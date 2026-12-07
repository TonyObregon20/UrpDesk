from datetime import datetime, timezone
from zoneinfo import ZoneInfo


PERU_TIMEZONE = ZoneInfo("America/Lima")


def now_in_peru() -> datetime:
    return datetime.now(PERU_TIMEZONE)


def now_in_peru_iso() -> str:
    return now_in_peru().isoformat()


def timestamp_in_peru(value: str) -> str:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(PERU_TIMEZONE).isoformat()
