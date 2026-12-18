import json

import pytest
from fastapi.testclient import TestClient

from app import store as store_module
from app.main import app


@pytest.fixture(autouse=True)
def temporary_actions_log(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "ACTIONS_LOG", tmp_path / "actions_log.jsonl")


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        test_client.post("/reset")
        yield test_client


@pytest.fixture
def call(client):

    def call_tool(tool: str, caller_id: str, role: str, **args) -> dict:
        body = {"caller_id": caller_id, "role": role, "args": args}
        return client.post(f"/tools/{tool}", json=body).json()

    return call_tool


def logged_actions() -> list[dict]:
    lines = store_module.ACTIONS_LOG.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def student_ids(response: dict) -> list[str]:
    return [student["student_id"] for student in response["data"]["students"]]
