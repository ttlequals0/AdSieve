"""
Daily cap accounting: both counters charge together or not at all.
"""

import asyncio
from dataclasses import replace
from datetime import timedelta

from app.core.database import CountingDatabase, SqliteDatabase
from app.models.common import RateKind, RateScope
from app.services import rate_limits
from app.services.limits import Limits
from tests.write_helpers import NOW, WINDOW

SUB, IP = "a" * 64, "b" * 64
KIND = RateKind.submissions


def limits(submitter: int, ip: int) -> Limits:
    return replace(
        Limits(), cap_submissions_per_submitter=submitter, cap_submissions_per_ip_hash=ip
    )


def key(scope: RateScope, ident: str) -> str:
    return f"{KIND}:{scope}:{ident}"


async def count_of(db: SqliteDatabase, scope: RateScope, ident: str) -> int:
    row = await db.fetch_one(
        "SELECT count FROM rate_counters WHERE key = ? AND window = ?", [key(scope, ident), WINDOW]
    )
    return int(row["count"]) if row else 0


async def charge(db: SqliteDatabase, who: str, ip: str, caps: Limits) -> rate_limits.Refusal | None:
    return await rate_limits.charge(db, KIND, who, ip, NOW, caps)


async def test_both_counters_charge_in_one_query(migrated_db: SqliteDatabase) -> None:
    counting = CountingDatabase(migrated_db)
    assert await rate_limits.charge(counting, KIND, SUB, IP, NOW, limits(5, 5)) is None
    assert (counting.queries, counting.statements) == (1, 1)
    assert await count_of(migrated_db, RateScope.submitter, SUB) == 1
    assert await count_of(migrated_db, RateScope.ip_hash, IP) == 1


async def test_ip_over_cap_leaves_the_submitter_uncharged(migrated_db: SqliteDatabase) -> None:
    caps = limits(5, 1)
    assert await charge(migrated_db, "c" * 64, IP, caps) is None  # another submitter fills the IP
    refusal = await charge(migrated_db, SUB, IP, caps)
    assert refusal and refusal.scope == RateScope.ip_hash and refusal.limit == 1
    assert await count_of(migrated_db, RateScope.submitter, SUB) == 0
    assert await count_of(migrated_db, RateScope.ip_hash, IP) == 1


async def test_submitter_over_cap_leaves_the_ip_uncharged(migrated_db: SqliteDatabase) -> None:
    caps = limits(1, 5)
    assert await charge(migrated_db, SUB, "d" * 64, caps) is None  # same submitter, other IP
    refusal = await charge(migrated_db, SUB, IP, caps)
    assert refusal and refusal.scope == RateScope.submitter and refusal.limit == 1
    assert await count_of(migrated_db, RateScope.ip_hash, IP) == 0
    assert await count_of(migrated_db, RateScope.submitter, SUB) == 1


async def test_both_over_cap_names_the_submitter(migrated_db: SqliteDatabase) -> None:
    caps = limits(1, 1)
    assert await charge(migrated_db, SUB, IP, caps) is None
    refusal = await charge(migrated_db, SUB, IP, caps)
    assert refusal and refusal.scope == RateScope.submitter
    assert (
        await count_of(migrated_db, RateScope.submitter, SUB),
        await count_of(migrated_db, RateScope.ip_hash, IP),
    ) == (1, 1)


async def test_a_zero_cap_refuses_and_charges_nothing(migrated_db: SqliteDatabase) -> None:
    for caps, scope in ((limits(0, 5), RateScope.submitter), (limits(5, 0), RateScope.ip_hash)):
        refusal = await charge(migrated_db, SUB, IP, caps)
        assert refusal and refusal.scope == scope
    assert await migrated_db.fetch_all("SELECT 1 FROM rate_counters") == []


async def test_a_new_window_starts_clean(migrated_db: SqliteDatabase) -> None:
    caps = limits(1, 1)
    assert await charge(migrated_db, SUB, IP, caps) is None
    assert await charge(migrated_db, SUB, IP, caps) is not None
    tomorrow = NOW + timedelta(days=1)
    assert await rate_limits.charge(migrated_db, KIND, SUB, IP, tomorrow, caps) is None


async def test_interleaved_writers_never_leave_the_counters_apart(
    migrated_db: SqliteDatabase,
) -> None:
    # Three submitters share one IP; the IP cap runs out while submitter caps do not.
    caps = limits(4, 5)
    who = [f"{n}" * 64 for n in "123"]
    results = await asyncio.gather(*(charge(migrated_db, who[i % 3], IP, caps) for i in range(12)))
    accepted = [r for r in results if r is None]
    assert len(accepted) == 5
    assert await count_of(migrated_db, RateScope.ip_hash, IP) == 5
    total = sum([await count_of(migrated_db, RateScope.submitter, w) for w in who])
    assert total == 5


async def test_refusals_never_move_a_counter(migrated_db: SqliteDatabase) -> None:
    caps = limits(2, 3)
    outcomes = []
    for i in range(20):
        who = "e" * 64 if i % 2 else SUB
        outcomes.append(await charge(migrated_db, who, IP, caps))
    accepted = sum(1 for o in outcomes if o is None)
    assert accepted == 3 and await count_of(migrated_db, RateScope.ip_hash, IP) == 3
    assert (
        await count_of(migrated_db, RateScope.submitter, SUB)
        + await count_of(migrated_db, RateScope.submitter, "e" * 64)
        == 3
    )
