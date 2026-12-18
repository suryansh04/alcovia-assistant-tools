from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from starlette.exceptions import HTTPException

from app.errors import ToolError
from app.policy import ask_which_student, check_student_access, identify_caller
from app.store import store
from app.tools import TOOLS

HTTP_STATUS = {
    "invalid_request": 400,
    "forbidden": 403,
    "not_found": 404,
    "needs_clarification": 422,
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.reset()
    yield


app = FastAPI(title="Alcovia assistant tools", lifespan=lifespan)


class ToolCall(BaseModel):
    caller_id: str = Field(min_length=1)
    role: Literal["teen", "parent", "coach"]
    args: dict | None = None


def parse(model: type[BaseModel], data, where: str):
    try:
        return model.model_validate(data)
    except ValidationError as error:
        problems = [
            f"{'.'.join([where, *map(str, problem['loc'])])}: {problem['msg']}"
            for problem in error.errors()
        ]
        raise ToolError("invalid_request", "; ".join(problems)) from None


def error_response(http_status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=http_status,
        content={"ok": False, "error": {"code": code, "message": message}},
    )


@app.exception_handler(ToolError)
async def tool_error_response(request: Request, error: ToolError) -> JSONResponse:
    return error_response(HTTP_STATUS[error.code], error.code, error.message)


@app.exception_handler(HTTPException)
async def http_error_response(request: Request, error: HTTPException) -> JSONResponse:
    code = "not_found" if error.status_code == 404 else "invalid_request"
    message = f"{request.method} {request.url.path}: {error.detail}"
    return error_response(error.status_code, code, message)


@app.get("/tools")
def list_tools() -> dict:
    tools = [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.args_model.model_json_schema(),
        }
        for tool in TOOLS.values()
    ]
    return {"ok": True, "data": {"tools": tools}}


@app.post("/reset")
async def reset() -> dict:
    store.reset()
    return {"ok": True, "data": {}}


# async, like /reset: calls share one thread, so they never change the data at once.
@app.post("/tools/{tool_name}")
async def call_tool(tool_name: str, request: Request) -> dict:
    tool = TOOLS.get(tool_name)
    if tool is None:
        raise ToolError(
            "not_found", f"There is no tool '{tool_name}'. GET /tools lists them."
        )
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        raise ToolError(
            "invalid_request", "The request body must be valid JSON."
        ) from None
    call = parse(ToolCall, body, where="request")
    caller = identify_caller(call.caller_id, call.role)
    args_data = call.args or {}
    # With several students, a missing student_id is a question for the user.
    if (
        "student_id" in tool.args_model.model_fields
        and not str(args_data.get("student_id") or "").strip()
        and len(caller.student_ids) > 1
    ):
        ask_which_student(caller)
    args = parse(tool.args_model, args_data, where="args")
    student_id = args.student_to_check()
    if student_id is not None:
        check_student_access(caller, student_id)
    return {"ok": True, "data": tool.handler(caller, args)}
