"""
Show-tier lookup by hash prefix. See docs/design.md, "Decision: show tier".
"""

from pydantic import Field

from app.models.common import ContractModel, HashPrefix, Sha256Hex
from app.models.patterns import PublicPattern


class ShowEntry(ContractModel):
    show_hash: Sha256Hex = Field(description="Full SHA-256 of the show guid.")
    patterns: list[PublicPattern]


class ShowsResponse(ContractModel):
    prefix: HashPrefix
    shows: list[ShowEntry] = Field(
        description="Every show in the bucket. Keep your own, drop the rest."
    )
