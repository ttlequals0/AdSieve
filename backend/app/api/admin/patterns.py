"""
Admin actions on patterns: list, remove, restore, lock, link and correct.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse

from app.api.deps import get_now
from app.api.errors import error_responses, no_store
from app.core.database import Database, get_db
from app.models.admin import (
    AdminPatternList,
    CorrectRequest,
    LinkRequest,
    PatternActionResponse,
    RemoveRequest,
    ShowArchiveRequest,
    ShowArchiveResponse,
)
from app.models.common import CommunityId, PatternStatus, PublicSubmitterId, Sha256Hex, SponsorMatch
from app.services import moderation
from app.utils.clock import iso

router = APIRouter()
PatternId = Annotated[CommunityId, Path()]
Db = Annotated[Database, Depends(get_db)]
Now = Annotated[datetime, Depends(get_now)]


@router.get(
    "/patterns",
    operation_id="admin_list_patterns",
    response_model=AdminPatternList,
    responses=error_responses(401, 422),
)
async def list_patterns(
    db: Db,
    now: Now,
    status: Annotated[PatternStatus | None, Query(description="Only this status.")] = None,
    submitter: Annotated[
        PublicSubmitterId | None, Query(description="Only this submitter's patterns.")
    ] = None,
    sponsor_match: Annotated[
        SponsorMatch | None, Query(description="Only this sponsor match.")
    ] = None,
    downvoted_within_days: Annotated[
        int | None,
        Query(ge=1, le=90, description="Only patterns with a visible downvote in this many days."),
    ] = None,  # open: the design says recent downvotes, not the window
    after: Annotated[
        CommunityId | None,
        Query(
            description="A `community_id`: return patterns after it. Use the previous `next_after`."
        ),
    ] = None,  # open: the design sets no paging cursor
    limit: Annotated[
        int, Query(ge=1, le=200, description="Page size.")
    ] = 50,  # open: the design sets no page size
) -> JSONResponse:
    """List by status, submitter, sponsor match, or recent downvotes."""
    since = iso(now - timedelta(days=downvoted_within_days)) if downvoted_within_days else None
    body = await moderation.list_patterns(db, status, submitter, sponsor_match, since, after, limit)
    return no_store(body)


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
    return no_store({"pattern": pattern})


@router.post(
    "/patterns/{community_id}/restore",
    operation_id="admin_restore_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def restore_pattern(community_id: PatternId, db: Db, now: Now) -> JSONResponse:
    """Republish a removed pattern, clear its counted strikes and lock it."""
    return no_store({"pattern": await moderation.restore_pattern(db, community_id, iso(now))})


@router.post(
    "/patterns/{community_id}/lock",
    operation_id="admin_lock_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 422),
)
async def lock_pattern(community_id: PatternId, db: Db) -> JSONResponse:
    """Make the pattern immune to strikes."""
    return no_store({"pattern": await moderation.set_lock(db, community_id, True)})


@router.delete(
    "/patterns/{community_id}/lock",
    operation_id="admin_unlock_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 422),
)
async def unlock_pattern(community_id: PatternId, db: Db) -> JSONResponse:
    """Remove the lock."""
    return no_store({"pattern": await moderation.set_lock(db, community_id, False)})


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
    return no_store({"pattern": await moderation.link_pattern(db, community_id, body, iso(now))})


@router.post(
    "/patterns/{community_id}/correct",
    operation_id="admin_correct_pattern",
    response_model=PatternActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def correct_pattern(
    community_id: PatternId, body: CorrectRequest, db: Db, now: Now
) -> JSONResponse:
    """Correct the sponsor or category of a published pattern; clients get it as an upsert."""
    return no_store({"pattern": await moderation.correct_pattern(db, community_id, body, iso(now))})


@router.post(
    "/shows/{show_hash}/archive",
    operation_id="admin_archive_show",
    response_model=ShowArchiveResponse,
    responses=error_responses(401, 404, 422),
)
async def archive_show(
    show_hash: Annotated[Sha256Hex, Path()], body: ShowArchiveRequest, db: Db, now: Now
) -> JSONResponse:
    """Archive a known show, or resume its eligible patterns when it returns."""
    return no_store(await moderation.archive_show(db, show_hash, body.archived, iso(now)))
