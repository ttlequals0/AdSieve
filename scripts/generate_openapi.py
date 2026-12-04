"""Write contract/openapi.json (client routes) and contract/admin-openapi.json (/admin routes).

uv run python scripts/generate_openapi.py [--check]
"""

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.main import app  # noqa: E402
from app.models.common import ADMIN_CONTRACT_VERSION, CONTRACT_VERSION  # noqa: E402

ADMIN_PREFIX = "/admin"
CLIENT_TARGET = ROOT / "contract" / "openapi.json"
ADMIN_TARGET = ROOT / "contract" / "admin-openapi.json"


def is_admin(path: str) -> bool:
    return path == ADMIN_PREFIX or path.startswith(ADMIN_PREFIX + "/")


def refs(node: Any) -> set[str]:
    """Every `#/components/<kind>/<name>` referenced anywhere under node."""
    if isinstance(node, dict):
        found = {node["$ref"]} if isinstance(node.get("$ref"), str) else set()
        return found.union(*(refs(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(refs(v) for v in node))
    return set()


def reachable(paths: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
    """The components the paths use, directly or through other components."""
    schemas = components.get("schemas", {})
    seen: set[str] = set()
    todo = {r for r in refs(paths) if r.startswith("#/components/schemas/")}
    while todo:
        ref = todo.pop()
        seen.add(ref)
        todo |= {r for r in refs(schemas[ref.rsplit("/", 1)[1]]) if r not in seen}
    used = {r.rsplit("/", 1)[1] for r in seen}
    out: dict[str, Any] = {"schemas": {k: v for k, v in schemas.items() if k in used}}
    schemes = {name for op in operations(paths) for req in op.get("security", []) for name in req}
    if schemes:
        out["securitySchemes"] = {
            k: v for k, v in components.get("securitySchemes", {}).items() if k in schemes
        }
    return out


def operations(paths: dict[str, Any]) -> list[dict[str, Any]]:
    return [op for item in paths.values() for op in item.values()]


def build(admin: bool) -> dict[str, Any]:
    """The document for the /admin routes, or for every other route, cut from the app's own."""
    full = app.openapi()
    paths = {p: item for p, item in full["paths"].items() if is_admin(p) == admin}
    info = {
        **full["info"],
        "title": f"{app.title} admin" if admin else app.title,
        "version": ADMIN_CONTRACT_VERSION if admin else CONTRACT_VERSION,
    }
    if admin:
        info["description"] = (
            "Operator routes for moderating the catalog. No MinusPod client calls them."
        )
    return {
        **{k: v for k, v in full.items() if k not in ("paths", "components", "info")},
        "info": info,
        "paths": paths,
        "components": reachable(paths, full.get("components", {})),
    }


def dump(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def render() -> str:
    return dump(build(admin=False))


def render_admin() -> str:
    return dump(build(admin=True))


def main() -> int:
    targets = ((CLIENT_TARGET, render()), (ADMIN_TARGET, render_admin()))
    if "--check" in sys.argv:
        stale = [
            t for t, text in targets if not t.exists() or t.read_text(encoding="ascii") != text
        ]
        for target in stale:
            print(f"contract/{target.name} is out of date; run scripts/generate_openapi.py")
        return 1 if stale else 0
    for target, text in targets:
        target.write_text(text, encoding="ascii")
    return 0


if __name__ == "__main__":
    sys.exit(main())
