"""
The variant cap and the duplicate collapse. Pure functions, shared by the submission gate, the seed
import and the repair task, so a stored list is shaped one way.
"""

from app.utils import shared_rules as rules

VARIANT_CAP = 5  # MinusPod's VARIANT_CAP in pattern_variants.py, counted on distinct variants


def collapse_duplicates(
    items: list[str], language: str
) -> tuple[list[tuple[int, str, str]], list[int]]:
    """Distinct (index, variant, canonical text) in order, and the indexes of the exact copies."""
    distinct: list[tuple[int, str, str]] = []
    copies: list[int] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        folded = rules.canonicalize_for_dedupe(item, language)
        key = folded or item.strip()
        if key in seen:
            copies.append(index)
            continue
        seen.add(key)
        distinct.append((index, item, folded))
    return distinct, copies


def capped(items: list[str], language: str) -> tuple[list[str], int, int]:
    """The stored form of a raw list (first VARIANT_CAP distinct), the copies collapsed and the cut."""
    distinct, copies = collapse_duplicates(items, language)
    return (
        [item for _, item, _ in distinct[:VARIANT_CAP]],
        len(copies),
        max(0, len(distinct) - VARIANT_CAP),
    )
