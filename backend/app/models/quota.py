"""
The caller's daily write caps. See docs/design.md, "Decision: abuse limits".
"""

from pydantic import AwareDatetime, Field

from app.models.common import ContractModel, RateKind, RateScope


class QuotaLimit(ContractModel):
    kind: RateKind
    scope: RateScope
    limit: int = Field(ge=0, description="The daily cap. 0 refuses every write of this kind.")
    used: int = Field(ge=0, description="Counted today, UTC.")
    remaining: int = Field(ge=0, description="Writes left under this cap today.")
    resets_at: AwareDatetime = Field(
        description="The next UTC midnight, when the counters restart."
    )


class QuotaResponse(ContractModel):
    limits: list[QuotaLimit] = Field(
        description="Every cap that can refuse the caller: submissions and votes per submitter and "
        "per IP hash, then the network's attempts. A write is refused when any has no room."
    )
