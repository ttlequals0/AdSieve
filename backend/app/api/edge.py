"""
Edge caching for the public reads, keyed on the normalised real parameters only. A cursor ahead
of the log is never stored (it becomes valid as the log grows); a write shows within one lifetime.
"""

import json
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi.responses import Response

from app.api.errors import NOSNIFF
from app.core.runtime import runtime

Produced = tuple[int, str, str, bool]  # status, body, Cache-Control, may be stored


async def cached(
    key: str, ttl: int, produce: Callable[[], Awaitable[Produced]], enabled: bool = True
) -> Response:
    if not enabled:
        status, body, control, _ = await produce()
        return _response(status, body, control)
    try:
        hit = await runtime.cache.get(key)
    except Exception:
        hit = None
    if hit is not None:
        code, stored_control, stored_body = hit.split("\n", 2)
        return _response(int(code), stored_body, stored_control)
    status, body, control, store = await produce()
    if store and status in (200, 410):
        put = _put(key, f"{status}\n{control}\n{body}", ttl)
        if runtime.deferred:
            runtime.background.schedule(put)
        else:
            await put
    return _response(status, body, control)


async def _put(key: str, entry: str, ttl: int) -> None:
    try:
        await runtime.cache.put(key, entry, ttl)
    except Exception:
        return


def _response(status: int, body: str, control: str) -> Response:
    return Response(
        content=body.encode("utf-8"),
        status_code=status,
        media_type="application/json",
        headers={"Cache-Control": control, **NOSNIFF},
    )


async def cached_json(
    key: str, max_age: int, enabled: bool, build: Callable[[], Awaitable[dict[str, Any]]]
) -> Response:
    """A public JSON read the edge may keep for `max_age` seconds."""

    async def produce() -> Produced:
        body = json.dumps(await build(), separators=(",", ":"), ensure_ascii=False)
        return 200, body, f"public, max-age={max_age}", True

    return await cached(key, max_age, produce, enabled)
