"""
Submission gates that need no database. The server validates and rejects, never cleans,
and returns reasons in the design's gate order.
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import cache

from app import seed_data
from app.models.common import Category, ErrorCode, GateReason, SponsorMatch, Tier
from app.models.patterns import (
    DroppedVariant,
    PatternSubmission,
    VariantDropReason,
    VariantSide,
)
from app.services import common_words, similarity, variants
from app.services.pii import has_pii
from app.utils import shared_rules as rules
from app.utils.variant_rules import VARIANT_CAP, collapse_duplicates

SHOW_ONLY_CATEGORIES = frozenset(
    {Category.intro, Category.outro, Category.recap, Category.interaction}
)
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
    sponsor_match: SponsorMatch
    intro_variants: list[str]
    outro_variants: list[str]
    dropped: list[DroppedVariant]


def primary_language(tag: str) -> str:
    return tag.lower().split("-")[0]


@cache
def _seed_index() -> tuple[dict[str, int], dict[str, int]]:
    by_name = {name.lower(): i for i, (name, _) in enumerate(seed_data.SPONSORS)}
    by_alias = {a.lower(): i for i, (_, aliases) in enumerate(seed_data.SPONSORS) for a in aliases}
    return by_name, by_alias


def seed_spelling(name: str) -> str | None:
    """The seed list's spelling of a sponsor name, or None when it is not on the list."""
    index = _seed_index()[0].get(name.strip().lower())
    return None if index is None else seed_data.SPONSORS[index][0]


def sponsor_name_problem(name: str, language: str) -> str | None:
    """Why a sponsor name is a common word, or None. A name on the seed list is always fine."""
    by_name, _ = _seed_index()
    if name.strip().lower() in by_name:
        return None
    if any(common_words.is_common(form, language) for form in common_words.forms(name)):
        return "sponsor is a common word, not a name"
    return None


def alias_problem(alias: str, sponsor: str, language: str) -> str | None:
    """Why an alias is too short or a common word, or None. A seed alias of its sponsor is fine."""
    by_name, by_alias = _seed_index()
    key = alias.strip().lower()
    if key in by_alias and by_alias[key] == by_name.get(sponsor.strip().lower()):
        return None
    if len(key) < common_words.MIN_ALIAS_CHARS:
        return f"sponsor alias is shorter than {common_words.MIN_ALIAS_CHARS} characters"
    forms = common_words.forms(alias)
    if any(common_words.is_common(f, language) for f in forms) or not all(
        common_words.has_real_word(f) for f in forms
    ):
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


def reason(code: ErrorCode, field: str, message: str) -> GateReason:
    return GateReason(code=code, field=field, message=message)


def sponsor_category_reasons(
    sponsor: str | None,
    aliases: list[str],
    category: Category,
    tier: Tier,
    text: str,
    language: str,
) -> list[GateReason]:
    """The sponsor name and category rule gates for a sponsor, its aliases and a category."""
    reasons: list[GateReason] = []
    if sponsor is not None:
        problem = rules.validate_sponsor_name(sponsor, "sponsor")
        problem = problem or sponsor_name_problem(sponsor, language)
        if problem:
            reasons.append(reason(ErrorCode.sponsor_name, "sponsor", problem))
    for alias in aliases:
        problem = rules.validate_sponsor_name(alias, "sponsor alias")
        if problem is None and sponsor is not None:
            problem = alias_problem(alias, sponsor, language)
        if problem:
            reasons.append(reason(ErrorCode.sponsor_name, "sponsor_aliases", problem))

    if category in SHOW_ONLY_CATEGORIES:
        if sponsor is not None or aliases:
            reasons.append(
                reason(ErrorCode.category_rule, "sponsor", f"{category} carries no sponsor")
            )
        if tier != Tier.show:
            reasons.append(
                reason(ErrorCode.category_rule, "tier", f"{category} is for the show tier only")
            )
    elif sponsor is None:
        reasons.append(
            reason(ErrorCode.category_rule, "sponsor", f"{category} needs a sponsor name")
        )
    elif not rules.names_in_text([sponsor, *aliases], text):
        reasons.append(
            reason(
                ErrorCode.category_rule,
                "text_template",
                "the sponsor name or an alias must appear in the text",
            )
        )
    return reasons


