"""
Admin API models. See docs/design.md, "Decision: moderation".
"""

from enum import StrEnum
from typing import Self

from pydantic import AwareDatetime, Field, model_validator

from app.models.ad_scopes import AdScope, Signature
from app.models.common import (
    MAX_SIGNATURES,
    Category,
    CommunityId,
    ContractModel,
    PatternStatus,
    PublicSubmitterId,
    RemovalReason,
    ScopeId,
    Sha256Hex,
    SponsorMatch,
    VoteReason,
    VoteValue,
)
from app.models.patterns import PublicPattern, SponsorText


class AdminPattern(PublicPattern):
    status: PatternStatus
    removal_reason: RemovalReason | None = None
    locked: bool
    submitter: PublicSubmitterId
    sponsor_match: SponsorMatch
    canonical_hash: Sha256Hex
    show_hash: Sha256Hex | None = None
    counted_strikes: int = Field(ge=0)
    downvotes: int = Field(ge=0)


class AdminPatternList(ContractModel):
    patterns: list[AdminPattern]
    # open: the design names the filters but not the paging.
    next_after: CommunityId | None = Field(
        default=None, description="Pass as `after` for the next page."
    )


class RemoveRequest(ContractModel):
    reason: RemovalReason
    note: str | None = Field(default=None, max_length=500)  # open: no note field in the design

    @model_validator(mode="after")
    def _admin_reasons(self) -> Self:
        if self.reason in (RemovalReason.strikes, RemovalReason.withdrawn):
            raise ValueError("strikes and withdrawn are set by the server only")
        return self


class LinkKind(StrEnum):
    duplicate = "duplicate"
    variant = "variant"


class LinkRequest(ContractModel):
    kind: LinkKind
    target: CommunityId = Field(description="The pattern this one duplicates or varies.")
    remove_duplicate: bool = Field(
        default=False,
        description="Atomically remove an unlocked duplicate after linking it to an active target.",
    )

    @model_validator(mode="after")
    def _removal_kind(self) -> Self:
        if self.remove_duplicate and self.kind != LinkKind.duplicate:
            raise ValueError("remove_duplicate requires a duplicate link")
        return self


class CorrectRequest(ContractModel):
    """The fields to change; one that is absent stays as it is. `sponsor: null` clears the sponsor."""

    sponsor: SponsorText | None = Field(
        default=None, description="The corrected sponsor name, under the submission rules."
    )
    category: Category | None = Field(default=None, description="The corrected category.")

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if not self.model_fields_set & {"sponsor", "category"}:
            raise ValueError("send a sponsor, a category or both")
        if "category" in self.model_fields_set and self.category is None:
            raise ValueError("category cannot be cleared")
        return self


class PatternActionResponse(ContractModel):
    """The pattern after a remove, restore, lock, unlock or link."""

    pattern: AdminPattern


class ShadowbanRequest(ContractModel):
    banned: bool
    purge: bool = Field(default=False, description="With a ban: also remove what was published.")
    restore: bool = Field(default=False, description="With an unban: publish what was held back.")

    @model_validator(mode="after")
    def _flags(self) -> Self:
        if self.purge and not self.banned:
            raise ValueError("purge applies to a ban")
        if self.restore and self.banned:
            raise ValueError("restore applies to an unban")
        return self


class ShadowbanResponse(ContractModel):
    shadowbanned: bool
    purged: int = Field(ge=0)
    restored: int = Field(ge=0)


class SubmitterSubmission(ContractModel):
    community_id: CommunityId
    status: PatternStatus
    created_at: AwareDatetime


class SubmitterVote(ContractModel):
    community_id: CommunityId
    value: VoteValue
    reason: VoteReason | None = None
    counted: bool
    hidden: bool
    created_at: AwareDatetime
    # open: the design says "votes for one submitter", not whether the IP hash shows.
    ip_hash: Sha256Hex = Field(
        description="The hash of the reduced network: an IPv6 /48 since contract 0.9.0. "
        "A hash from an earlier /64 matches nothing now."
    )


class SubmitterDetail(ContractModel):
    public_id: PublicSubmitterId
    role: str | None = Field(description="Unused for now.")
    shadowbanned: bool
    first_seen: AwareDatetime
    submissions: list[SubmitterSubmission]
    votes: list[SubmitterVote]


class SubmissionCounts(ContractModel):
    active: int = Field(ge=0)
    hidden: int = Field(ge=0)
    removed: int = Field(ge=0)
    archived: int = Field(ge=0)


class SubmitterSummary(ContractModel):
    public_id: PublicSubmitterId
    role: str | None = Field(description="`seed` for the reserved submitter of the imported seed.")
    shadowbanned: bool
    shadowbanned_at: AwareDatetime | None = Field(
        default=None, description="When the ban was set. Null while not banned."
    )
    first_seen: AwareDatetime
    submissions: SubmissionCounts = Field(description="Their patterns, by status.")
    votes_cast: int = Field(ge=0, description="Votes they hold now. An undone vote is not kept.")


class SubmitterList(ContractModel):
    submitters: list[SubmitterSummary]
    next_after: PublicSubmitterId | None = Field(
        default=None, description="Pass as `after` for the next page."
    )


class ScopeKind(StrEnum):
    network = "network"
    ad_platform = "ad_platform"


class ScopeAction(StrEnum):
    add = "add"
    approve = "approve"
    retire = "retire"
    refresh = "refresh"


class ScopeState(StrEnum):
    candidate = "candidate"
    published = "published"
    retired = "retired"


class ScopeCandidate(ContractModel):
    kind: ScopeKind
    id: ScopeId
    name: str
    signatures: list[Signature] = Field(max_length=MAX_SIGNATURES)
    active_show_count: int = Field(ge=0)


class AdminAdScopes(ContractModel):
    ad_scopes_version: int = Field(ge=1)
    ad_platforms: list[AdScope]
    networks: list[AdScope]
    candidates: list[ScopeCandidate] = Field(description="Proposed, not yet published.")


class AdScopeActionRequest(ContractModel):
    action: ScopeAction
    kind: ScopeKind
    id: ScopeId
    name: str | None = Field(default=None, min_length=1, max_length=80)
    signatures: list[Signature] | None = Field(default=None, max_length=MAX_SIGNATURES)
    active_show_count: int | None = Field(default=None, ge=0)
    retired: bool | None = None

    @model_validator(mode="after")
    def _add_needs_details(self) -> Self:
        if self.action == ScopeAction.add and (self.name is None or self.signatures is None):
            raise ValueError("add needs name and signatures")
        if self.action == ScopeAction.refresh and self.active_show_count is None:
            raise ValueError("refresh needs active_show_count")
        if self.retired is not None and self.action != ScopeAction.refresh:
            raise ValueError("retired applies only to refresh")
        return self


class ShowArchiveRequest(ContractModel):
    archived: bool


class ShowArchiveResponse(ContractModel):
    show_hash: Sha256Hex
    archived: bool
    changed: int = Field(ge=0)


class AdScopeActionResponse(ContractModel):
    ad_scopes_version: int = Field(ge=1)
    kind: ScopeKind
    id: ScopeId
    state: ScopeState
