"""
Admin actions on IP hashes.

Shadowban and unban every write from an IP hash.
See docs/design.md, "Decision: moderation".

Stub: returns 501 until the server is built.
"""

from typing import Annotated

from fastapi import APIRouter, Path
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.admin import ShadowbanRequest, ShadowbanResponse
from app.models.common import Sha256Hex

router = APIRouter()


@router.post(
    "/ip-hashes/{hash}/shadowban",
    operation_id="admin_shadowban_ip_hash",
    response_model=ShadowbanResponse,
    responses=error_responses(401, 422),
)
async def shadowban_ip_hash(
    hash: Annotated[Sha256Hex, Path()], body: ShadowbanRequest
) -> JSONResponse:
    """Ban or unban every write from an IP hash."""
    return not_implemented()
