"""
Admin actions on patterns.

List, remove, restore, lock and link.
See docs/design.md, "Decision: moderation".
"""

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse

from app.api.deps import get_now
from app.api.errors import NOSNIFF, error_responses
from app.core.database import Database, get_db
from app.models.admin import (
    AdminPatternList,
    LinkRequest,
    PatternActionResponse,
    RemoveRequest,
)
from app.models.common import CommunityId, PatternStatus, PublicSubmitterId, SponsorMatch
from app.services import moderation
from app.utils.clock import iso

router = APIRouter()
PatternId = Annotated[CommunityId, Path()]
Db = Annotated[Database, Depends(get_db)]
Now = Annotated[datetime, Depends(get_now)]


def reply(content: dict[str, Any]) -> JSONResponse:
    return JSONResponse(content=content, headers={"Cache-Control": "no-store", **NOSNIFF})


@router.get(
    "/patterns",
    operation_id="admin_list_patterns",
    response_model=AdminPatternList,
    responses=error_responses(401, 422),
)
async def list_patterns(
    db: Db,
    now: Now,
    status: Annotated[PatternStatus | None, Query()] = None,
    submitter: Annotated[PublicSubmitterId | None, Query()] = None,
    sponsor_match: Annotated[SponsorMatch | None, Query()] = None,
    downvoted_within_days: Annotated[int | None, Query(ge=1, le=90)] = None,  # open
    after: Annotated[CommunityId | None, Query()] = None,  # open
    limit: Annotated[int, Query(ge=1, le=200)] = 50,  # open
) -> JSONResponse:
    """List by status, submitter, sponsor match, or recent downvotes."""
    since = iso(now - timedelta(days=downvoted_within_days)) if downvoted_within_days else None
    body = await moderation.list_patterns(db, status, submitter, sponsor_match, since, after, limit)
    return reply(body)


@router.post(
    "/patterns/{community_id}/remove",
    operation_id="admin_remove_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def remove_pattern(
    community_id: PatternId, body: RemoveRequest, db: Db, now: Now
) -> JSONResponse:
    """Remove with a reason, including `takedown`, which deletes the text and keeps its hash."""
    pattern = await moderation.remove_pattern(db, community_id, body, iso(now))
    return reply({"pattern": pattern})


@router.post(
    "/patterns/{community_id}/restore",
    operation_id="admin_restore_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def restore_pattern(community_id: PatternId, db: Db, now: Now) -> JSONResponse:
    """Republish a removed pattern, clear its counted strikes and lock it."""
    return reply({"pattern": await moderation.restore_pattern(db, community_id, iso(now))})


@router.post(
    "/patterns/{community_id}/lock",
    operation_id="admin_lock_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 422),
)
async def lock_pattern(community_id: PatternId, db: Db) -> JSONResponse:
    """Make the pattern immune to strikes."""
    return reply({"pattern": await moderation.set_lock(db, community_id, True)})


@router.delete(
    "/patterns/{community_id}/lock",
    operation_id="admin_unlock_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 422),
)
async def unlock_pattern(community_id: PatternId, db: Db) -> JSONResponse:
    """Remove the lock."""
    return reply({"pattern": await moderation.set_lock(db, community_id, False)})


@router.post(
    "/patterns/{community_id}/link",
    operation_id="admin_link_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def link_pattern(
    community_id: PatternId, body: LinkRequest, db: Db, now: Now
) -> JSONResponse:
    """Mark a pattern as a duplicate or variant of another. Used by the scheduled dedupe job."""
    return reply({"pattern": await moderation.link_pattern(db, community_id, body, iso(now))})
