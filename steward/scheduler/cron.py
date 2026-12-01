"""Minimal cron expression parser for 5-field expressions.

Supports: minute hour day month weekday
- Ranges: 1-5
- Lists: 1,3,5
- Steps: */5, 1-10/2
- Wildcards: *

Does not support: L (last), W (weekday), # (nth weekday), or month/day names.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class CronExpr:
    """A parsed 5-field cron expression."""
    minutes: set[int]
    hours: set[int]
    days: set[int]
    months: set[int]
    weekdays: set[int]  # 0=Sunday, 6=Saturday
    raw: str

    def matches(self, dt: datetime) -> bool:
        """Check if a datetime matches this cron expression."""
        day_matches = dt.day in self.days
        weekday_matches = (dt.weekday() + 1) % 7 in self.weekdays
        fields = self.raw.split()
        # Cron combines restricted day-of-month and weekday fields with OR.
        if fields[2].startswith("*") or fields[4].startswith("*"):
            calendar_matches = day_matches and weekday_matches
        else:
            calendar_matches = day_matches or weekday_matches
        return (
            dt.minute in self.minutes
            and dt.hour in self.hours
            and dt.month in self.months
            and calendar_matches
        )


def _parse_field(field: str, min_val: int, max_val: int, name: str) -> set[int]:
    """Parse one cron field into a set of integers."""
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"empty {name} list item")
        # Handle step values: */2 or 1-10/2
        if "/" in part:
            range_part, step_str = part.split("/", 1)
            try:
                step = int(step_str)
            except ValueError as exc:
                raise ValueError(f"invalid {name} step: {step_str}") from exc
            if step <= 0:
                raise ValueError(f"{name} step must be positive: {step}")
            if range_part == "*":
                start, end = min_val, max_val
            elif "-" in range_part:
                s, e = range_part.split("-", 1)
                start, end = int(s), int(e)
            else:
                start, end = int(range_part), max_val
            if start > end or start < min_val or end > max_val:
                raise ValueError(f"invalid {name} range: {range_part}")
            for v in range(start, end + 1, step):
                values.add(v)
        elif part == "*":
            values.update(range(min_val, max_val + 1))
        elif "-" in part:
            s, e = part.split("-", 1)
            start, end = int(s), int(e)
            if start > end or start < min_val or end > max_val:
                raise ValueError(f"invalid {name} range: {part}")
            values.update(range(start, end + 1))
        else:
            try:
                v = int(part)
            except ValueError as exc:
                raise ValueError(f"invalid {name} value: {part}") from exc
            if min_val <= v <= max_val:
                values.add(v)
            else:
                raise ValueError(f"{name} value out of range: {v}")
    if not values:
        raise ValueError(f"empty {name} field")
    return values


def parse_cron(expr: str) -> CronExpr:
    """Parse a 5-field cron expression."""
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError(f"cron expression must have 5 fields, got {len(parts)}: {expr!r}")
    minutes, hours, days, months, weekdays = parts
    return CronExpr(
        minutes=_parse_field(minutes, 0, 59, "minute"),
        hours=_parse_field(hours, 0, 23, "hour"),
        days=_parse_field(days, 1, 31, "day"),
        months=_parse_field(months, 1, 12, "month"),
        weekdays={value % 7 for value in _parse_field(weekdays, 0, 7, "weekday")},
        raw=expr,
    )


def next_run(cron: CronExpr, after: datetime) -> datetime:
    """Compute the next datetime matching cron after the given time.

    Skips nonmatching days and hours, up to 8 years out (including leap years).
    """
    # Start from the next minute
    current = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    max_date = after + timedelta(days=366 * 8)
    while current < max_date:
        if cron.matches(current):
            return current
        if current.month not in cron.months:
            current = (current + timedelta(days=1)).replace(hour=0, minute=0)
        elif current.hour not in cron.hours:
            current = (current + timedelta(hours=1)).replace(minute=0)
        elif current.minute not in cron.minutes:
            current += timedelta(minutes=1)
        else:
            current = (current + timedelta(days=1)).replace(hour=0, minute=0)
    raise ValueError(f"no matching time within 8 years for cron: {cron.raw}")
