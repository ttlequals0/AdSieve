"""
Admin actions on the network and ad platform lists. See docs/design.md, "Decision: ad scopes".

IDs are append-only: add, approve and retire never rename or delete. A version
bump and its entry change go in one batch; a lost race can bump once too often,
which only costs clients one extra fetch.
"""

import json
from typing import Any

from app.api.errors import invalid_state, not_found
from app.core.database import Database, IntegrityViolation, Row
from app.models.admin import AdScopeActionRequest, ScopeAction, ScopeKind, ScopeState

TABLES = {ScopeKind.network: "ad_scope_networks", ScopeKind.ad_platform: "ad_scope_platforms"}
VERSION_SQL = "SELECT value FROM settings WHERE key = 'ad_scopes_version'"
BUMP_SQL = (
    "UPDATE settings SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT), updated_at = ?1 "
    "WHERE key = 'ad_scopes_version'"
)
PUBLISHED_AT_SQL = (
    "INSERT INTO settings (key, value, updated_at) VALUES ('ad_scopes_published_at', ?1, ?1) "
    "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at"
)
NEXT_VERSION = "(SELECT CAST(value AS INTEGER) + 1 FROM settings WHERE key = 'ad_scopes_version')"


def _entry(row: Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "signatures": json.loads(row["signatures"]),
        "added_in": row["added_in"],
        "retired": bool(row["retired"]),
    }


async def _version(db: Database) -> int:
    row = await db.fetch_one(VERSION_SQL)
    return int(row["value"]) if row else 1


async def list_scopes(db: Database) -> dict[str, Any]:
    out: dict[str, Any] = {"ad_scopes_version": await _version(db)}
    candidates: list[dict[str, Any]] = []
    for kind, table, key in (
        (ScopeKind.ad_platform, TABLES[ScopeKind.ad_platform], "ad_platforms"),
        (ScopeKind.network, TABLES[ScopeKind.network], "networks"),
    ):
        rows = await db.fetch_all(
            f"SELECT * FROM {table} ORDER BY position, id"  # noqa: S608 - interpolates fixed constants only, never input
        )  # noqa: S608 - interpolates fixed constants only, never input
        out[key] = [_entry(r) for r in rows if r["status"] == "published"]
        candidates += [
            {
                "kind": kind.value,
                "id": r["id"],
                "name": r["name"],
                "signatures": json.loads(r["signatures"]),
                "active_show_count": r["active_show_count"],
            }
            for r in rows
            if r["status"] == "candidate"
        ]
    out["candidates"] = candidates
    return out


async def apply_action(db: Database, request: AdScopeActionRequest, now: str) -> dict[str, Any]:
    table = TABLES[request.kind]
    row = await db.fetch_one(
        f"SELECT * FROM {table} WHERE id = ?1",  # noqa: S608 - interpolates fixed constants only, never input
        [request.id],  # noqa: S608 - interpolates fixed constants only, never input
    )  # noqa: S608 - interpolates fixed constants only, never input
    bump = [(BUMP_SQL, [now]), (PUBLISHED_AT_SQL, [now])]
    if request.action == ScopeAction.add:
        if row is not None:
            raise invalid_state("That ID already exists. IDs are permanent.")
        publish_now = request.kind == ScopeKind.ad_platform
        position = await db.fetch_one(
            f"SELECT COALESCE(MAX(position) + 1, 0) AS next FROM {table}"  # noqa: S608 - interpolates fixed constants only, never input
        )  # noqa: S608 - interpolates fixed constants only, never input
        insert = (
            f"INSERT INTO {table} (id, name, signatures, position, added_in, retired, status, "  # noqa: S608 - interpolates fixed constants only, never input
            f"active_show_count) VALUES (?1, ?2, ?3, ?4, {NEXT_VERSION}, 0, ?5, ?6)",
            [
                request.id,
                request.name,
                json.dumps(request.signatures),
                position["next"] if position else 0,
                "published" if publish_now else "candidate",
                request.active_show_count or 0,
            ],
        )
        try:
            await db.batch([insert, *bump] if publish_now else [insert])
        except IntegrityViolation:
            raise invalid_state("That ID already exists. IDs are permanent.") from None
        state = ScopeState.published if publish_now else ScopeState.candidate
    else:
        if row is None:
            raise not_found("entry")
        if request.action == ScopeAction.approve:
            if row["status"] != "candidate":
                raise invalid_state("Only a candidate can be approved.")
            change = (
                f"UPDATE {table} SET status = 'published', added_in = {NEXT_VERSION} "  # noqa: S608 - interpolates fixed constants only, never input
                "WHERE id = ?1 AND status = 'candidate'",
                [request.id],
            )
            state = ScopeState.published
        else:
            if row["status"] != "published" or row["retired"]:
                raise invalid_state("Only a published, active entry can be retired.")
            change = (
                f"UPDATE {table} SET retired = 1 WHERE id = ?1 AND retired = 0",  # noqa: S608 - interpolates fixed constants only, never input
                [request.id],
            )  # noqa: S608 - interpolates fixed constants only, never input
            state = ScopeState.retired
        await db.batch([change, *bump])
    return {
        "ad_scopes_version": await _version(db),
        "kind": request.kind.value,
        "id": request.id,
        "state": state.value,
    }
