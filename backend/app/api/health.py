"""
Health check endpoints.
"""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import get_settings
from app.config import Settings
from app.core.database import Database, get_db

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health")
async def health_check(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, str]:
    """Basic health check. Does not touch the database."""
    return {
        "status": "healthy",
        "environment": settings.ENVIRONMENT,
        "version": settings.APP_VERSION,
    }


@router.get("/health/ready")
async def readiness_check(
    settings: Annotated[Settings, Depends(get_settings)], db: Database = Depends(get_db)
) -> dict[str, Any]:
    """Readiness check. Verifies the database answers a query."""
    base = {"environment": settings.ENVIRONMENT, "version": settings.APP_VERSION}
    try:
        await db.fetch_one("SELECT 1 AS ok")
    except Exception as exc:
        logger.error("Readiness check failed: %s", type(exc).__name__)
        return {"status": "not_ready", "database": "disconnected", **base}
    return {"status": "ready", "database": "connected", **base}
