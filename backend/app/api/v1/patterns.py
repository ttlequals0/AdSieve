"""
Pattern submission.

`POST /v1/patterns`: one pattern per request. Runs the server gates, the
exact-duplicate and variant-link checks, and the similarity signal.
See docs/design.md, "Decision: submission" and "Decision: dedupe".

Stub: returns 501 until the server is built.
"""

from typing import Annotated

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse

from app.api.errors import error_responses, not_implemented
from app.models.common import INSTANCE_ID_HEADER, InstanceId
from app.models.patterns import PatternSubmission, SubmitResponse

router = APIRouter()


@router.post(
    "/patterns",
    operation_id="submit_pattern",
    status_code=201,
    response_model=SubmitResponse,
    responses={
        200: {
            "model": SubmitResponse,
            "description": "Exact duplicate. Not stored; counted as a confirm.",
        },
        **error_responses(400, 413, 422, 429),
    },
)
async def submit_pattern(
    pattern: PatternSubmission,
    instance_id: Annotated[InstanceId, Header(alias=INSTANCE_ID_HEADER)],
) -> JSONResponse:
    """Submit one pattern. 201 created or variant, 200 duplicate."""
    return not_implemented()
