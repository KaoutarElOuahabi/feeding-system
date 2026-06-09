"""Week-window helpers for weekly quantity tracking.

The production week runs Monday → Saturday (6 planned days), so the daily plan
is summed over that 6-day range. Request timestamps, however, are matched over
the whole calendar week (Monday 00:00 → the following Monday 00:00) so any
activity on Saturday/Sunday still counts toward the week it belongs to.

All datetimes are naive UTC to match how request timestamps are stored.
"""

from datetime import date, datetime, time, timedelta


def week_start(today: date) -> date:
    """Monday of the week containing ``today`` (Monday = 0)."""
    return today - timedelta(days=today.weekday())


def plan_week_range(today: date) -> tuple[date, date]:
    """Half-open ``[Monday, Sunday)`` date range covering the 6 planned days Mon–Sat."""
    start = week_start(today)
    return start, start + timedelta(days=6)


def request_week_range(today: date) -> tuple[datetime, datetime]:
    """Half-open ``[Monday 00:00, next Monday 00:00)`` range for request timestamps."""
    day_start = datetime.combine(week_start(today), time.min)
    return day_start, day_start + timedelta(days=7)
