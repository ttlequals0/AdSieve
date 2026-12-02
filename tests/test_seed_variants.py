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

from app.models.common import ErrorCode
from app.models.patterns import PatternSubmission
from app.services.gates import alias_problem, sponsor_name_problem, static_gates

MINUSPOD = Path(os.environ.get("MINUSPOD_DIR", "/nonexistent-set-MINUSPOD_DIR"))
CATALOG = MINUSPOD / "patterns" / "community"

pytestmark = pytest.mark.skipif(
    not CATALOG.is_dir(),
    reason="MINUSPOD_DIR is unset or not a MinusPod checkout: the bundled catalog check did not run",
)


def patterns() -> list[dict[str, object]]:
    files = sorted(p for p in CATALOG.glob("*.json") if p.name != "index.json")
    return [json.loads(p.read_text(encoding="utf-8")) for p in files]


def test_no_bundled_pattern_is_refused_for_a_variant_except_over_the_cap() -> None:
    dropped: Counter[str] = Counter()
    accepted = capped = 0
    for pattern in patterns():
        sub = PatternSubmission(
            text_template=pattern["text_template"],
            intro_variants=pattern.get("intro_variants") or [],
            outro_variants=pattern.get("outro_variants") or [],
            avg_duration=pattern.get("avg_duration"),
            category=pattern.get("category"),
            sponsor=pattern.get("sponsor"),
            sponsor_aliases=pattern.get("sponsor_aliases") or [],
            sponsor_tags=pattern.get("sponsor_tags") or [],
            source_language="en",
            tier="all",
        )
        reasons, prepared = static_gates(sub)
        refused_for = {r.message for r in reasons if r.code == ErrorCode.variants}
        # Only the cap on distinct variants may refuse; a weak variant is dropped instead.
        assert all("more than" in m for m in refused_for), refused_for
        capped += bool(refused_for)
        if prepared:
            accepted += 1
            dropped.update(d.reason.value for d in prepared.dropped)
    # 16 patterns are refused for empty tags, which the import fills in offline.
    assert (accepted, capped) == (179, 2)
    # Weak variants dropped from the rest: exact copies collapse, the others fall short of the
    # 20 characters, 3 words or 30 percent overlap. Real ad reads merged in from other episodes
    # are a maintainer decision, pinned here so the rule cannot drift unseen.
    assert dropped == Counter(
        {"duplicate": 34, "no_overlap": 16, "too_short": 6, "too_few_words": 1}
    )


def test_every_bundled_sponsor_name_and_alias_passes_the_name_gates() -> None:
    for pattern in patterns():
        sponsor = str(pattern.get("sponsor") or "")
        assert sponsor_name_problem(sponsor, "en") is None, sponsor
        for alias in pattern.get("sponsor_aliases") or []:  # type: ignore[attr-defined]
            assert alias_problem(alias, sponsor, "en") is None, alias
