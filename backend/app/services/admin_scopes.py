"""
Admin actions on the network and ad platform lists. IDs are append-only; a version bump and
its entry change share one batch, and a lost race at worst costs clients one extra fetch.
"""

import json
from typing import Any

from app.api.errors import invalid_state, not_found
from app.core.database import Database, IntegrityViolation, Result
from app.models.admin import AdScopeActionRequest, ScopeAction, ScopeKind, ScopeState
from app.services import catalog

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


def _version(result: Result) -> int:
    return int(result.rows[0]["value"]) if result.rows else 1


async def list_scopes(db: Database) -> dict[str, Any]:
    kinds = (
        (ScopeKind.ad_platform, "ad_platforms"),
        (ScopeKind.network, "networks"),
    )
    results = await db.batch(
        [
            (VERSION_SQL, []),
            *[
                (
                    f"SELECT * FROM {TABLES[kind]} ORDER BY position, id",  # noqa: S608 - interpolates fixed constants only, never input
                    [],
                )
                for kind, _ in kinds
            ],
        ]
    )
    out: dict[str, Any] = {"ad_scopes_version": _version(results[0])}
    candidates: list[dict[str, Any]] = []
    for (kind, key), result in zip(kinds, results[1:], strict=True):
        out[key] = [catalog.scope_entry(r) for r in result.rows if r["status"] == "published"]
        candidates += [
            {
                "kind": kind.value,
                "id": r["id"],
                "name": r["name"],
                "signatures": json.loads(r["signatures"]),
                "active_show_count": r["active_show_count"],
            }
            for r in result.rows
            if r["status"] == "candidate"
        ]
    out["candidates"] = candidates
    return out


async def apply_action(db: Database, request: AdScopeActionRequest, now: str) -> dict[str, Any]:
    table = TABLES[request.kind]
    bump = [(BUMP_SQL, [now]), (PUBLISHED_AT_SQL, [now])]
    if request.action == ScopeAction.add:
        publish_now = request.kind == ScopeKind.ad_platform
        insert = (
            f"INSERT INTO {table} (id, name, signatures, position, added_in, retired, status, "  # noqa: S608 - interpolates fixed constants only, never input
            f"active_show_count) VALUES (?1, ?2, ?3, (SELECT COALESCE(MAX(position) + 1, 0) FROM {table}), "
            f"{NEXT_VERSION}, 0, ?4, ?5)",
            [
                request.id,
                request.name,
                json.dumps(request.signatures),
                "published" if publish_now else "candidate",
                request.active_show_count or 0,
            ],
        )
        try:
            results = await db.batch([insert, *(bump if publish_now else []), (VERSION_SQL, [])])
        except IntegrityViolation:
            raise invalid_state("That ID already exists. IDs are permanent.") from None
        state = ScopeState.published if publish_now else ScopeState.candidate
    else:
        row = await db.fetch_one(
            f"SELECT * FROM {table} WHERE id = ?1",  # noqa: S608 - interpolates fixed constants only, never input
            [request.id],
        )
        if row is None:
            raise not_found("entry")
        if request.action == ScopeAction.refresh:
            retired = row["retired"] if request.retired is None else int(request.retired)
            if row["status"] == "candidate" and request.retired is not None:
                raise invalid_state(
                    "A candidate must be approved before it can be retired or reactivated."
                )
            name = request.name if request.name is not None else row["name"]
            signatures = (
                json.dumps(request.signatures)
                if request.signatures is not None
                else row["signatures"]
            )
            change = (
                f"UPDATE {table} SET active_show_count = ?2, name = ?3, signatures = ?4, retired = ?5 WHERE id = ?1",  # noqa: S608 - table is selected from a fixed mapping
                [request.id, request.active_show_count, name, signatures, retired],
            )
            changed = (name, json.loads(signatures), retired) != (
                row["name"],
                json.loads(row["signatures"]),
                row["retired"],
            )
            if row["status"] != "published" or not changed:
                bump = []
            state = (
                ScopeState.candidate
                if row["status"] == "candidate"
                else (ScopeState.retired if retired else ScopeState.published)
            )
        elif request.action == ScopeAction.approve:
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
            )
            state = ScopeState.retired
        results = await db.batch([change, *bump, (VERSION_SQL, [])])
    return {
        "ad_scopes_version": _version(results[-1]),
        "kind": request.kind.value,
        "id": request.id,
        "state": state.value,
    }
