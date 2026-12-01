"""
The admin bearer token check, applied to every admin route.
"""

from typing import Annotated

from fastapi import Depends, Request

from app.api.deps import get_settings
from app.api.errors import unauthorized
from app.config import Settings
from app.core.security import admin_token_ok


async def require_admin(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> None:
    if not admin_token_ok(request.headers.get("authorization"), settings.ADMIN_TOKEN):
        raise unauthorized()
