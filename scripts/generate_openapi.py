"""Write contract/openapi.json (client routes) and contract/admin-openapi.json (admin routes).

uv run python scripts/generate_openapi.py [--check]
"""

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import fastapi  # noqa: E402
import fastapi.routing  # noqa: E402
from contract_files import sync  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.openapi.utils import get_openapi  # noqa: E402

from app.api.admin_auth import require_admin  # noqa: E402
from app.main import app  # noqa: E402
from app.models.common import ADMIN_CONTRACT_VERSION, CONTRACT_VERSION  # noqa: E402

CLIENT_TARGET = ROOT / "contract" / "openapi.json"
ADMIN_TARGET = ROOT / "contract" / "admin-openapi.json"
ADMIN_DESCRIPTION = "Operator routes for moderating the catalog. No MinusPod client calls them."


def fastapi_error(problem: str) -> RuntimeError:
    return RuntimeError(
        f"FastAPI {fastapi.__version__}: {problem}; the route split relies on"
        " fastapi.routing.iter_route_contexts, tested on 0.165.0"
    )


def split_routes(routes: Any) -> tuple[list[Any], list[Any]]:
    """(client, admin): a route is admin when the admin router's token check guards it."""
    iterate = getattr(fastapi.routing, "iter_route_contexts", None)
    if iterate is None:
        raise fastapi_error("iter_route_contexts is missing")
    contexts = list(iterate(routes))
    guarded = [
        any(getattr(d, "dependency", None) is require_admin for d in getattr(c, "dependencies", []))
        for c in contexts
    ]
    client = [c for c, g in zip(contexts, guarded, strict=True) if not g]
    admin = [c for c, g in zip(contexts, guarded, strict=True) if g]
    if not client or not admin:
        raise fastapi_error(f"the split found {len(client)} client and {len(admin)} admin routes")
    return client, admin


def build(source: FastAPI, routes: list[Any], admin: bool) -> dict[str, Any]:
    """One contract document over the given routes; schemas and security schemes follow them."""
    document: dict[str, Any] = get_openapi(
        title=f"{source.title} admin" if admin else source.title,
        version=ADMIN_CONTRACT_VERSION if admin else CONTRACT_VERSION,
        description=ADMIN_DESCRIPTION if admin else source.description,
        routes=routes,
    )
    return document


def dump(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def main() -> int:
    client, admin = split_routes(app.routes)
    return sync(
        [
            (CLIENT_TARGET, dump(build(app, client, admin=False))),
            (ADMIN_TARGET, dump(build(app, admin, admin=True))),
        ],
        "contract",
        "generate_openapi.py",
    )


if __name__ == "__main__":
    sys.exit(main())
