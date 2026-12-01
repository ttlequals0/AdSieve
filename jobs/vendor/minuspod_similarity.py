# MinusPod 3cac6ed326b4e8f699b6a487fb0c0bec33e76cf1, src/utils/pattern_similarity.py.
# The thresholds and comparison are copied unchanged. See LICENSE.MinusPod.
from difflib import SequenceMatcher

DUPLICATE_THRESHOLD = 0.95
VARIANT_THRESHOLD = 0.75


def similarity(a: str, b: str) -> float:
    """Compute the similarity ratio between two canonicalized strings."""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()
