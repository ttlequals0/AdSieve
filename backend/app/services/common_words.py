"""
Words too common to name a sponsor or stand as an alias: stopwords plus generic podcast words.
One list for the sponsor-name and alias gates. English stopwords come from the shared rules and
apply in every language; a few other languages add their own short lists.
"""

import re
import unicodedata

from app.utils import shared_rules as rules

MIN_ALIAS_CHARS = 3
GENERIC_PODCAST_WORDS = frozenset(
    {
        "show", "episode", "episodes", "podcast", "podcasts", "today", "listen", "listening",
        "listener", "listeners", "welcome", "back", "thanks", "thank", "sponsor", "sponsors",
        "sponsored", "brought", "host", "hosts", "season", "week", "weekly", "daily", "new",
        "now", "here", "more", "free", "ad", "ads", "break", "music", "news", "support",
        "programa", "episodio", "hoy", "bienvenidos", "emission", "heute", "folge",
        "sendung", "willkommen", "bem", "vindo",
    }
)  # fmt: skip
STOPWORDS_BY_LANGUAGE = {
    "es": frozenset(
        "el la los las un una unos unas de del y o en con por para que es se al lo".split()
    ),
    "fr": frozenset(
        "le la les un une des de du et ou en dans avec pour que est se au aux ce".split()
    ),
    "de": frozenset(
        "der die das ein eine und oder in mit fuer für von zu ist den dem des im am".split()
    ),
    "pt": frozenset(
        "o a os as um uma de do da dos das e ou em com por para que se ao no na".split()
    ),
    "it": frozenset("il lo la i gli le un una di del della e o in con per che si al nel".split()),
    "nl": frozenset("de het een en of in met voor van te is op aan dat die".split()),
}
_ENGLISH = rules._CANONICAL_STOPWORDS
ALL_STOPWORDS = _ENGLISH.union(*STOPWORDS_BY_LANGUAGE.values())
_WORD = re.compile(r"\w+")
GENERIC_TLDS = frozenset(
    "com org net info biz app dev io ai fm tv co me xyz online site store shop tech club live show"
    " audio media news blog page link fun pro life world today studio network health care fit money"
    " finance cloud design academy education edu gov".split()
)
_GENERIC = "|".join(sorted(GENERIC_TLDS))
# Optional second-level label only before a two-letter country code (co.uk, com.au).
_TLD = re.compile(
    rf"(?:\.(?:co|com|org|net|ac|gov|edu)(?=\.[a-z]{{2}}$))?\.(?:[a-z]{{2}}|{_GENERIC})$",
    re.IGNORECASE | re.ASCII,
)


def words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFKC", text).casefold())


def forms(name: str) -> list[str]:
    """The name and, when it ends in a domain suffix, the name without it ("Public.com")."""
    stripped = _TLD.sub("", name.strip())
    return [name, stripped] if stripped != name.strip() else [name]


def is_common(name: str, language: str) -> bool:
    """True when every word is a stopword (English or the declared language) or a generic word."""
    found = words(name)
    common = GENERIC_PODCAST_WORDS | _ENGLISH | STOPWORDS_BY_LANGUAGE.get(language, frozenset())
    return bool(found) and all(word in common for word in found)


def has_real_word(name: str) -> bool:
    """True when some word is not a stopword in any supported language."""
    return any(word not in ALL_STOPWORDS for word in words(name))
