"""
Request dependencies: settings, clock, ID source, notifier and the writer identity.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request

from app.api.errors import ApiError
from app.config import Settings
from app.config import settings as default_settings
from app.core.runtime import runtime
from app.core.security import SecurityError, client_ip, ip_hash, public_id, reduce_ip
from app.models.common import ErrorCode, ErrorResponse
from app.services.notifications import Notifier, NullNotifier, WebhookNotifier
from app.services.submit import Writer


def get_settings(request: Request) -> Settings:
    """Settings from the Worker env when there is one, else the process defaults."""
    env = request.scope.get("env")
    return default_settings if env is None else Settings.from_env(env)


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


def make_writer(request: Request, instance_id: str, settings: Settings) -> Writer:
    """Hash the instance ID and the client address; neither raw value leaves this function."""
    address = client_ip(dict(request.headers))
    try:
        if address is None:
            raise SecurityError("no client address")
        reduce_ip(address)
    except SecurityError:
        body = ErrorResponse(
            code=ErrorCode.invalid_request, message="The client address is unavailable."
        )
        raise ApiError(400, body) from None
    return Writer(public_id(instance_id), ip_hash(address, settings.IP_HASH_SECRET))
