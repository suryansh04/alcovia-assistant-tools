import pytest
from conftest import student_ids


@pytest.mark.parametrize("name", ["tara", "TARA NAIR", "  Tara   Nair  ", "nair"])
def test_name_filter_ignores_case_and_extra_spaces(call, name):
    assert student_ids(call("list_students", "C01", "coach", name=name)) == ["ST008"]


def test_messy_stored_name_is_cleaned(call):
    response = call("list_students", "ST011", "teen")
    assert response["data"]["students"][0]["name"] == "Aarav Khanna"


def test_apostrophe_in_name_is_kept(call):
    response = call("list_students", "ST014", "teen")
    assert response["data"]["students"][0]["name"] == "Kiara D'Souza"


def test_shared_first_name_returns_every_match(call):
    assert student_ids(call("list_students", "C02", "coach", name="aarav")) == [
        "ST003",
        "ST011",
    ]


def test_paused_student_is_listed_with_status(call):
    response = call("list_students", "C03", "coach", name="Arjun")
    assert response["data"]["students"] == [
        {
            "student_id": "ST013",
            "name": "Arjun Malhotra",
            "grade": 10,
            "coach_id": "C03",
            "status": "paused",
        }
    ]


@pytest.mark.parametrize("name", ["", "   ", 7, ["Tara"]])
def test_blank_or_non_text_name_is_invalid(call, name):
    response = call("list_students", "C01", "coach", name=name)
    assert response["error"]["code"] == "invalid_request"


def test_null_name_means_no_filter(call):
    assert len(student_ids(call("list_students", "C01", "coach", name=None))) == 5


def test_roadmap_of_a_new_student_is_not_found_not_empty(call):
    response = call("get_roadmap", "P015", "parent", student_id="ST015")
    assert response["ok"] is False
    assert response["error"]["code"] == "not_found"


@pytest.mark.parametrize("student_id", ["st001", " ST001 "])
def test_student_id_ignores_case_and_spaces(call, student_id):
    response = call("get_roadmap", "ST001", "teen", student_id=student_id)
    assert response["data"]["student_id"] == "ST001"


def test_coach_can_read_roadmap_of_a_paused_student(call):
    assert call("get_roadmap", "C03", "coach", student_id="ST013")["ok"] is True


def roadmap_milestones(response: dict) -> dict:
    return {
        m["milestone_id"]: m
        for goal in response["data"]["goals"]
        for m in goal["milestones"]
    }


def test_milestone_that_a_newer_log_contradicts_is_unconfirmed(call):
    # Roadmap (updated 2026-12-01) says "done"; log L057 (2026-12-18) says pending.
    milestones = roadmap_milestones(
        call("get_roadmap", "ST002", "teen", student_id="ST002")
    )
    prototype = milestones["ST002-G1-M2"]
    assert prototype["status"] == "unconfirmed"
    assert "'done'" in prototype["note"]
    assert "2026-12-18" in prototype["note"]
    assert "still pending" in prototype["note"]
    flagged = [mid for mid, m in milestones.items() if m["status"] == "unconfirmed"]
    assert flagged == ["ST002-G1-M2"]
    assert [mid for mid, m in milestones.items() if "note" in m] == flagged


def test_unconfirmed_status_does_not_change_the_stored_roadmap(call):
    first = call("get_roadmap", "P002", "parent", student_id="ST002")
    second = call("get_roadmap", "P002", "parent", student_id="ST002")
    assert first == second


def test_roadmaps_without_newer_logs_have_no_notes(call):
    for student_id in ["ST005", "ST006"]:
        roadmap = call("get_roadmap", "P004", "parent", student_id=student_id)["data"]
        for goal in roadmap["goals"]:
            for milestone in goal["milestones"]:
                assert set(milestone) == {"milestone_id", "title", "status", "due_date"}


def sessions(call, student_id: str, status: str | None = None) -> list[dict]:
    args = {"student_id": student_id}
    if status:
        args["status"] = status
    return call("list_sessions", student_id, "teen", **args)["data"]["sessions"]


def session_ids(session_list: list[dict]) -> list[str]:
    return [s["session_id"] for s in session_list]


def test_past_session_never_marked_done_is_past_and_completed(call):
    assert "S006" not in session_ids(sessions(call, "ST002", "upcoming"))
    s006 = next(s for s in sessions(call, "ST002", "past") if s["session_id"] == "S006")
    assert s006["status"] == "completed"
    assert s006["summary"] == "Worked on talk structure."


def test_utc_start_time_is_shown_in_ist(call):
    # S007 is stored as 06:00Z: 11:30 IST today, 1.5 hours after "now".
    upcoming = sessions(call, "ST007", "upcoming")
    assert upcoming[0]["session_id"] == "S007"
    assert upcoming[0]["start"] == "2026-12-21T11:30:00+05:30"
    s008 = next(s for s in sessions(call, "ST010", "past") if s["session_id"] == "S008")
    assert s008["start"] == "2026-12-20T18:00:00+05:30"


def test_cancelled_session_is_not_upcoming_but_is_listed(call):
    # S009 (23 Dec) was cancelled; ST004's next real session is S028 (29 Dec).
    assert session_ids(sessions(call, "ST004", "upcoming")) == ["S028"]
    s009 = next(s for s in sessions(call, "ST004") if s["session_id"] == "S009")
    assert s009["status"] == "cancelled"


def test_duplicated_session_is_listed_once(call):
    assert session_ids(sessions(call, "ST012")).count("S057") == 1


@pytest.mark.parametrize("status", [None, "upcoming", "past"])
def test_sessions_are_sorted_earliest_first(call, status):
    starts = [s["start"] for s in sessions(call, "ST002", status)]
    assert starts == sorted(starts)
    assert starts


