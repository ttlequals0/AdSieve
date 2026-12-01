"""
A route class that charges the per-network attempt counter before FastAPI parses the body, so a
request with malformed JSON costs an attempt like any other refused request.
"""

import inspect
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute

from app.api.deps import charge_attempt, get_now, get_settings
from app.core.database import get_db


async def _resolve(request: Request, dependency: Callable[..., Any]) -> Any:
    """Call a dependency the way FastAPI would, honouring a test override."""
    target = request.app.dependency_overrides.get(dependency, dependency)
    value = target(request) if inspect.signature(target).parameters else target()
    return await value if inspect.isawaitable(value) else value


class AttemptRoute(APIRoute):
    gate_reasons = False  # a 422 on this route lists gate reasons instead of a plain refusal

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def charged(request: Request) -> Response:
            await charge_attempt(
                request,
                await _resolve(request, get_db),
                await _resolve(request, get_settings),
                await _resolve(request, get_now),
            )
            return await handler(request)

        return charged


class SubmitRoute(AttemptRoute):
    gate_reasons = True
