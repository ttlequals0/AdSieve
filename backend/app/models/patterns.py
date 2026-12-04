"""
Pattern submission and the public pattern shape.

See docs/design.md, "Decision: submission", "Decision: dedupe" and "Decision: tiers".
"""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import AwareDatetime, BeforeValidator, Field, StringConstraints, model_validator

from app.models.common import (
    AVG_DURATION_MAX_S,
    MAX_TAGS,
    TEXT_MAX_CHARS,
    TEXT_MIN_CHARS,
    VARIANT_RAW_MAX,
    Category,
    CommunityId,
    ContractModel,
    Language,
    LanguageTag,
    ScopeId,
    Sha256Hex,
    Tag,
    Tier,
)
from app.utils.shared_rules import MAX_ALIASES, MAX_SPONSOR_NAME_CHARS, NAME_PUNCTUATION
from app.utils.variant_rules import VARIANT_CAP

_UUID_RE = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
ShowGuid = Annotated[
    str,
    BeforeValidator(lambda v: v.lower() if isinstance(v, str) else v),
    StringConstraints(pattern=_UUID_RE),
]
SponsorText = Annotated[str, StringConstraints(max_length=MAX_SPONSOR_NAME_CHARS)]
Phrase = Annotated[str, StringConstraints(max_length=TEXT_MAX_CHARS)]
_NAME_PUNCT = " ".join(sorted(NAME_PUNCTUATION))


class PatternSubmission(ContractModel):
    """One pattern. The server assigns `community_id`; the client never sends one."""

    text_template: str = Field(
        min_length=TEXT_MIN_CHARS,
        max_length=TEXT_MAX_CHARS,
        description="Cleaned ad text. Character rules: see app.utils.shared_rules.",
    )
    intro_variants: list[Phrase] = Field(
        default_factory=list,
        max_length=VARIANT_RAW_MAX,
        description=(
            f"At most {VARIANT_CAP} distinct after duplicates collapse. A variant that fails "
            "a quality check is dropped and listed in `dropped_variants`."
        ),
    )
    outro_variants: list[Phrase] = Field(
        default_factory=list,
        max_length=VARIANT_RAW_MAX,
        description="Same rules as `intro_variants`, matched at the end of the ad.",
    )
    avg_duration: float | None = Field(default=None, gt=0, le=AVG_DURATION_MAX_S)
    category: Category | None = None
    sponsor: SponsorText | None = Field(
        default=None,
        description=(
            f"At most {MAX_SPONSOR_NAME_CHARS} characters. Punctuation allowed: {_NAME_PUNCT}. "
            "Required for sponsor, cross_promo and self_promo; absent for the other categories."
        ),
    )
    sponsor_aliases: list[SponsorText] = Field(default_factory=list, max_length=MAX_ALIASES)
    sponsor_tags: list[Tag] = Field(
        default_factory=list,
        max_length=MAX_TAGS,
        description="Vocabulary tags. At least one, or `universal`, for the all tier.",
    )
    source_language: LanguageTag
    tier: Tier
    network_id: ScopeId | None = None
    ad_platform_id: ScopeId | None = None
    show_guid: ShowGuid | None = Field(
        default=None,
        description="Upstream podcast:guid, a UUID; upper case is folded to lower. Show tier only.",
    )
    variant_of: CommunityId | None = None
    canonical_hash: Sha256Hex | None = Field(
        default=None,
        description="Advisory only. The server recomputes it on its own Unicode data.",
    )
    submitted_app_version: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _tier_fields(self) -> Self:
        want = {
            Tier.network: "network_id",
            Tier.ad_platform: "ad_platform_id",
            Tier.show: "show_guid",
        }
        for tier, name in want.items():
            if (self.tier == tier) != (getattr(self, name) is not None):
                raise ValueError(f"{name} is required for, and only for, the {tier} tier")
        return self


class SubmitResult(StrEnum):
    created = "created"
    variant = "variant"
    duplicate = "duplicate"


class VariantSide(StrEnum):
    intro = "intro"
    outro = "outro"


class VariantDropReason(StrEnum):
    duplicate = "duplicate"
    too_short = "too_short"
    no_words = "no_words"
    too_few_words = "too_few_words"
    no_overlap = "no_overlap"


class DroppedVariant(ContractModel):
    """A submitted variant the server did not keep. `index` is its place in the submitted list."""

    side: VariantSide
    index: int = Field(ge=0)
    reason: VariantDropReason


class SubmitResponse(ContractModel):
    result: SubmitResult
    community_id: CommunityId = Field(
        description=(
            "The new pattern, or the existing one for `duplicate`. A shadowbanned "
            "submitter gets a `created` result with an ID that is never published."
        )
    )
    canonical_hash: Sha256Hex = Field(description="The server's hash; authoritative.")
    variant_of: CommunityId | None = None
    dropped_variants: list[DroppedVariant] = Field(
        default_factory=list,
        description=(
            "Variants that were not kept: a duplicate, or one that failed a quality check. "
            "The pattern is accepted either way. Empty when nothing was dropped."
        ),
    )


class PublicPattern(ContractModel):
    """A published pattern as sync and show lookup return it."""

    community_id: CommunityId
    text_template: str
    intro_variants: list[str] = Field(max_length=VARIANT_CAP)
    outro_variants: list[str] = Field(max_length=VARIANT_CAP)
    avg_duration: float | None
    category: Category | None
    sponsor: str | None
    sponsor_aliases: list[str]
    sponsor_tags: list[str]
    source_language: Language
    tier: Tier
    network_id: ScopeId | None = None
    ad_platform_id: ScopeId | None = None
    variant_of: CommunityId | None = None
    created_at: AwareDatetime
    last_confirmed_at: AwareDatetime
    upvotes: int = Field(ge=0)
