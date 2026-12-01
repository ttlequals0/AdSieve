"""
The cheap near-duplicate signal. See docs/design.md, "Decision: dedupe".

Word overlap for spaced scripts, character trigrams for scripts written
without spaces. It never rejects; it only feeds a notification.
"""

from app.utils import shared_rules as rules

UNSPACED_LANGUAGES = frozenset({"zh", "ja", "th", "lo", "km", "my"})
THRESHOLD = 0.75  # open: the design sets no threshold; this is the client's variant band
CHUNK = 3
MAX_COMPARED = 25


def features(text: str, language: str) -> frozenset[str]:
    canonical = rules.canonicalize_for_dedupe(text, language)
    if language in UNSPACED_LANGUAGES:
        solid = canonical.replace(" ", "")
        return frozenset(solid[i : i + CHUNK] for i in range(max(len(solid) - CHUNK + 1, 1)))
    return frozenset(canonical.split())


def overlap(a: frozenset[str], b: frozenset[str]) -> float:
    """Jaccard overlap of two feature sets."""
    union = len(a | b)
    return len(a & b) / union if union else 0.0
