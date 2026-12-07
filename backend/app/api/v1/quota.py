"""
GET /v1/quota: the caller's daily caps and what is left, read-only. See docs/design.md, "Decision: abuse limits".
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import get_now, get_settings, make_writer
from app.api.errors import error_responses, invalid_instance_id, no_store
from app.config import Settings
from app.core.database import Database, get_db
from app.core.security import is_instance_id
from app.models.common import INSTANCE_ID_HEADER
from app.models.quota import QuotaResponse
from app.services import rate_limits

router = APIRouter()

_RESPONSES = error_responses(400, 503)
_RESPONSES[400]["description"] = "Missing or malformed instance ID, or no usable client address."


@router.get(
    "/quota",
    operation_id="get_quota",
    response_model=QuotaResponse,
    responses=_RESPONSES,
    # Read from the request, not a declared parameter, so FastAPI adds no 422 this route cannot give.
    openapi_extra={
        "parameters": [
            {
                "name": INSTANCE_ID_HEADER,
                "in": "header",
                "required": True,
                "description": "Private instance ID: 32 random bytes, hex encoded. Never logged.",
                "schema": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            }
        ]
    },
)
async def get_quota(
    request: Request,
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    now: Annotated[datetime, Depends(get_now)],
) -> JSONResponse:
    """Caps, use and room left for this caller. Counts nothing and is never cached."""
    instance_id = request.headers.get(INSTANCE_ID_HEADER, "")
    if not is_instance_id(instance_id):
        raise invalid_instance_id()
    writer = make_writer(request, instance_id, settings)
    limits = await rate_limits.quota(db, writer.public_id, writer.ip_hash, now)
    return no_store(QuotaResponse.model_validate({"limits": limits}).model_dump(mode="json"))
