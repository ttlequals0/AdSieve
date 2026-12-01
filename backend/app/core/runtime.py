"""
The two things a request needs from the Workers runtime, behind interfaces.

`backend/entry.py` is the only file that imports the runtime. It calls
`install` at start-up with `waitUntil` and `fetch` adapters. Under plain Python
(tests, local tools) the defaults run work on the event loop and send nothing.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Protocol


class Background(Protocol):
    def schedule(self, work: Awaitable[None]) -> None:
        """Run work after the response is sent. Failures must not reach the request."""
        ...


class HttpSender(Protocol):
    async def post(self, url: str, body: bytes, headers: dict[str, str]) -> int:
        """POST the body and return the HTTP status."""
        ...


class EdgeCache(Protocol):
    """The Workers Cache API behind a seam: text under a key for a number of seconds."""

    async def get(self, key: str) -> str | None: ...

    async def put(self, key: str, body: str, ttl: int) -> None: ...


class NullCache:
    """Plain Python and workers.dev, where the Cache API stores nothing: every read is a miss."""

    async def get(self, key: str) -> str | None:
        return None

    async def put(self, key: str, body: str, ttl: int) -> None:
        return


class MemoryCache:
    """A cache with expiry on an injectable clock, for tests and local tools."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._items: dict[str, tuple[float, str]] = {}

    async def get(self, key: str) -> str | None:
        item = self._items.get(key)
        if item is None or item[0] <= self._clock():
            return None
        return item[1]

    async def put(self, key: str, body: str, ttl: int) -> None:
        self._items[key] = (self._clock() + ttl, body)


class LoopBackground:
    """Plain Python: schedule on the running loop and keep a reference until it finishes."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Future[None]] = set()

    def schedule(self, work: Awaitable[None]) -> None:
        task = asyncio.ensure_future(_swallow(work))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


async def _swallow(work: Awaitable[None]) -> None:
    try:
        await work
    except Exception:  # noqa: BLE001 - background work never fails a request
        return


class NullSender:
    async def post(self, url: str, body: bytes, headers: dict[str, str]) -> int:
        raise RuntimeError("no HTTP sender is installed")


class Runtime:
    def __init__(self) -> None:
        self.background: Background = LoopBackground()
        self.sender: HttpSender = NullSender()
        self.cache: EdgeCache = NullCache()


runtime = Runtime()


def install(
    *,
    schedule: Callable[[Awaitable[None]], None],
    post: Callable[..., Awaitable[int]],
    cache: EdgeCache | None = None,
) -> None:
    """Called once by the Worker entry point with the runtime's waitUntil and fetch."""

    class _Background:
        def schedule(self, work: Awaitable[None]) -> None:
            schedule(_swallow(work))

    class _Sender:
        async def post(self, url: str, body: bytes, headers: dict[str, str]) -> int:
            return await post(url, body, headers)

    runtime.background = _Background()
    runtime.sender = _Sender()
    if cache is not None:
        runtime.cache = cache
