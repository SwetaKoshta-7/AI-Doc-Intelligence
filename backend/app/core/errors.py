"""Uniform error responses.

Every error leaves the API as {"detail": "<string>"}. Validation errors (422) also
carry "errors": [{"field", "message"}].

Why this matters:
* The React auth screen renders err.response.data.detail directly. FastAPI's default
  422 returns `detail` as a LIST of objects, which would crash the page.
* FastAPI's default 422 body echoes the submitted `input`. For register/login that
  would send the plaintext password back. This module never reads `input`.
* Unexpected exceptions return a generic message; details stay in the server log.

Validation messages come from fixed text per error type. The only text passed through
from pydantic is the message of our OWN validators (ValueError raised in a
field_validator), so those validators must never put submitted input in a message.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.cache_control import NO_STORE, is_auth_path

logger = logging.getLogger(__name__)

GENERIC_SERVER_ERROR = "Internal server error."
MAX_ERRORS = 20

_SOURCES = frozenset({"body", "query", "path", "header", "cookie"})
# Errors about the request body as a whole. Their location can contain client-supplied
# text (an unexpected key name, a JSON offset), so they are reported as "body".
_BODY_LEVEL_TYPES = frozenset(
    {"json_invalid", "extra_forbidden", "model_attributes_type", "model_type", "dict_type"}
)
_CUSTOM_VALIDATOR_PREFIX = "Value error, "
_EMAIL_MESSAGE_PREFIX = "value is not a valid email address"


def _status_phrase(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Error"


def _field_name(loc: Any, error_type: str) -> str:
    if error_type in _BODY_LEVEL_TYPES:
        return "body"
    parts = list(loc) if isinstance(loc, (list, tuple)) else []
    if parts and parts[0] in _SOURCES:
        parts = parts[1:]
    return ".".join(str(part) for part in parts)[:100] or "body"


def _int_from_ctx(ctx: Any, key: str) -> int | None:
    value = ctx.get(key) if isinstance(ctx, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _plural(count: int) -> str:
    return "character" if count == 1 else "characters"


def _message_for(error: dict[str, Any], field: str) -> str:
    """Build a safe message. Never uses error["input"]."""
    error_type = str(error.get("type", ""))
    message = str(error.get("msg", ""))
    ctx = error.get("ctx")

    if error_type == "value_error":
        if message.startswith(_CUSTOM_VALIDATOR_PREFIX):
            return message[len(_CUSTOM_VALIDATOR_PREFIX):]  # our own validators
        if message.startswith(_EMAIL_MESSAGE_PREFIX):
            return "Enter a valid email address."
        return f"Field '{field}' has an invalid value."
    if error_type == "missing":
        return f"Field '{field}' is required."
    if error_type == "string_too_short":
        minimum = _int_from_ctx(ctx, "min_length")
        if minimum is None:
            return f"Field '{field}' is too short."
        return f"Field '{field}' must be at least {minimum} {_plural(minimum)} long."
    if error_type == "string_too_long":
        maximum = _int_from_ctx(ctx, "max_length")
        if maximum is None:
            return f"Field '{field}' is too long."
        return f"Field '{field}' must be at most {maximum} {_plural(maximum)} long."
    if error_type in {"string_type", "string_unicode"}:
        return f"Field '{field}' must be text."
    if error_type == "json_invalid":
        return "Request body is not valid JSON."
    if error_type == "extra_forbidden":
        return "Request contains an unexpected field."
    if error_type in {"model_attributes_type", "model_type", "dict_type"}:
        return "Request body must be a JSON object."
    if error_type in {"int_parsing", "int_type", "int_from_float"}:
        return f"Field '{field}' must be a whole number."
    if error_type in {"uuid_parsing", "uuid_type"}:
        return f"Field '{field}' must be a valid UUID."
    return f"Field '{field}' is invalid."


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    items: list[dict[str, str]] = []
    for error in exc.errors()[:MAX_ERRORS]:
        field = _field_name(error.get("loc", ()), str(error.get("type", "")))
        items.append({"field": field, "message": _message_for(error, field)})
    # Log field names only, never values.
    logger.info(
        "Validation failed on %s %s (fields: %s)",
        request.method, request.url.path, [item["field"] for item in items],
    )
    detail = items[0]["message"] if items else "Invalid request."
    return JSONResponse(status_code=422, content={"detail": detail, "errors": items})


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    headers = getattr(exc, "headers", None)
    if exc.status_code in (204, 304):  # these responses must not have a body
        return Response(status_code=exc.status_code, headers=headers)
    detail = exc.detail if isinstance(exc.detail, str) else _status_phrase(exc.status_code)
    return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=headers)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # Starlette re-raises after this handler runs, so the server logs the full
    # traceback. Here we only log a one-line summary and hide details from the client.
    logger.error("Unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path)
    response = JSONResponse(status_code=500, content={"detail": GENERIC_SERVER_ERROR})
    # This response is sent by Starlette's outermost ServerErrorMiddleware, i.e. OUTSIDE
    # NoStoreMiddleware, so the no-store rule for auth paths must be applied here too.
    if is_auth_path(request.scope.get("path", "")):
        response.headers["Cache-Control"] = NO_STORE
    return response


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)