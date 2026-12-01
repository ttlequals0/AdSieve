"""
GET /v1/shows/{prefix}: every show whose guid hash starts with the prefix.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import Response

from app.api.deps import get_settings
from app.api.edge import cached_json
from app.api.errors import error_responses
from app.config import Settings
from app.core.database import Database, get_db
from app.models.common import HashPrefix
from app.models.shows import ShowsResponse
from app.services import catalog

router = APIRouter()

SHOWS_MAX_AGE_S = 300  # open: the design says edge-cached and sets no lifetime


@router.get(
    "/shows/{prefix}",
    operation_id="get_shows",
    response_model=ShowsResponse,
    responses=error_responses(422),
)
async def get_shows(
    prefix: Annotated[HashPrefix, Path()],
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Every show in the bucket with its patterns. Public and cacheable; no instance ID."""

    return await cached_json(
        f"shows:{prefix}",
        SHOWS_MAX_AGE_S,
        settings.EDGE_CACHE != "off",
        lambda: catalog.get_shows(db, prefix),
    )
