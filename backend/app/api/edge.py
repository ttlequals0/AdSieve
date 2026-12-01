"""
Edge caching for the public reads, keyed on the normalised real parameters only. A cursor ahead
of the log is never stored (it becomes valid as the log grows); a write shows within one lifetime.
"""

from collections.abc import Awaitable, Callable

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
    except Exception:  # noqa: BLE001 - a broken cache is a miss, never a failed request
        hit = None
    if hit is not None:
        code, _, rest = hit.partition("\n")
        stored_control, _, stored_body = rest.partition("\n")
        return _response(int(code), stored_body, stored_control)
    status, body, control, store = await produce()
    if store and status in (200, 410):
        try:
            await runtime.cache.put(key, f"{status}\n{control}\n{body}", ttl)
        except Exception:  # noqa: BLE001
            pass
    return _response(status, body, control)


def _response(status: int, body: str, control: str) -> Response:
    return Response(
        content=body.encode("utf-8"),
        status_code=status,
        media_type="application/json",
        headers={"Cache-Control": control, **NOSNIFF},
    )
