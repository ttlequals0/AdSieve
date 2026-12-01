"""
Published network and ad platform lists.

`GET /v1/ad-scopes`. See docs/design.md, "Decision: ad scopes".

Stub: returns 501 until the server is built.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.errors import not_implemented
from app.models.ad_scopes import AdScopesResponse

router = APIRouter()


@router.get("/ad-scopes", operation_id="get_ad_scopes", response_model=AdScopesResponse)
async def get_ad_scopes() -> JSONResponse:
    """The published lists. Public and cacheable. Fetch when `ad_scopes_version` moves."""
    return not_implemented()
