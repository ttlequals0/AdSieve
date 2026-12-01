"""
The intro and outro variant rule. A variant is at least MIN_VARIANT_CHARS long, has enough distinct
words, and shares MIN_MATCH_PERCENT of its distinct words with a start or end window of the text,
sized by its length plus a margin. Sponsor categories also need the sponsor named (gates.py).
"""

from app.services import similarity

MIN_VARIANT_CHARS = 20
MIN_MATCH_PERCENT = 60
MARGIN_WORDS = 4
MARGIN_CHUNKS = 8
MIN_DISTINCT_WORDS = 4
MIN_DISTINCT_CHUNKS = 8  # the unspaced-script equivalent of four words


def problem(variant: str, template: list[str], language: str, intro: bool) -> str | None:
    """Why the variant is refused, or None. `template` is similarity.tokens of the text."""
    trimmed = variant.strip()
    if len(trimmed) < MIN_VARIANT_CHARS:
        return f"is shorter than {MIN_VARIANT_CHARS} characters"
    mine = similarity.tokens(trimmed, language)
    if not any(mine):
        return "has no words"
    unspaced = language in similarity.UNSPACED_LANGUAGES
    distinct = set(mine)
    if len(distinct) < (MIN_DISTINCT_CHUNKS if unspaced else MIN_DISTINCT_WORDS):
        return "has too few distinct words"
    margin = MARGIN_CHUNKS if unspaced else MARGIN_WORDS
    size = len(mine) + margin
    window = set(template[:size] if intro else template[-size:])
    found = len(distinct & window)
    if found * 100 < MIN_MATCH_PERCENT * len(distinct):
        place = "start" if intro else "end"
        return f"does not match the {place} of the text"
    return None
