from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo


def next_wall_time(now, clock, zone_name, interval, previous=None):
    """Return a naive UTC deadline, keeping the local calendar cadence across DST."""
    zone = ZoneInfo(zone_name)
    local_now = now.replace(tzinfo=UTC).astimezone(zone)
    clock_time = time.fromisoformat(clock)
    day = local_now.date()
    if previous:
        origin = previous.replace(tzinfo=UTC).astimezone(zone).date()
        period_days = interval // 1440
        day = origin + timedelta(days=max(1, (day - origin).days // period_days) * period_days)
    target = datetime.combine(day, clock_time, zone).astimezone(UTC)
    if target <= local_now.astimezone(UTC):
        day += timedelta(days=interval // 1440 if previous else 1)
        target = datetime.combine(day, clock_time, zone).astimezone(UTC)
    return target.replace(tzinfo=None)
