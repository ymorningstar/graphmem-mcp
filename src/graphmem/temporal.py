"""UTC ISO-8601 normalization so stored strings sort like instants."""

from __future__ import annotations

from datetime import datetime, timezone

MIN_YEAR = 1970
MAX_YEAR = 2100


class TemporalError(ValueError):
    pass


def normalize_timestamp(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TemporalError("timestamp must be a non-empty ISO-8601 string")
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise TemporalError(f"invalid ISO-8601 timestamp {value!r}: {exc}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    parsed = parsed.astimezone(timezone.utc)
    if not MIN_YEAR <= parsed.year <= MAX_YEAR:
        raise TemporalError(f"timestamp {value!r} is outside {MIN_YEAR}-{MAX_YEAR}")
    return parsed.strftime("%Y-%m-%dT%H:%M:%S+00:00")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
