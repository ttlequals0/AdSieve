"""
The intro and outro variant rule. A variant is at least MIN_VARIANT_CHARS long, has enough distinct
words, and is tied to the text: MIN_MATCH_PERCENT of its distinct words sit in a start or end window,
or it names the sponsor, or MIN_ANYWHERE_PERCENT of them occur anywhere in the text. The server cannot
tell generic speech from ad speech in a variant that is part of the template.
"""

from app.services import similarity

MIN_VARIANT_CHARS = 20
MIN_MATCH_PERCENT = 60
MARGIN_WORDS = 4
MARGIN_CHUNKS = 8
MIN_DISTINCT_WORDS = 3
MIN_DISTINCT_CHUNKS = 6  # the unspaced-script equivalent of three words
MIN_ANYWHERE_PERCENT = 30


def problem(
    variant: str, template: list[str], language: str, intro: bool, names_sponsor: bool = False
) -> str | None:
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
    if len(distinct & window) * 100 >= MIN_MATCH_PERCENT * len(distinct) or names_sponsor:
        return None
    if len(distinct & set(template)) * 100 >= MIN_ANYWHERE_PERCENT * len(distinct):
        return None
    return "does not match the text"
