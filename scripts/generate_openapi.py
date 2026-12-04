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

from contract_files import sync  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.openapi.utils import get_openapi  # noqa: E402
from fastapi.routing import iter_route_contexts  # noqa: E402

from app.api.admin_auth import require_admin  # noqa: E402
from app.main import app  # noqa: E402
from app.models.common import ADMIN_CONTRACT_VERSION, CONTRACT_VERSION  # noqa: E402

CLIENT_TARGET = ROOT / "contract" / "openapi.json"
ADMIN_TARGET = ROOT / "contract" / "admin-openapi.json"
ADMIN_DESCRIPTION = "Operator routes for moderating the catalog. No MinusPod client calls them."


def split_routes(routes: Any) -> tuple[list[Any], list[Any]]:
    """(client, admin): a route is admin when the admin router's token check guards it."""
    contexts = list(iter_route_contexts(routes))
    guarded = [
        any(d.dependency is require_admin for d in getattr(c, "dependencies", [])) for c in contexts
    ]
    return (
        [c for c, g in zip(contexts, guarded, strict=True) if not g],
        [c for c, g in zip(contexts, guarded, strict=True) if g],
    )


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
