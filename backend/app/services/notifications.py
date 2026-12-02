"""
Maintainer webhooks in MinusPod's payload shape and HMAC signature. Delivery runs after the
response and never fails a request. At most five per event name an hour; see MAX_PER_EVENT_PER_HOUR.
"""

import hashlib
import hmac
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import SecretStr

from app.core.database import Database
from app.core.runtime import Background, HttpSender
from app.services import rate_limits
from app.utils.clock import iso

logger = logging.getLogger(__name__)

EVENT_FIRST_PUBLISH = "Pattern Published First Time"
EVENT_REMOVED = "Pattern Removed"
EVENT_UNKNOWN_SPONSOR = "Unknown Sponsor"
EVENT_POSSIBLE_DUPLICATE = "Possible Duplicate"
EVENT_NETWORK_PROPOSED = "Network Proposed"
EVENT_SUPPRESSED = "Notifications Suppressed"
EVENTS = (
    EVENT_FIRST_PUBLISH,
    EVENT_REMOVED,
    EVENT_UNKNOWN_SPONSOR,
    EVENT_POSSIBLE_DUPLICATE,
    EVENT_NETWORK_PROPOSED,
    EVENT_SUPPRESSED,
)
# The coalescing rule: at most this many webhooks per event name per UTC hour. The first one
# over sends a single "Notifications Suppressed" notice and the rest are dropped.
MAX_PER_EVENT_PER_HOUR = 5
SIGNATURE_HEADER = "X-MinusPod-Signature"
MAX_ATTEMPTS = 2

_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+!|<>~])")


def escape_text(value: str) -> str:
    """Escape Markdown and break @mentions, so free text cannot format or ping."""
    return _MARKDOWN.sub(r"\\\1", value).replace("@", "@​")


class Notifier(Protocol):
    enabled: bool

    def notify(self, event: str, fields: dict[str, Any]) -> None: ...

    def schedule(self, work: Awaitable[None]) -> None: ...


async def notify_limited(
    db: Database, notifier: Notifier, event: str, fields: dict[str, Any], window: str
) -> None:
    count = int((await rate_limits.bump(db, f"notify:{event}", window))["count"])
    if count <= MAX_PER_EVENT_PER_HOUR:
        notifier.notify(event, fields)
    elif count == MAX_PER_EVENT_PER_HOUR + 1:
        notifier.notify(EVENT_SUPPRESSED, {"suppressed_event": event, "per_hour": count - 1})


class NullNotifier:
    enabled = False

    def notify(self, event: str, fields: dict[str, Any]) -> None:
        return

    def schedule(self, work: Awaitable[None]) -> None:
        work.close()  # type: ignore[attr-defined]


class WebhookNotifier:
    def __init__(
        self,
        url: str,
        secret: SecretStr | None,
        sender: HttpSender,
        background: Background,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.enabled = True
        self._url = url
        self._secret = secret
        self._sender = sender
        self._background = background
        self._clock = clock

    def build(self, event: str, fields: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
        safe = {k: escape_text(v) if isinstance(v, str) else v for k, v in fields.items()}
        payload = {
            "event": event,
            "timestamp": iso(self._clock()),
            **safe,
        }
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._secret is not None and self._secret.get_secret_value():
            key = self._secret.get_secret_value().encode("utf-8")
            headers[SIGNATURE_HEADER] = "sha256=" + hmac.new(key, body, hashlib.sha256).hexdigest()
        return body, headers

    def notify(self, event: str, fields: dict[str, Any]) -> None:
        body, headers = self.build(event, fields)
        self._background.schedule(self._deliver(body, headers))

    def schedule(self, work: Awaitable[None]) -> None:
        self._background.schedule(work)

    async def _deliver(self, body: bytes, headers: dict[str, str]) -> None:
        for _ in range(MAX_ATTEMPTS):
            try:
                if await self._sender.post(self._url, body, headers) < 500:
                    return
            except Exception:
                logger.warning("webhook delivery failed")
