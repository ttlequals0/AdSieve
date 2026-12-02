"""
Abuse caps and strike rules in one place. A row in the `settings` table overrides a default
without a deploy; the dataclass holds the only defaults, and a missing row falls back to them.
"""

from dataclasses import dataclass, fields

from app.core.database import Row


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


SETTING_KEYS = tuple(f.name for f in fields(Limits))
_DEFAULTS = {f.name: f.default for f in fields(Limits)}


def settings_value(key: str) -> str:
    """An SQL expression for the integer setting `key`, or its default when the row is absent."""
    return (
        f"COALESCE((SELECT CAST(value AS INTEGER) FROM settings WHERE key = '{key}'), "  # noqa: S608 - interpolates fixed constants only, never input
        f"{_DEFAULTS[key]})"
    )


# The settings as columns of another query, so a request reads them without its own round trip.
LIMIT_COLUMNS = ", ".join(f"{settings_value(k)} AS {k}" for k in SETTING_KEYS)


def limits_from_row(row: Row) -> Limits:
    return Limits(**{k: int(row[k]) for k in SETTING_KEYS})
