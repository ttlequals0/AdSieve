"""
One counted strike per network, upvotes per network, the 24-hour confirmation refresh, and
restore locking: the rules that hold after any sequence of votes and moderation.
"""

import random
from datetime import timedelta
from typing import Any

from httpx import AsyncClient

from app.api.deps import get_now
from app.core.database import SqliteDatabase
from app.main import app
from tests.test_admin_routes import admin, ban
from tests.test_admin_routes import publish as admin_publish
from tests.test_vote_route import D, E, F, pattern, publish, vote
from tests.write_helpers import INSTANCE_A, INSTANCE_B, IP_A, IP_B, IP_C, NOW, iph, pub

X = "198.18.0.9"
THRESHOLD = 3


async def test_ip_unban_counts_one_strike_per_network(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    for instance in ("1" * 64, "2" * 64, "3" * 64):
        assert (await vote(migrated_client, cid, "down", (instance, X))).status_code == 200
    assert (await pattern(migrated_db, cid))["counted_strikes"] == 1
    path = f"/admin/ip-hashes/{iph(X)}/shadowban"
    await admin(migrated_client, "POST", path, {"banned": True})
    assert (await pattern(migrated_db, cid))["counted_strikes"] == 0
    await admin(migrated_client, "POST", path, {"banned": False})
    row = await pattern(migrated_db, cid)
    assert (row["counted_strikes"], row["status"]) == (1, "active")
    counted = await migrated_db.fetch_all("SELECT submitter_id FROM votes WHERE counted = 1")
    assert counted == [{"submitter_id": min(pub(i * 64) for i in "123")}]


async def test_a_second_voter_on_a_network_takes_over_when_the_first_undoes(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "down", ("1" * 64, X))
    await vote(migrated_client, cid, "down", ("2" * 64, X))
    first = min(pub("1" * 64), pub("2" * 64))
    mine = "1" * 64 if pub("1" * 64) == first else "2" * 64
    await vote(migrated_client, cid, "undo", (mine, X))
    assert (await pattern(migrated_db, cid))["counted_strikes"] == 1


async def test_upvotes_count_networks_not_rows(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    for i in range(30):
        await vote(migrated_client, cid, "up", (f"{i + 1:064x}", X))
    assert (await pattern(migrated_db, cid))["upvotes"] == 1
    await vote(migrated_client, cid, "up", (INSTANCE_A, IP_A))
    assert (await pattern(migrated_db, cid))["upvotes"] == 2


async def test_a_submission_duplicate_counts_as_one_confirmation_per_network(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    from tests.test_submit_route import body, post

    cid = await publish(migrated_client)
    for i in range(5):
        again = await post(migrated_client, body(), f"{i + 1:064x}", X)
        assert again.json()["result"] == "duplicate"
    assert (await pattern(migrated_db, cid))["upvotes"] == 1


async def set_clock(moment: Any) -> None:
    app.dependency_overrides[get_now] = lambda: moment


async def test_an_upvote_refreshes_the_published_confirmation_only_after_24_hours(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    published = (await pattern(migrated_db, cid))["last_confirmed_at"]
    log = "SELECT seq FROM changes WHERE community_id = ?"
    seq = (await migrated_db.fetch_one(log, [cid]))["seq"]  # type: ignore[index]
    await set_clock(NOW + timedelta(hours=23, minutes=59))
    await vote(migrated_client, cid, "up", (INSTANCE_A, IP_A))
    row = await pattern(migrated_db, cid)
    assert (row["upvotes"], row["last_confirmed_at"]) == (1, published)
    assert (await migrated_db.fetch_one(log, [cid]))["seq"] == seq  # type: ignore[index]
    later = NOW + timedelta(hours=24, minutes=1)
    await set_clock(later)
    await vote(migrated_client, cid, "up", D)
    row = await pattern(migrated_db, cid)
    assert row["last_confirmed_at"] == later.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert (await migrated_db.fetch_one(log, [cid]))["seq"] > seq  # type: ignore[index,operator]
    refreshed = (await migrated_db.fetch_one(log, [cid]))["seq"]  # type: ignore[index]
    await set_clock(later + timedelta(hours=1))
    await vote(migrated_client, cid, "up", E)
    assert (await migrated_db.fetch_one(log, [cid]))["seq"] == refreshed  # type: ignore[index]


async def test_a_banned_upvote_never_refreshes_the_confirmation(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    await vote(migrated_client, cid, "up", (INSTANCE_A, IP_A))
    await ban(migrated_client, INSTANCE_A)
    published = (await pattern(migrated_db, cid))["last_confirmed_at"]
    await set_clock(NOW + timedelta(days=3))
    await vote(migrated_client, cid, "up", (INSTANCE_A, IP_A))
    assert (await pattern(migrated_db, cid))["last_confirmed_at"] == published


async def test_restore_locks_the_pattern_and_the_same_voters_cannot_remove_it_again(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = await publish(migrated_client)
    voters = [(INSTANCE_A, IP_A), D, E]
    for who in voters:
        await vote(migrated_client, cid, "down", who)
    assert (await pattern(migrated_db, cid))["status"] == "removed"
    restored = await admin(migrated_client, "POST", f"/admin/patterns/{cid}/restore")
    assert restored.json()["pattern"]["locked"] is True
    for who in [*voters, F]:
        await vote(migrated_client, cid, "down", who)
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["counted_strikes"], row["locked"]) == ("active", 0, 1)
    await admin(migrated_client, "DELETE", f"/admin/patterns/{cid}/lock")
    await vote(migrated_client, cid, "up", (INSTANCE_A, IP_A))
    row = await pattern(migrated_db, cid)
    assert (row["status"], row["counted_strikes"]) == ("active", 0)


# The property test: seeded random operations, the invariants checked after each.

OWNER = (INSTANCE_B, IP_B)
VOTERS = [
    (f"{i:064x}", ip)
    for i, ip in enumerate(
        ["198.51.100.1", "198.51.100.1", IP_B, IP_B, IP_C, X, X, "198.51.100.9"], 1
    )
]
IPS = sorted({ip for _, ip in VOTERS})


async def justified(db: SqliteDatabase, cid: str) -> set[tuple[str, str]] | None:
    """The other-network strikes counted now, or None when too few to make a withdrawal struck."""
    rows = await db.fetch_all(
        "SELECT submitter_id, ip_hash FROM votes WHERE community_id = ? AND counted = 1 AND hidden = 0 "
        "AND ip_hash <> ?",
        [cid, iph(IP_B)],
    )
    mine = {(r["submitter_id"], r["ip_hash"]) for r in rows}
    return mine if len(mine) >= max(1, THRESHOLD - 1) else None


async def banned(db: SqliteDatabase, submitter: str, ip: str) -> bool:
    row = await db.fetch_one(
        "SELECT (SELECT shadowbanned FROM submitters WHERE public_id = ?) AS s, "
        "EXISTS (SELECT 1 FROM ip_bans WHERE ip_hash = ?) AS i",
        [submitter, ip],
    )
    return bool(row and (row["s"] or row["i"]))


async def check_struck(db: SqliteDatabase, record: dict[str, set[tuple[str, str]]]) -> None:
    """withdrawn_struck is 1 exactly when enough of the strikes at withdrawal are still unbanned."""
    for p in await db.fetch_all(
        "SELECT community_id, status, removal_reason, withdrawn_struck FROM patterns"
    ):
        live = 0
        for sub, ip in record.get(p["community_id"], set()):
            live += not await banned(db, sub, ip)
        withdrawn = p["status"] == "removed" and p["removal_reason"] == "withdrawn"
        expected = withdrawn and live >= max(1, THRESHOLD - 1)
        assert bool(p["withdrawn_struck"]) == expected, p


async def check(db: SqliteDatabase) -> None:
    for p in await db.fetch_all(
        "SELECT community_id, status, locked, counted_strikes FROM patterns"
    ):
        votes = await db.fetch_all(
            "SELECT v.submitter_id, v.ip_hash, v.counted, v.value, v.hidden, v.void, "
            "(SELECT shadowbanned FROM submitters s WHERE s.public_id = v.submitter_id) AS sb, "
            "EXISTS (SELECT 1 FROM ip_bans b WHERE b.ip_hash = v.ip_hash) AS ib "
            "FROM votes v WHERE v.community_id = ?",
            [p["community_id"]],
        )
        counted = [v for v in votes if v["counted"]]
        networks = [v["ip_hash"] for v in counted]
        assert len(networks) == len(set(networks)), "two counted strikes from one network"
        eligible = [
            v
            for v in votes
            if v["value"] == "down"
            and not v["hidden"]
            and not v["void"]
            and not v["sb"]
            and not v["ib"]
        ]
        expected = {}
        for v in sorted(eligible, key=lambda v: v["submitter_id"]):
            expected.setdefault(v["ip_hash"], v["submitter_id"])
        assert sorted((v["ip_hash"], v["submitter_id"]) for v in counted) == sorted(
            expected.items()
        )
        assert p["counted_strikes"] == len(expected)
        if p["status"] == "active" and not p["locked"]:
            assert p["counted_strikes"] < THRESHOLD


async def withdraw_with_strikers(
    client: AsyncClient,
    db: SqliteDatabase,
    rng: random.Random,
    cid: str,
    record: dict[str, set[tuple[str, str]]],
    chance: float,
) -> None:
    """Optionally put two unbanned strikers on other networks, then the owner withdraws."""
    if rng.random() < chance:
        for helper in rng.sample([v for v in VOTERS if v[1] != IP_B], 2):
            await vote(client, cid, "up", helper)  # makes the submitter known
            for path in (
                f"/admin/submitters/{pub(helper[0])}/shadowban",
                f"/admin/ip-hashes/{iph(helper[1])}/shadowban",
            ):
                await admin(client, "POST", path, {"banned": False})
            await vote(client, cid, "down", helper)
    record[cid] = await justified(db, cid) or set()
    await vote(client, cid, "down", OWNER)


async def test_random_votes_bans_restores_and_purges_keep_one_strike_per_network(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    rng = random.Random(20261130)
    patterns = [await admin_publish(migrated_client, n) for n in range(3)]
    record: dict[str, set[tuple[str, str]]] = {}
    seen_struck = 0
    for _ in range(160):
        op = rng.choice(
            ["vote"] * 8
            + [
                "ban",
                "unban",
                "ipban",
                "ipunban",
                "restore",
                "lock",
                "withdraw",
                "withdraw",
                "withdraw",
                *["flip_then_ban"] * 4,
                *["same_tick"] * 2,
            ]
        )
        who = rng.choice(VOTERS)
        if op == "vote":
            value = rng.choice(["up", "down", "down", "down", "undo"])
            await vote(migrated_client, rng.choice(patterns), value, who)
        elif op == "withdraw":
            cid = rng.choice(patterns)
            if (await pattern(migrated_db, cid))["status"] == "active":
                await withdraw_with_strikers(migrated_client, migrated_db, rng, cid, record, 0.6)
        elif op == "same_tick":
            struck = [c for c, members in record.items() if members]
            if struck:
                cid = rng.choice(struck)
                await vote(
                    migrated_client, cid, rng.choice(["up", "undo", "down"]), rng.choice(VOTERS)
                )
                await vote(migrated_client, cid, "down", OWNER)
        elif op == "flip_then_ban":
            cid = rng.choice(patterns)
            if (await pattern(migrated_db, cid))["status"] == "active":
                await withdraw_with_strikers(migrated_client, migrated_db, rng, cid, record, 1.0)
                members = sorted(record[cid])
                if members:
                    sub, ip = rng.choice(members)
                    striker = next(v for v in VOTERS if pub(v[0]) == sub)
                    await vote(migrated_client, cid, rng.choice(["undo", "up"]), striker)
                    ban = rng.choice([f"/admin/submitters/{sub}", f"/admin/ip-hashes/{ip}"])
                    await admin(migrated_client, "POST", ban + "/shadowban", {"banned": True})
                    await check_struck(migrated_db, record)
                    if rng.random() < 0.7:
                        await admin(migrated_client, "POST", ban + "/shadowban", {"banned": False})
        elif op in ("ban", "unban"):
            known = await migrated_db.fetch_one(
                "SELECT 1 AS k FROM submitters WHERE public_id = ?", [pub(who[0])]
            )
            if known:
                flags = (
                    {"purge": rng.random() < 0.3}
                    if op == "ban"
                    else {"restore": rng.random() < 0.5}
                )
                await admin(
                    migrated_client,
                    "POST",
                    f"/admin/submitters/{pub(who[0])}/shadowban",
                    {"banned": op == "ban", **flags},
                )
        elif op in ("ipban", "ipunban"):
            flags = (
                {"purge": rng.random() < 0.3} if op == "ipban" else {"restore": rng.random() < 0.5}
            )
            path = f"/admin/ip-hashes/{iph(rng.choice(IPS))}/shadowban"
            await admin(migrated_client, "POST", path, {"banned": op == "ipban", **flags})
        elif op == "restore":
            cid = rng.choice(patterns)
            await admin(migrated_client, "POST", f"/admin/patterns/{cid}/restore")
            record.pop(cid, None)
        else:
            method = rng.choice(["POST", "DELETE"])
            await admin(migrated_client, method, f"/admin/patterns/{rng.choice(patterns)}/lock")
        await check(migrated_db)
        await check_struck(migrated_db, record)
        flagged = await migrated_db.fetch_one(
            "SELECT COUNT(*) AS n FROM patterns WHERE withdrawn_struck = 1"
        )
        seen_struck += flagged["n"] if flagged else 0
    assert seen_struck, "the run never produced a struck withdrawal"
