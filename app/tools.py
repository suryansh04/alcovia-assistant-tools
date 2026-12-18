import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app import faq_search
from app.errors import ToolError
from app.policy import (
    Caller,
    can_see_faq,
    check_escalation,
    check_feedback,
    check_reschedule,
    in_winter_break,
)
from app.public_fields import (
    public_faq,
    public_progress_log,
    public_roadmap,
    public_session,
    public_student,
)
from app.store import store

NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def parse_iso_date(text: str) -> date:
    # Only YYYY-MM-DD: "01/11/2026" could mean 1 Nov or 11 Jan, so it is refused.
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise ValueError("use YYYY-MM-DD, e.g. 2026-12-01")
    return date.fromisoformat(text)


IsoDate = Annotated[
    str, AfterValidator(parse_iso_date), Field(json_schema_extra={"format": "date"})
]
StudentId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True, min_length=1),
    Field(description="The student's id, e.g. 'ST001'. Get it from list_students."),
]


def parse_ist_datetime(text: str) -> datetime:
    # A bare date would silently become midnight.
    if not re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}", text):
        raise ValueError("use a date and time, e.g. 2026-12-28T17:30:00+05:30")
    moment = datetime.fromisoformat(text)
    # Alcovia serves only families in India (D12).
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=store.now.tzinfo)
    try:
        return moment.astimezone(store.now.tzinfo)
    except OverflowError:
        raise ValueError("the date is out of range") from None


IstDatetime = Annotated[str, AfterValidator(parse_ist_datetime)]


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    def student_to_check(self) -> str | None:
        return getattr(self, "student_id", None)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[ToolArgs]
    handler: Callable[[Caller, ToolArgs], dict]


class ListStudentsArgs(ToolArgs):
    name: NonBlankText | None = Field(
        None,
        description="Part of a student's name, any case, e.g. 'tara'. Omit to list all.",
    )


def list_students(caller: Caller, args: ListStudentsArgs) -> dict:
    students = [store.students[sid] for sid in sorted(caller.student_ids)]
    if args.name:
        query = " ".join(args.name.split()).casefold()
        students = [s for s in students if query in s["name"].casefold()]
    return {"students": [public_student(s) for s in students]}


class GetRoadmapArgs(ToolArgs):
    student_id: StudentId


def get_roadmap(caller: Caller, args: GetRoadmapArgs) -> dict:
    roadmap = store.roadmaps.get(args.student_id)
    if roadmap is None:
        raise ToolError(
            "not_found",
            f"Student '{args.student_id}' has no roadmap yet. Do not invent one; "
            "the coach creates it after onboarding.",
        )
    result = public_roadmap(roadmap)
    for goal in result["goals"]:
        for milestone in goal["milestones"]:
            newer_log = find_newer_log_about(milestone["title"], roadmap)
            if newer_log:
                milestone["note"] = (
                    f"The roadmap ({roadmap['updated_at']}) says "
                    f"'{milestone['status']}'. A newer progress log "
                    f'({newer_log["date"]}) says: "{newer_log["text"]}" '
                    "Ask the coach to confirm."
                )
                milestone["status"] = "unconfirmed"
    return result


def find_newer_log_about(milestone_title: str, roadmap: dict) -> dict | None:
    for log in reversed(store.progress_logs):
        if (
            log["student_id"] == roadmap["student_id"]
            and log["date"] > roadmap["updated_at"]
            and milestone_title.casefold() in log["text"].casefold()
        ):
            return log
    return None


class ListSessionsArgs(ToolArgs):
    student_id: StudentId
    status: Literal["upcoming", "past"] | None = Field(
        None,
        description=(
            "'upcoming' for sessions that will take place, 'past' for sessions "
            "before now. Omit to get all sessions, including cancelled ones."
        ),
    )


def list_sessions(caller: Caller, args: ListSessionsArgs) -> dict:
    sessions = [
        s for s in store.sessions.values() if s["student_id"] == args.student_id
    ]
    if args.status == "upcoming":
        sessions = [
            s for s in sessions if s["status"] == "scheduled" and s["start"] > store.now
        ]
    elif args.status == "past":
        sessions = [s for s in sessions if s["start"] <= store.now]
    result = []
    for session in sorted(sessions, key=lambda s: s["start"]):
        public = public_session(session)
        if session["status"] == "scheduled" and in_winter_break(session["start"]):
            # Checked on every call, so a reschedule out of the break clears it (F9).
            public["status"] = "unconfirmed"
            public["note"] = (
                "This session is booked on a date in the winter break (30 Dec to "
                "3 Jan), when there are no sessions (FAQ F016). Ask the coach to "
                "confirm."
            )
        result.append(public)
    return {"sessions": result}


class GetProgressArgs(ToolArgs):
    # "from" is a Python keyword, so the fields use aliases.
    student_id: StudentId
    from_date: IsoDate | None = Field(
        None, alias="from", description="First day to include, YYYY-MM-DD."
    )
    to_date: IsoDate | None = Field(
        None, alias="to", description="Last day to include, YYYY-MM-DD."
    )

    @model_validator(mode="after")
    def check_range_order(self):
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError("'from' must be on or before 'to'")
        return self


