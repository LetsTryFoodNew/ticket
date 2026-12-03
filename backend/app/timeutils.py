"""Time helpers.

Rule: store every datetime as timezone-aware UTC.
Convert to IST only when showing it to a person (API output, emails).
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.config import settings


def now_utc() -> datetime:
    """Current time, timezone-aware, in UTC."""
    return datetime.now(timezone.utc)


def local_zone() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def as_utc(value: datetime) -> datetime:
    """Make a datetime timezone-aware UTC (SQLite gives back naive datetimes)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def to_local(value: datetime) -> datetime:
    """UTC -> IST, for display."""
    return as_utc(value).astimezone(local_zone())


def iso_local(value: datetime | None) -> str | None:
    """ISO 8601 string in IST, e.g. 2026-12-20T19:00:00+05:30."""
    if value is None:
        return None
    return to_local(value).isoformat()


def pretty_datetime(value: datetime) -> str:
    """e.g. '20 Dec 2026, 7:00 PM' (IST), for emails and the ticket image."""
    local = to_local(value)
    hour12 = local.strftime("%I").lstrip("0") or "12"
    return f"{local.day} {local.strftime('%b %Y')}, {hour12}:{local.strftime('%M %p')}"


def pretty_time(value: datetime) -> str:
    """e.g. '7:42 PM' (IST), for the gate screen."""
    local = to_local(value)
    hour12 = local.strftime("%I").lstrip("0") or "12"
    return f"{hour12}:{local.strftime('%M %p')}"
