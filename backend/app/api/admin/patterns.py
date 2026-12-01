"""
Admin actions on patterns.

List, remove, restore, lock and link.
See docs/design.md, "Decision: moderation".

Stub: every route returns 501 until the server is built.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.admin import (
    AdminPatternList,
    LinkRequest,
    PatternActionResponse,
    RemoveRequest,
)
from app.models.common import CommunityId, PatternStatus, PublicSubmitterId, SponsorMatch

router = APIRouter()
PatternId = Annotated[CommunityId, Path()]


@router.get(
    "/patterns",
    operation_id="admin_list_patterns",
    response_model=AdminPatternList,
    responses=error_responses(401, 422),
)
async def list_patterns(
    status: Annotated[PatternStatus | None, Query()] = None,
    submitter: Annotated[PublicSubmitterId | None, Query()] = None,
    sponsor_match: Annotated[SponsorMatch | None, Query()] = None,
    downvoted_within_days: Annotated[int | None, Query(ge=1, le=90)] = None,  # open
    after: Annotated[CommunityId | None, Query()] = None,  # open
    limit: Annotated[int, Query(ge=1, le=200)] = 50,  # open
) -> JSONResponse:
    """List by status, submitter, sponsor match, or recent downvotes."""
    return not_implemented()


@router.post(
    "/patterns/{community_id}/remove",
    operation_id="admin_remove_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def remove_pattern(community_id: PatternId, body: RemoveRequest) -> JSONResponse:
    """Remove with a reason, including `takedown`, which deletes the text and keeps its hash."""
    return not_implemented()


@router.post(
    "/patterns/{community_id}/restore",
    operation_id="admin_restore_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def restore_pattern(community_id: PatternId) -> JSONResponse:
    """Republish a removed pattern and clear its counted strikes."""
    return not_implemented()


@router.post(
    "/patterns/{community_id}/lock",
    operation_id="admin_lock_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 422),
)
async def lock_pattern(community_id: PatternId) -> JSONResponse:
    """Make the pattern immune to strikes."""
    return not_implemented()


@router.delete(
    "/patterns/{community_id}/lock",
    operation_id="admin_unlock_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 422),
)
async def unlock_pattern(community_id: PatternId) -> JSONResponse:
    """Remove the lock."""
    return not_implemented()


@router.post(
    "/patterns/{community_id}/link",
    operation_id="admin_link_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def link_pattern(community_id: PatternId, body: LinkRequest) -> JSONResponse:
    """Mark a pattern as a duplicate or variant of another. Used by the scheduled dedupe job."""
    return not_implemented()
