"""
Contract building blocks: version, enums, field types, errors. Every model forbids unknown
fields; clients ignore unknown response fields.
"""

from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

# Bump on any change to openapi.json or the fixtures. See contract/README.md.
CONTRACT_VERSION = "0.13.0"

# Limits from docs/design.md, "Decision: submission" and "Decision: abuse limits".
TEXT_MIN_CHARS = 50
TEXT_MAX_CHARS = 3500
AVG_DURATION_MAX_S = 300
BODY_MAX_BYTES = 16 * 1024
VARIANT_CAP = 5  # MinusPod's VARIANT_CAP in pattern_variants.py, counted on distinct variants
VARIANT_RAW_MAX = (
    500  # a list longer than this is refused unread; duplicates collapse first below it
)
MAX_TAGS = 10  # open: the design sets no tag cap
MAX_SIGNATURES = 20  # open: the design sets no signature cap
INSTANCE_ID_HEADER = "X-Instance-ID"  # the instance ID travels in this header

_HEX64 = r"^[0-9a-f]{64}$"
_UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

CommunityId = Annotated[
    str,
    StringConstraints(pattern=_UUID),
    Field(description="Server-assigned pattern ID (UUID, lowercase)."),
]
Sha256Hex = Annotated[str, StringConstraints(pattern=_HEX64)]
InstanceId = Annotated[
    str,
    StringConstraints(pattern=_HEX64),
    Field(description="Private instance ID: 32 random bytes, hex encoded. Never logged."),
]
PublicSubmitterId = Annotated[
    str,
    StringConstraints(pattern=_HEX64),
    Field(description="SHA-256 of the private instance ID."),
]
HashPrefix = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9a-f]{4}$"),
    Field(description="First 4 hex characters of SHA-256 of the show guid."),
]
ScopeId = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z0-9_]{1,40}$"),
    Field(description="Permanent ad scope ID: lowercase letters, digits, underscores."),
]
Language = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z]{2,3}$"),
    Field(description="Lowercased primary language subtag, as stored and compared."),
]
# MinusPod's tag shape (valid_language) is accepted, so any two or three letters pass; the
# lowercased primary subtag is stored. No ISO 639 list exists in MinusPod's shared code to import.
LanguageTag = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}$"),
    Field(
        description="Language tag such as en, yue or pt-BR. The server keeps the lowercased primary subtag."
    ),
]
Tag = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Category(StrEnum):
    """MinusPod's SEGMENT_CATEGORIES."""

    sponsor = "sponsor"
    cross_promo = "cross_promo"
    self_promo = "self_promo"
    interaction = "interaction"
    intro = "intro"
    outro = "outro"
    recap = "recap"


class Tier(StrEnum):
    all = "all"
    network = "network"
    ad_platform = "ad_platform"
    show = "show"


class SyncTier(StrEnum):
    """Tiers served by /v1/changes. The show tier is fetched by hash prefix instead."""

    all = "all"
    network = "network"
    ad_platform = "ad_platform"


class PatternStatus(StrEnum):
    active = "active"
    hidden = "hidden"
    removed = "removed"
    archived = "archived"  # the design reserves it for a dead show's patterns; nothing sets it yet


class RemovalReason(StrEnum):
    strikes = "strikes"
    withdrawn = "withdrawn"
    takedown = "takedown"
    # open: the design names only takedown; the rest are a proposed fixed list.
    duplicate = "duplicate"
    abuse = "abuse"
    other = "other"


class SponsorMatch(StrEnum):
    """MinusPod's _classify_sponsor values."""

    exact = "exact"
    alias = "alias"
    fuzzy = "fuzzy"
    unknown = "unknown"


class VoteValue(StrEnum):
    up = "up"
    down = "down"
    undo = "undo"


class VoteReason(StrEnum):
    false_positive = "false_positive"
    wrong_sponsor = "wrong_sponsor"
    not_an_ad = "not_an_ad"
    contaminated_text = "contaminated_text"
    other = "other"


class RateKind(StrEnum):
    submissions = "submissions"
    votes = "votes"
    attempts = "attempts"


class RateScope(StrEnum):
    # open: the design's 429 example shows "instance"; the caps are per submitter and per IP hash.
    submitter = "submitter"
    ip_hash = "ip_hash"


class ErrorCode(StrEnum):
    """Every machine-readable error code the API returns."""

    # Request-level
    invalid_request = "invalid_request"
    invalid_instance_id = "invalid_instance_id"
    payload_too_large = "payload_too_large"
    length_required = "length_required"
    unauthorized = "unauthorized"
    not_found = "not_found"
    invalid_state = "invalid_state"
    cursor_expired = "cursor_expired"
    rate_limited = "rate_limited"
    unavailable = "unavailable"
    internal_error = "internal_error"
    # Submission refusal (422) and the gate reasons inside it
    rejected = "rejected"
    shape_invalid = "shape_invalid"
    characters = "characters"
    text_length = "text_length"
    variants = "variants"
    duration = "duration"
    language = "language"
    category = "category"
    tags = "tags"
    sponsor_name = "sponsor_name"
    category_rule = "category_rule"
    pii = "pii"
    variant_link = "variant_link"
    tier = "tier"
    taken_down = "taken_down"
    previously_removed = "previously_removed"


class GateReason(ContractModel):
    code: ErrorCode
    field: str | None = Field(default=None, description="Request field the reason is about.")
    message: str


class ErrorResponse(ContractModel):
    """The one error body. `code` is stable; `message` is for people."""

    code: ErrorCode
    message: str
    reasons: list[GateReason] | None = Field(default=None, description="Present on `rejected`.")
    # Present on `rate_limited`, with the Retry-After header.
    kind: RateKind | None = None
    scope: RateScope | None = None
    limit: int | None = None
    retry_at: AwareDatetime | None = None
    retry_after: int | None = Field(default=None, description="Seconds.")
    # Present on `cursor_expired`.
    oldest_seq: int | None = Field(
        default=None, description="Compaction floor. open: the design names only the 410."
    )
