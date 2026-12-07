"""
Sponsors with an accepted pattern. See docs/design.md, "Decision: sponsor list".
"""

from pydantic import Field

from app.models.common import ContractModel
from app.utils.shared_rules import MAX_SPONSOR_NAME_CHARS


class SponsorEntry(ContractModel):
    name: str = Field(
        min_length=1,
        max_length=MAX_SPONSOR_NAME_CHARS,
        description="Display spelling: the seed list's when the sponsor is on it, else the most used.",
    )
    aliases: list[str] = Field(
        max_length=20,
        description="Aliases of its visible patterns, deduplicated, sorted, at most 20.",
    )
    patterns: int = Field(ge=1, description="Visible patterns for this sponsor.")
    seed: bool = Field(description="The name is on the vendored seed list.")


class SponsorsResponse(ContractModel):
    sponsors: list[SponsorEntry] = Field(
        max_length=2000, description="Sorted by name, case-insensitively. At most 2000."
    )
