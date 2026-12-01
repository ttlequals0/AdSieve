"""
Admin API router. The router dependency checks the bearer token in constant time.
"""

from fastapi import APIRouter, Depends
from fastapi.security import HTTPBearer

from app.api.admin import ad_scopes, ip_bans, maintenance, patterns, submitters
from app.api.admin_auth import require_admin

bearer = HTTPBearer(auto_error=False, description="Admin token held as a Worker secret.")

admin_router = APIRouter(dependencies=[Depends(bearer), Depends(require_admin)])

admin_router.include_router(patterns.router, tags=["admin"])
admin_router.include_router(submitters.router, tags=["admin"])
admin_router.include_router(ip_bans.router, tags=["admin"])
admin_router.include_router(ad_scopes.router, tags=["admin"])
admin_router.include_router(maintenance.router, tags=["admin"])
