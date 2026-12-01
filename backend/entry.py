"""
Cloudflare Worker entry point.

The Workers runtime imports this module. It wraps the FastAPI app in the
ASGI adapter the runtime provides and hands the app two runtime services:
`waitUntil`, so a webhook is sent after the response, and `fetch`, for the
webhook call itself. Nothing else belongs here: the `workers` module exists
only inside the runtime, so keeping the import in this file lets the app and
its tests run under plain Python.
"""

from workers import asgi, fetch, wait_until  # type: ignore[import-not-found]

from app.core.runtime import install
from app.main import app


async def _post(url: str, body: bytes, headers: dict[str, str]) -> int:
    response = await fetch(url, method="POST", headers=headers, body=body.decode("utf-8"))
    return int(response.status)


install(schedule=lambda work: wait_until(asgi.run_in_background(work)), post=_post)

Default = asgi.entrypoint(app)
