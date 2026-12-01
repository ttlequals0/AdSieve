"""
Admin actions on ad scopes.

Read candidates, add, approve and retire networks and ad platforms. Used
by the scheduled refresh job. See docs/design.md, "Decision: ad scopes".
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.deps import get_now
from app.api.errors import NOSNIFF, error_responses
from app.core.database import Database, get_db
from app.models.admin import AdminAdScopes, AdScopeActionRequest, AdScopeActionResponse
from app.services import admin_scopes
from app.utils.clock import iso

router = APIRouter()
HEADERS = {"Cache-Control": "no-store", **NOSNIFF}


@router.get(
    "/ad-scopes",
    operation_id="admin_get_ad_scopes",
    response_model=AdminAdScopes,
    responses=error_responses(401),
)
async def get_ad_scopes(db: Annotated[Database, Depends(get_db)]) -> JSONResponse:
    """Published lists plus candidates with show counts."""
    return JSONResponse(content=await admin_scopes.list_scopes(db), headers=HEADERS)


@router.post(
    "/ad-scopes",
    operation_id="admin_ad_scope_action",
    response_model=AdScopeActionResponse,
    responses=error_responses(401, 409, 422),
)
async def ad_scope_action(
    body: AdScopeActionRequest,
    db: Annotated[Database, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> JSONResponse:
    """Add, approve or retire a network or ad platform."""
    return JSONResponse(
        content=await admin_scopes.apply_action(db, body, iso(now)), headers=HEADERS
    )
