"""
A published pattern never holds more than VARIANT_CAP variants on a side: the shared collapse and
the seed import.
"""

import json
from pathlib import Path

from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.models.patterns import PublicPattern
from app.utils.variant_rules import VARIANT_CAP, capped, collapse_duplicates
from tests.test_seed_import import page_all, pattern, seed, write_corpus

WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
MANY = [f"variant {w} of the sponsor read" for w in WORDS]


def test_capped_collapses_copies_keeps_order_and_cuts_at_the_cap() -> None:
    assert capped([], "en") == ([], 0, 0)
    assert capped(MANY[:3], "en") == (MANY[:3], 0, 0)
    mixed = [MANY[1], MANY[0], MANY[1].upper(), MANY[0] + "!", MANY[2]]
    assert capped(mixed, "en") == ([MANY[1], MANY[0], MANY[2]], 2, 0)
    assert capped(MANY, "en") == (MANY[:VARIANT_CAP], 0, 3)
    assert capped(MANY + MANY, "en") == (MANY[:VARIANT_CAP], 8, 3)


def test_collapse_duplicates_reports_the_copies() -> None:
    distinct, copies = collapse_duplicates([MANY[0], MANY[1], MANY[0]], "en")
    assert [i for i, _, _ in distinct] == [0, 1] and copies == [2]


async def test_seed_import_stores_the_capped_list_and_reports_the_loss(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient, tmp_path: Path
) -> None:
    corpus = write_corpus(
        tmp_path,
        [
            pattern(1, intro_variants=MANY, outro_variants=MANY[:2] + MANY[:2]),
            pattern(2, intro_variants=MANY[:2]),
        ],
    )
    rows, report = seed.build_rows(corpus, "en")
    assert report["variants_dropped"] == {
        pattern(1)["community_id"]: {
            "intro": {"duplicates": 0, "cut_by_cap": 3},
            "outro": {"duplicates": 2, "cut_by_cap": 0},
        }
    }
    migrated_db.execute_script(seed.render_sql(rows))
    stored = await migrated_db.fetch_all(
        "SELECT intro_variants, outro_variants FROM patterns ORDER BY community_id"
    )
    assert json.loads(stored[0]["intro_variants"]) == MANY[:VARIANT_CAP]
    assert json.loads(stored[0]["outro_variants"]) == MANY[:2]
    assert json.loads(stored[1]["intro_variants"]) == MANY[:2]
    await assert_catalog_within_cap(migrated_client)


async def assert_catalog_within_cap(client: AsyncClient) -> None:
    changes = await page_all(client, 100)
    assert changes
    for change in changes:
        shown = PublicPattern.model_validate(change["pattern"])
        assert len(shown.intro_variants) <= VARIANT_CAP
        assert len(shown.outro_variants) <= VARIANT_CAP
