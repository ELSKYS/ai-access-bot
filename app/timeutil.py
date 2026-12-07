"""Time utilities. All timestamps are UTC epoch seconds; quota day uses Asia/Shanghai."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def now_ts() -> int:
    return int(time.time())


def usage_date(ts: int, tz_name: str = "Asia/Shanghai") -> str:
    """Compute calendar YYYY-MM-DD in the given timezone (never UTC date())."""
    dt = datetime.fromtimestamp(ts, tz=ZoneInfo(tz_name))
    return dt.date().isoformat()


def fmt_local(ts: int | None, tz_name: str = "Asia/Shanghai") -> str:
    if ts is None:
        return "-"
    dt = datetime.fromtimestamp(ts, tz=ZoneInfo(tz_name))
    return dt.strftime("%Y-%m-%d %H:%M")


def fmt_utc(ts: int | None) -> str:
    if ts is None:
        return "-"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
