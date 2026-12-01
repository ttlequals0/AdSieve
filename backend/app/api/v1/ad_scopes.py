"""
Published network and ad platform lists.

`GET /v1/ad-scopes`. See docs/design.md, "Decision: ad scopes".
"""

import json
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.api.deps import get_settings
from app.api.edge import Produced, cached
from app.config import Settings
from app.core.database import Database, get_db
from app.models.ad_scopes import AdScopesResponse
from app.services import catalog

router = APIRouter()

AD_SCOPES_MAX_AGE_S = 300  # open: the design says edge-cached and sets no lifetime


@router.get("/ad-scopes", operation_id="get_ad_scopes", response_model=AdScopesResponse)
async def get_ad_scopes(
    db: Annotated[Database, Depends(get_db)], settings: Annotated[Settings, Depends(get_settings)]
) -> Response:
    """The published lists. Public and cacheable. Fetch when `ad_scopes_version` moves."""

    async def produce() -> Produced:
        body = json.dumps(
            await catalog.get_ad_scopes(db), separators=(",", ":"), ensure_ascii=False
        )
        return 200, body, f"public, max-age={AD_SCOPES_MAX_AGE_S}", True

    return await cached("ad-scopes", AD_SCOPES_MAX_AGE_S, produce, settings.EDGE_CACHE != "off")
