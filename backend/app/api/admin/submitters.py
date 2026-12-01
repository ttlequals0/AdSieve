"""
Admin actions on submitters.

Inspect a submitter, shadowban and unban.
See docs/design.md, "Decision: moderation".

Stub: every route returns 501 until the server is built.
"""

from typing import Annotated

from fastapi import APIRouter, Path
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.admin import ShadowbanRequest, ShadowbanResponse, SubmitterDetail
from app.models.common import PublicSubmitterId

router = APIRouter()
SubmitterId = Annotated[PublicSubmitterId, Path()]


@router.get(
    "/submitters/{public_id}",
    operation_id="admin_get_submitter",
    response_model=SubmitterDetail,
    responses=error_responses(401, 404, 422),
)
async def get_submitter(public_id: SubmitterId) -> JSONResponse:
    """Submissions and votes for one submitter."""
    return not_implemented()


@router.post(
    "/submitters/{public_id}/shadowban",
    operation_id="admin_shadowban_submitter",
    response_model=ShadowbanResponse,
    responses=error_responses(401, 404, 422),
)
async def shadowban_submitter(public_id: SubmitterId, body: ShadowbanRequest) -> JSONResponse:
    """Ban or unban a submitter."""
    return not_implemented()
