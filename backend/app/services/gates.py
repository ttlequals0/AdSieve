"""
Submission gates that need no database. The server validates and rejects, never cleans,
and returns reasons in the design's gate order.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from functools import cache, lru_cache

from app import seed_data
from app.models.common import Category, ErrorCode, GateReason, SponsorMatch, Tier
from app.models.patterns import PatternSubmission
from app.services import common_words, similarity, variants
from app.services.pii import has_pii
from app.utils import shared_rules as rules

UNIVERSAL_TAG = "universal"
SHOW_ONLY_CATEGORIES = frozenset(
    {Category.intro, Category.outro, Category.recap, Category.interaction}
)
EMPTY_HASH = hashlib.sha256(b"").hexdigest()
# Han, kana, Thai, Lao, Khmer, Myanmar: written without spaces between words (MinusPod utils/text.py).
_UNSPACED = "က-႟ក-៿฀-໿぀-ヿㇰ-ㇿ" "㐀-䶿一-鿿豈-﫿ｦ-ﾟ\U00020000-\U0002fa1f"
_UNSPACED_RE = re.compile("[" + _UNSPACED + "]")
_BEFORE = r"(?<![^\W" + _UNSPACED + "])"
_AFTER = r"(?![^\W" + _UNSPACED + "])"
_MIN_FUZZY_CHARS = 3
_WORD_RE = re.compile(r"\w+")
_LATIN_RE = re.compile("[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u1e00-\u1eff]")
_LOOKALIKE_RE = re.compile(
    "[\u0370-\u03ff\u1f00-\u1fff\u0400-\u052f\u1c80-\u1c8f\u2de0-\u2dff\ua640-\ua69f]"
)
# Micro and ohm signs fold to Greek letters under NFKC and sit beside Latin in units.
_UNIT_LETTERS = str.maketrans("", "", "\u03bc\u03a9")


def mixes_scripts(text: str) -> bool:
    """True when one word mixes Latin letters with Cyrillic or Greek ones, a homoglyph trick.

    Server only: the client may hold older local text with such a word, and a refusal there would
    hide it; the shared rules stay unchanged.
    """
    folded = unicodedata.normalize("NFKC", text)
    if not _LOOKALIKE_RE.search(folded) or not _LATIN_RE.search(folded):
        return False
    return any(
        _LATIN_RE.search(word) and _LOOKALIKE_RE.search(word.translate(_UNIT_LETTERS))
        for word in _WORD_RE.findall(folded)
    )


@dataclass(frozen=True)
class Prepared:
    """A submission that passed the static gates, in the form that is stored."""

    language: str
    sponsor_key: str
    canonical_hash: str
    canonical_text: str
    other_hash: (
        str  # the hash under the other stopword mode, so a language tag cannot dodge a refusal
    )
    tags: list[str]
    sponsor_match: SponsorMatch


def primary_language(tag: str) -> str:
    return tag.lower().split("-")[0]


@cache
def vocabulary() -> frozenset[str]:
    return frozenset(seed_data.TAGS) | {UNIVERSAL_TAG}


@lru_cache(maxsize=512)
def _name_re(terms: tuple[str, ...]) -> re.Pattern[str]:
    """Whole-word match for spaced scripts; edges in unspaced scripts need no boundary."""
    parts = []
    for term in sorted(terms, key=lambda t: (-len(t), t)):
        before = not _UNSPACED_RE.match(term[0])
        after = not _UNSPACED_RE.match(term[-1])
        parts.append(
            (_BEFORE if before else "") + "(?i:" + re.escape(term) + ")" + (_AFTER if after else "")
        )
    return re.compile("|".join(parts))


_TLD_RE = re.compile(r"\.(?:com|org|net|co|io|fm|tv|ai)$", re.IGNORECASE)


def spoken_forms(names: list[str]) -> list[str]:
    """The names plus each without a trailing domain suffix: "Public.com" is said "Public"."""
    return [*names, *(_TLD_RE.sub("", n) for n in names if _TLD_RE.search(n))]


def variant_names(category: Category, sponsor: str | None, aliases: list[str]) -> list[str]:
    """The names a variant may carry to tie it to the sponsor; none for a show-only category."""
    if category in SHOW_ONLY_CATEGORIES:
        return []
    return spoken_forms([sponsor or "", *aliases])


def names_in_text(names: list[str], text: str) -> bool:
    terms = tuple(sorted({n.strip() for n in names if n and n.strip()}))
    return bool(terms) and _name_re(terms).search(text) is not None


@cache
def _seed_index() -> tuple[dict[str, int], dict[str, int]]:
    by_name = {name.lower(): i for i, (name, _, _) in enumerate(seed_data.SPONSORS)}
    by_alias = {
        a.lower(): i for i, (_, aliases, _) in enumerate(seed_data.SPONSORS) for a in aliases
    }
    return by_name, by_alias


def sponsor_name_problem(name: str, language: str) -> str | None:
    """Why a sponsor name is a common word, or None. A name on the seed list is always fine."""
    by_name, _ = _seed_index()
    if name.strip().lower() in by_name or not common_words.is_common(name, language):
        return None
    return "sponsor is a common word, not a name"


def alias_problem(alias: str, sponsor: str, language: str) -> str | None:
    """Why an alias is a common word, or None. A known alias of a listed sponsor is always fine."""
    by_name, by_alias = _seed_index()
    key = alias.strip().lower()
    if key in by_alias and by_alias[key] == by_name.get(sponsor.strip().lower()):
        return None
    if common_words.is_common(alias, language):
        return "sponsor alias is a common word, not a name"
    return None


def classify_sponsor(name: str | None) -> SponsorMatch:
    """MinusPod's _classify_sponsor against the vendored seed list."""
    if not name:
        return SponsorMatch.unknown
    lname = name.strip().lower()
    by_name, by_alias = _seed_index()
    if lname in by_name:
        return SponsorMatch.exact
    if lname in by_alias:
        return SponsorMatch.alias
    if len(lname) >= _MIN_FUZZY_CHARS and any(n in lname or lname in n for n in by_name):
        return SponsorMatch.fuzzy
    return SponsorMatch.unknown


