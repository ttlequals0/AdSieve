"""
Cloudflare Worker entry point.

The Workers runtime imports this module. It wraps the FastAPI app in the
ASGI adapter the runtime provides. Nothing else belongs here: the `workers`
module exists only inside the runtime, so keeping the import in this file
lets the app and its tests run under plain Python.
"""

from workers import asgi  # type: ignore[import-not-found]

from app.main import app

Default = asgi.entrypoint(app)
