"""
Health check endpoints.
"""

from typing import Any

from fastapi import APIRouter, Depends

from app.config import settings
from app.core.database import Database, get_db

router = APIRouter()


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Basic health check. Does not touch the database."""
    return {
        "status": "healthy",
        "environment": settings.ENVIRONMENT,
        "version": settings.APP_VERSION,
    }


@router.get("/health/ready")
async def readiness_check(db: Database = Depends(get_db)) -> dict[str, Any]:
    """Readiness check. Verifies the database answers a query."""
    base = {"environment": settings.ENVIRONMENT, "version": settings.APP_VERSION}
    try:
        await db.fetch_one("SELECT 1 AS ok")
    except Exception as exc:  # noqa: BLE001 - report any failure as not ready
        return {"status": "not_ready", "database": "disconnected", "error": str(exc), **base}
    return {"status": "ready", "database": "connected", **base}
