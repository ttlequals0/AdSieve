"""
One seeding registry for the contract fixtures, shared by pytest and scripts/replay_fixtures.py.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.services import rate_limits
from tests import seed_helpers as seed
from tests.test_admin_fixtures import seed_state as seed_admin
from tests.test_write_fixtures import seed_state as seed_write
from tests.write_helpers import INSTANCE_A, IP_A, WINDOW, IdSource, iph, pub


@dataclass
class SeedCtx:
    """What a seeder gets: the database, the fixture entry, both fixture files and, for writes, the client."""

    db: SqliteDatabase
    entry: dict[str, Any]
    request: dict[str, Any]
    expected: dict[str, Any]
    client: AsyncClient | None = None
    ids: IdSource | None = None

    @property
    def body(self) -> dict[str, Any]:
        body: dict[str, Any] = self.expected["body"]
        return body


Seeder = Callable[[SeedCtx], Awaitable[None]]


async def seed_changes(db: SqliteDatabase, body: dict[str, Any]) -> None:
    await seed.set_setting(db, "ad_scopes_version", str(body["ad_scopes_version"]))
    template = seed.load("get_changes/200_full_page.response.json")["body"]["changes"][0]["pattern"]
    patterns = [c["pattern"] for c in body["changes"] if c["op"] == "upsert"]
    for i, p in enumerate(patterns):
        if p["network_id"]:
            entry = {
                "id": p["network_id"],
                "name": "Example Network",
                "signatures": [],
                "added_in": 1,
                "retired": False,
            }
            await seed.put_scope(db, "network", entry, i)
    for change in body["changes"]:
        if change["op"] == "upsert":
            await seed.put_pattern(db, change["pattern"])
        else:
            gone = {**template, "community_id": change["community_id"], "text_template": ""}
            await seed.put_pattern(db, gone, status="removed", removal_reason=change["reason"])
        await seed.put_change(db, change["seq"], change["op"], change["community_id"])
    if body["has_more"]:
        extra = seed.build_pattern(0, community_id="ffffffff-0000-4000-8000-000000000001")
        await seed.put_pattern(db, extra)
        await seed.put_change(db, body["next"] + 1, "upsert", extra["community_id"])


async def seed_sponsors(db: SqliteDatabase, body: dict[str, Any]) -> None:
    for i, sponsor in enumerate(body["sponsors"]):
        for n in range(sponsor["patterns"]):
            pattern = seed.build_pattern(
                0,
                community_id=f"{i:08x}-0000-4000-8000-{n:012x}",
                sponsor=sponsor["name"],
                sponsor_aliases=sponsor["aliases"],
            )
            await seed.put_pattern(db, pattern)


async def seed_stats(db: SqliteDatabase) -> None:
    """Five visible patterns across tiers and categories, and rows the totals must leave out."""
    show = seed.sha("show")
    await seed.put_show(db, show)
    await seed.put_scope(
        db,
        "network",
        {"id": "example_network", "name": "N", "signatures": [], "added_in": 1, "retired": False},
        0,
    )
    a, b = seed.sha("submitter-a"), seed.sha("submitter-b")
    # Contributors: A and B (feed), E (show tier only); the seed, C (removed) and D (hidden) are out.
    rows = [  # sponsor, category, tier, created, status, submitter
        ("Acme", "sponsor", "all", "2026-11-30T09:00:00Z", "active", a),
        ("Acme", "sponsor", "all", "2026-11-29T09:00:00Z", "active", a),
        ("Example Co", None, "network", "2026-11-29T10:00:00Z", "active", b),
        ("Our Show", "self_promo", "all", "2026-11-20T10:00:00Z", "active", seed.SEED_SUBMITTER),
        ("Our Show", "sponsor", "all", "2026-11-01T10:00:00Z", "active", seed.SEED_SUBMITTER),
        ("Gone Co", "sponsor", "all", "2026-11-30T10:00:00Z", "removed", seed.sha("submitter-c")),
        ("Held Co", "sponsor", "all", "2026-11-30T10:00:00Z", "hidden", seed.sha("submitter-d")),
        ("Show Co", "sponsor", "show", "2026-11-30T10:00:00Z", "active", seed.sha("submitter-e")),
    ]
    for n, (sponsor, category, tier, created, status, submitter) in enumerate(rows, start=1):
        pattern = seed.build_pattern(
            n,
            sponsor=sponsor,
            category=category,
            tier=tier,
            network_id="example_network" if tier == "network" else None,
            created_at=created,
        )
        await seed.put_pattern(
            db,
            pattern,
            status=status,
            removal_reason="strikes" if status == "removed" else None,
            show_hash=show if tier == "show" else None,
            submitter=submitter,
        )
        if tier != "show":
            await seed.put_change(
                db, n, "remove" if status == "removed" else "upsert", pattern["community_id"]
            )
    # A vote-only participant, who is not a contributor but is an active user.
    await seed.put_vote(db, seed.build_pattern(1)["community_id"], seed.sha("submitter-f"))


async def seed_ad_scopes(db: SqliteDatabase, body: dict[str, Any]) -> None:
    await seed.set_setting(db, "ad_scopes_version", str(body["ad_scopes_version"]))
    await seed.set_setting(db, "ad_scopes_published_at", body["published_at"])
    await db.execute("DELETE FROM ad_scope_platforms")
    await db.execute("DELETE FROM ad_scope_networks")
    for kind, key in (("ad_platform", "ad_platforms"), ("network", "networks")):
        for i, item in enumerate(body[key]):
            await seed.put_scope(db, kind, item, i)


async def seed_quota(db: SqliteDatabase, body: dict[str, Any]) -> None:
    """The counters the fixture reports as used, under the shared test caller."""
    keys = rate_limits.quota_keys(pub(INSTANCE_A), iph(IP_A))
    for limit in body["limits"]:
        key = next(k for kind, scope, k in keys if (kind, scope) == (limit["kind"], limit["scope"]))
        if limit["used"]:
            await db.execute(
                "INSERT INTO rate_counters (key, window, count) VALUES (?, ?, ?)",
                [key, WINDOW, limit["used"]],
            )


async def _nothing(ctx: SeedCtx) -> None:
    """An operation whose fixtures need no database state."""


async def _write(ctx: SeedCtx) -> None:
    assert ctx.client is not None and ctx.ids is not None
    await seed_write(ctx.client, ctx.db, ctx.ids, ctx.entry, ctx.request)


async def _admin(ctx: SeedCtx) -> None:
    await seed_admin(ctx.db, ctx.entry)


async def _changes(ctx: SeedCtx) -> None:
    if ctx.entry["status"] == 410:
        floor = ctx.body["oldest_seq"]
        await seed.set_setting(ctx.db, "changes_floor", str(floor))
        await ctx.db.execute(
            "INSERT INTO sqlite_sequence (name, seq) VALUES ('changes', ?)", [floor + 10]
        )
    elif ctx.entry["status"] == 200:
        await seed_changes(ctx.db, ctx.body)


async def _ad_scopes(ctx: SeedCtx) -> None:
    if ctx.entry["status"] == 200:
        await seed_ad_scopes(ctx.db, ctx.body)


async def _shows(ctx: SeedCtx) -> None:
    if ctx.entry["status"] == 200:
        for show in ctx.body["shows"]:
            await seed.put_show(ctx.db, show["show_hash"])
            for p in show["patterns"]:
                await seed.put_pattern(ctx.db, p, show_hash=show["show_hash"])


async def _sponsors(ctx: SeedCtx) -> None:
    if ctx.entry["status"] == 200:
        await seed_sponsors(ctx.db, ctx.body)


async def _stats(ctx: SeedCtx) -> None:
    if ctx.entry["status"] == 200:
        await seed_stats(ctx.db)


async def _quota(ctx: SeedCtx) -> None:
    if ctx.entry["status"] == 200:
        await seed_quota(ctx.db, ctx.body)


ADMIN_OPERATIONS = (
    "admin_ad_scope_action",
    "admin_archive_show",
    "admin_correct_pattern",
    "admin_get_ad_scopes",
    "admin_get_submitter",
    "admin_link_pattern",
    "admin_list_patterns",
    "admin_list_submitters",
    "admin_lock_pattern",
    "admin_remove_pattern",
    "admin_restore_pattern",
    "admin_shadowban_ip_hash",
    "admin_shadowban_submitter",
    "admin_unlock_pattern",
)

SEEDERS: dict[str, Seeder] = {
    "get_health": _nothing,
    "get_health_ready": _nothing,
    "get_changes": _changes,
    "get_ad_scopes": _ad_scopes,
    "get_shows": _shows,
    "get_sponsors": _sponsors,
    "get_stats": _stats,
    "get_quota": _quota,
    "submit_pattern": _write,
    "vote_pattern": _write,
    **dict.fromkeys(ADMIN_OPERATIONS, _admin),
}


async def seed_fixture(ctx: SeedCtx) -> None:
    """Put the database in the state the fixture assumes; an unregistered operation is an error."""
    operation = ctx.entry["operation_id"]
    if operation not in SEEDERS:
        raise LookupError(f"no seeder registered for {operation}; add it to tests/seeders.py")
    await SEEDERS[operation](ctx)
