"""Schedules in words a person's request can be put in: a five-field crontab
in settings.TIME_ZONE, checked before it becomes a Job row. A row the scheduler
cannot read would stop every job's sync, not its own alone."""
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger
from django.conf import settings
from django.utils import timezone

WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")


def next_fire(crontab: str, after: datetime | None = None) -> datetime | None:
    """The first time it comes at or after `after` (now when omitted); None when it never does."""
    trigger = CronTrigger.from_crontab(crontab, timezone=ZoneInfo(settings.TIME_ZONE))
    return trigger.get_next_fire_time(None, after or timezone.now())


def check(crontab: str) -> str:
    """The crontab as it is stored, or a ValueError that says what to write instead."""
    fields = crontab.lower().split()
    if len(fields) != 5:
        raise ValueError(f"a schedule is five fields, 'minute hour day-of-month month day-of-week', got {crontab!r}")
    # Names only: cron counts the days from Sunday and APScheduler from Monday, so a number would run a day
    # off without a word, and APScheduler refuses a range that starts on Sunday.
    if fields[4] != "*" and not set(fields[4].split(",")) <= set(WEEKDAYS):
        raise ValueError(f"the days of the week are * or names separated by commas ({', '.join(WEEKDAYS)}), "
                         f"not numbers or ranges, got {fields[4]!r}")
    checked = " ".join(fields)
    try:
        fire = next_fire(checked)
    except ValueError as problem:
        raise ValueError(f"{crontab!r} is not a schedule: {problem}")
    if fire is None:
        raise ValueError(f"{crontab!r} names a day that never comes")
    return checked
