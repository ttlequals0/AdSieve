"""
Votes. Confirms and flags are one concept. See docs/design.md, "Decision: votes and strikes".
"""

from typing import Self

from pydantic import Field, model_validator

from app.models.common import CommunityId, ContractModel, VoteReason, VoteValue


class VoteRequest(ContractModel):
    vote: VoteValue
    reason: VoteReason | None = Field(default=None, description="Only with a downvote.")

    @model_validator(mode="after")
    def _reason_only_on_down(self) -> Self:
        if self.reason is not None and self.vote != VoteValue.down:
            raise ValueError("reason is allowed only with a downvote")
        return self


class VoteResponse(ContractModel):
    """The same shape whether or not the downvote counted as a strike."""

    community_id: CommunityId
    vote: VoteValue
    # open: the design has no separate withdrawal route; the own submitter's downvote withdraws.
    withdrawn: bool = Field(
        description="True when the voter is the submitter and the pattern is now removed."
    )
