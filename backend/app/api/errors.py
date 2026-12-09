"""
The one error body, the exception routes raise, and helpers to document it.
"""

from http import HTTPStatus
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.models.common import (
    INSTANCE_ID_HEADER,
    ErrorCode,
    ErrorResponse,
    GateReason,
)

NOSNIFF = {"X-Content-Type-Options": "nosniff"}

_DESCRIPTIONS = {
    400: "Missing or malformed instance ID.",
    401: "Missing or wrong admin token.",
    404: "No such pattern, submitter or entry.",
    405: "Wrong HTTP method for the route. Carries Allow.",
    409: "The target is not in a state that allows this action.",
    410: "The cursor is older than the compaction floor or ahead of the log; run a full resync.",
    411: "A body without a valid Content-Length. Rejected before parsing.",
    413: "Body over 16 KB. Rejected before parsing.",
    422: "Refused. `code` says why; `reasons` lists gate failures.",
    429: "Over a daily cap. Carries Retry-After.",
    503: "Writes are unavailable: the server is missing its secret.",
}
_ALLOW = {
    "Allow": {
        "description": "The methods the route accepts.",
        "schema": {"type": "string"},
    }
}
_RETRY_AFTER = {
    "Retry-After": {
        "description": "Seconds until the cap resets.",
        "schema": {"type": "integer"},
    }
}


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI `responses` entries that point at ErrorResponse."""
    out: dict[int | str, dict[str, Any]] = {}
    for status in statuses:
        entry: dict[str, Any] = {"model": ErrorResponse, "description": _DESCRIPTIONS[status]}
        if status == 429:
            entry["headers"] = _RETRY_AFTER
        if status == 405:
            entry["headers"] = _ALLOW
        out[status] = entry
    return out


def no_store(
    content: Any, status: int = 200, headers: dict[str, str] | None = None
) -> JSONResponse:
    """A JSON response no cache may keep, with nosniff."""
    return JSONResponse(
        content=content,
        status_code=status,
        headers={"Cache-Control": "no-store", **NOSNIFF, **(headers or {})},
    )


class ApiError(Exception):
    """An error with its HTTP status and the contract body. Raised by routes and services."""

    def __init__(
        self, status: int, error: ErrorResponse, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(error.code)
        self.status = status
        self.error = error
        self.headers = headers or {}


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return no_store(exc.error.model_dump(mode="json", exclude_none=True), exc.status, exc.headers)


_CODE_BY_STATUS = {
    404: ErrorCode.not_found,
    401: ErrorCode.unauthorized,
    403: ErrorCode.unauthorized,
    409: ErrorCode.invalid_state,
    411: ErrorCode.length_required,
    413: ErrorCode.payload_too_large,
    429: ErrorCode.rate_limited,
    503: ErrorCode.unavailable,
}


def _phrase(status: int) -> str:
    try:
        return f"{HTTPStatus(status).phrase}."
    except ValueError:
        return "Request refused."


async def http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Starlette's own errors (404, 405) get the contract body, nosniff and no-store."""
    assert isinstance(exc, StarletteHTTPException)  # the handler registry types exc as Exception
    code = _CODE_BY_STATUS.get(exc.status_code) or (
        ErrorCode.internal_error if exc.status_code >= 500 else ErrorCode.invalid_request
    )
    message = "Not found." if exc.status_code == 404 else _phrase(exc.status_code)
    body = ErrorResponse(code=code, message=message)
    return no_store(
        body.model_dump(mode="json", exclude_none=True), exc.status_code, dict(exc.headers or {})
    )


def not_found(what: str = "pattern") -> ApiError:
    return ApiError(404, ErrorResponse(code=ErrorCode.not_found, message=f"No such {what}."))


def invalid_state(message: str) -> ApiError:
    return ApiError(409, ErrorResponse(code=ErrorCode.invalid_state, message=message))


def invalid_instance_id() -> ApiError:
    body = ErrorResponse(
        code=ErrorCode.invalid_instance_id,
        message=f"{INSTANCE_ID_HEADER} must be 64 lowercase hex characters.",
    )
    return ApiError(400, body)


