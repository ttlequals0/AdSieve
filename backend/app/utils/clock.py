"""
Timestamp text as the database stores it.
"""

from datetime import UTC, datetime


def iso(moment: datetime) -> str:
    """UTC, second precision, with a Z suffix."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def day_window(moment: datetime) -> str:
    """The UTC date, the daily rate-counter window."""
    return moment.astimezone(UTC).strftime("%Y-%m-%d")


def hour_window(moment: datetime) -> str:
    """The UTC hour, the hourly notification window."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H")
