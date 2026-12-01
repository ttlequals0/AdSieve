"""
Admin actions on submitters.

Inspect a submitter, shadowban and unban.
See docs/design.md, "Decision: moderation".
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse

from app.api.deps import get_now
from app.api.errors import NOSNIFF, error_responses
from app.core.database import Database, get_db
from app.models.admin import ShadowbanRequest, ShadowbanResponse, SubmitterDetail
from app.models.common import PublicSubmitterId
from app.services import moderation, shadowban
from app.services.limits import load_limits
from app.utils.clock import iso

router = APIRouter()
SubmitterId = Annotated[PublicSubmitterId, Path()]
HEADERS = {"Cache-Control": "no-store", **NOSNIFF}


@router.get(
    "/submitters/{public_id}",
    operation_id="admin_get_submitter",
    response_model=SubmitterDetail,
    responses=error_responses(401, 404, 422),
)
async def get_submitter(
    public_id: SubmitterId, db: Annotated[Database, Depends(get_db)]
) -> JSONResponse:
    """Submissions and votes for one submitter."""
    return JSONResponse(content=await moderation.submitter_detail(db, public_id), headers=HEADERS)


@router.post(
    "/submitters/{public_id}/shadowban",
    operation_id="admin_shadowban_submitter",
    response_model=ShadowbanResponse,
    responses=error_responses(401, 404, 422),
)
async def shadowban_submitter(
    public_id: SubmitterId,
    body: ShadowbanRequest,
    db: Annotated[Database, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> JSONResponse:
    """Ban or unban a submitter."""
    await shadowban.ensure_submitter(db, public_id)
    limits = await load_limits(db)
    result = await shadowban.apply(
        db, "submitter_id", public_id, body, iso(now), limits.strike_threshold
    )
    return JSONResponse(content=result.model_dump(mode="json"), headers=HEADERS)
