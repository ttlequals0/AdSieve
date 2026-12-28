"""
Read-side queries for sync, show lookup and ad scopes: a fixed number of indexed statements
per request, no pydantic model per row (see tests/test_read_routes.py for the plans).
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.core.database import Database, Row
from app.models.common import Category, Tier
from app.services import gates
from app.utils.clock import iso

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
    "source_language",
    "tier",
    "network_id",
    "ad_platform_id",
    "variant_of",
    "created_at",
    "last_confirmed_at",
    "upvotes",
)
_JSON_FIELDS = frozenset({"intro_variants", "outro_variants", "sponsor_aliases"})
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
        "(SELECT value FROM settings WHERE key = 'ad_scopes_version') AS ad_scopes_version, "
        "COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'changes'), 0) AS max_seq"
    )


# Active: not removed, hidden or taken down; a shadowbanned writer's rows are stored hidden.
ACTIVE_SQL = "p.status = 'active'"
# A row of an instance that took part: any status but hidden, which is a banned write.
ACCEPTED_PATTERN_SQL = "p.status <> 'hidden'"
ACCEPTED_VOTE_SQL = "v.hidden = 0"
# Not the reserved seed submitter, for a query over `submitters s`.
NOT_SEED_SQL = "s.role IS NOT 'seed'"
# What a client can see in the feed: active and not show-tier, which is never logged.
VISIBLE_SQL = f"{ACTIVE_SQL} AND p.tier <> 'show'"
# A real sponsor row: a cross or self promo names a show or network.
SPONSOR_ROW_SQL = (
    "(p.category IS NULL OR p.category = 'sponsor') AND p.sponsor_key <> '' "
    "AND TRIM(COALESCE(p.sponsor, '')) <> ''"
)

# since = 0 is a full sync: active patterns only, no tombstones.
CHANGES_FULL_SQL = _page_sql(f"c.op = 'upsert' AND {VISIBLE_SQL}")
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


# Hard bounds on one sponsor answer.
SPONSORS_MAX = 2000
SPONSOR_ALIASES_MAX = 20
# Row cap per request; a sponsor whose rows are cut is left out.
SPONSORS_MAX_ROWS = 20000

# Flat read of visible sponsor rows in key order, from idx_patterns_sponsor_list.
SPONSORS_SQL = (
    "SELECT p.sponsor_key, p.sponsor, p.sponsor_aliases, p.created_at "  # noqa: S608 - interpolates fixed constants only, never input
    f"FROM patterns p INDEXED BY idx_patterns_sponsor_list WHERE {VISIBLE_SQL} AND {SPONSOR_ROW_SQL} "
    "ORDER BY p.sponsor_key LIMIT ?1"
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


def _text_aliases(raw: str) -> list[str]:
    """The string items of a stored alias list; anything else adds none."""
    if raw == "[]":
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        return []
    return [a for a in items if isinstance(a, str)] if isinstance(items, list) else []


async def get_sponsors(db: Database) -> dict[str, Any]:
    """One statement: each sponsor with a visible pattern, sorted case-insensitively, up to SPONSORS_MAX."""
    counts: dict[str, dict[str, tuple[int, str]]] = {}
    aliases: dict[str, set[str]] = {}
    rows = await db.fetch_all(SPONSORS_SQL, [SPONSORS_MAX_ROWS])
    cut_key = rows[-1]["sponsor_key"] if len(rows) == SPONSORS_MAX_ROWS else None
    for row in rows:
        key = row["sponsor_key"]
        if key == cut_key:
            break
        if key not in counts:
            if len(counts) == SPONSORS_MAX:
                break
            counts[key], aliases[key] = {}, set()
        n, first = counts[key].get(row["sponsor"], (0, row["created_at"]))
        counts[key][row["sponsor"]] = (n + 1, min(first, row["created_at"]))
        aliases[key].update(_text_aliases(row["sponsor_aliases"]))
    sponsors: list[dict[str, Any]] = []
    for key, by_spelling in counts.items():
        found = [(n, first, v) for v, (n, first) in by_spelling.items()]
        # Most patterns first, then the earliest, then the text, so the pick never depends on row order.
        name = min(found, key=lambda s: (-s[0], s[1], s[2]))[2]
        listed = next((seed for _, _, v in found if (seed := gates.seed_spelling(v))), None)
        sponsors.append(
            {
                "name": listed or name,
                "aliases": sorted(aliases[key])[:SPONSOR_ALIASES_MAX],
                "patterns": sum(s[0] for s in found),
                "seed": listed is not None,
            }
        )
    folded = {s["name"]: s["name"].lower() for s in sponsors}
    sponsors.sort(key=lambda s: (folded[s["name"]], s["name"]))
    return {"sponsors": sponsors}


STATS_DAYS = 7
_FEED_TIERS = [t for t in Tier if t != Tier.show]
_FEED = "p.tier <> 'show'"

# ?1 to ?7 the seven UTC dates. One pass over the active patterns; each figure picks its rows in its aggregate.
# The feed figures skip show-tier rows; shows and contributors cover every tier.
# The seed id is read once, as an uncorrelated scalar subquery.
_STATS_COLUMNS = [
    f"COALESCE(SUM({_FEED}), 0) AS total",
    *(f"COALESCE(SUM(p.tier = '{t}'), 0) AS tier_{t}" for t in _FEED_TIERS),
    *(
        f"COALESCE(SUM({_FEED} AND COALESCE(p.category, 'sponsor') = '{c}'), 0) AS category_{c}"
        for c in Category
    ),
    f"COUNT(DISTINCT CASE WHEN {_FEED} AND {SPONSOR_ROW_SQL} THEN p.sponsor_key END) AS sponsors",
    "COUNT(DISTINCT CASE WHEN p.tier = 'show' THEN p.show_hash END) AS shows",
    "COUNT(DISTINCT CASE WHEN p.submitter_id <> COALESCE("
    "(SELECT public_id FROM submitters WHERE role = 'seed'), '') THEN p.submitter_id END) AS contributors",
    *(
        f"COALESCE(SUM({_FEED} AND SUBSTR(p.created_at, 1, 10) = ?{n}), 0) AS day_{n}"
        for n in range(1, STATS_DAYS + 1)
    ),
]
STATS_SQL = f"SELECT {', '.join(_STATS_COLUMNS)} FROM patterns p WHERE {ACTIVE_SQL}"  # noqa: S608 - interpolates fixed constants only, never input
# The active users (one index probe per submitter) and the change log head; no pass over patterns.
STATS_HEAD_SQL = (
    f"SELECT (SELECT COUNT(*) FROM submitters s WHERE {NOT_SEED_SQL} AND ("  # noqa: S608 - interpolates fixed constants only, never input
    f"EXISTS (SELECT 1 FROM patterns p WHERE p.submitter_id = s.public_id AND {ACCEPTED_PATTERN_SQL}) "
    f"OR EXISTS (SELECT 1 FROM votes v WHERE v.submitter_id = s.public_id AND {ACCEPTED_VOTE_SQL}))) AS active_users, "
    "COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'changes'), 0) AS head, "
    "(SELECT changed_at FROM changes ORDER BY seq DESC LIMIT 1) AS head_at"
)


async def get_stats(
    db: Database, now: datetime, version: str, contract_version: str
) -> dict[str, Any]:
    """Network totals, from two statements."""
    days = [iso(now - timedelta(days=n))[:10] for n in range(STATS_DAYS - 1, -1, -1)]
    totals = (await db.fetch_all(STATS_SQL, days))[0]
    head = (await db.fetch_all(STATS_HEAD_SQL))[0]
    return {
        "patterns": int(totals["total"]),
        "by_tier": {t.value: int(totals[f"tier_{t}"]) for t in _FEED_TIERS},
        "by_category": {c.value: int(totals[f"category_{c}"]) for c in Category},
        "sponsors": int(totals["sponsors"]),
        "shows": int(totals["shows"]),
        "contributors": int(totals["contributors"]),
        "active_users": int(head["active_users"]),
        "added_per_day": [
            {"date": day, "patterns": int(totals[f"day_{n}"])} for n, day in enumerate(days, 1)
        ],
        "latest_change": {"seq": int(head["head"]), "at": head["head_at"]},
        "version": version,
        "contract_version": contract_version,
    }
