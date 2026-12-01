"""
Words too common to name a sponsor or stand as an alias: the English stopwords of the shared
rules plus generic podcast words. One list, used by the sponsor-name and alias gates.
"""

import re
import unicodedata

from app.utils import shared_rules as rules

GENERIC_PODCAST_WORDS = frozenset(
    {
        "show", "episode", "episodes", "podcast", "podcasts", "today", "listen", "listening",
        "listener", "listeners", "welcome", "back", "thanks", "thank", "sponsor", "sponsors",
        "sponsored", "brought", "host", "hosts", "season", "week", "weekly", "daily", "new",
        "now", "here", "more", "free", "ad", "ads", "break", "music", "news", "support",
    }
)  # fmt: skip
_WORD = re.compile(r"\w+")


def words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFKC", text).casefold())


def is_common(name: str, language: str) -> bool:
    """True when every word of the name is a stopword or a generic podcast word."""
    found = words(name)
    common = GENERIC_PODCAST_WORDS | (
        rules._CANONICAL_STOPWORDS if language == "en" else frozenset()
    )
    return bool(found) and all(word in common for word in found)
