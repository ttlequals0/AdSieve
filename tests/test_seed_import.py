"""
The seed import script against SQLite: counts, skipped patterns, and a full sync of the result.
"""

import importlib.util
import json
import os
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.database import SqliteDatabase
from app.models.patterns import PublicPattern
from app.utils import shared_rules as rules

ROOT = Path(__file__).resolve().parent.parent
MINUSPOD = Path(os.environ.get("MINUSPOD_DIR", "/nonexistent-set-MINUSPOD_DIR"))

spec = importlib.util.spec_from_file_location(
    "import_seed", ROOT / "scripts" / "import_seed_patterns.py"
)
assert spec and spec.loader
seed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed)

TEXT = (
    "This episode is brought to you by Acme. Acme makes office supplies simple: order online and "
    "get free delivery. Go to acme.example and use code SHOW at checkout."
)


def pattern(n: int, **overrides: Any) -> dict[str, Any]:
    base = {
        "scope": "global",
        "category": "sponsor",
        "text_template": f"{TEXT} Offer number {n}.",
        "intro_variants": [TEXT[:60]],
        "outro_variants": [],
        "avg_duration": 30.0,
        "sponsor": "Acme",
        "sponsor_aliases": ["acme.example"],
        "sponsor_tags": ["business"],
        "source_language": None,
        "community_id": f"00000000-0000-4000-8000-{n:012d}",
        "submitted_at": "2026-06-19T02:23:13.711516+00:00",
        "sponsor_match": "exact",
    }
    return {**base, **overrides}


def write_corpus(root: Path, patterns: list[dict[str, Any]]) -> Path:
    folder = root / "patterns" / "community"
    folder.mkdir(parents=True)
    seeds = root / "src" / "seed_data"
    seeds.mkdir(parents=True)
    (seeds / "tag_vocabulary.csv").write_text(
        "category,tag,description\nsponsor_industry,business,x\n"
    )
    for p in patterns:
        (folder / f"{p['community_id']}.json").write_text(json.dumps(p), encoding="utf-8")
    (folder / "index.json").write_text("{}")
    return root


def test_report_and_skips(tmp_path: Path) -> None:
    corpus = write_corpus(
        tmp_path,
        [
            pattern(1),
            pattern(2, sponsor_tags=[]),
            pattern(3, sponsor="Acme <b>"),
            pattern(4, sponsor_tags=["made_up"]),
            pattern(5, text_template=pattern(1)["text_template"]),
            pattern(6, text_template="too short"),
        ],
    )
    rows, report = seed.build_rows(corpus, None)
    assert rows == [] and report["no_language"] and len(report["no_language"]) == 6
    rows, report = seed.build_rows(corpus, "en")
    ids = {r["community_id"][-1] for r in rows}
    assert ids == {"1", "2", "4"}
    assert report["read"] == 6 and report["no_tags"] == [pattern(2)["community_id"]]
    assert set(report["rule_failures"]) == {pattern(3)["community_id"], pattern(6)["community_id"]}
    assert report["duplicates"] == [[pattern(5)["community_id"], pattern(1)["community_id"]]]
    assert report["unknown_tags"] == {pattern(4)["community_id"]: ["made_up"]}


def test_quote_escapes_and_refuses_nul() -> None:
    assert (
        seed.quote("it's") == "'it''s'" and seed.quote(None) == "NULL" and seed.quote(2.5) == "2.5"
    )
    with pytest.raises(ValueError):
        seed.quote("a\x00b")


async def test_hostile_values_round_trip_through_the_generated_sql(
    migrated_db: SqliteDatabase,
) -> None:
    hostile = 'x\'); DROP TABLE patterns; -- "quoted" \\ back\nnew line'
    row = {
        "community_id": "00000000-0000-4000-8000-000000000001",
        "text_template": hostile,
        "intro_variants": "[]",
        "outro_variants": "[]",
        "avg_duration": None,
        "category": "sponsor",
        "sponsor": hostile,
        "sponsor_key": "x",
        "sponsor_aliases": "[]",
        "sponsor_tags": "[]",
        "source_language": "en",
        "tier": "all",
        "canonical_hash": "a" * 64,
        "canonical_text": "x",
        "other_hash": "b" * 64,
        "submitter_id": seed.SEED_SUBMITTER,
        "sponsor_match": "unknown",
        "status": "active",
        "created_at": "2026-01-01T00:00:00Z",
        "last_confirmed_at": "2026-01-01T00:00:00Z",
    }
    migrated_db.execute_script(seed.render_sql([row]))
    stored = await migrated_db.fetch_one("SELECT text_template, sponsor FROM patterns")
    assert stored == {"text_template": hostile, "sponsor": hostile}


