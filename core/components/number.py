"""`number`: one value, large, with how far it moved in the window."""
from datetime import timedelta

from django.utils import timezone

from core.components import series

DESCRIPTION = "one value, large: the newest row of its source; with times, also its change over the days"
WHEN = "one figure he wants to see at a glance: a rate now, this month's sum, how many times something happened"
EXAMPLE = {"config": {"days": 30}, "source": {"query": {
    "from": "observations", "trackers": ["<topic>"], "columns": {"at": "observed_at", "value": "reading", "unit": "subject.unit"}, "order": ["-at"]}}}
NEEDS = {"value": series.VALUE}
TAKES = {"at": series.AT, "name": "whose value it is", "unit": series.UNIT}
CONFIG = {"days": "over how many days the change is counted (30)", "unit": series.UNIT_CONFIG}
FOCUS = ()
DEFAULT_DAYS, MOST_DAYS = 30, 3660


def validate(config: dict, columns: list[str]) -> dict:
    days = config.get("days", DEFAULT_DAYS)
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= MOST_DAYS:
        raise ValueError(f"days must be a whole number from 1 to {MOST_DAYS}")
    return {"days": days, **series.unit_config(config)}


def draw(config: dict, result: dict) -> dict:
    """The latest value whatever its age, and the points of the window that its change is counted over."""
    drawn = series.series(config, result["rows"])
    if len(drawn) > 1:
        raise ValueError(f"a number shows one value, and its source names {', '.join(each['title'] for each in drawn)}: narrow it to one")
    since = timezone.now() - timedelta(days=config["days"])
    return {"series": [{**each, "points": [point for point in each["points"] if point["at"] and point["at"] >= since]} for each in drawn]}
