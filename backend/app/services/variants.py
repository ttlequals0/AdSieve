"""
The intro and outro variant rule. A variant is at least MIN_VARIANT_CHARS long and shares
MIN_MATCH_PERCENT of its words with a start or end window of the text, sized by its length plus a margin.
"""

from app.services import similarity

MIN_VARIANT_CHARS = 20
MIN_MATCH_PERCENT = 60
MARGIN_WORDS = 4
MARGIN_CHUNKS = 8


def problem(variant: str, template: list[str], language: str, intro: bool) -> str | None:
    """Why the variant is refused, or None. `template` is similarity.tokens of the text."""
    trimmed = variant.strip()
    if len(trimmed) < MIN_VARIANT_CHARS:
        return f"is shorter than {MIN_VARIANT_CHARS} characters"
    mine = similarity.tokens(trimmed, language)
    if not any(mine):
        return "has no words"
    margin = MARGIN_CHUNKS if language in similarity.UNSPACED_LANGUAGES else MARGIN_WORDS
    size = len(mine) + margin
    window = set(template[:size] if intro else template[-size:])
    found = sum(token in window for token in mine)
    if found * 100 < MIN_MATCH_PERCENT * len(mine):
        place = "start" if intro else "end"
        return f"does not match the {place} of the text"
    return None