async def page_all(client: AsyncClient, limit: int) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    since = 0
    while True:
        body = (await client.get("/v1/changes", params={"since": since, "limit": limit})).json()
        changes += body["changes"]
        since = body["next"]
        if not body["has_more"]:
            return changes


async def import_and_page(
    db: SqliteDatabase, client: AsyncClient, corpus: Path, expected: int
) -> None:
    rows, report = seed.build_rows(corpus, "en")
    assert len(rows) == expected
    db.execute_script(seed.render_sql(rows))
    assert (await db.fetch_one("SELECT count(*) AS n FROM patterns"))["n"] == expected  # type: ignore[index]
    assert (await db.fetch_one("SELECT count(*) AS n FROM changes"))["n"] == expected  # type: ignore[index]
    for limit in (7, 100):
        changes = await page_all(client, limit)
        assert len(changes) == expected
        assert [c["seq"] for c in changes] == list(range(1, expected + 1))
        assert len({c["community_id"] for c in changes}) == expected
        for change in changes:
            assert change["op"] == "upsert"
            PublicPattern.model_validate(change["pattern"])
            assert (
                change["pattern"]["tier"] == "all" and change["pattern"]["source_language"] == "en"
            )


async def test_small_corpus_round_trip(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient, tmp_path: Path
) -> None:
    corpus = write_corpus(tmp_path, [pattern(n) for n in range(1, 21)])
    await import_and_page(migrated_db, migrated_client, corpus, 20)


@pytest.mark.skipif(
    not (MINUSPOD / "patterns" / "community").is_dir(),
    reason="MINUSPOD_DIR is unset or not a MinusPod checkout: the bundled catalog check did not run",
)
async def test_bundled_catalog_round_trip(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    await import_and_page(migrated_db, migrated_client, MINUSPOD, 197)


async def test_the_import_stores_both_hashes_and_the_canonical_text(
    migrated_db: SqliteDatabase, tmp_path: Path
) -> None:
    rows, _ = seed.build_rows(write_corpus(tmp_path, [pattern(1)]), "en")
    migrated_db.execute_script(seed.render_sql(rows))
    stored = await migrated_db.fetch_one(
        "SELECT canonical_hash, other_hash, canonical_text, text_template FROM patterns"
    )
    assert stored is not None
    text = stored["text_template"]
    assert stored["canonical_hash"] == rules.canonical_hash(text, "en")
    assert stored["other_hash"] == rules.canonical_hash(text, "xx")
    assert stored["canonical_text"] == rules.canonicalize_for_dedupe(text, "en")


async def test_a_second_run_changes_nothing_and_fills_rows_the_migration_left_empty(
    migrated_db: SqliteDatabase, tmp_path: Path
) -> None:
    rows, _ = seed.build_rows(write_corpus(tmp_path, [pattern(n) for n in range(1, 5)]), "en")
    script = seed.render_sql(rows)
    migrated_db.execute_script(script)
    full = await migrated_db.fetch_all("SELECT * FROM patterns ORDER BY community_id")
    changes = await migrated_db.fetch_all("SELECT * FROM changes ORDER BY seq")
    migrated_db.execute_script(script)
    assert await migrated_db.fetch_all("SELECT * FROM patterns ORDER BY community_id") == full
    assert await migrated_db.fetch_all("SELECT * FROM changes ORDER BY seq") == changes
    # As deployed before the fill: no hashes on three rows; the fourth was taken down.
    await migrated_db.execute("UPDATE patterns SET canonical_text = NULL, other_hash = NULL")
    await migrated_db.execute(
        "UPDATE patterns SET text_template = '', removal_reason = 'takedown', status = 'removed', "
        "removed_at = created_at WHERE community_id = ?",
        [rows[3]["community_id"]],
    )
    await migrated_db.execute(
        "UPDATE patterns SET sponsor = 'Edited' WHERE community_id = ?", [rows[0]["community_id"]]
    )
    migrated_db.execute_script(script)
    after = {r["community_id"]: r for r in await migrated_db.fetch_all("SELECT * FROM patterns")}
    for row in rows[:3]:
        got = after[row["community_id"]]
        assert (got["canonical_text"], got["other_hash"]) == (
            row["canonical_text"],
            row["other_hash"],
        )
    assert after[rows[0]["community_id"]]["sponsor"] == "Edited"
    gone = after[rows[3]["community_id"]]
    assert gone["canonical_text"] is None and gone["text_template"] == ""
    assert len(await migrated_db.fetch_all("SELECT 1 FROM changes")) == 4
