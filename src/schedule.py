from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TEHRAN_TZ = ZoneInfo("Asia/Tehran")
# Active Tehran even-hour slots matching cron `30 4,6,8,10,12,14,16,18,20 * * *`
SCHEDULED_TEHRAN_HOURS = (0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22)


def get_tz(tz_name: str = "Asia/Tehran") -> ZoneInfo:
    return ZoneInfo(tz_name)


def tehran_now(tz_name: str = "Asia/Tehran") -> datetime:
    return datetime.now(get_tz(tz_name))


def to_tehran(dt: datetime, tz_name: str = "Asia/Tehran") -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(get_tz(tz_name))


def is_quiet_hours(
    now: datetime,
    quiet_start: int = 1,
    quiet_end: int = 8,
    tz_name: str = "Asia/Tehran",
) -> bool:
    """Return True if local hour falls inside [quiet_start, quiet_end)."""
    if quiet_start == quiet_end:
        return False
    local = to_tehran(now, tz_name)
    hour = local.hour
    if quiet_start < quiet_end:
        return quiet_start <= hour < quiet_end
    return hour >= quiet_start or hour < quiet_end


def hours_since(last_post_at: datetime, now: datetime) -> float:
    last_utc = (
        last_post_at.replace(tzinfo=timezone.utc)
        if last_post_at.tzinfo is None
        else last_post_at.astimezone(timezone.utc)
    )
    now_utc = (
        now.replace(tzinfo=timezone.utc)
        if now.tzinfo is None
        else now.astimezone(timezone.utc)
    )
    return max(0.0, (now_utc - last_utc).total_seconds() / 3600.0)


def needs_emergency_post(
    last_post_at: datetime | None,
    now: datetime,
    inactivity_hours: float = 4.0,
) -> bool:
    if last_post_at is None:
        return True
    return hours_since(last_post_at, now) >= float(inactivity_hours)


def next_scheduled_run_tehran(
    now: datetime,
    quiet_start: int = 1,
    quiet_end: int = 8,
    tz_name: str = "Asia/Tehran",
) -> datetime:
    """Compute the next active 2-hour Tehran run slot strictly after `now`."""
    local = to_tehran(now, tz_name)
    candidate_base = local.replace(minute=0, second=0, microsecond=0)
    # Advance to next even hour strictly after `local`
    for step in range(1, 30):
        cand = candidate_base + timedelta(hours=step)
        if cand <= local:
            continue
        if cand.hour % 2 != 0:
            continue
        if is_quiet_hours(cand, quiet_start, quiet_end, tz_name):
            continue
        return cand
    return local + timedelta(hours=2)
