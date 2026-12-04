"""
Admin actions on submitters: list, inspect, shadowban and unban.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse

from app.api.deps import get_now
from app.api.errors import error_responses, no_store
from app.core.database import Database, get_db
from app.models.admin import ShadowbanRequest, ShadowbanResponse, SubmitterDetail, SubmitterList
from app.models.common import PublicSubmitterId
from app.services import moderation, shadowban
from app.utils.clock import iso

router = APIRouter()
SubmitterId = Annotated[PublicSubmitterId, Path()]


@router.get(
    "/submitters",
    operation_id="admin_list_submitters",
    response_model=SubmitterList,
    responses=error_responses(401, 422),
)
async def list_submitters(
    db: Annotated[Database, Depends(get_db)],
    shadowbanned: Annotated[
        bool | None, Query(description="Only banned submitters (true) or only the others (false).")
    ] = None,
    after: Annotated[
        PublicSubmitterId | None,
        Query(
            description="A `public_id`: return submitters after it. Use the previous `next_after`."
        ),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200, description="Page size.")] = 50,
) -> JSONResponse:
    """List every submitter in `public_id` order, with counts of their patterns and votes."""
    return no_store(await moderation.list_submitters(db, shadowbanned, after, limit))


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
    return no_store(await moderation.submitter_detail(db, public_id))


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
    result = await shadowban.apply(db, "submitter_id", public_id, body, iso(now))
    return no_store(result.model_dump(mode="json"))
