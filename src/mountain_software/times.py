"""Times, one rule for the whole project: UTC, stored as text like ``2026-12-25T06:00:00Z``.

This text sorts in time order, so SQL can compare it directly. A time without a zone is refused:
guessing its zone would shift the weather by six or seven hours in Alberta, and nothing would look wrong.
"""

from __future__ import annotations

from datetime import UTC, datetime

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def as_utc(t: datetime) -> datetime:
    """The same moment in UTC. ``ValueError`` when ``t`` has no time zone."""
    if t.tzinfo is None:
        raise ValueError(f"time without a time zone: {t.isoformat()} (use UTC)")
    return t.astimezone(UTC)


def to_text(t: datetime) -> str:
    """A time as the database stores it, to the second."""
    return as_utc(t).strftime(FORMAT)


def from_text(text: str) -> datetime:
    """A stored time back as a UTC ``datetime``. ``ValueError`` for any other form."""
    return datetime.strptime(text, FORMAT).replace(tzinfo=UTC)
