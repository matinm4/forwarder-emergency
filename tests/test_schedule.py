from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from src.schedule import (
    TEHRAN_TZ,
    hours_since,
    is_quiet_hours,
    needs_emergency_post,
    next_scheduled_run_tehran,
    tehran_now,
)


def test_quiet_hours_exact_tehran_boundaries():
    # Quiet hours 01:00 to 08:00 Asia/Tehran
    assert is_quiet_hours(datetime(2026, 12, 15, 0, 59, tzinfo=TEHRAN_TZ), 1, 8) is False
    assert is_quiet_hours(datetime(2026, 12, 15, 1, 0, tzinfo=TEHRAN_TZ), 1, 8) is True
    assert is_quiet_hours(datetime(2026, 12, 15, 4, 30, tzinfo=TEHRAN_TZ), 1, 8) is True
    assert is_quiet_hours(datetime(2026, 12, 15, 7, 59, tzinfo=TEHRAN_TZ), 1, 8) is True
    assert is_quiet_hours(datetime(2026, 12, 15, 8, 0, tzinfo=TEHRAN_TZ), 1, 8) is False
    assert is_quiet_hours(datetime(2026, 12, 15, 23, 59, tzinfo=TEHRAN_TZ), 1, 8) is False


def test_quiet_hours_wraparound_midnight():
    # e.g. 23:00 to 07:00
    assert is_quiet_hours(datetime(2026, 12, 15, 22, 59, tzinfo=TEHRAN_TZ), 23, 7) is False
    assert is_quiet_hours(datetime(2026, 12, 15, 23, 0, tzinfo=TEHRAN_TZ), 23, 7) is True
    assert is_quiet_hours(datetime(2026, 12, 16, 2, 0, tzinfo=TEHRAN_TZ), 23, 7) is True
    assert is_quiet_hours(datetime(2026, 12, 16, 7, 0, tzinfo=TEHRAN_TZ), 23, 7) is False


def test_quiet_hours_converts_utc_input_to_tehran():
    # 21:30 UTC == 01:00 Tehran (UTC+3:30)
    utc_0100_tehran = datetime(2026, 12, 15, 21, 30, tzinfo=timezone.utc)
    assert is_quiet_hours(utc_0100_tehran, 1, 8) is True
    # 04:30 UTC == 08:00 Tehran
    utc_0800_tehran = datetime(2026, 12, 15, 4, 30, tzinfo=timezone.utc)
    assert is_quiet_hours(utc_0800_tehran, 1, 8) is False


def test_inactivity_threshold_and_empty_channel():
    now = datetime(2026, 12, 15, 14, 0, tzinfo=TEHRAN_TZ)
    assert needs_emergency_post(now - timedelta(hours=3, minutes=59), now, 4.0) is False
    assert needs_emergency_post(now - timedelta(hours=4, minutes=0), now, 4.0) is True
    assert needs_emergency_post(now - timedelta(hours=7), now, 4.0) is True
    # Brand-new channel with no posts yet -> needs post
    assert needs_emergency_post(None, now, 4.0) is True
    assert round(hours_since(now - timedelta(hours=2, minutes=30), now), 2) == 2.5


def test_next_scheduled_run_skips_quiet_hours():
    # At 00:30 Tehran -> next active 2h slot is 08:00 Tehran (not 02:00!)
    dt = datetime(2026, 12, 15, 0, 30, tzinfo=TEHRAN_TZ)
    nxt = next_scheduled_run_tehran(dt, quiet_start=1, quiet_end=8)
    assert (nxt.hour, nxt.minute) == (8, 0)
    assert nxt.day == 15

    # At 14:15 Tehran -> next slot is 16:00 Tehran
    dt2 = datetime(2026, 12, 15, 14, 15, tzinfo=TEHRAN_TZ)
    nxt2 = next_scheduled_run_tehran(dt2, quiet_start=1, quiet_end=8)
    assert (nxt2.hour, nxt2.minute) == (16, 0)

    # At 22:10 Tehran -> next slot is 00:00 next day
    dt3 = datetime(2026, 12, 15, 22, 10, tzinfo=TEHRAN_TZ)
    nxt3 = next_scheduled_run_tehran(dt3, quiet_start=1, quiet_end=8)
    assert (nxt3.hour, nxt3.minute) == (0, 0)
    assert nxt3.day == 16
