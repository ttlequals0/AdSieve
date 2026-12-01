"""
Read-side queries for sync, show lookup and ad scopes.

Each function runs a fixed number of statements and returns plain dicts shaped
like the contract models, so a request does not build a pydantic model per row.
All statements use bound parameters and an index; see tests/test_read_routes.py
for the query plans.
"""

import json
from dataclasses import dataclass
from typing import Any

from app.core.database import Database, Row

PATTERN_COLUMNS = (
    "p.community_id, p.text_template, p.intro_variants, p.outro_variants, p.avg_duration, "
    "p.category, p.sponsor, p.sponsor_aliases, p.sponsor_tags, p.source_language, p.tier, "
    "p.network_id, p.ad_platform_id, p.variant_of, p.created_at, p.last_confirmed_at, p.upvotes"
)

SETTINGS_SQL = (
    "SELECT key, value FROM settings WHERE key IN "
    "('changes_floor', 'vocabulary_version', 'ad_scopes_version')"
)

# since = 0 is a full sync: active patterns only, no tombstones.
# open: show-tier rows are never logged; the tier filter is a second guard.
CHANGES_FULL_SQL = (
    f"SELECT c.seq, c.op, p.removal_reason, {PATTERN_COLUMNS} "
    "FROM changes c CROSS JOIN patterns p ON p.community_id = c.community_id "
    "WHERE c.seq > ? AND c.op = 'upsert' AND p.status = 'active' AND p.tier <> 'show' "
    "ORDER BY c.seq LIMIT ?"
)
CHANGES_DELTA_SQL = (
    f"SELECT c.seq, c.op, p.removal_reason, {PATTERN_COLUMNS} "
    "FROM changes c CROSS JOIN patterns p ON p.community_id = c.community_id "
    "WHERE c.seq > ? AND p.tier <> 'show' AND (c.op = 'remove' OR p.status = 'active') "
    "ORDER BY c.seq LIMIT ?"
)

SHOWS_SQL = (
    f"SELECT s.show_hash, {PATTERN_COLUMNS} "
    "FROM shows s LEFT JOIN patterns p INDEXED BY idx_patterns_show "
    "ON p.show_hash = s.show_hash AND p.status = 'active' "
    "WHERE s.show_hash BETWEEN ? AND ? "
    "ORDER BY s.show_hash, p.created_at, p.community_id"
)

AD_SCOPES_SQL = (
    "SELECT 'meta' AS kind, key AS id, value AS name, '[]' AS signatures, 0 AS added_in, 0 AS retired, 0 AS position "
    "FROM settings WHERE key IN ('ad_scopes_version', 'ad_scopes_published_at') "
    "UNION ALL "
    "SELECT 'ad_platform', id, name, signatures, added_in, retired, position "
    "FROM ad_scope_platforms WHERE status = 'published' "
    "UNION ALL "
    "SELECT 'network', id, name, signatures, added_in, retired, position "
    "FROM ad_scope_networks WHERE status = 'published' "
    "ORDER BY 1, 7, 2"
)

DEFAULT_REMOVAL_REASON = "other"


def pattern_dict(row: Row) -> dict[str, Any]:
    return {
        "community_id": row["community_id"],
        "text_template": row["text_template"],
        "intro_variants": json.loads(row["intro_variants"]),
        "outro_variants": json.loads(row["outro_variants"]),
        # D1 returns a whole-number REAL as an int.
        "avg_duration": None if row["avg_duration"] is None else float(row["avg_duration"]),
        "category": row["category"],
        "sponsor": row["sponsor"],
        "sponsor_aliases": json.loads(row["sponsor_aliases"]),
        "sponsor_tags": json.loads(row["sponsor_tags"]),
        "source_language": row["source_language"],
        "tier": row["tier"],
        "network_id": row["network_id"],
        "ad_platform_id": row["ad_platform_id"],
        "variant_of": row["variant_of"],
        "created_at": row["created_at"],
        "last_confirmed_at": row["last_confirmed_at"],
        "upvotes": row["upvotes"],
    }


@dataclass
class ChangesPage:
    body: dict[str, Any] | None
    floor: int


async def get_changes(db: Database, since: int, limit: int) -> ChangesPage:
    """Two statements: the settings, then one page of the change log. body is None for a stale cursor."""
    settings = {r["key"]: int(r["value"]) for r in await db.fetch_all(SETTINGS_SQL)}
    floor = settings.get("changes_floor", 0)
    if 0 < since < floor:
        return ChangesPage(None, floor)
    sql = CHANGES_FULL_SQL if since == 0 else CHANGES_DELTA_SQL
    rows = await db.fetch_all(sql, [since, limit + 1])
    page = rows[:limit]
    changes: list[dict[str, Any]] = []
    for row in page:
        change: dict[str, Any] = {
            "seq": row["seq"],
            "op": row["op"],
            "community_id": row["community_id"],
        }
        if row["op"] == "upsert":
            change["pattern"] = pattern_dict(row)
        else:
            change["reason"] = row["removal_reason"] or DEFAULT_REMOVAL_REASON
        changes.append(change)
    body = {
        "changes": changes,
        "next": page[-1]["seq"] if page else since,
        "has_more": len(rows) > limit,
        "vocabulary_version": settings.get("vocabulary_version", 1),
        "ad_scopes_version": settings.get("ad_scopes_version", 1),
    }
    return ChangesPage(body, floor)


async def get_shows(db: Database, prefix: str) -> dict[str, Any]:
    """One statement: every show in the bucket with its active patterns."""
    low, high = prefix + "0" * 60, prefix + "f" * 60
    shows: dict[str, list[dict[str, Any]]] = {}
    for row in await db.fetch_all(SHOWS_SQL, [low, high]):
        patterns = shows.setdefault(row["show_hash"], [])
        if row["community_id"] is not None:
            patterns.append(pattern_dict(row))
    return {
        "prefix": prefix,
        "shows": [{"show_hash": h, "patterns": p} for h, p in shows.items()],
    }


async def get_ad_scopes(db: Database) -> dict[str, Any]:
    """One statement: version, publish time and both published lists."""
    meta: dict[str, str] = {}
    lists: dict[str, list[dict[str, Any]]] = {"ad_platform": [], "network": []}
    for row in await db.fetch_all(AD_SCOPES_SQL):
        if row["kind"] == "meta":
            meta[row["id"]] = row["name"]
        else:
            lists[row["kind"]].append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "signatures": json.loads(row["signatures"]),
                    "added_in": row["added_in"],
                    "retired": bool(row["retired"]),
                }
            )
    return {
        "ad_scopes_version": int(meta.get("ad_scopes_version", "1")),
        "published_at": meta.get("ad_scopes_published_at", "1970-01-01T00:00:00Z"),
        "ad_platforms": lists["ad_platform"],
        "networks": lists["network"],
    }
