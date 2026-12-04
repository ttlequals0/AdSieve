"""
GET /v1/changes?since=<seq>: upserts and removals in sequence order. Carries no instance ID.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.api.deps import get_settings
from app.api.edge import Produced, cached
from app.api.errors import error_responses
from app.config import Settings
from app.core.database import Database, get_db
from app.models.common import ErrorCode, ErrorResponse
from app.models.sync import ChangesResponse
from app.services import catalog

router = APIRouter()

PAGE_SIZE = 100  # the default and the most changes a page holds
MAX_CURSOR = 2**63 - 1  # the largest integer SQLite stores

# open: the design says full-sync pages are cached at the edge and sets no lifetimes.
FULL_SYNC_MAX_AGE_S = 300
DELTA_MAX_AGE_S = 60
STALE_CURSOR_MAX_AGE_S = 60


@router.get(
    "/changes",
    operation_id="get_changes",
    response_model=ChangesResponse,
    responses=error_responses(410, 422),
)
async def get_changes(
    since: Annotated[
        int,
        Query(ge=0, le=MAX_CURSOR, description="Cursor. 0 returns every active pattern, paged."),
    ],
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=PAGE_SIZE, description="Page size.")] = PAGE_SIZE,
) -> Response:
    """Changes after `since`, in sequence order. Public and cacheable; no instance ID."""
    max_age = DELTA_MAX_AGE_S if since else FULL_SYNC_MAX_AGE_S

    async def produce() -> Produced:
        page = await catalog.get_changes(db, since, limit)
        if page.body is None:
            message = "The cursor is not in this log: it is older than the floor or ahead of it. Page from since=0."
            error = ErrorResponse(
                code=ErrorCode.cursor_expired, message=message, oldest_seq=page.floor
            )
            control = "no-store" if page.ahead else f"public, max-age={STALE_CURSOR_MAX_AGE_S}"
            return 410, error.model_dump_json(exclude_none=True), control, not page.ahead
        return 200, page.body, f"public, max-age={max_age}", True

    # A cursor past the head must not create entries: the key space stays the real cursors.
    return await cached(f"changes:{since}:{limit}", max_age, produce, settings.EDGE_CACHE != "off")
