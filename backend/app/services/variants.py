"""
The intro and outro variant rule, in one place with its numbers.

A variant must be at least MIN_VARIANT_CHARS characters after trimming, and at least
MIN_MATCH_PERCENT of its canonical words (character chunks for unspaced scripts) must appear
in a window at the start of the text (intro) or the end (outro). The window is the variant's own
length plus MARGIN_WORDS words (MARGIN_CHUNKS chunks), so a reworded opening passes and an
unrelated phrase does not.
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
