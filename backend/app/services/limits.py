"""
Abuse caps and strike rules, held in one place.

Defaults are the design's values (docs/design.md, "Decision: abuse limits" and
"Decision: votes and strikes"). The `settings` table overrides them without a
deploy; migration 0001 seeds the same values.
"""

from dataclasses import dataclass, fields

from app.core.database import Database, Row

SETTING_KEYS = (
    "cap_submissions_per_submitter",
    "cap_votes_per_submitter",
    "cap_submissions_per_ip_hash",
    "cap_votes_per_ip_hash",
    "strike_threshold",
    "hidden_retention_days",
    "cap_attempts_per_ip_hash",
)


@dataclass(frozen=True)
class Limits:
    cap_submissions_per_submitter: int = 50
    cap_votes_per_submitter: int = 200
    cap_submissions_per_ip_hash: int = 100
    cap_votes_per_ip_hash: int = 400
    strike_threshold: int = 3
    hidden_retention_days: int = 90
    # open: the design sets no attempt cap; this is above the 500 writes a network may make a day.
    cap_attempts_per_ip_hash: int = 1000


# The settings as columns of another query, so a request reads them without its own round trip.
LIMIT_COLUMNS = ", ".join(
    f"(SELECT value FROM settings WHERE key = '{k}') AS {k}"  # noqa: S608 - interpolates fixed constants only, never input
    for k in SETTING_KEYS  # noqa: S608 - interpolates fixed constants only, never input
)


def limits_from_row(row: Row | None) -> Limits:
    known = {f.name for f in fields(Limits)}
    return Limits(**{k: int(v) for k, v in (row or {}).items() if k in known and v is not None})


async def load_limits(db: Database) -> Limits:
    """One statement: the settings rows over the design defaults."""
    marks = ", ".join("?" for _ in SETTING_KEYS)
    rows = await db.fetch_all(
        f"SELECT key, value FROM settings WHERE key IN ({marks})",  # noqa: S608 - interpolates fixed constants only, never input
        list(SETTING_KEYS),  # noqa: S608 - interpolates fixed constants only, never input
    )
    known = {f.name for f in fields(Limits)}
    return Limits(**{r["key"]: int(r["value"]) for r in rows if r["key"] in known})