def _reason(code: ErrorCode, field: str, message: str) -> GateReason:
    return GateReason(code=code, field=field, message=message)


def other_hash(text: str, language: str) -> str:
    """The text's hash under the stopword mode the language does not use."""
    return rules.canonical_hash(text, "xx" if language == "en" else "en")


def static_gates(sub: PatternSubmission) -> tuple[list[GateReason], Prepared | None]:
    """Run every database-free gate. Returns all failures in gate order, or the prepared record."""
    reasons: list[GateReason] = []
    language = primary_language(sub.source_language)

    # Characters
    for message in rules.validate_text_fields(
        {"text_template": sub.text_template},
        {"intro_variants": sub.intro_variants, "outro_variants": sub.outro_variants},
    ):
        field = message.split(" ", 1)[0]
        reasons.append(_reason(ErrorCode.characters, field, message))

    for field, value in (
        ("text_template", sub.text_template),
        ("sponsor", sub.sponsor or ""),
        *(("sponsor_aliases", a) for a in sub.sponsor_aliases),
        *(("intro_variants", v) for v in sub.intro_variants),
        *(("outro_variants", v) for v in sub.outro_variants),
    ):
        if mixes_scripts(value):
            message = f"{field} has a word that mixes Latin letters with Cyrillic or Greek"
            reasons.append(_reason(ErrorCode.characters, field, message))
            break

    # Length: the range is checked by the model; the canonical text must not be empty.
    canonical = rules.canonicalize_for_dedupe(sub.text_template, language)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if digest == EMPTY_HASH:
        reasons.append(
            _reason(
                ErrorCode.text_length, "text_template", "text has no letters or digits to compare"
            )
        )

    # Variants
    category = sub.category or Category.sponsor
    names = variant_names(category, sub.sponsor, sub.sponsor_aliases)
    if digest != EMPTY_HASH and not any(r.code == ErrorCode.characters for r in reasons):
        template = similarity.tokens_of(canonical, language)
        for field, items, intro in (
            ("intro_variants", sub.intro_variants, True),
            ("outro_variants", sub.outro_variants, False),
        ):
            for item in items:
                why = variants.problem(
                    item, template, language, intro, bool(names) and names_in_text(names, item)
                )
                if why:
                    reasons.append(_reason(ErrorCode.variants, field, f"a variant {why}"))
                    break

    # Tags
    unknown = [t for t in sub.sponsor_tags if t not in vocabulary()]
    if unknown:
        reasons.append(
            _reason(ErrorCode.tags, "sponsor_tags", f"unknown tags: {', '.join(unknown[:3])}")
        )
    elif sub.tier == Tier.all and not sub.sponsor_tags:
        reasons.append(
            _reason(
                ErrorCode.tags, "sponsor_tags", "the all tier needs at least one tag, or universal"
            )
        )

    # Sponsor name
    if sub.sponsor is not None:
        problem = rules.validate_sponsor_name(sub.sponsor, "sponsor")
        problem = problem or sponsor_name_problem(sub.sponsor, language)
        if problem:
            reasons.append(_reason(ErrorCode.sponsor_name, "sponsor", problem))
    for alias in sub.sponsor_aliases:
        problem = rules.validate_sponsor_name(alias, "sponsor alias")
        if problem is None and sub.sponsor is not None:
            problem = alias_problem(alias, sub.sponsor, language)
        if problem:
            reasons.append(_reason(ErrorCode.sponsor_name, "sponsor_aliases", problem))

    # Category rules
    if category in SHOW_ONLY_CATEGORIES:
        if sub.sponsor is not None or sub.sponsor_aliases:
            reasons.append(
                _reason(ErrorCode.category_rule, "sponsor", f"{category} carries no sponsor")
            )
        if sub.tier != Tier.show:
            reasons.append(
                _reason(ErrorCode.category_rule, "tier", f"{category} is for the show tier only")
            )
    elif sub.sponsor is None:
        reasons.append(
            _reason(ErrorCode.category_rule, "sponsor", f"{category} needs a sponsor name")
        )
    elif not names_in_text([sub.sponsor, *sub.sponsor_aliases], sub.text_template):
        reasons.append(
            _reason(
                ErrorCode.category_rule,
                "text_template",
                "the sponsor name or an alias must appear in the text",
            )
        )

    # PII
    for field, value in (
        ("text_template", sub.text_template),
        *(("intro_variants", v) for v in sub.intro_variants),
        *(("outro_variants", v) for v in sub.outro_variants),
    ):
        if has_pii(value):
            reasons.append(
                _reason(ErrorCode.pii, field, "contains an email address or phone number")
            )
            break

    if reasons:
        return reasons, None
    sponsor_key = rules.canonicalize_for_dedupe(sub.sponsor, language) if sub.sponsor else ""
    return [], Prepared(
        language=language,
        sponsor_key=sponsor_key,
        canonical_hash=digest,
        canonical_text=canonical,
        other_hash=other_hash(sub.text_template, language),
        tags=list(dict.fromkeys(sub.sponsor_tags)),
        sponsor_match=classify_sponsor(sub.sponsor),
    )
