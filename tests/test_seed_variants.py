"""
The variant, sponsor-name and alias gates against the bundled catalog of real patterns, so the
rules cannot drift away from real data. Needs a MinusPod checkout in MINUSPOD_DIR; CI without one
skips it, like the other bundled-catalog checks.
"""

import json
import os
from collections import Counter
from pathlib import Path

import pytest

from app.models.common import Category
from app.services import similarity, variants
from app.services.gates import (
    alias_problem,
    names_in_text,
    primary_language,
    sponsor_name_problem,
    variant_names,
)
from app.utils import shared_rules as rules

MINUSPOD = Path(os.environ.get("MINUSPOD_DIR", "/nonexistent-set-MINUSPOD_DIR"))
CATALOG = MINUSPOD / "patterns" / "community"
VARIANT_CAP = 5  # the server keeps at most this many of each; the bundled catalog has a few more

pytestmark = pytest.mark.skipif(
    not CATALOG.is_dir(),
    reason="MINUSPOD_DIR is unset or not a MinusPod checkout: the bundled catalog check did not run",
)


def patterns() -> list[dict[str, object]]:
    files = sorted(p for p in CATALOG.glob("*.json") if p.name != "index.json")
    return [json.loads(p.read_text(encoding="utf-8")) for p in files]


def test_genuine_variants_pass_and_the_few_that_fail_are_defective() -> None:
    seen: Counter[str] = Counter()
    total = 0
    for pattern in patterns():
        language = primary_language(str(pattern.get("source_language") or "en"))
        text = str(pattern["text_template"])
        template = similarity.tokens_of(rules.canonicalize_for_dedupe(text, language), language)
        names = variant_names(
            Category(pattern.get("category") or "sponsor"),
            pattern.get("sponsor"),  # type: ignore[arg-type]
            list(pattern.get("sponsor_aliases") or []),  # type: ignore[call-overload]
        )
        for field, intro in (("intro_variants", True), ("outro_variants", False)):
            for variant in list(pattern.get(field) or [])[:VARIANT_CAP]:  # type: ignore[call-overload]
                total += 1
                why = variants.problem(
                    variant,
                    template,
                    language,
                    intro,
                    bool(names) and names_in_text(names, variant),
                )
                if why:
                    seen[why] += 1
    assert total == 601
    # Defective by any reading: under 20 characters (one is empty), under 3 distinct words, or
    # text that shares under 30 percent of its words with the pattern and names no sponsor.
    assert seen == Counter(
        {
            "is shorter than 20 characters": 6,
            "has too few distinct words": 1,
            "does not match the text": 8,
        }
    )


def test_every_bundled_sponsor_name_and_alias_passes_the_name_gates() -> None:
    for pattern in patterns():
        sponsor = str(pattern.get("sponsor") or "")
        assert sponsor_name_problem(sponsor, "en") is None, sponsor
        for alias in pattern.get("sponsor_aliases") or []:  # type: ignore[attr-defined]
            assert alias_problem(alias, sponsor, "en") is None, alias
