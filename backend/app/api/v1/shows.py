"""
Show-tier lookup by hash prefix.

`GET /v1/shows/{prefix}`: every show whose guid hash starts with the
prefix. See docs/design.md, "Decision: show tier".

Stub: returns 501 until the server is built.
"""

from typing import Annotated

from fastapi import APIRouter, Path
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.common import HashPrefix
from app.models.shows import ShowsResponse

router = APIRouter()


@router.get(
    "/shows/{prefix}",
    operation_id="get_shows",
    response_model=ShowsResponse,
    responses=error_responses(422),
)
async def get_shows(prefix: Annotated[HashPrefix, Path()]) -> JSONResponse:
    """Every show in the bucket with its patterns. Public and cacheable; no instance ID."""
    return not_implemented()
