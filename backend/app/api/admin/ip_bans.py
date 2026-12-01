"""
Admin shadowban and unban of every write from an IP hash.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse

from app.api.deps import get_now
from app.api.errors import error_responses, no_store
from app.core.database import Database, get_db
from app.models.admin import ShadowbanRequest, ShadowbanResponse
from app.models.common import Sha256Hex
from app.services import shadowban
from app.utils.clock import iso

router = APIRouter()


@router.post(
    "/ip-hashes/{hash}/shadowban",
    operation_id="admin_shadowban_ip_hash",
    response_model=ShadowbanResponse,
    responses=error_responses(401, 422),
)
async def shadowban_ip_hash(
    hash: Annotated[Sha256Hex, Path()],
    body: ShadowbanRequest,
    db: Annotated[Database, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> JSONResponse:
    """Ban or unban every write from an IP hash (of the reduced network, an IPv6 /48)."""
    result = await shadowban.apply(db, "ip_hash", hash, body, iso(now))
    return no_store(result.model_dump(mode="json"))