def unauthorized() -> ApiError:
    return ApiError(
        401,
        ErrorResponse(code=ErrorCode.unauthorized, message="Missing or wrong admin token."),
        {"WWW-Authenticate": "Bearer"},
    )


def rejected(reasons: list[GateReason]) -> ApiError:
    noun = "gate" if len(reasons) == 1 else "gates"
    message = f"The pattern failed {len(reasons)} {noun}."
    body = ErrorResponse(code=ErrorCode.rejected, message=message, reasons=reasons)
    return ApiError(422, body)


def rate_limited(refusal: Any) -> ApiError:
    body = ErrorResponse(
        code=ErrorCode.rate_limited,
        message=f"Daily {refusal.kind} cap reached.",
        kind=refusal.kind,
        scope=refusal.scope,
        limit=refusal.limit,
        retry_at=refusal.retry_at,
        retry_after=refusal.retry_after,
    )
    return ApiError(429, body, {"Retry-After": str(refusal.retry_after)})


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Map FastAPI validation failures onto ErrorResponse."""
    assert isinstance(exc, RequestValidationError)
    errors = exc.errors()
    if any(e["loc"][:1] == ("header",) for e in errors):
        return await api_error_handler(request, invalid_instance_id())
    submit = getattr(request.scope.get("route"), "gate_reasons", False)
    reasons = [_gate_reason(e) for e in errors] if submit else []
    reasons.sort(key=lambda r: GATE_ORDER.index(r.code))
    body = ErrorResponse(
        code=ErrorCode.rejected if submit else ErrorCode.invalid_request,
        message="Request refused.",
        reasons=reasons if submit else None,
    )
    return no_store(body.model_dump(mode="json", exclude_none=True), 422)


# The design's gate order; reasons from the model checks sort into it.
GATE_ORDER = [
    ErrorCode.shape_invalid,
    ErrorCode.characters,
    ErrorCode.text_length,
    ErrorCode.variants,
    ErrorCode.duration,
    ErrorCode.language,
    ErrorCode.category,
    ErrorCode.sponsor_name,
    ErrorCode.category_rule,
    ErrorCode.pii,
    ErrorCode.taken_down,
    ErrorCode.previously_removed,
    ErrorCode.variant_link,
    ErrorCode.tier,
]
_FIELD_GATES = {
    "text_template": ErrorCode.text_length,
    "intro_variants": ErrorCode.text_length,
    "outro_variants": ErrorCode.text_length,
    "avg_duration": ErrorCode.duration,
    "source_language": ErrorCode.language,
    "category": ErrorCode.category,
    "sponsor": ErrorCode.sponsor_name,
    "sponsor_aliases": ErrorCode.sponsor_name,
    "tier": ErrorCode.tier,
    "network_id": ErrorCode.tier,
    "ad_platform_id": ErrorCode.tier,
    "show_guid": ErrorCode.tier,
}
# Errors about the shape of the request, whatever the field.
_SHAPE_TYPES = {"extra_forbidden", "missing", "json_invalid", "model_attributes_type"}


def _gate_reason(error: Any) -> GateReason:
    loc = error["loc"][1:]
    field = ".".join(str(p) for p in loc) or None
    kind = str(error["type"])
    name = str(loc[0]) if loc else ""
    if kind in _SHAPE_TYPES or kind.endswith(("_type", "_parsing")):
        code = ErrorCode.shape_invalid
    elif not loc and kind == "value_error":
        code = ErrorCode.tier  # the tier and scope id model check
    elif kind == "too_long" and name in ("intro_variants", "outro_variants") and len(loc) == 1:
        code = ErrorCode.shape_invalid
    else:
        code = _FIELD_GATES.get(name, ErrorCode.shape_invalid)
    message = (
        "is not in the expected format" if kind == "string_pattern_mismatch" else str(error["msg"])
    )
    return GateReason(
        code=code,
        field=field,
        message=f"{field} {message}" if field and kind == "string_pattern_mismatch" else message,
    )
