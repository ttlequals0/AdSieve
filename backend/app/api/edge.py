"""
Edge caching for the public read routes, keyed only on the normalised real parameters.

A cached entry is a status and a body. Only a 200 and the 410 for a cursor are stored; no
other error is, and no key depends on a request header, so a header cannot bust or poison it.
Lifetimes are the routes' own. A write is visible to readers within one lifetime at most.
"""

from collections.abc import Awaitable, Callable

from fastapi.responses import Response

from app.api.errors import NOSNIFF
from app.core.runtime import runtime

Produced = tuple[int, str, str]  # status, body, Cache-Control


async def cached(key: str, ttl: int, produce: Callable[[], Awaitable[Produced]]) -> Response:
    hit = await runtime.cache.get(key)
    if hit is not None:
        code, _, rest = hit.partition("\n")
        stored_control, _, stored_body = rest.partition("\n")
        return _response(int(code), stored_body, stored_control)
    status, body, control = await produce()
    if status in (200, 410):
        await runtime.cache.put(key, f"{status}\n{control}\n{body}", ttl)
    return _response(status, body, control)


def _response(status: int, body: str, control: str) -> Response:
    return Response(
        content=body.encode("utf-8"),
        status_code=status,
        media_type="application/json",
        headers={"Cache-Control": control, **NOSNIFF},
    )
