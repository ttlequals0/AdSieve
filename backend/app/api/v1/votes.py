"""
Votes on published patterns.

`POST /v1/patterns/{community_id}/vote` with up, down or undo. A counted
downvote is a strike; three remove the pattern.
See docs/design.md, "Decision: votes and strikes".

Stub: returns 501 until the server is built.
"""

from typing import Annotated

from fastapi import APIRouter, Header, Path
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.common import INSTANCE_ID_HEADER, CommunityId, InstanceId
from app.models.votes import VoteRequest, VoteResponse

router = APIRouter()


@router.post(
    "/patterns/{community_id}/vote",
    operation_id="vote_pattern",
    response_model=VoteResponse,
    responses=error_responses(400, 404, 413, 422, 429),
)
async def vote_pattern(
    community_id: Annotated[CommunityId, Path()],
    body: VoteRequest,
    instance_id: Annotated[InstanceId, Header(alias=INSTANCE_ID_HEADER)],
) -> JSONResponse:
    """Cast, change or undo a vote. The response is the same whether or not a downvote counted."""
    return not_implemented()
