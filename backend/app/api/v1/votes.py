"""
Votes on published patterns.

`POST /v1/patterns/{community_id}/vote` with up, down or undo. A counted
downvote is a strike; three remove the pattern.
See docs/design.md, "Decision: votes and strikes".
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Request
from fastapi.responses import JSONResponse

from app.api.deps import get_notifier, get_now, get_settings, make_writer
from app.api.errors import NOSNIFF, error_responses
from app.config import Settings
from app.core.database import Database, get_db
from app.models.common import INSTANCE_ID_HEADER, CommunityId, InstanceId
from app.models.votes import VoteRequest, VoteResponse
from app.services.limits import load_limits
from app.services.notifications import Notifier
from app.services.voting import cast_vote

router = APIRouter()


@router.post(
    "/patterns/{community_id}/vote",
    operation_id="vote_pattern",
    response_model=VoteResponse,
    responses=error_responses(400, 404, 413, 422, 429),
)
async def vote_pattern(
    request: Request,
    community_id: Annotated[CommunityId, Path()],
    body: VoteRequest,
    instance_id: Annotated[InstanceId, Header(alias=INSTANCE_ID_HEADER)],
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    now: Annotated[datetime, Depends(get_now)],
    notifier: Annotated[Notifier, Depends(get_notifier)],
) -> JSONResponse:
    """Cast, change or undo a vote. The response is the same whether or not a downvote counted."""
    writer = make_writer(request, instance_id, settings)
    result = await cast_vote(
        db,
        community_id,
        body,
        writer,
        limits=await load_limits(db),
        now=now,
        notifier=notifier,
    )
    return JSONResponse(
        content=result.model_dump(mode="json", exclude_none=True),
        headers={"Cache-Control": "no-store", **NOSNIFF},
    )
