"""
GET /v1/stats: network totals over what the sync feed exposes. See docs/design.md, "Decision: network stats".
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.api.deps import get_now, get_settings
from app.api.edge import cached_json
from app.config import Settings
from app.core.database import Database, get_db
from app.models.common import CONTRACT_VERSION
from app.models.stats import StatsResponse
from app.services import catalog

router = APIRouter()

STATS_MAX_AGE_S = (
    300  # open: the design sets no lifetime; a network total needs no minute freshness
)


@router.get("/stats", operation_id="get_stats", response_model=StatsResponse)
async def get_stats(
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    now: Annotated[datetime, Depends(get_now)],
) -> Response:
    """Totals for a health check and a stats page. Public and cacheable; no instance ID."""

    return await cached_json(
        "stats",
        STATS_MAX_AGE_S,
        settings.EDGE_CACHE != "off",
        lambda: catalog.get_stats(db, now, settings.APP_VERSION, CONTRACT_VERSION),
    )
