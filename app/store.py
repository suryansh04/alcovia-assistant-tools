import json
from datetime import date, datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ACTIONS_LOG = DATA_DIR.parent / "actions_log.jsonl"


def read_data_file(name: str):
    with open(DATA_DIR / f"{name}.json", encoding="utf-8") as file:
        return json.load(file)


def clean_name(name: str) -> str:
    name = " ".join(name.split())
    return name.title() if name.islower() else name


def clean_log_date(text: str) -> str:
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return datetime.strptime(text, "%d/%m/%Y").date().isoformat()


def clean_session(session: dict, now: datetime) -> dict:
    start = datetime.fromisoformat(session["start"]).astimezone(now.tzinfo)
    status = session["status"]
    # A past session marked scheduled took place only if it has a summary (D9).
    if status == "scheduled" and start < now:
        status = "completed" if session["summary_for_family"] else "unconfirmed"
    return {**session, "start": start, "original_start": start, "status": status}


def clean_progress_log(log: dict) -> dict:
    return {
        **log,
        "student_id": log["student_id"].upper(),
        "date": clean_log_date(log["date"]),
    }


def keep_newest_faq_per_question(faqs: list[dict]) -> list[dict]:
    newest = {}
    for faq in sorted(faqs, key=lambda faq: faq["updated_at"]):
        newest[faq["question"].casefold()] = faq
    return sorted(newest.values(), key=lambda faq: faq["faq_id"])


class Store:
    def __init__(self):
        # Not reset(): an import (e.g. by the tests) must not erase a running server's log.
        self.load()

    def load(self) -> None:
        self.now = datetime.fromisoformat(read_data_file("meta")["now"])
        self.students = {
            student["student_id"]: {**student, "name": clean_name(student["name"])}
            for student in read_data_file("students")
        }
        self.parents = {
            parent["parent_id"]: parent for parent in read_data_file("parents")
        }
        self.coaches = {coach["coach_id"]: coach for coach in read_data_file("coaches")}
        self.roadmaps = {
            roadmap["student_id"]: roadmap for roadmap in read_data_file("roadmaps")
        }
        self.progress_logs = sorted(
            (clean_progress_log(log) for log in read_data_file("progress_logs")),
            key=lambda log: (log["date"], log["log_id"]),
        )
        self.faqs = keep_newest_faq_per_question(read_data_file("faqs"))
        # Keyed by id, so the duplicate S057 row collapses.
        self.sessions = {
            session["session_id"]: clean_session(session, self.now)
            for session in read_data_file("sessions")
        }
        self.actions = []

    def reset(self) -> None:
        self.load()
        # A log of changes that the reloaded data does not have would be false.
        ACTIONS_LOG.write_text("", encoding="utf-8")

    def record_action(self, entry: dict) -> None:
        entry = {"at": self.now.isoformat(), **entry}
        with open(ACTIONS_LOG, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")
        self.actions.append(entry)


store = Store()