def sponsor_text_reasons(sponsor: str | None) -> list[GateReason]:
    """The character and PII gates for a sponsor name alone, for a change outside a submission."""
    if sponsor and (mixes_scripts(sponsor) or has_pii(sponsor)):
        return [reason(ErrorCode.characters, "sponsor", "sponsor has unusable text")]
    return []


def sponsor_identity(sponsor: str | None, language: str) -> tuple[str, SponsorMatch]:
    """The stored sponsor key and seed-list match of a sponsor name."""
    return sponsor_key_of(sponsor, language), classify_sponsor(sponsor)


def sponsor_key_of(sponsor: str | None, language: str) -> str:
    """The stored sponsor key: canonical text of the name, empty without one."""
    return rules.canonicalize_for_dedupe(sponsor, language) if sponsor else ""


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
        reasons.append(reason(ErrorCode.characters, field, message))

    for field, value in (
        ("text_template", sub.text_template),
        ("sponsor", sub.sponsor or ""),
        *(("sponsor_aliases", a) for a in sub.sponsor_aliases),
        *(("intro_variants", v) for v in sub.intro_variants),
        *(("outro_variants", v) for v in sub.outro_variants),
    ):
        if mixes_scripts(value):
            message = f"{field} has a word that mixes Latin letters with Cyrillic or Greek"
            reasons.append(reason(ErrorCode.characters, field, message))
            break

    # Length: the range is checked by the model; the canonical text must not be empty.
    canonical, other_canonical = rules.canonical_forms(sub.text_template, language)
    if not canonical:
        reasons.append(
            reason(
                ErrorCode.text_length, "text_template", "text has no letters or digits to compare"
            )
        )

    # Variants: duplicates collapse, then each failing variant is dropped; only the cap refuses.
    kept: dict[VariantSide, list[str]] = {VariantSide.intro: [], VariantSide.outro: []}
    dropped: list[DroppedVariant] = []
    category = sub.category or Category.sponsor
    if canonical and not any(r.code == ErrorCode.characters for r in reasons):
        template = similarity.tokens_of(canonical, language)
        for side, items in (
            (VariantSide.intro, sub.intro_variants),
            (VariantSide.outro, sub.outro_variants),
        ):
            distinct, copies = collapse_duplicates(items, language)
            dropped += [
                DroppedVariant(side=side, index=i, reason=VariantDropReason.duplicate)
                for i in copies
            ]
            if len(distinct) > VARIANT_CAP:
                message = f"more than {VARIANT_CAP} distinct variants"
                reasons.append(reason(ErrorCode.variants, f"{side}_variants", message))
                continue
            for index, item, folded in distinct:
                why = variants.problem(item, folded, template, language)
                if why:
                    dropped.append(DroppedVariant(side=side, index=index, reason=why))
                else:
                    kept[side].append(item)

    reasons += sponsor_category_reasons(
        sub.sponsor, sub.sponsor_aliases, category, sub.tier, sub.text_template, language
    )

    # PII
    for field, value in (
        ("text_template", sub.text_template),
        *(("intro_variants", v) for v in sub.intro_variants),
        *(("outro_variants", v) for v in sub.outro_variants),
        ("sponsor", sub.sponsor or ""),
        *(("sponsor_aliases", v) for v in sub.sponsor_aliases),
    ):
        if has_pii(value):
            reasons.append(
                reason(ErrorCode.pii, field, "contains an email address or phone number")
            )
            break

    if reasons:
        return reasons, None
    sponsor_key, sponsor_match = sponsor_identity(sub.sponsor, language)
    return [], Prepared(
        language=language,
        sponsor_key=sponsor_key,
        canonical_hash=rules.hash_canonical(canonical),
        canonical_text=canonical,
        other_hash=rules.hash_canonical(other_canonical),
        sponsor_match=sponsor_match,
        intro_variants=kept[VariantSide.intro],
        outro_variants=kept[VariantSide.outro],
        dropped=sorted(dropped, key=lambda d: (d.side != VariantSide.intro, d.index)),
    )
