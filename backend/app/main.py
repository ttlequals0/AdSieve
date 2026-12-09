"""
Main FastAPI application module.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.admin.router import admin_router
from app.api.body_limit import BodyLimitMiddleware
from app.api.docs import router as docs_router
from app.api.errors import (
    ApiError,
    api_error_handler,
    error_responses,
    http_error_handler,
    no_store,
    validation_error_handler,
)
from app.api.health import router as health_router
from app.api.v1.router import api_router as v1_router
from app.config import settings
from app.models.common import CONTRACT_VERSION, ErrorCode, ErrorResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.APP_NAME,
    version=CONTRACT_VERSION,
    description=settings.APP_DESCRIPTION,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    responses=error_responses(405),  # every route can answer a wrong method
)

app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(StarletteHTTPException, http_error_handler)
app.add_middleware(BodyLimitMiddleware)
app.include_router(health_router, tags=["health"])
app.include_router(docs_router)
app.include_router(v1_router, prefix="/v1")
app.include_router(admin_router, prefix="/admin")


@app.exception_handler(500)
async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Internal server error: %s", type(exc).__name__)
    body = ErrorResponse(code=ErrorCode.internal_error, message="Internal server error.")
    return no_store(body.model_dump(mode="json", exclude_none=True), 500)