def get_progress(caller: Caller, args: GetProgressArgs) -> dict:
    entries = [
        log
        for log in store.progress_logs
        if log["student_id"] == args.student_id
        and (args.from_date is None or log["date"] >= args.from_date.isoformat())
        and (args.to_date is None or log["date"] <= args.to_date.isoformat())
    ]
    return {"entries": [public_progress_log(log) for log in entries]}


class SearchFaqsArgs(ToolArgs):
    query: NonBlankText = Field(
        description="The user's question in plain words, e.g. 'how long is a session'."
    )


def search_faqs(caller: Caller, args: SearchFaqsArgs) -> dict:
    visible = [faq for faq in store.faqs if can_see_faq(caller, faq)]
    return {"results": [public_faq(f) for f in faq_search.search(args.query, visible)]}


class RescheduleSessionArgs(ToolArgs):
    session_id: Annotated[
        str,
        StringConstraints(strip_whitespace=True, to_upper=True, min_length=1),
        Field(description="The session's id, e.g. 'S005'. Get it from list_sessions."),
    ]
    new_datetime: IstDatetime = Field(
        description="The new start date and time, ISO 8601, e.g. "
        "'2026-12-28T17:30:00+05:30'. A time without a zone is read as IST."
    )

    def student_to_check(self) -> str:
        return find_session(self.session_id)["student_id"]


def find_session(session_id: str) -> dict:
    session = store.sessions.get(session_id)
    if session is None:
        raise ToolError("not_found", f"There is no session with id '{session_id}'.")
    return session


def reschedule_session(caller: Caller, args: RescheduleSessionArgs) -> dict:
    session = find_session(args.session_id)
    new_start = args.new_datetime
    check_reschedule(session, new_start)
    # Log first: if the write fails, the session is not changed.
    store.record_action(
        {
            "action": "reschedule_session",
            "caller_id": caller.caller_id,
            "role": caller.role,
            "session_id": session["session_id"],
            "student_id": session["student_id"],
            "old_start": session["start"].isoformat(),
            "new_start": new_start.isoformat(),
        }
    )
    session["start"] = new_start
    return {"session": public_session(session)}


class EscalateToCoachArgs(ToolArgs):
    student_id: StudentId
    reason: NonBlankText = Field(
        max_length=100,
        description="A short label for the topic, e.g. 'mentor_change', "
        "'schedule', 'complaint', 'wellbeing', 'payment'.",
    )
    summary: NonBlankText = Field(
        max_length=5000,
        description="What the user wants and why, in a few sentences, so the coach "
        "can act without asking again.",
    )


def escalate_to_coach(caller: Caller, args: EscalateToCoachArgs) -> dict:
    check_escalation(args.student_id, args.reason, args.summary)
    done_before = sum(1 for a in store.actions if a["action"] == "escalate_to_coach")
    task = {
        "task_id": f"T-{done_before + 1:04d}",
        "student_id": args.student_id,
        "coach_id": store.students[args.student_id]["coach_id"],
        "reason": args.reason,
    }
    store.record_action(
        {
            "action": "escalate_to_coach",
            "caller_id": caller.caller_id,
            "role": caller.role,
            **task,
            "summary": args.summary,
        }
    )
    return {"task": task}


class LogFeedbackArgs(ToolArgs):
    student_id: StudentId
    text: NonBlankText = Field(
        max_length=5000,
        description="The feedback or complaint in the user's own words.",
    )


def log_feedback(caller: Caller, args: LogFeedbackArgs) -> dict:
    check_feedback(args.student_id, args.text)
    done_before = sum(1 for a in store.actions if a["action"] == "log_feedback")
    feedback = {
        "feedback_id": f"FB-{done_before + 1:04d}",
        "student_id": args.student_id,
    }
    store.record_action(
        {
            "action": "log_feedback",
            "caller_id": caller.caller_id,
            "role": caller.role,
            **feedback,
            "text": args.text,
        }
    )
    return {"feedback": feedback}


