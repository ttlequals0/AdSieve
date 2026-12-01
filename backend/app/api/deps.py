"""
Request dependencies: settings, clock, ID source, notifier and the writer identity.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request

from app.api.errors import ApiError, rate_limited
from app.config import Settings
from app.config import settings as default_settings
from app.core.database import Database, get_db
from app.core.runtime import runtime
from app.core.security import SecurityError, client_ip, hash_reduced, public_id, reduce_ip
from app.models.common import ErrorCode, ErrorResponse
from app.services import rate_limits
from app.services.notifications import Notifier, NullNotifier, WebhookNotifier
from app.services.submit import Writer


def get_settings(request: Request) -> Settings:
    """Settings from the Worker env when there is one, else the process defaults; built once per request."""
    env = request.scope.get("env")
    if env is None:
        return default_settings
    if not hasattr(request.state, "settings"):
        request.state.settings = Settings.from_env(env)
    return request.state.settings  # type: ignore[no-any-return]


def get_now() -> datetime:
    return datetime.now(UTC)


def get_id_factory() -> Callable[[], str]:
    return lambda: str(uuid.uuid4())


def get_notifier(settings: Annotated[Settings, Depends(get_settings)]) -> Notifier:
    if not settings.WEBHOOK_URL:
        return NullNotifier()
    return WebhookNotifier(
        settings.WEBHOOK_URL, settings.WEBHOOK_SECRET, runtime.sender, runtime.background
    )


def client_hash(request: Request, settings: Settings) -> str | None:
    """The network hash of the caller, None without a valid address; 503 without the secret."""
    cached: str | None = getattr(request.state, "ip_hash", None)
    if cached is not None:
        return cached
    address = client_ip(dict(request.headers))
    if address is None:
        return None
    try:
        reduced = reduce_ip(address)
    except SecurityError:
        return None
    try:
        hashed = hash_reduced(reduced, settings.IP_HASH_SECRET)
    except SecurityError:
        body = ErrorResponse(
            code=ErrorCode.unavailable, message="Writes are unavailable: the server is not set up."
        )
        raise ApiError(503, body) from None
    request.state.ip_hash = hashed
    return hashed


async def charge_attempt(
    request: Request,
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    now: Annotated[datetime, Depends(get_now)],
) -> None:
    """Count the request against its network before any gate, body check or lookup runs."""
    hashed = client_hash(request, settings)
    if hashed is None:
        return
    refusal = await rate_limits.charge_attempt(db, hashed, now)
    if refusal:
        raise rate_limited(refusal)


def make_writer(request: Request, instance_id: str, settings: Settings) -> Writer:
    """Hash the instance ID and the client address; neither raw value leaves this function."""
    hashed = client_hash(request, settings)
    if hashed is None:
        body = ErrorResponse(
            code=ErrorCode.invalid_request, message="The client address is unavailable."
        )
        raise ApiError(400, body)
    return Writer(public_id(instance_id), hashed)
