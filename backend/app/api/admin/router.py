"""
Admin API main router.

Every route below requires the admin bearer token. The check is added here,
as a router dependency, when the first admin route is implemented. Until
then the bearer scheme only documents the requirement.
"""

from fastapi import APIRouter, Depends
from fastapi.security import HTTPBearer

from app.api.admin import ad_scopes, ip_bans, patterns, submitters

bearer = HTTPBearer(auto_error=False, description="Admin token held as a Worker secret.")

admin_router = APIRouter(dependencies=[Depends(bearer)])

admin_router.include_router(patterns.router, tags=["admin"])
admin_router.include_router(submitters.router, tags=["admin"])
admin_router.include_router(ip_bans.router, tags=["admin"])
admin_router.include_router(ad_scopes.router, tags=["admin"])
