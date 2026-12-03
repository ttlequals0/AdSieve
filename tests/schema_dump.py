"""
A structural dump of a database's schema, for comparing two migration routes and pinning the result.
"""

import re
from typing import Any

from app.core.database import Database

EPOCH = "1970-01-01T00:00:00Z"


def collapse(sql: str | None) -> str | None:
    return re.sub(r"\s+", " ", sql).strip() if sql else None


async def dump_schema(db: Database) -> dict[str, Any]:
    out: dict[str, Any] = {"tables": {}, "indexes": {}, "settings": {}}
    objects = await db.fetch_all(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' AND name <> 'schema_migrations' ORDER BY name"
    )
    for obj in objects:
        name = obj["name"]
        if obj["type"] == "table":
            info = await db.fetch_all(f"PRAGMA table_info({name})")
            out["tables"][name] = [
                [c["name"], c["type"], c["notnull"], c["dflt_value"], c["pk"]] for c in info
            ]
        elif obj["type"] == "index":
            columns = await db.fetch_all(f"PRAGMA index_info({name})")
            listed = await db.fetch_all(f"PRAGMA index_list({obj['tbl_name']})")
            flags = next(i for i in listed if i["name"] == name)
            out["indexes"][name] = {
                "table": obj["tbl_name"],
                "unique": flags["unique"],
                "partial": flags["partial"],
                "columns": [c["name"] for c in columns],
                "sql": collapse(obj["sql"]),
            }
    for row in await db.fetch_all("SELECT key, value FROM settings ORDER BY key"):
        out["settings"][row["key"]] = row["value"]
    # Migration 0007 stamps the apply time, so the snapshot pins only that it is not the epoch.
    if out["settings"].get("ad_scopes_published_at", EPOCH) != EPOCH:
        out["settings"]["ad_scopes_published_at"] = "<migration time>"
    return out
