import json

import pytest

from app import store as store_module
from app.store import DATA_DIR
from app.tools import TOOLS

SAMPLE_CALLS = json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8"))
ERROR_CODES = {"forbidden", "not_found", "invalid_request", "needs_clarification"}


@pytest.mark.parametrize("sample", SAMPLE_CALLS, ids=lambda sample: sample["tool"])
def test_sample_call_gives_the_expected_response(client, sample):
    response = client.post(f"/tools/{sample['tool']}", json=sample["request"])
    assert response.json() == sample["response"]


def test_get_tools_describes_every_tool(client):
    response = client.get("/tools").json()
    assert response["ok"] is True
    listed = {tool["name"]: tool for tool in response["data"]["tools"]}
    assert listed.keys() == TOOLS.keys()
    for tool in listed.values():
        assert len(tool["description"]) > 50
        assert tool["input_schema"]["type"] == "object"


def assert_error(response, code: str, http_status: int):
    assert response.status_code == http_status
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == code
    assert body["error"]["code"] in ERROR_CODES
    assert body["error"]["message"]


def test_unknown_tool_is_not_found(client):
    response = client.post(
        "/tools/delete_student", json={"caller_id": "ST001", "role": "teen", "args": {}}
    )
    assert_error(response, "not_found", 404)


def test_deeply_nested_body_is_invalid_not_a_crash(client):
    body = b"[" * 100_000 + b"]" * 100_000
    response = client.post("/tools/list_students", content=body)
    assert_error(response, "invalid_request", 400)


def test_body_that_is_not_json_is_invalid(client):
    response = client.post("/tools/list_students", content="caller_id=ST001")
    assert_error(response, "invalid_request", 400)


def test_body_that_is_not_an_object_is_invalid(client):
    response = client.post("/tools/list_students", json=["ST001", "teen"])
    assert_error(response, "invalid_request", 400)


@pytest.mark.parametrize(
    "body",
    [
        {"role": "teen", "args": {}},
        {"caller_id": "ST001", "args": {}},
        {"caller_id": "", "role": "teen", "args": {}},
        {"caller_id": "ST001", "role": "admin", "args": {}},
        {"caller_id": 1, "role": "teen", "args": {}},
        {"caller_id": "ST001", "role": "teen", "args": "ST001"},
    ],
    ids=[
        "no caller_id",
        "no role",
        "blank caller_id",
        "unknown role",
        "caller_id not text",
        "args not object",
    ],
)
def test_malformed_request_is_invalid(client, body):
    assert_error(client.post("/tools/list_students", json=body), "invalid_request", 400)


@pytest.mark.parametrize(
    "body",
    [
        {"caller_id": "ST001", "role": "teen"},
        {"caller_id": "ST001", "role": "teen", "args": None},
    ],
)
def test_missing_args_means_no_args(client, body):
    assert client.post("/tools/list_students", json=body).json()["ok"] is True


def test_unknown_argument_is_refused(client):
    body = {"caller_id": "P001", "role": "parent", "args": {"student_id": "ST012"}}
    response = client.post("/tools/list_students", json=body)
    assert_error(response, "invalid_request", 400)
    assert "student_id" in response.json()["error"]["message"]


@pytest.mark.parametrize(
    ("method", "path", "code", "http_status"),
    [
        ("POST", "/nope", "not_found", 404),
        ("GET", "/reset", "invalid_request", 405),
        ("GET", "/tools/list_students", "invalid_request", 405),
    ],
)
def test_unknown_path_or_method_uses_the_error_format(
    client, method, path, code, http_status
):
    assert_error(client.request(method, path), code, http_status)


def test_bad_date_message_shows_the_format(call):
    response = call("get_progress", "ST001", "teen", student_id="ST001", to="1/12/2026")
    assert "YYYY-MM-DD" in response["error"]["message"]


def test_import_does_not_erase_a_running_servers_log(tmp_path, monkeypatch):
    log = tmp_path / "actions_log.jsonl"
    log.write_text('{"action": "reschedule_session"}\n', encoding="utf-8")
    monkeypatch.setattr(store_module, "ACTIONS_LOG", log)
    store_module.Store()
    assert log.read_text(encoding="utf-8") == '{"action": "reschedule_session"}\n'


def test_server_start_clears_the_log(client):
    assert store_module.ACTIONS_LOG.read_text(encoding="utf-8") == ""
