"""
Catalog sync for the all, network and ad platform tiers.

`GET /v1/changes?since=<seq>`: upserts and removals in sequence order.
Carries no instance ID. See docs/design.md, "Decision: sync".

Stub: returns 501 until the server is built.
"""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.sync import ChangesResponse

router = APIRouter()


@router.get(
    "/changes",
    operation_id="get_changes",
    response_model=ChangesResponse,
    responses=error_responses(410, 422),
)
async def get_changes(
    since: Annotated[
        int, Query(ge=0, description="Cursor. 0 returns every active pattern, paged.")
    ],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,  # open: the design sets no page size
) -> JSONResponse:
    """Changes after `since`, in sequence order. Public and cacheable; no instance ID."""
    return not_implemented()
