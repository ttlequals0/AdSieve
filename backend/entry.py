"""
Cloudflare Worker entry point and the only file that imports the runtime. It installs waitUntil,
fetch and the Cache API, checks body length before the adapter buffers, and runs cron cleanup.
"""

from datetime import UTC, datetime

import js  # type: ignore[import-not-found]
from pyodide.ffi import to_js  # type: ignore[import-not-found]
from workers import Response, asgi, fetch, wait_until  # type: ignore[import-not-found]

from app.api.body_limit import length_refusal
from app.core.database import D1Database
from app.core.runtime import install
from app.main import app
from app.services.maintenance import run_scheduled


async def _post(url: str, body: bytes, headers: dict[str, str]) -> int:
    response = await fetch(url, method="POST", headers=headers, body=body.decode("utf-8"))
    return int(response.status)


class _WorkersCache:
    """The Workers Cache API through the JS bridge. Documented as functional on custom
    domains only, so expect misses on workers.dev."""

    @staticmethod
    def _url(key: str) -> str:
        return "https://cache.adsieve.invalid/" + key.replace(":", "/")  # keys must be valid URLs

    async def get(self, key: str) -> str | None:
        found = await js.caches.default.match(self._url(key))
        return None if found is None else str(await found.text())

    async def put(self, key: str, body: str, ttl: int) -> None:
        init = to_js(
            {"headers": {"Cache-Control": f"public, max-age={ttl}"}},
            dict_converter=js.Object.fromEntries,
        )
        await js.caches.default.put(self._url(key), js.Response.new(body, init))


install(
    schedule=lambda work: wait_until(asgi.run_in_background(work)),
    post=_post,
    cache=_WorkersCache(),
)


class Default(asgi.entrypoint(app)):  # type: ignore[misc]
    async def fetch(self, request):  # type: ignore[no-untyped-def]
        """Refuse an oversize or unsized body before the adapter buffers it."""
        refusal = length_refusal(
            request.headers.get("content-length"),
            request.headers.get("transfer-encoding"),
            request.body is not None,  # the adapter reads the body whenever the request has one
        )
        if refusal:
            status, raw, headers = refusal
            return Response(raw.decode("utf-8"), status=status, headers=headers)
        return await super().fetch(request)

    async def scheduled(self, controller, env, ctx):  # type: ignore[no-untyped-def]
        """All four parameters are required by the runtime."""
        await run_scheduled(D1Database(self.env.DB), controller.cron, datetime.now(UTC))
