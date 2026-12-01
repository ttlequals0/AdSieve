"""
Admin API main router.

Every route below requires the admin bearer token. The check is added here,
as a router dependency, when the first admin route is implemented.
"""

from fastapi import APIRouter

from app.api.admin import ad_scopes, ip_bans, patterns, submitters

admin_router = APIRouter()

admin_router.include_router(patterns.router, tags=["admin"])
admin_router.include_router(submitters.router, tags=["admin"])
admin_router.include_router(ip_bans.router, tags=["admin"])
admin_router.include_router(ad_scopes.router, tags=["admin"])
