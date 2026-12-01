"""
A removed row without a reason cannot exist and would still be refused; very short unspaced text
has no features to match.
"""

import pytest

from app.core.database import IntegrityViolation, SqliteDatabase
from app.services import refusals, similarity

H = "a" * 64
O = "b" * 64  # noqa: E741


async def test_the_schema_refuses_a_removed_row_without_a_reason(
    migrated_db: SqliteDatabase,
) -> None:
    await migrated_db.execute(
        "INSERT INTO submitters (public_id, first_seen) VALUES (?, 'x')", ["1" * 64]
    )
    with pytest.raises(IntegrityViolation):
        await migrated_db.execute(
            "INSERT INTO patterns (community_id, text_template, source_language, tier, "
            "canonical_hash, submitter_id, status, created_at, last_confirmed_at) "
            "VALUES (?, 't', 'en', 'all', ?, ?, 'removed', 'x', 'x')",
            ["0" * 36, H, "1" * 64],
        )


async def test_the_removed_predicate_holds_for_a_null_reason(db: SqliteDatabase) -> None:
    """Judged on a bare table, since the real one cannot hold such a row."""
    await db.execute(
        "CREATE TABLE patterns (community_id TEXT, canonical_hash TEXT, status TEXT, removal_reason TEXT)"
    )
    for cid, reason in (("null", None), ("withdrawn", "withdrawn"), ("abuse", "abuse")):
        await db.execute("INSERT INTO patterns VALUES (?, ?, 'removed', ?)", [cid, H, reason])
    rows = await db.fetch_all(
        "SELECT r.community_id FROM patterns r WHERE "  # noqa: S608 - interpolates fixed constants only, never input
        + refusals.removed("?1", "?2"),
        [H, O],
    )
    assert sorted(r["community_id"] for r in rows) == ["abuse", "null"]


def test_unspaced_text_shorter_than_a_chunk_has_no_features() -> None:
    for short in ("", "中", "中文"):
        assert similarity.tokens_of(short, "zh") == []
    assert similarity.tokens_of("中文字", "zh") == ["中文字"]
    a, b = similarity.features_of("中", "zh"), similarity.features_of("文", "zh")
    assert similarity.overlap(a, b) == 0.0 and similarity.overlap(a, a) == 0.0
