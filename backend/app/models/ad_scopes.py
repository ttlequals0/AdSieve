"""
Published networks and ad platforms. See docs/design.md, "Decision: ad scopes".
"""

from typing import Annotated

from pydantic import AwareDatetime, Field, StringConstraints

from app.models.common import MAX_SIGNATURES, ContractModel, ScopeId

Signature = Annotated[str, StringConstraints(min_length=1, max_length=100)]  # open: no length set


class AdScope(ContractModel):
    id: ScopeId
    name: str = Field(min_length=1, max_length=80)  # open: no length set
    signatures: list[Signature] = Field(max_length=MAX_SIGNATURES)
    added_in: int = Field(ge=1, description="The ad_scopes_version that added the entry.")
    retired: bool


class AdScopesResponse(ContractModel):
    ad_scopes_version: int = Field(ge=1)
    published_at: AwareDatetime
    ad_platforms: list[AdScope]
    networks: list[AdScope]
