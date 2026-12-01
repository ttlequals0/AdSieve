"""
Round trips and CPU on the submit path: one canonicalisation per text, a name match that equals the
regex it replaced, cap refusals before the gates, and a ban that lands mid-submit.
"""

import random
import re
from collections.abc import Sequence
from typing import Any

from httpx import AsyncClient

from app.core.database import CountingDatabase, Result, SqliteDatabase, Statement, get_db
from app.main import app
from app.services import gates, submit
from app.utils import shared_rules as rules
from tests import seed_helpers as seed
from tests.test_submit_route import body, post
from tests.write_helpers import INSTANCE_A, INSTANCE_B, IP_A, IP_B, pub

POOL = list("abcxyz AZ09 \t\n.,!/-_'ßİKſσς́‍é中文" "カกＡ") + [
    "the ",
    " and ",
    "2024",
    "12/31/99",
    "Monday",
    "January",
    "acme",
    "Acme.",
    "co",
    "x" * 3,
]


def noise(rng: random.Random, n: int = 40) -> str:
    return "".join(rng.choice(POOL) for _ in range(rng.randint(0, n)))


def test_one_canonicalisation_gives_both_modes() -> None:
    rng = random.Random(7)
    for _ in range(3000):
        text = noise(rng)
        for language in ("en", "de", "zh"):
            other = "xx" if language == "en" else "en"
            assert gates.canonical_forms(text, language) == (
                rules.canonicalize_for_dedupe(text, language),
                rules.canonicalize_for_dedupe(text, other),
            )
            assert gates.hash_canonical(
                gates.canonical_forms(text, language)[0]
            ) == rules.canonical_hash(text, language)
            assert gates.other_hash(text, language) == rules.canonical_hash(text, other)


def reference_names_in_text(names: list[str], text: str) -> bool:
    """The per-submission regex the find-based match replaced."""
    terms = sorted({n.strip() for n in names if n and n.strip()})
    if not terms:
        return False
    parts = []
    for term in sorted(terms, key=lambda t: (-len(t), t)):
        before = not gates._UNSPACED_RE.match(term[0])
        after = not gates._UNSPACED_RE.match(term[-1])
        parts.append(
            (gates._BEFORE if before else "")
            + "(?i:"
            + re.escape(term)
            + ")"
            + (gates._AFTER if after else "")
        )
    return re.compile("|".join(parts)).search(text) is not None


def test_name_match_equals_the_regex_it_replaced() -> None:
    rng = random.Random(11)
    for _ in range(5000):
        names = [noise(rng, 6) for _ in range(rng.randint(0, 3))]
        text = noise(rng, 60)
        assert gates.names_in_text(names, text) == reference_names_in_text(names, text), (
            names,
            text,
        )
    for names, text in (
        (["Acme"], "an acme. ad"),
        (["Acme"], "acmeville"),
        (["acme.example"], "go to ACME.example now"),
        (["a_b"], "x a_b"),
    ):
        assert gates.names_in_text(names, text) == reference_names_in_text(names, text)


class BanDuringSubmit:
    """A database that bans the writer right after the gate reads, before the insert."""

    def __init__(self, inner: SqliteDatabase, public_id: str) -> None:
        self._inner = inner
        self._public_id = public_id

    async def batch(self, statements: Sequence[Statement]) -> list[Result]:
        results = await self._inner.batch(statements)
        if statements[0][0] == submit.HASH_SQL:
            await self._inner.execute(
                "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, 'x')",
                [self._public_id],
            )
            await self._inner.execute(
                "UPDATE submitters SET shadowbanned = 1 WHERE public_id = ?", [self._public_id]
            )
        return results

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


async def test_a_ban_between_the_gate_read_and_the_insert_stores_the_row_hidden(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    wrapped = BanDuringSubmit(migrated_db, pub(INSTANCE_A))

    async def override() -> BanDuringSubmit:
        return wrapped

    app.dependency_overrides[get_db] = override
    response = await post(migrated_client, body())
    assert response.status_code == 201
    row = await migrated_db.fetch_one("SELECT status, hidden_at FROM patterns")
    assert row is not None and row["status"] == "hidden" and row["hidden_at"] is not None
    assert await migrated_db.fetch_all("SELECT 1 FROM changes") == []


async def test_a_writer_over_a_cap_is_refused_before_any_gate_runs(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient, monkeypatch: Any
) -> None:
    await seed.set_setting(migrated_db, "cap_submissions_per_submitter", "1")
    assert (await post(migrated_client, body())).status_code == 201

    def refuse(*_: Any) -> Any:
        raise AssertionError("the static gates ran for a writer over the cap")

    monkeypatch.setattr(submit, "static_gates", refuse)
    again = await post(migrated_client, body(sponsor_tags=["zz"]))
    assert again.status_code == 429 and again.json()["scope"] == "submitter"
    # Banned and unbanned writers get the same refusal.
    await migrated_db.execute(
        "UPDATE submitters SET shadowbanned = 1 WHERE public_id = ?", [pub(INSTANCE_A)]
    )
    banned = await post(migrated_client, body(sponsor_tags=["zz"]))
    assert banned.status_code == 429 and banned.json() == again.json()
    monkeypatch.undo()
    other = await post(migrated_client, body(), INSTANCE_B, IP_B)
    assert other.status_code != 429 or other.json()["scope"] != "submitter"


async def test_a_submission_with_a_variant_link_and_a_scope_reads_once(
    migrated_db: SqliteDatabase, migrated_client: AsyncClient
) -> None:
    parent = (await post(migrated_client, body())).json()["community_id"]
    counting = CountingDatabase(migrated_db)

    async def override() -> CountingDatabase:
        return counting

    app.dependency_overrides[get_db] = override
    data = body(
        text_template=body()["text_template"] + " Another line.",
        variant_of=parent,
        tier="ad_platform",
        ad_platform_id="megaphone",
    )
    response = await post(migrated_client, data, INSTANCE_A, IP_A)
    assert response.status_code == 201, response.text
    assert counting.queries == 5