def test_past_and_upcoming_together_cover_every_live_session(call):
    every = set(session_ids(sessions(call, "ST001")))
    split = session_ids(sessions(call, "ST001", "past")) + session_ids(
        sessions(call, "ST001", "upcoming")
    )
    assert every == set(split)
    assert len(split) == len(set(split)) == 5


def test_missing_or_empty_summary_is_null(call):
    s011 = sessions(call, "ST009", "past")
    assert next(s for s in s011 if s["session_id"] == "S011")["summary"] is None
    assert all(s["summary"] is None for s in sessions(call, "ST009", "upcoming"))


def test_session_booked_in_winter_break_is_unconfirmed_but_still_upcoming(call):
    [s068] = sessions(call, "ST015", "upcoming")
    assert s068["session_id"] == "S068"
    assert s068["status"] == "unconfirmed"
    assert "winter break" in s068["note"]
    assert all("note" not in s for s in sessions(call, "ST001"))


@pytest.mark.parametrize("status", ["next", "UPCOMING", "", "all", 1])
def test_unknown_session_status_filter_is_invalid(call, status):
    response = call("list_sessions", "ST001", "teen", student_id="ST001", status=status)
    assert response["error"]["code"] == "invalid_request"


def progress(call, student_id: str, **dates) -> list[dict]:
    response = call("get_progress", student_id, "teen", student_id=student_id, **dates)
    return response["data"]["entries"]


def test_progress_dates_in_day_month_year_are_cleaned_and_sorted(call):
    entries = progress(call, "ST002")
    assert [e["log_id"] for e in entries] == [
        "L008",
        "L007",
        "L005",
        "L006",
        "L057",
    ]
    assert next(e for e in entries if e["log_id"] == "L006")["date"] == "2026-12-17"


def test_progress_logged_with_lowercase_student_id_is_found(call):
    entries = progress(call, "ST003")
    assert "L010" in [e["log_id"] for e in entries]
    assert {e["student_id"] for e in entries} == {"ST003"}


def test_progress_range_includes_both_end_days(call):
    one_day = progress(call, "ST012", **{"from": "2026-12-17", "to": "2026-12-17"})
    assert [e["log_id"] for e in one_day] == ["L048"]


def test_progress_range_can_be_open_on_either_side(call):
    assert [e["log_id"] for e in progress(call, "ST012", **{"from": "2026-12-10"})] == [
        "L047",
        "L048",
    ]
    assert [e["log_id"] for e in progress(call, "ST012", to="2026-11-30")] == ["L045"]


def test_progress_with_nothing_logged_is_an_empty_list(call):
    assert progress(call, "ST015") == []
    assert progress(call, "ST012", **{"from": "2027-01-01"}) == []


@pytest.mark.parametrize(
    "dates",
    [
        {"from": "01/11/2026"},
        {"from": "2026-02-30"},
        {"to": "2026-11-1"},
        {"to": "yesterday"},
        {"from": 20261101},
        {"from": "2026-12-10", "to": "2026-12-01"},
        {"from_date": "2026-12-10"},
    ],
    ids=[
        "day first",
        "no such day",
        "short month",
        "word",
        "number",
        "from after to",
        "python name",
    ],
)
def test_bad_progress_dates_are_invalid(call, dates):
    response = call("get_progress", "ST012", "teen", student_id="ST012", **dates)
    assert response["error"]["code"] == "invalid_request"


def faqs_for(call, query: str, caller=("ST004", "teen")) -> list[str]:
    response = call("search_faqs", *caller, query=query)
    return [faq["faq_id"] for faq in response["data"]["results"]]


@pytest.mark.parametrize(
    ("query", "best"),
    [
        ("How do I reschedule a session?", "F017"),
        ("can we move Thursday's session", "F017"),
        ("refund policy", "F018"),
        ("can I get my money back", "F018"),
        ("is there a winter break", "F016"),
        ("can I switch mentor", "F010"),
        ("pause the programme", "F011"),
        ("can I pay in instalments", "F014"),
        ("what happens if I miss a session", "F005"),
        ("is there a discount for siblings", "F015"),
        ("sibling discount", "F015"),
        ("how are workshops held", "F009"),
        ("what payment methods do you accept", "F014"),
        ("what is the alcovia program", "F001"),
        ("can the program be paused", "F011"),
        ("what is alcovia", "F001"),
        ("moving my session", "F017"),
        ("can we shift the session", "F017"),
    ],
)
def test_faq_search_puts_the_answering_entry_first(call, query, best):
    assert faqs_for(call, query)[0] == best


@pytest.mark.parametrize("query", ["reschedule a session", "refund policy"])
def test_outdated_duplicate_faqs_are_never_returned(call, query):
    found = faqs_for(call, query)
    assert "F002" not in found
    assert "F003" not in found


@pytest.mark.parametrize(
    "query",
    [
        "how much does the programme cost",
        "is there a session tomorrow",
        "when is my next session",
        "do sessions happen on sunday",
        "how much money is the programme",
        "do I need to pay for the app",
        "can I reschedule a workshop",
        "what is the fee",
        "what are the fees",
        "what is the weather today",
        "how do I",
    ],
)
def test_faq_search_returns_nothing_rather_than_a_loose_match(call, query):
    assert faqs_for(call, query) == []


def test_faq_result_fields(call):
    response = call("search_faqs", "ST004", "teen", query="how long is a session")
    for faq in response["data"]["results"]:
        assert set(faq) == {"faq_id", "question", "answer", "updated_at"}


@pytest.mark.parametrize("query", ["", "   ", None, 5])
def test_blank_or_missing_faq_query_is_invalid(call, query):
    response = call("search_faqs", "ST004", "teen", query=query)
    assert response["error"]["code"] == "invalid_request"
