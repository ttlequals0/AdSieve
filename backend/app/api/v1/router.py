"""
API v1 main router.
"""

from fastapi import APIRouter

from app.api.v1 import ad_scopes, patterns, quota, shows, sponsors, stats, sync, votes

api_router = APIRouter()

api_router.include_router(patterns.router, tags=["patterns"])
api_router.include_router(votes.router, tags=["votes"])
api_router.include_router(sync.router, tags=["sync"])
api_router.include_router(shows.router, tags=["shows"])
api_router.include_router(ad_scopes.router, tags=["ad-scopes"])
api_router.include_router(sponsors.router, tags=["sponsors"])
api_router.include_router(quota.router, tags=["quota"])
api_router.include_router(stats.router, tags=["stats"])
