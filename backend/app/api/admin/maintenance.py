"""
Admin maintenance: the one-time fill of the other-mode hash after migration 0010.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.errors import NOSNIFF, error_responses
from app.core.database import Database, get_db
from app.models.admin import FillResponse
from app.services import maintenance

router = APIRouter()


@router.post(
    "/maintenance/other-hashes",
    operation_id="admin_fill_other_hashes",
    response_model=FillResponse,
    responses=error_responses(401),
)
async def fill_other_hashes(db: Annotated[Database, Depends(get_db)]) -> JSONResponse:
    """Fill in a batch of missing other-mode hashes. Repeat until `remaining` is 0; safe to repeat."""
    result = await maintenance.fill_other_hashes(db)
    return JSONResponse(
        content={"filled": result.filled, "remaining": result.remaining},
        headers={"Cache-Control": "no-store", **NOSNIFF},
    )
