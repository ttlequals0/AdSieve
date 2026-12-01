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


def tokens(text: str, language: str) -> list[str]:
    """Canonical words, or overlapping character chunks for scripts written without spaces."""
    return tokens_of(rules.canonicalize_for_dedupe(text, language), language)


def tokens_of(canonical: str, language: str) -> list[str]:
    if language in UNSPACED_LANGUAGES:
        solid = canonical.replace(" ", "")
        return [solid[i : i + CHUNK] for i in range(max(len(solid) - CHUNK + 1, 1))]
    return canonical.split()


def features(text: str, language: str) -> frozenset[str]:
    return frozenset(tokens(text, language))


def features_of(canonical: str, language: str) -> frozenset[str]:
    return frozenset(tokens_of(canonical, language))


def overlap(a: frozenset[str], b: frozenset[str]) -> float:
    """Jaccard overlap of two feature sets."""
    union = len(a | b)
    return len(a & b) / union if union else 0.0
