"""
GET /v1/sponsors: sponsors with a pattern visible in the sync feed. See docs/design.md, "Decision: sponsor list".
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.api.deps import get_settings
from app.api.edge import cached_json
from app.config import Settings
from app.core.database import Database, get_db
from app.models.sponsors import SponsorsResponse
from app.services import catalog

router = APIRouter()

SPONSORS_MAX_AGE_S = 300  # open: the design sets no lifetime; the other full reads' 300 s


@router.get("/sponsors", operation_id="get_sponsors", response_model=SponsorsResponse)
async def get_sponsors(
    db: Annotated[Database, Depends(get_db)], settings: Annotated[Settings, Depends(get_settings)]
) -> Response:
    """Sponsors with an accepted pattern. Public and cacheable; no instance ID."""

    return await cached_json(
        "sponsors",
        SPONSORS_MAX_AGE_S,
        settings.EDGE_CACHE != "off",
        lambda: catalog.get_sponsors(db),
    )
