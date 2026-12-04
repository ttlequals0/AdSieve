"""
Interactive docs and the schema. The environment is read per request, so the routes always
exist and answer 404 in production.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse

from app.api.deps import get_settings
from app.config import Settings
from app.models.common import ADMIN_CONTRACT_VERSION, CONTRACT_VERSION

router = APIRouter(include_in_schema=False)


def _development_only(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if settings.production:
        raise HTTPException(status_code=404, detail="Not found")


@router.get("/openapi.json", dependencies=[Depends(_development_only)])
async def openapi_schema(request: Request) -> JSONResponse:
    schema = request.app.openapi()
    info = {
        **schema["info"],
        "version": f"{CONTRACT_VERSION} client, {ADMIN_CONTRACT_VERSION} admin",
    }
    return JSONResponse({**schema, "info": info})


@router.get("/docs", dependencies=[Depends(_development_only)])
async def swagger_ui(request: Request) -> HTMLResponse:
    return get_swagger_ui_html(openapi_url="/openapi.json", title=f"{request.app.title} docs")


@router.get("/redoc", dependencies=[Depends(_development_only)])
async def redoc(request: Request) -> HTMLResponse:
    return get_redoc_html(openapi_url="/openapi.json", title=f"{request.app.title} docs")
