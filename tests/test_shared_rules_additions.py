"""
The shared rules added in 1.1.0 (canonical_forms, hash_canonical, drop_stopwords, names_in_text)
agree with the per-language path, with the regex the find-based match replaced, and with MinusPod's
vectors.
"""

import json
import random
import re
from pathlib import Path
from typing import Any

import pytest

from app.utils import shared_rules as rules

VECTORS = Path(__file__).parent / "vectors"
POOL = list("abcxyz AZ09 \t\n.,!/-_'ßİKſσς́‍é中文カกＡ") + [
    "the ",
    " and ",
    "2024",
    "12/31/99",
    "Monday",
    "January",
    "acme",
    "Acme.",
    "co",
    "xxx",
]


def noise(rng: random.Random, n: int = 40) -> str:
    return "".join(rng.choice(POOL) for _ in range(rng.randint(0, n)))


def test_one_pass_gives_both_modes_and_the_hashes() -> None:
    rng = random.Random(7)
    for _ in range(3000):
        text = noise(rng)
        for language in ("en", "en-US", None, "de", "zh"):
            other = "xx" if rules._is_english(language) else "en"
            forms = rules.canonical_forms(text, language)
            assert forms == (
                rules.canonicalize_for_dedupe(text, language),
                rules.canonicalize_for_dedupe(text, other),
            )
            assert rules.hash_canonical(forms[0]) == rules.canonical_hash(text, language)
            assert rules.hash_canonical(forms[1]) == rules.canonical_hash(text, other)
    assert rules.drop_stopwords("") == ""


def reference_names_in_text(names: list[str], text: str) -> bool:
    """The per-submission regex the find-based match replaced."""
    terms = sorted({n.strip() for n in names if n and n.strip()})
    if not terms:
        return False
    parts = []
    for term in sorted(terms, key=lambda t: (-len(t), t)):
        before = not rules._UNSPACED_RE.match(term[0])
        after = not rules._UNSPACED_RE.match(term[-1])
        parts.append(
            (rules._BEFORE if before else "")
            + "(?i:"
            + re.escape(term)
            + ")"
            + (rules._AFTER if after else "")
        )
    return re.compile("|".join(parts)).search(text) is not None


def test_names_in_text_equals_the_regex_it_replaced() -> None:
    rng = random.Random(11)
    for _ in range(5000):
        names = [noise(rng, 6) for _ in range(rng.randint(0, 3))]
        text = noise(rng, 60)
        assert rules.names_in_text(names, text) == reference_names_in_text(names, text), (
            names,
            text,
        )


def load(name: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = json.loads((VECTORS / name).read_text(encoding="ascii"))["cases"]
    return cases


@pytest.mark.parametrize("case", load("canonical_forms.json"))
def test_canonical_forms_vectors(case: dict[str, Any]) -> None:
    forms = rules.canonical_forms(case["input"], case["language"])
    assert list(forms) == case["forms"]
    assert [rules.hash_canonical(f) for f in forms] == case["hashes"]


@pytest.mark.parametrize("case", load("names_in_text.json"))
def test_names_in_text_vectors(case: dict[str, Any]) -> None:
    assert rules.names_in_text(case["names"], case["text"]) == case["expected"]