TOOLS = {
    tool.name: tool
    for tool in [
        Tool(
            name="list_students",
            description=(
                "List the students the current user can act for. A teen gets only "
                "themselves, a parent gets their own children, and a coach gets the "
                "students assigned to them. Call this first when you need a student_id, "
                "or when the user mentions a student by name and you must find out who "
                "they mean. If several students match a name, ask the user which one. "
                "An empty list means no student with that name is linked to this user: "
                "say so and do not guess another student. Each student has student_id, "
                "name, grade, coach_id and status ('active' or 'paused')."
            ),
            args_model=ListStudentsArgs,
            handler=list_students,
        ),
        Tool(
            name="get_roadmap",
            description=(
                "Get a student's roadmap: their goals for the year, and each goal's "
                "milestones with status ('done', 'in_progress', 'not_started' or "
                "'unconfirmed') and due_date. Use it for questions such as 'what is "
                "left on the roadmap?' or 'is the prototype done?'. updated_at is the "
                "date the roadmap was last changed. 'unconfirmed' means a newer "
                "progress log may disagree with the roadmap; its 'note' gives both "
                "sources. Tell the user both, say it needs the coach to confirm, and "
                "do not say it is done or not done. Errors: not_found means the student has no roadmap "
                "yet (new students) or the id does not exist; forbidden means this "
                "user may not see that student."
            ),
            args_model=GetRoadmapArgs,
            handler=get_roadmap,
        ),
        Tool(
            name="list_sessions",
            description=(
                "List a student's mentor sessions, earliest first. Use status "
                "'upcoming' for 'when is my next session?' (the first result is the "
                "next one) and 'past' for sessions that already took place. Omit "
                "status to see everything, including cancelled sessions. Each session "
                "has session_id (needed by reschedule_session), mentor_name, start "
                "(ISO 8601 with time zone; times are in IST, +05:30), duration_min, "
                "status ('scheduled', 'completed', 'cancelled' or 'unconfirmed') and "
                "summary (what the session covered, or null). 'unconfirmed' means the "
                "data disagrees about this session, e.g. a booking inside the winter "
                "break, or a past session whose outcome was never recorded. Do not "
                "say it will happen or did happen: tell the user what its 'note' "
                "says, if any, and that the coach must confirm. An empty list means there are no such sessions: "
                "say so. Errors: not_found means the student id does not exist; "
                "forbidden means this user may not see that student."
            ),
            args_model=ListSessionsArgs,
            handler=list_sessions,
        ),
        Tool(
            name="get_progress",
            description=(
                "Get a student's dated progress entries, written by the coach after "
                "check-ins, earliest first. Use it for 'how is she doing?' or 'what "
                "happened this month?'. 'from' and 'to' are optional and inclusive "
                "(YYYY-MM-DD); omit both for all entries. An empty list means no "
                "progress was logged in that range: say so, do not guess. Errors: "
                "invalid_request means a date is not YYYY-MM-DD or 'from' is after "
                "'to'; not_found means the student id does not exist; forbidden means "
                "this user may not see that student."
            ),
            args_model=GetProgressArgs,
            handler=get_progress,
        ),
        Tool(
            name="search_faqs",
            description=(
                "Search the programme FAQs: policies, session rules, payments, "
                "refunds, breaks, workshops, the app. Use it for general questions, "
                "not for one student's data. Results are best first; only use what an "
                "entry's answer says. An empty list means no FAQ answers the "
                "question: say you do not know and suggest asking the coach. Never "
                "answer from a FAQ that is only loosely related."
            ),
            args_model=SearchFaqsArgs,
            handler=search_faqs,
        ),
        Tool(
            name="reschedule_session",
            description=(
                "Move a scheduled session to a new start time. This changes the real "
                "booking: call it only after the user has confirmed the exact new "
                "date and time. Get session_id from list_sessions. new_datetime is "
                "read as IST (+05:30) unless it gives another zone. Rules (FAQ F017, F016): "
                "the session must be scheduled and start at least 12 hours from now; "
                "the new time must also be at least 12 hours from now; at most 3 "
                "reschedules per student per month; no sessions from 30 December to "
                "3 January; the new start must be between 08:00 and 21:00 IST and "
                "at most 30 days from the originally booked start; "
                "the new time must not clash with the student's or the "
                "mentor's other sessions. Returns the updated session. Errors: "
                "invalid_request means a rule refused the move or the input is wrong; "
                "the message says which, so tell the user and do not retry with a "
                "time they did not choose. not_found means the session id does not "
                "exist; forbidden means this user may not act for that student."
            ),
            args_model=RescheduleSessionArgs,
            handler=reschedule_session,
        ),
        Tool(
            name="escalate_to_coach",
            description=(
                "Create a task for the student's own coach, when the user needs a "
                "person: a request you cannot do with the other tools (e.g. change "
                "mentor, pause the programme, a refused reschedule), a complaint "
                "that needs action, or a worry about the student. The coach is "
                "found from the student; you cannot choose another coach. Write a "
                "summary the coach can act on without asking again. It does not "
                "message anyone now: tell the user the coach will follow up, but do "
                "not promise a time. Returns the task with task_id and coach_id. "
                "Errors: invalid_request means an argument is missing or blank, or "
                "the same request was already sent (the message gives its task_id); "
                "not_found means the student id does not exist; forbidden means "
                "this user may not act for that student. For simple feedback with "
                "no action needed, use log_feedback instead."
            ),
            args_model=EscalateToCoachArgs,
            handler=escalate_to_coach,
        ),
        Tool(
            name="log_feedback",
            description=(
                "Record feedback or a complaint about the programme for a student: "
                "a session, a workshop, a mentor, the app. Use it when the user "
                "wants their opinion noted and no person needs to act. If the user "
                "needs something done, or is worried about the student, use "
                "escalate_to_coach instead. Put the user's words in text; do not "
                "add your own opinion. It does not message anyone now. Returns "
                "feedback_id. Errors: invalid_request means the text is missing or "
                "blank, or the same feedback was already recorded (the message "
                "gives its feedback_id); not_found means the student id does not "
                "exist; forbidden means this user may not act for that student."
            ),
            args_model=LogFeedbackArgs,
            handler=log_feedback,
        ),
    ]
}
