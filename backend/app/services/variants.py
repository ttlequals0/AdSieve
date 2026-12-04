"""
The intro and outro variant rule; a variant that fails it is dropped, not refused. It needs
MIN_VARIANT_CHARS characters, enough distinct words, and MIN_OVERLAP_PERCENT of them shared with
the text, wherever they sit: MinusPod merges variants from several episodes, so wording and
position differ from the template.
"""

from app.models.common import VARIANT_CAP
from app.models.patterns import VariantDropReason
from app.services import similarity
from app.utils import shared_rules as rules

MIN_VARIANT_CHARS = 20
MIN_OVERLAP_PERCENT = 30
MIN_DISTINCT_WORDS = 3
MIN_DISTINCT_CHUNKS = 6  # the unspaced-script equivalent of three words


def problem(
    variant: str, canonical: str, template: list[str], language: str
) -> VariantDropReason | None:
    """Why the variant is dropped, or None. `canonical` is the variant's canonical text and
    `template` the tokens of the text's."""
    trimmed = variant.strip()
    if len(trimmed) < MIN_VARIANT_CHARS:
        return VariantDropReason.too_short
    mine = similarity.tokens_of(canonical, language)
    if not any(mine):
        return VariantDropReason.no_words
    distinct = set(mine)
    unspaced = language in similarity.UNSPACED_LANGUAGES
    if len(distinct) < (MIN_DISTINCT_CHUNKS if unspaced else MIN_DISTINCT_WORDS):
        return VariantDropReason.too_few_words
    if len(distinct & set(template)) * 100 < MIN_OVERLAP_PERCENT * len(distinct):
        return VariantDropReason.no_overlap
    return None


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


def capped(items: list[str], language: str) -> list[str]:
    """The stored form of a raw variant list: duplicates collapse, the first VARIANT_CAP stay."""
    distinct, _ = collapse_duplicates(items, language)
    return [item for _, item, _ in distinct[:VARIANT_CAP]]
