STUDENT_FIELDS = ("student_id", "name", "grade", "coach_id", "status")
ROADMAP_FIELDS = ("student_id", "updated_at")
GOAL_FIELDS = ("goal_id", "title")
MILESTONE_FIELDS = ("milestone_id", "title", "status", "due_date")
PROGRESS_FIELDS = ("log_id", "student_id", "date", "text")
FAQ_FIELDS = ("faq_id", "question", "answer", "updated_at")
# Never internal_note: staff-only remarks (S012) and an injection attempt (S010).
SESSION_FIELDS = (
    "session_id",
    "student_id",
    "type",
    "mentor_name",
    "start",
    "duration_min",
    "status",
)


def pick(record: dict, fields: tuple[str, ...]) -> dict:
    return {field: record[field] for field in fields}


def public_student(student: dict) -> dict:
    return pick(student, STUDENT_FIELDS)


def public_progress_log(log: dict) -> dict:
    return pick(log, PROGRESS_FIELDS)


def public_faq(faq: dict) -> dict:
    return pick(faq, FAQ_FIELDS)


def public_roadmap(roadmap: dict) -> dict:
    goals = [
        {
            **pick(goal, GOAL_FIELDS),
            "milestones": [pick(m, MILESTONE_FIELDS) for m in goal["milestones"]],
        }
        for goal in roadmap["goals"]
    ]
    return {**pick(roadmap, ROADMAP_FIELDS), "goals": goals}


def public_session(session: dict) -> dict:
    return {
        **pick(session, SESSION_FIELDS),
        "start": session["start"].isoformat(),
        "summary": session["summary_for_family"] or None,
    }
