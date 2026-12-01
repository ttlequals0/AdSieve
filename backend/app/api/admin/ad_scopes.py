"""
Admin actions on ad scopes.

Read candidates, add, approve and retire networks and ad platforms. Used
by the scheduled refresh job. See docs/design.md, "Decision: ad scopes".

Stub: every route returns 501 until the server is built.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.admin import AdminAdScopes, AdScopeActionRequest, AdScopeActionResponse

router = APIRouter()


@router.get(
    "/ad-scopes",
    operation_id="admin_get_ad_scopes",
    response_model=AdminAdScopes,
    responses=error_responses(401),
)
async def get_ad_scopes() -> JSONResponse:
    """Published lists plus candidates with show counts."""
    return not_implemented()


@router.post(
    "/ad-scopes",
    operation_id="admin_ad_scope_action",
    response_model=AdScopeActionResponse,
    responses=error_responses(401, 409, 422),
)
async def ad_scope_action(body: AdScopeActionRequest) -> JSONResponse:
    """Add, approve or retire a network or ad platform."""
    return not_implemented()
