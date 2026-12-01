"""
The intro and outro variant rule. A variant is at least MIN_VARIANT_CHARS long, has enough distinct
words, and shares MIN_OVERLAP_PERCENT of them with the text, wherever they sit. MinusPod merges
variants from several episodes into one pattern, so they differ in wording from the one template and
position says little; naming the sponsor is no substitute for overlap. The server cannot tell
generic speech from ad speech in a variant that is part of the template.
"""

from app.services import similarity

MIN_VARIANT_CHARS = 20
MIN_OVERLAP_PERCENT = 30
MIN_DISTINCT_WORDS = 3
MIN_DISTINCT_CHUNKS = 6  # the unspaced-script equivalent of three words


def problem(variant: str, template: list[str], language: str) -> str | None:
    """Why the variant is refused, or None. `template` is similarity.tokens of the text."""
    trimmed = variant.strip()
    if len(trimmed) < MIN_VARIANT_CHARS:
        return f"is shorter than {MIN_VARIANT_CHARS} characters"
    mine = similarity.tokens(trimmed, language)
    if not any(mine):
        return "has no words"
    distinct = set(mine)
    unspaced = language in similarity.UNSPACED_LANGUAGES
    if len(distinct) < (MIN_DISTINCT_CHUNKS if unspaced else MIN_DISTINCT_WORDS):
        return "has too few distinct words"
    if len(distinct & set(template)) * 100 < MIN_OVERLAP_PERCENT * len(distinct):
        return "does not match the text"
    return None
