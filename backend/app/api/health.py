"""
Health check endpoints.
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.deps import get_settings
from app.config import Settings
from app.core.database import Database, get_db
from app.models.common import CONTRACT_VERSION
from app.models.health import HealthResponse, ReadyResponse

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health", operation_id="get_health", response_model=HealthResponse)
async def health_check(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Basic health check. Does not touch the database."""
    return HealthResponse(
        status="healthy",
        environment=settings.ENVIRONMENT,
        version=settings.APP_VERSION,
        contract_version=CONTRACT_VERSION,
    )


@router.get(
    "/health/ready",
    operation_id="get_health_ready",
    response_model=ReadyResponse,
    responses={503: {"model": ReadyResponse, "description": "The database does not answer."}},
)
async def readiness_check(
    settings: Annotated[Settings, Depends(get_settings)], db: Database = Depends(get_db)
) -> ReadyResponse | JSONResponse:
    """Readiness check. Verifies the database answers a query; 503 when it does not."""
    base = {
        "environment": settings.ENVIRONMENT,
        "version": settings.APP_VERSION,
        "contract_version": CONTRACT_VERSION,
    }
    try:
        await db.fetch_one("SELECT 1 AS ok")
    except Exception as exc:
        logger.error("Readiness check failed: %s", type(exc).__name__)
        down = ReadyResponse(status="not_ready", database="disconnected", **base)
        return JSONResponse(down.model_dump(mode="json"), status_code=503)
    return ReadyResponse(status="ready", database="connected", **base)
