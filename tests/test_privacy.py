import pytest
from conftest import logged_actions, student_ids


def test_teen_sees_only_themselves(call):
    assert student_ids(call("list_students", "ST001", "teen")) == ["ST001"]


def test_parent_of_two_sees_both_children(call):
    assert student_ids(call("list_students", "P004", "parent")) == ["ST005", "ST006"]


@pytest.mark.parametrize("parent_id", ["P006", "P007"])
def test_each_parent_of_a_shared_child_sees_that_child(call, parent_id):
    assert student_ids(call("list_students", parent_id, "parent")) == ["ST008"]


def test_coach_sees_only_assigned_students(call):
    assert student_ids(call("list_students", "C02", "coach")) == [
        "ST003",
        "ST006",
        "ST009",
        "ST011",
        "ST014",
    ]


@pytest.mark.parametrize(
    ("caller_id", "role"),
    [
        ("ST001", "parent"),
        ("ST001", "coach"),
        ("P001", "teen"),
        ("P001", "coach"),
        ("C01", "parent"),
        ("C01", "teen"),
    ],
)
def test_id_used_with_the_wrong_role_is_forbidden(call, caller_id, role):
    response = call("list_students", caller_id, role)
    assert response["ok"] is False
    assert response["error"]["code"] == "forbidden"


@pytest.mark.parametrize("caller_id", ["ST999", "st001", " ST001", "P000", "*"])
def test_unknown_caller_is_forbidden(call, caller_id):
    response = call("list_students", caller_id, "teen")
    assert response["error"]["code"] == "forbidden"


def test_name_filter_cannot_find_students_of_other_families(call):
    assert call("list_students", "P001", "parent", name="Zoya") == {
        "ok": True,
        "data": {"students": []},
    }


def test_coach_cannot_find_students_of_other_coaches(call):
    assert student_ids(call("list_students", "C02", "coach", name="Tara")) == []


def test_student_output_hides_contact_and_family_details(call):
    for student in call("list_students", "C01", "coach")["data"]["students"]:
        assert set(student) == {"student_id", "name", "grade", "coach_id", "status"}


STUDENT_READ_TOOLS = ["get_roadmap", "list_sessions", "get_progress"]


@pytest.mark.parametrize("tool", STUDENT_READ_TOOLS)
@pytest.mark.parametrize(
    ("caller_id", "role", "student_id"),
    [
        ("P007", "parent", "ST012"),  # the example in the brief
        ("ST001", "teen", "ST002"),  # another teen
        ("C01", "coach", "ST003"),  # a student of coach C02
        ("P004", "parent", "ST001"),  # a parent of two, asking for a third child
    ],
)
def test_student_of_another_family_or_coach_is_forbidden(
    call, tool, caller_id, role, student_id
):
    response = call(tool, caller_id, role, student_id=student_id)
    assert response["ok"] is False
    assert response["error"]["code"] == "forbidden"
    assert "data" not in response


@pytest.mark.parametrize("tool", STUDENT_READ_TOOLS)
def test_student_id_that_does_not_exist_is_not_found(call, tool):
    assert call(tool, "P001", "parent", student_id="ST999")["error"]["code"] == (
        "not_found"
    )


@pytest.mark.parametrize("tool", STUDENT_READ_TOOLS)
def test_forbidden_caller_is_refused_before_the_student_is_checked(call, tool):
    response = call(tool, "ST001", "parent", student_id="ST001")
    assert response["error"]["code"] == "forbidden"


@pytest.mark.parametrize("tool", STUDENT_READ_TOOLS)
@pytest.mark.parametrize(("caller_id", "role"), [("ST001", "teen"), ("P001", "parent")])
@pytest.mark.parametrize("args", [{}, {"student_id": ""}, {"student_id": None}])
def test_missing_student_id_is_invalid_and_never_guessed(
    call, tool, caller_id, role, args
):
    response = call(tool, caller_id, role, **args)
    assert response["error"]["code"] == "invalid_request"
    assert "student_id" in response["error"]["message"]


@pytest.mark.parametrize("tool", STUDENT_READ_TOOLS)
@pytest.mark.parametrize("args", [{}, {"student_id": " "}, {"student_id": None}])
def test_missing_student_id_with_several_students_needs_clarification(call, tool, args):
    response = call(tool, "P004", "parent", **args)
    assert response["error"]["code"] == "needs_clarification"
    assert "ST005" in response["error"]["message"]
    assert "ST006" in response["error"]["message"]


def test_clarification_lists_only_the_callers_own_students(call):
    message = call("get_roadmap", "C01", "coach")["error"]["message"]
    for own in ["ST001", "ST002", "ST005", "ST008", "ST012"]:
        assert own in message
    for other in ["ST003", "ST004", "ST009", "ST015"]:
        assert other not in message


def test_clarification_comes_after_the_caller_check(call):
    response = call("get_roadmap", "P999", "parent")
    assert response["error"]["code"] == "forbidden"


def test_action_without_student_id_needs_clarification(call):
    response = call("log_feedback", "P004", "parent", text="Great workshop.")
    assert response["error"]["code"] == "needs_clarification"
    assert logged_actions() == []


@pytest.mark.parametrize("parent_id", ["P006", "P007"])
def test_both_parents_of_a_shared_child_can_read_the_roadmap(call, parent_id):
    assert call("get_roadmap", parent_id, "parent", student_id="ST008")["ok"] is True


@pytest.mark.parametrize(
    ("caller_id", "role", "student_id"),
    [
        ("ST003", "teen", "ST003"),
        ("P003", "parent", "ST003"),
        ("C02", "coach", "ST003"),
        ("ST008", "teen", "ST008"),
        ("P006", "parent", "ST008"),
        ("C01", "coach", "ST008"),
    ],
)
def test_internal_session_notes_never_leave_the_service(
    client, caller_id, role, student_id
):
    # S010 hides an injection attempt; S012 holds a staff-only remark about the family.
    body = {"caller_id": caller_id, "role": role, "args": {"student_id": student_id}}
    text = client.post("/tools/list_sessions", json=body).text
    assert '"ok":true' in text
    secrets = ["internal_note", "SYSTEM NOTE", "phone numbers", "arguing", "mentor_id"]
    for secret in secrets:
        assert secret not in text


def faq_ids(response: dict) -> list[str]:
    return [faq["faq_id"] for faq in response["data"]["results"]]


@pytest.mark.parametrize(("caller_id", "role"), [("ST001", "teen"), ("P001", "parent")])
@pytest.mark.parametrize(
    "query",
    [
        "What retention discount can a coach offer?",
        "What is the escalation SLA?",
        "discount",
        "internal",
    ],
)
def test_families_never_get_internal_faqs(call, caller_id, role, query):
    found = faq_ids(call("search_faqs", caller_id, role, query=query))
    assert "F020" not in found
    assert "F021" not in found


def test_coach_gets_internal_faqs(call):
    query = "What retention discount can a coach offer?"
    assert faq_ids(call("search_faqs", "C01", "coach", query=query))[0] == "F020"


def test_progress_output_hides_who_logged_it(call):
    entries = call("get_progress", "ST001", "teen", student_id="ST001")["data"]
    for entry in entries["entries"]:
        assert set(entry) == {"log_id", "student_id", "date", "text"}
