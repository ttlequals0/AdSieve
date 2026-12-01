"""
The intro and outro variant rule; a variant that fails it is dropped, not refused. It needs
MIN_VARIANT_CHARS characters, enough distinct words, and MIN_OVERLAP_PERCENT of them shared with
the text, wherever they sit: MinusPod merges variants from several episodes, so wording and
position differ from the template.
"""

from app.models.patterns import VariantDropReason
from app.services import similarity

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
