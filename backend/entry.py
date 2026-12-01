"""
Cloudflare Worker entry point.

The Workers runtime imports this module. It wraps the FastAPI app in the
ASGI adapter the runtime provides and hands the app two runtime services:
`waitUntil`, so a webhook is sent after the response, and `fetch`, for the
webhook call itself. Nothing else belongs here: the `workers` module exists
only inside the runtime, so keeping the import in this file lets the app and
its tests run under plain Python.

The same class handles cron triggers: `scheduled` runs the cleanup task that
`app/services/maintenance.py` registers for the cron expression.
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
    """The Workers Cache API through the JS bridge. Functional on custom domains only; on
    workers.dev the calls succeed but nothing is stored, so every read is a miss."""

    async def get(self, key: str) -> str | None:
        found = await js.caches.default.match(key)
        return None if found is None else str(await found.text())

    async def put(self, key: str, body: str, ttl: int) -> None:
        init = to_js(
            {"headers": {"Cache-Control": f"public, max-age={ttl}"}},
            dict_converter=js.Object.fromEntries,
        )
        await js.caches.default.put(key, js.Response.new(body, init))


install(
    schedule=lambda work: wait_until(asgi.run_in_background(work)),
    post=_post,
    cache=_WorkersCache(),
)


class Default(asgi.entrypoint(app)):  # type: ignore[misc]
    async def fetch(self, request):  # type: ignore[no-untyped-def]
        """Refuse an oversize or unsized body before the adapter buffers it."""
        refusal = length_refusal(
            request.method,
            request.headers.get("content-length"),
            request.headers.get("transfer-encoding"),
        )
        if refusal:
            status, raw, headers = refusal
            return Response(raw.decode("utf-8"), status=status, headers=headers)
        return await super().fetch(request)

    async def scheduled(self, controller, env, ctx):  # type: ignore[no-untyped-def]
        """All four parameters are required by the runtime."""
        await run_scheduled(D1Database(self.env.DB), controller.cron, datetime.now(UTC))
