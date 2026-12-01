"""
The one error body, helpers to document it, and the 501 stub response.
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
    410: "The cursor is older than the compaction floor; run a full resync.",
    413: "Body over 16 KB. Rejected before parsing.",
    422: "Refused. `code` says why; `reasons` lists gate failures.",
    429: "Over a daily cap. Carries Retry-After.",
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


def not_implemented() -> JSONResponse:
    body = ErrorResponse(code=ErrorCode.not_implemented, message="Not implemented yet.")
    return JSONResponse(status_code=501, content=body.model_dump(mode="json", exclude_none=True))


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
            status_code=400, content=body.model_dump(mode="json", exclude_none=True)
        )
    submit = request.method == "POST" and request.url.path == "/v1/patterns"
    reasons = [
        GateReason(
            code=ErrorCode.shape_invalid,
            field=".".join(str(p) for p in e["loc"][1:]) or None,
            message=str(e["msg"]),
        )
        for e in errors
    ]
    body = ErrorResponse(
        code=ErrorCode.rejected if submit else ErrorCode.invalid_request,
        message="Request refused.",
        reasons=reasons if submit else None,
    )
    return JSONResponse(status_code=422, content=body.model_dump(mode="json", exclude_none=True))


NOSNIFF = {"X-Content-Type-Options": "nosniff"}


def cached_json(body: dict[str, Any], max_age: int, s_maxage: int | None = None) -> Response:
    """A JSON response the edge may cache. Compact encoding, nosniff, explicit Cache-Control."""
    control = f"public, max-age={max_age}"
    if s_maxage is not None:
        control += f", s-maxage={s_maxage}"
    return Response(
        content=json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
        media_type="application/json",
        headers={"Cache-Control": control, **NOSNIFF},
    )


def error_json(status: int, error: ErrorResponse, cache: str = "no-store") -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content=error.model_dump(mode="json", exclude_none=True),
        headers={"Cache-Control": cache, **NOSNIFF},
    )
