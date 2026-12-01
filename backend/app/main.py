"""
Main FastAPI application module.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.admin.router import admin_router
from app.api.body_limit import BodyLimitMiddleware
from app.api.errors import ApiError, api_error_handler, validation_error_handler
from app.api.health import router as health_router
from app.api.v1.router import api_router as v1_router
from app.config import settings
from app.models.common import CONTRACT_VERSION

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.APP_NAME,
    version=CONTRACT_VERSION,
    description=settings.APP_DESCRIPTION,
    docs_url=None if settings.production else "/docs",
    redoc_url=None,
    openapi_url=None if settings.production else "/openapi.json",
)

app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(ApiError, api_error_handler)
app.add_middleware(BodyLimitMiddleware)
app.include_router(health_router, tags=["health"], include_in_schema=False)
app.include_router(v1_router, prefix="/v1")
app.include_router(admin_router, prefix="/admin")


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    """Custom 404 handler."""
    return JSONResponse(status_code=404, content={"detail": "Not found"})


@app.exception_handler(500)
async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Custom 500 handler."""
    logger.error("Internal server error: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})
