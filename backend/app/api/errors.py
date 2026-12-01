"""
The one error body, the exception routes raise, and helpers to document it.
"""

import json
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from app.models.common import (
    INSTANCE_ID_HEADER,
    ErrorCode,
    ErrorResponse,
    GateReason,
)

_DESCRIPTIONS = {
    400: "Missing or malformed instance ID.",
    401: "Missing or wrong admin token.",
    404: "No such pattern, submitter or entry.",
    409: "The target is not in a state that allows this action.",
    410: "The cursor is older than the compaction floor or ahead of the log; run a full resync.",
    411: "A body without a valid Content-Length. Rejected before parsing.",
    413: "Body over 16 KB. Rejected before parsing.",
    422: "Refused. `code` says why; `reasons` lists gate failures.",
    429: "Over a daily cap. Carries Retry-After.",
    503: "Writes are unavailable: the server is missing its secret.",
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
        out[status] = entry
    return out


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
    return JSONResponse(
        status_code=exc.status,
        content=exc.error.model_dump(mode="json", exclude_none=True),
        headers={"Cache-Control": "no-store", **NOSNIFF, **exc.headers},
    )


def not_found(what: str = "pattern") -> ApiError:
    return ApiError(404, ErrorResponse(code=ErrorCode.not_found, message=f"No such {what}."))


def invalid_state(message: str) -> ApiError:
    return ApiError(409, ErrorResponse(code=ErrorCode.invalid_state, message=message))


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
        body = ErrorResponse(
            code=ErrorCode.invalid_instance_id,
            message=f"{INSTANCE_ID_HEADER} must be 64 lowercase hex characters.",
        )
        return JSONResponse(
            status_code=400,
            content=body.model_dump(mode="json", exclude_none=True),
            headers={"Cache-Control": "no-store", **NOSNIFF},
        )
    submit = request.method == "POST" and request.url.path == "/v1/patterns"
    reasons = [_gate_reason(e) for e in errors] if submit else []
    reasons.sort(key=lambda r: GATE_ORDER.index(r.code))
    body = ErrorResponse(
        code=ErrorCode.rejected if submit else ErrorCode.invalid_request,
        message="Request refused.",
        reasons=reasons if submit else None,
    )
    return JSONResponse(
        status_code=422,
        content=body.model_dump(mode="json", exclude_none=True),
        headers={"Cache-Control": "no-store", **NOSNIFF},
    )


# The design's gate order; reasons from the model checks sort into it.
GATE_ORDER = [
    ErrorCode.shape_invalid,
    ErrorCode.characters,
    ErrorCode.text_length,
    ErrorCode.variants,
    ErrorCode.duration,
    ErrorCode.language,
    ErrorCode.category,
    ErrorCode.tags,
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
    "sponsor_tags": ErrorCode.tags,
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


NOSNIFF = {"X-Content-Type-Options": "nosniff"}


def cached_json(body: dict[str, Any] | str, max_age: int, s_maxage: int | None = None) -> Response:
    """A JSON response the edge may cache. Compact encoding, nosniff, explicit Cache-Control."""
    control = f"public, max-age={max_age}"
    if s_maxage is not None:
        control += f", s-maxage={s_maxage}"
    text = (
        body
        if isinstance(body, str)
        else json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    )
    return Response(
        content=text.encode("utf-8"),
        media_type="application/json",
        headers={"Cache-Control": control, **NOSNIFF},
    )


def error_json(status: int, error: ErrorResponse, cache: str = "no-store") -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content=error.model_dump(mode="json", exclude_none=True),
        headers={"Cache-Control": cache, **NOSNIFF},
    )
