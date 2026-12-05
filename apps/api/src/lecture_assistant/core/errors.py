"""Error responses in RFC 9457 `application/problem+json` format.

Every error body carries the request id so a user report can be matched to the logs.
Error bodies never echo request input or internal exception messages.
"""

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from lecture_assistant.core.logging import request_id_var

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_PREFIX = "urn:lecture-assistant:problem:"


class ValidationIssue(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    """RFC 9457 problem details, plus `request_id` and optional validation issues."""

    type: str = Field(default="about:blank")
    title: str
    status: int
    detail: str | None = None
    request_id: str | None = None
    errors: list[ValidationIssue] | None = None


class AppError(Exception):
    """Base class for errors the API reports to clients on purpose."""

    status: int = 400
    code: str = "bad-request"
    title: str = "Bad request"

    def __init__(self, detail: str | None = None, *, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        self.headers = headers


class NotFoundError(AppError):
    status = 404
    code = "not-found"
    title = "Not found"


class UnauthorizedError(AppError):
    status = 401
    code = "unauthorized"
    title = "Authentication required"

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail, headers={"WWW-Authenticate": "Bearer"})


class ForbiddenError(AppError):
    status = 403
    code = "forbidden"
    title = "Forbidden"


class ConflictError(AppError):
    status = 409
    code = "conflict"
    title = "Conflict"


class RateLimitedError(AppError):
    status = 429
    code = "rate-limited"
    title = "Too many requests"

    def __init__(self, retry_after_s: int) -> None:
        super().__init__(headers={"Retry-After": str(retry_after_s)})


class UpstreamUnavailableError(AppError):
    status = 503
    code = "upstream-unavailable"
    title = "A required service is unavailable"


def problem_response(problem: Problem, headers: dict[str, str] | None = None) -> JSONResponse:
    if problem.request_id is None:
        problem = problem.model_copy(update={"request_id": request_id_var.get()})
    return JSONResponse(
        status_code=problem.status,
        content=problem.model_dump(exclude_none=True),
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


def internal_error_problem() -> Problem:
    return Problem(
        type=f"{PROBLEM_TYPE_PREFIX}internal-error",
        title="Internal server error",
        status=500,
    )


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - registered for AppError only
    return problem_response(
        Problem(
            type=f"{PROBLEM_TYPE_PREFIX}{exc.code}",
            title=exc.title,
            status=exc.status,
            detail=exc.detail,
        ),
        headers=exc.headers,
    )


async def _http_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    title = _status_title(exc.status_code)
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail != title else None
    return problem_response(
        Problem(title=title, status=exc.status_code, detail=detail),
        headers=dict(exc.headers) if exc.headers else None,
    )


async def _validation_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    issues = [_to_issue(error) for error in exc.errors()]
    return problem_response(
        Problem(
            type=f"{PROBLEM_TYPE_PREFIX}validation-error",
            title="Request validation failed",
            status=422,
            errors=issues,
        )
    )


def _to_issue(error: Any) -> ValidationIssue:
    # Deliberately drop `input` and `ctx`: they can contain personal data.
    return ValidationIssue(
        loc=[part for part in error.get("loc", ()) if isinstance(part, str | int)],
        msg=str(error.get("msg", "")),
        type=str(error.get("type", "")),
    )


def _status_title(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
