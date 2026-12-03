"""
Read-side queries for sync, show lookup and ad scopes: a fixed number of indexed statements
per request, no pydantic model per row (see tests/test_read_routes.py for the plans).
"""

import json
from dataclasses import dataclass
from typing import Any

from app.core.database import Database, Row

# The public pattern fields in wire order; the JSON ones are stored as text.
PATTERN_FIELDS = (
    "community_id",
    "text_template",
    "intro_variants",
    "outro_variants",
    "avg_duration",
    "category",
    "sponsor",
    "sponsor_aliases",
    "sponsor_tags",
    "source_language",
    "tier",
    "network_id",
    "ad_platform_id",
    "variant_of",
    "created_at",
    "last_confirmed_at",
    "upvotes",
)
_JSON_FIELDS = frozenset({"intro_variants", "outro_variants", "sponsor_aliases", "sponsor_tags"})
PATTERN_COLUMNS = ", ".join(f"p.{f}" for f in PATTERN_FIELDS)

# The page is built in SQL (json_object, json_group_array), so the Worker joins strings instead of
# building a dict and encoding it per row. D1 supports the SQLite JSON functions.
_PATTERN_JSON = (
    "json_object("
    + ", ".join(
        f"'{f}', json(p.{f})" if f in _JSON_FIELDS else f"'{f}', p.{f}" for f in PATTERN_FIELDS
    )
    + ")"
)
_CHANGE_JSON = (
    "CASE WHEN c.op = 'upsert' THEN json_object('seq', c.seq, 'op', c.op, "
    "'community_id', c.community_id, 'pattern', json(" + _PATTERN_JSON + ")) "
    "ELSE json_object('seq', c.seq, 'op', c.op, 'community_id', c.community_id, "
    "'reason', CASE WHEN p.status = 'hidden' THEN 'other' ELSE COALESCE(p.removal_reason, 'other') END) END"
)


def _page_sql(condition: str) -> str:
    """?1 cursor, ?2 limit plus one, ?3 limit. One row: the page JSON, its size and the settings."""
    return (
        "WITH page AS MATERIALIZED (SELECT c.seq AS seq, "  # noqa: S608 - interpolates fixed constants only, never input
        + _CHANGE_JSON
        + " AS j "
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
# Show-tier rows are never logged; the tier filter is a second guard.
CHANGES_FULL_SQL = _page_sql("c.op = 'upsert' AND p.status = 'active' AND p.tier <> 'show'")
CHANGES_DELTA_SQL = _page_sql("p.tier <> 'show' AND (c.op = 'remove' OR p.status = 'active')")

# Per show, so a flood in one show cannot push another out of the bucket. An honest show holds a
# few dozen patterns (variants merge into one); 200 is 4 days of one submitter's daily limit (50).
SHOWS_MAX_PER_SHOW = 200
# Across the bucket, taken by per-show rank first so every show is thinned evenly, none dropped.
SHOWS_MAX_ROWS = 2000

_SHOWS_OUTER = ", ".join(PATTERN_FIELDS)


def shows_sql(per_show: int, total: int) -> str:
    """Show lookup. Rank: fewest counted strikes, then oldest. Bucket cut: rank, then oldest show."""
    return (
        f"SELECT show_hash, {_SHOWS_OUTER} FROM (SELECT * FROM ("  # noqa: S608 - interpolates fixed constants only, never input
        f"SELECT s.show_hash AS show_hash, {PATTERN_COLUMNS}, ROW_NUMBER() OVER (PARTITION BY s.show_hash "
        "ORDER BY p.counted_strikes, p.created_at, p.community_id) AS rn, "
        "MIN(p.created_at) OVER (PARTITION BY s.show_hash) AS show_age "
        "FROM shows s JOIN patterns p INDEXED BY idx_patterns_show "
        "ON p.show_hash = s.show_hash AND p.status = 'active' "
        "WHERE s.show_hash BETWEEN ? AND ?) "
        f"WHERE rn <= {per_show} ORDER BY rn, show_age, show_hash LIMIT {total}) ORDER BY show_hash, rn"
    )


SHOWS_SQL = shows_sql(SHOWS_MAX_PER_SHOW, SHOWS_MAX_ROWS)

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
    out = {f: json.loads(row[f]) if f in _JSON_FIELDS else row[f] for f in PATTERN_FIELDS}
    # D1 returns a whole-number REAL as an int.
    out["avg_duration"] = None if row["avg_duration"] is None else float(row["avg_duration"])
    return out


def scope_entry(row: Row) -> dict[str, Any]:
    """A published ad scope list entry from its row."""
    return {
        "id": row["id"],
        "name": row["name"],
        "signatures": json.loads(row["signatures"]),
        "added_in": row["added_in"],
        "retired": bool(row["retired"]),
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
    next_seq = row["last"] if row["n"] > limit else int(row["max_seq"])
    more = "true" if row["n"] > limit else "false"
    body = (
        f'{{"changes":{row["changes"]},"next":{next_seq},"has_more":{more},'
        f'"vocabulary_version":{int(row["vocabulary_version"] or 1)},'
        f'"ad_scopes_version":{int(row["ad_scopes_version"] or 1)}}}'
    )
    return ChangesPage(body, floor)


async def get_shows(db: Database, prefix: str) -> dict[str, Any]:
    """One statement: the shows in the bucket with their active patterns, at most SHOWS_MAX_PER_SHOW each and SHOWS_MAX_ROWS in all."""
    low, high = prefix + "0" * 60, prefix + "f" * 60
    shows: dict[str, list[dict[str, Any]]] = {}
    for row in await db.fetch_all(SHOWS_SQL, [low, high]):
        shows.setdefault(row["show_hash"], []).append(pattern_dict(row))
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
            lists[row["kind"]].append(scope_entry(row))
    return {
        "ad_scopes_version": int(meta.get("ad_scopes_version", "1")),
        "published_at": meta.get("ad_scopes_published_at", "1970-01-01T00:00:00Z"),
        "ad_platforms": lists["ad_platform"],
        "networks": lists["network"],
    }
