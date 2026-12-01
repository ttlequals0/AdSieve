"""
Pattern submission.

`POST /v1/patterns`: one pattern per request. Runs the server gates, the
exact-duplicate and variant-link checks, and the similarity signal.
See docs/design.md, "Decision: submission" and "Decision: dedupe".

"""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse

from app.api.deps import (
    charge_attempt,
    get_id_factory,
    get_notifier,
    get_now,
    get_settings,
    make_writer,
)
from app.api.errors import NOSNIFF, error_responses
from app.config import Settings
from app.core.database import Database, get_db
from app.models.common import INSTANCE_ID_HEADER, InstanceId
from app.models.patterns import PatternSubmission, SubmitResponse
from app.services.notifications import Notifier
from app.services.submit import submit_pattern

router = APIRouter()


@router.post(
    "/patterns",
    operation_id="submit_pattern",
    dependencies=[Depends(charge_attempt)],
    status_code=201,
    response_model=SubmitResponse,
    responses={
        200: {
            "model": SubmitResponse,
            "description": "Exact duplicate. Not stored; counted as a confirm.",
        },
        **error_responses(400, 411, 413, 422, 429, 503),
    },
)
async def submit(
    request: Request,
    pattern: PatternSubmission,
    instance_id: Annotated[InstanceId, Header(alias=INSTANCE_ID_HEADER)],
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    now: Annotated[datetime, Depends(get_now)],
    new_id: Annotated[Callable[[], str], Depends(get_id_factory)],
    notifier: Annotated[Notifier, Depends(get_notifier)],
) -> JSONResponse:
    """Submit one pattern. 201 created or variant, 200 duplicate."""
    writer = make_writer(request, instance_id, settings)
    outcome = await submit_pattern(
        db,
        pattern,
        writer,
        now=now,
        new_id=new_id(),
        notifier=notifier,
    )
    return JSONResponse(
        status_code=outcome.status,
        content=outcome.response.model_dump(mode="json", exclude_none=True),
        headers={"Cache-Control": "no-store", **NOSNIFF},
    )
