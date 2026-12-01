"""
Admin actions on ad scopes: read candidates, add, approve and retire. Used by the refresh job.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.deps import get_notifier, get_now
from app.api.errors import error_responses, no_store
from app.core.database import Database, get_db
from app.models.admin import (
    AdminAdScopes,
    AdScopeActionRequest,
    AdScopeActionResponse,
    ScopeAction,
    ScopeKind,
)
from app.services import admin_scopes
from app.services.notifications import EVENT_NETWORK_PROPOSED, Notifier, notify_limited
from app.utils.clock import hour_window, iso

router = APIRouter()


@router.get(
    "/ad-scopes",
    operation_id="admin_get_ad_scopes",
    response_model=AdminAdScopes,
    responses=error_responses(401),
)
async def get_ad_scopes(db: Annotated[Database, Depends(get_db)]) -> JSONResponse:
    """Published lists plus candidates with show counts."""
    return no_store(await admin_scopes.list_scopes(db))


@router.post(
    "/ad-scopes",
    operation_id="admin_ad_scope_action",
    response_model=AdScopeActionResponse,
    responses=error_responses(401, 404, 409, 422),
)
async def ad_scope_action(
    body: AdScopeActionRequest,
    db: Annotated[Database, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    notifier: Annotated[Notifier, Depends(get_notifier)],
) -> JSONResponse:
    """Add, approve or retire a network or ad platform."""
    result = await admin_scopes.apply_action(db, body, iso(now))
    if notifier.enabled and body.action == ScopeAction.add and body.kind == ScopeKind.network:
        notifier.schedule(
            notify_limited(
                db,
                notifier,
                EVENT_NETWORK_PROPOSED,
                {
                    "id": body.id,
                    "name": body.name or "",
                    "active_show_count": body.active_show_count or 0,
                },
                hour_window(now),
            )
        )
    return no_store(result)
