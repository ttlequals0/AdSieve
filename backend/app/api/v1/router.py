"""
API v1 main router.
"""

from fastapi import APIRouter

from app.api.v1 import ad_scopes, patterns, shows, sync, votes

api_router = APIRouter()

api_router.include_router(patterns.router, tags=["patterns"])
api_router.include_router(votes.router, tags=["votes"])
api_router.include_router(sync.router, tags=["sync"])
api_router.include_router(shows.router, tags=["shows"])
api_router.include_router(ad_scopes.router, tags=["ad-scopes"])
