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

# The page is built in SQL (json_object, json_group_array), so the Worker joins strings instead of
# building a dict and encoding it per row. D1 supports the SQLite JSON functions.
_PATTERN_JSON = (
    "json_object('community_id', p.community_id, 'text_template', p.text_template, "
    "'intro_variants', json(p.intro_variants), 'outro_variants', json(p.outro_variants), "
    "'avg_duration', p.avg_duration, 'category', p.category, 'sponsor', p.sponsor, "
    "'sponsor_aliases', json(p.sponsor_aliases), 'sponsor_tags', json(p.sponsor_tags), "
    "'source_language', p.source_language, 'tier', p.tier, 'network_id', p.network_id, "
    "'ad_platform_id', p.ad_platform_id, 'variant_of', p.variant_of, 'created_at', p.created_at, "
    "'last_confirmed_at', p.last_confirmed_at, 'upvotes', p.upvotes)"
)
_CHANGE_JSON = (
    "CASE WHEN c.op = 'upsert' THEN json_object('seq', c.seq, 'op', c.op, "
    "'community_id', c.community_id, 'pattern', json(" + _PATTERN_JSON + ")) "
    "ELSE json_object('seq', c.seq, 'op', c.op, 'community_id', c.community_id, "
    "'reason', COALESCE(p.removal_reason, 'other')) END"
)


def _page_sql(condition: str) -> str:
    """?1 cursor, ?2 limit plus one, ?3 limit. One row: the page JSON, its size and the settings."""
    return (
        "WITH page AS MATERIALIZED (SELECT c.seq AS seq, "  # noqa: S608 - interpolates fixed constants only, never input
        + _CHANGE_JSON
        + " AS j "  # noqa: S608 - interpolates fixed constants only, never input
        "FROM changes c CROSS JOIN patterns p ON p.community_id = c.community_id "
        "WHERE c.seq > ?1 AND " + condition + " ORDER BY c.seq LIMIT ?2) "
        "SELECT (SELECT json_group_array(json(j)) FROM (SELECT j FROM page ORDER BY seq LIMIT ?3)) AS changes, "
        "(SELECT COUNT(*) FROM page) AS n, "
        "(SELECT seq FROM page ORDER BY seq LIMIT 1 OFFSET MAX(MIN(?3, (SELECT COUNT(*) FROM page)) - 1, 0)) AS last, "
        "(SELECT value FROM settings WHERE key = 'changes_floor') AS floor, "
        "(SELECT value FROM settings WHERE key = 'vocabulary_version') AS vocabulary_version, "
        "(SELECT value FROM settings WHERE key = 'ad_scopes_version') AS ad_scopes_version, "
        "COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'changes'), 0) AS max_seq"
    )


# since = 0 is a full sync: active patterns only, no tombstones.
# open: show-tier rows are never logged; the tier filter is a second guard.
CHANGES_FULL_SQL = _page_sql("c.op = 'upsert' AND p.status = 'active' AND p.tier <> 'show'")
CHANGES_DELTA_SQL = _page_sql("p.tier <> 'show' AND (c.op = 'remove' OR p.status = 'active')")

SHOWS_SQL = (
    f"SELECT s.show_hash, {PATTERN_COLUMNS} "  # noqa: S608 - interpolates fixed constants only, never input
    "FROM shows s JOIN patterns p INDEXED BY idx_patterns_show "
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
    body: str | None  # the response JSON; None when the cursor is stale or ahead
    floor: int
    ahead: bool = False  # the cursor is past the log's head: true only until the log grows


async def get_changes(db: Database, since: int, limit: int) -> ChangesPage:
    """One statement: the page as JSON text. body is None for a cursor below the floor or ahead of the log."""
    sql = CHANGES_FULL_SQL if since == 0 else CHANGES_DELTA_SQL
    row = (await db.fetch_all(sql, [since, limit + 1, limit]))[0]
    floor = int(row["floor"] or 0)
    if since > int(row["max_seq"]):
        return ChangesPage(None, floor, ahead=True)
    if 0 < since < floor:
        return ChangesPage(None, floor)
    next_seq = row["last"] if row["last"] is not None else since
    more = "true" if row["n"] > limit else "false"
    body = (
        f'{{"changes":{row["changes"]},"next":{next_seq},"has_more":{more},'
        f'"vocabulary_version":{int(row["vocabulary_version"] or 1)},'
        f'"ad_scopes_version":{int(row["ad_scopes_version"] or 1)}}}'
    )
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
