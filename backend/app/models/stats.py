"""
Network totals over what the sync feed exposes. See docs/design.md, "Decision: network stats".
"""

import datetime as dt

from pydantic import AwareDatetime, Field

from app.models.common import Category, ContractModel, Tier


class DayCount(ContractModel):
    date: dt.date = Field(description="UTC date.")
    patterns: int = Field(ge=0, description="Visible patterns created on that date.")


class LatestChange(ContractModel):
    seq: int = Field(
        ge=0,
        description="The head of the change log: the cursor a full sync ends on. 0 when empty.",
    )
    at: AwareDatetime | None = Field(
        description="When that change was logged, or null when the log is empty."
    )


class StatsResponse(ContractModel):
    patterns: int = Field(ge=0, description="Patterns a client can sync (active, not show tier).")
    by_tier: dict[Tier, int] = Field(
        description="The sync feed's tiers; the show tier is not in the feed."
    )
    by_category: dict[Category, int] = Field(description="A missing category counts as sponsor.")
    sponsors: int = Field(
        ge=0,
        description="Distinct sponsors, as `GET /v1/sponsors` lists them, but not capped at its 2,000.",
    )
    shows: int = Field(ge=0, description="Shows with at least one active show-tier pattern.")
    contributors: int = Field(
        ge=0,
        description="Distinct submitters with at least one active pattern, show tier included; "
        "the seed import is not counted. One total, no per-submitter data.",
    )
    active_users: int = Field(
        ge=0,
        description="Submitters that have taken part, each counted once: one with a pattern in any "
        "status but hidden or a vote not stored hidden, ever. The seed import is not counted.",
    )
    added_per_day: list[DayCount] = Field(
        description="The last 7 UTC days, oldest first, today last."
    )
    latest_change: LatestChange
    version: str = Field(description="Server version.")
    contract_version: str = Field(description="Client contract version.")
