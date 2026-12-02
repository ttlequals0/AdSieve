"""
Shared pieces for the write-route tests: fixed identities, a clock, a recording notifier.
"""

import asyncio
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.core.security import ip_hash, public_id

NOW = datetime(2026, 11, 30, 17, 40, 0, tzinfo=UTC)
WINDOW = "2026-11-30"
ADMIN_TOKEN = "example-admin-token-0123456789abcdef"
SETTINGS = Settings(IP_HASH_SECRET="s" * 40, ADMIN_TOKEN=ADMIN_TOKEN)  # type: ignore[arg-type]
ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}

# The ID the fixtures use, and others.
INSTANCE_A = "3f9c1e7ab25d40c6988e1f0b7d6a2c4455aa19e3b0d7c8f2614e9a3d5b70c8e1"
INSTANCE_B = "b" * 64
INSTANCE_C = "c" * 64
IP_A, IP_B, IP_C = "203.0.113.7", "198.51.100.20", "192.0.2.33"


def pub(instance: str) -> str:
    return public_id(instance)


def iph(ip: str) -> str:
    return ip_hash(ip, SETTINGS.IP_HASH_SECRET)


def headers(instance: str = INSTANCE_A, ip: str = IP_A) -> dict[str, str]:
    return {"X-Instance-ID": instance, "CF-Connecting-IP": ip}


class RecordingNotifier:
    """Stands in for the webhook: records events and holds scheduled work until drained."""

    enabled = True

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self._work: list[Awaitable[None]] = []

    def notify(self, event: str, fields: dict[str, Any]) -> None:
        self.events.append((event, fields))

    def schedule(self, work: Awaitable[None]) -> None:
        self._work.append(work)

    async def drain(self) -> None:
        pending, self._work = self._work, []
        await asyncio.gather(*pending)

    def names(self) -> list[str]:
        return [name for name, _ in self.events]


class IdSource:
    """Hands out community IDs in order; tests may queue specific ones first."""

    def __init__(self) -> None:
        self.queue: list[str] = []
        self.count = 0

    def __call__(self) -> str:
        if self.queue:
            return self.queue.pop(0)
        self.count += 1
        return f"00000000-0000-4000-8000-{self.count:012d}"


class Interleaver:
    """A Database that runs one competing action just before the next batch, to force a race."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.hook: Any = None

    def arm(self, hook: Any) -> None:
        self.hook = hook

    async def batch(self, statements: Any) -> Any:
        if self.hook is not None:
            hook, self.hook = self.hook, None
            await hook()
        return await self._inner.batch(statements)

    async def fetch_all(self, sql: str, params: Any = ()) -> Any:
        return await self._inner.fetch_all(sql, params)

    async def fetch_one(self, sql: str, params: Any = ()) -> Any:
        return await self._inner.fetch_one(sql, params)

    async def execute(self, sql: str, params: Any = ()) -> None:
        await self._inner.execute(sql, params)
