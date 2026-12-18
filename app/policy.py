from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import NoReturn

from app.errors import ToolError
from app.store import store

# FAQ F016
WINTER_BREAK = (date(2026, 12, 30), date(2027, 1, 3))
# FAQ F017
RESCHEDULE_NOTICE = timedelta(hours=12)
RESCHEDULES_PER_MONTH = 3
# Assumption (D12): no source gives session hours.
SESSION_HOURS = (time(8, 0), time(21, 0))
# Assumption (D12): a longer move is a cancellation, not a reschedule.
MAX_MOVE = timedelta(days=30)


def in_winter_break(moment: datetime) -> bool:
    first_day, last_day = WINTER_BREAK
    return first_day <= moment.astimezone(store.now.tzinfo).date() <= last_day


@dataclass(frozen=True)
class Caller:
    caller_id: str
    role: str
    student_ids: frozenset[str]


def identify_caller(caller_id: str, role: str) -> Caller:
    if role == "teen" and caller_id in store.students:
        linked = {caller_id}
    elif role == "parent" and caller_id in store.parents:
        linked = {
            sid for sid, s in store.students.items() if caller_id in s["parent_ids"]
        }
    elif role == "coach" and caller_id in store.coaches:
        linked = {
            sid for sid, s in store.students.items() if s["coach_id"] == caller_id
        }
    else:
        raise ToolError(
            "forbidden", f"There is no {role} account with id '{caller_id}'."
        )
    return Caller(caller_id, role, frozenset(linked))


def check_student_access(caller: Caller, student_id: str) -> None:
    if student_id in caller.student_ids:
        return
    if student_id in store.students:
        raise ToolError(
            # No id: for a session, it would show which student owns it.
            "forbidden",
            "This user is not allowed to see or act for this student.",
        )
    raise ToolError("not_found", f"There is no student with id '{student_id}'.")


def ask_which_student(caller: Caller) -> NoReturn:
    choices = ", ".join(
        f"{sid} ({store.students[sid]['name']})" for sid in sorted(caller.student_ids)
    )
    raise ToolError(
        "needs_clarification",
        f"student_id is missing and this user can act for several students: "
        f"{choices}. Ask the user which one, then call again with its student_id.",
    )


def can_see_faq(caller: Caller, faq: dict) -> bool:
    return faq["audience"] == "all" or caller.role == "coach"


def check_reschedule(session: dict, new_start: datetime) -> None:
    session_id, student_id = session["session_id"], session["student_id"]
    if session["start"] <= store.now:
        refuse(
            f"Session {session_id} was at {session['start'].isoformat()}, which has "
            "passed. Only future sessions can be rescheduled."
        )
    if session["status"] != "scheduled":
        refuse(
            f"Session {session_id} is {session['status']}, so it cannot be "
            "rescheduled. Ask the coach to book a new session."
        )
    if session["start"] - store.now < RESCHEDULE_NOTICE:
        refuse(
            f"Session {session_id} starts in less than 12 hours. FAQ F017 needs at "
            "least 12 hours' notice. Ask the coach."
        )
    # All actions happen at the fixed "now", so all fall in the current month.
    used = sum(
        1
        for action in store.actions
        if action["action"] == "reschedule_session"
        and action["student_id"] == student_id
    )
    if used >= RESCHEDULES_PER_MONTH:
        refuse(
            f"Student {student_id} has already rescheduled {used} sessions this "
            "month, the limit in FAQ F017. Ask the coach."
        )
    if new_start - store.now < RESCHEDULE_NOTICE:
        refuse(
            "The new time must be at least 12 hours from now "
            f"({store.now.isoformat()}), so the mentor gets notice too."
        )
    if new_start == session["start"]:
        refuse(f"Session {session_id} is already at that time.")
    # From the original booking, so moves in a row cannot add up.
    if abs(new_start - session["original_start"]) > MAX_MOVE:
        refuse(
            "A session can move at most 30 days from its original time "
            f"({session['original_start'].isoformat()}). For a longer change, ask "
            "the coach."
        )
    if in_winter_break(new_start):
        refuse(
            "The new time is in the winter break (30 Dec to 3 Jan), when there are "
            "no sessions (FAQ F016). Choose another day."
        )
    first_start, last_start = SESSION_HOURS
    if not first_start <= new_start.astimezone(store.now.tzinfo).time() <= last_start:
        refuse("Sessions start between 08:00 and 21:00 IST. Choose another time.")
    for other in store.sessions.values():
        if other is session or other["status"] != "scheduled":
            continue
        if not overlaps(other, new_start, session["duration_min"]):
            continue
        if other["student_id"] == student_id:
            refuse(
                f"Student {student_id} already has session {other['session_id']} "
                "at that time. Choose another time."
            )
        if other["mentor_id"] == session["mentor_id"]:
            # Do not name the other session: it is another family's data.
            refuse(
                "The mentor already has a session at that time. Choose another time."
            )


def check_escalation(student_id: str, reason: str, summary: str) -> None:
    for action in store.actions:
        if (
            action["action"] == "escalate_to_coach"
            and action["student_id"] == student_id
            and action["reason"].casefold() == reason.casefold()
            and action["summary"] == summary
        ):
            refuse(
                f"This was already sent to the coach as task {action['task_id']}. "
                "Do not send it again; tell the user it is with the coach."
            )


def check_feedback(student_id: str, text: str) -> None:
    for action in store.actions:
        if (
            action["action"] == "log_feedback"
            and action["student_id"] == student_id
            and action["text"] == text
        ):
            refuse(
                f"This feedback is already recorded as {action['feedback_id']}. "
                "Do not send it again."
            )


def overlaps(session: dict, start: datetime, duration_min: int) -> bool:
    end = start + timedelta(minutes=duration_min)
    other_end = session["start"] + timedelta(minutes=session["duration_min"])
    return start < other_end and session["start"] < end


def refuse(message: str) -> NoReturn:
    raise ToolError("invalid_request", message)
