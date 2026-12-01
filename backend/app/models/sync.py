"""
Catalog sync by cursor. See docs/design.md, "Decision: sync".
"""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from app.models.common import CommunityId, ContractModel, RemovalReason
from app.models.patterns import PublicPattern


class ChangeOp(StrEnum):
    upsert = "upsert"
    remove = "remove"


class UpsertChange(ContractModel):
    seq: int = Field(ge=1)
    op: Literal[ChangeOp.upsert]
    community_id: CommunityId
    pattern: PublicPattern


class RemoveChange(ContractModel):
    seq: int = Field(ge=1)
    op: Literal[ChangeOp.remove]
    community_id: CommunityId
    reason: RemovalReason = Field(description="Clients show it on a protected row.")


Change = Annotated[UpsertChange | RemoveChange, Field(discriminator="op")]


class ChangesResponse(ContractModel):
    changes: list[Change]
    next: int = Field(ge=0, description="Store as the cursor; pass as `since` next time.")
    has_more: bool
    vocabulary_version: int = Field(ge=1)
    ad_scopes_version: int = Field(ge=1, description="Fetch /v1/ad-scopes when it moves.")
