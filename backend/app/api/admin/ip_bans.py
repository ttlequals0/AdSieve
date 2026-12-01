"""
Admin shadowban and unban of every write from an IP hash.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse

from app.api.deps import get_now
from app.api.errors import NOSNIFF, error_responses
from app.core.database import Database, get_db
from app.models.admin import ShadowbanRequest, ShadowbanResponse
from app.models.common import Sha256Hex
from app.services import shadowban
from app.services.limits import load_limits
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
    """Ban or unban every write from an IP hash.

    The hash is of the reduced network (an IPv6 /48 since 0.10.0), and the server cannot tell a
    hash it has never seen from one made under the old /64 rule: either matches no writes.
    """
    limits = await load_limits(db)
    result = await shadowban.apply(db, "ip_hash", hash, body, iso(now), limits.strike_threshold)
    return JSONResponse(
        content=result.model_dump(mode="json"),
        headers={"Cache-Control": "no-store", **NOSNIFF},
    )
