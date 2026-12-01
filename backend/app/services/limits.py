"""
Abuse caps and strike rules, held in one place.

Defaults are the design's values (docs/design.md, "Decision: abuse limits" and
"Decision: votes and strikes"). The `settings` table overrides them without a
deploy; migration 0001 seeds the same values.
"""

from dataclasses import dataclass, fields

from app.core.database import Database

SETTING_KEYS = (
    "cap_submissions_per_submitter",
    "cap_votes_per_submitter",
    "cap_submissions_per_ip_hash",
    "cap_votes_per_ip_hash",
    "strike_threshold",
    "hidden_retention_days",
)


@dataclass(frozen=True)
class Limits:
    cap_submissions_per_submitter: int = 50
    cap_votes_per_submitter: int = 200
    cap_submissions_per_ip_hash: int = 100
    cap_votes_per_ip_hash: int = 400
    strike_threshold: int = 3
    hidden_retention_days: int = 90


async def load_limits(db: Database) -> Limits:
    """One statement: the settings rows over the design defaults."""
    marks = ", ".join("?" for _ in SETTING_KEYS)
    rows = await db.fetch_all(
        f"SELECT key, value FROM settings WHERE key IN ({marks})", list(SETTING_KEYS)
    )
    known = {f.name for f in fields(Limits)}
    return Limits(**{r["key"]: int(r["value"]) for r in rows if r["key"] in known})
