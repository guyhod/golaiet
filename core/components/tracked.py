"""What the types that draw trackers share: which trackers a configuration names, the number it draws
from them, and the rows behind it.

Such a component holds no figure of its own. What it shows is read from the trackers' observations and
assessments each time the page is, so it cannot go stale beside its tracker. Which numbers a tracker
offers is its kind's to say (`measures(subject)`); a kind without them (the life kinds, which have a
screen of their own) cannot be drawn by these types."""
from datetime import timedelta

from django.utils import timezone

from core import kinds
from core.models import Observation, Tracker

# The configuration keys, as list_component_types words them.
TRACKERS = "the slugs of the trackers it draws, as a list; not the life trackers, which have their own screen"
MEASURE = ("which number: price (a stock), score (a country's peace score, a topic's score) or reading (a topic "
           "whose subject has a reading); left out, the first that the trackers share")
DAYS = "how far back, in days (30)"
LIMIT = "how many rows (6)"

DEFAULT_DAYS, MOST_DAYS = 30, 366
DEFAULT_ROWS, MOST_ROWS = 6, 30
# Past this many days a line keeps one point a day, the last: a stock files one every 15 minutes.
EVERY_POINT_DAYS = 31
# Payload keys that mark an observation as a number in a series and not as news.
NUMBER_KEYS = ("price", "reading")


def measures(tracker: Tracker) -> dict[str, dict]:
    kind_module = kinds.get(tracker.kind)
    return kind_module.measures(tracker.subject) if hasattr(kind_module, "measures") else {}


def _whole(value, label: str, most: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= most:
        raise ValueError(f"{label} must be a whole number from 1 to {most}")
    return value


def _named(slugs, known) -> list[Tracker]:
    """The trackers of these names among the ones that may be named, in the order given."""
    if not isinstance(slugs, list) or not all(isinstance(slug, str) for slug in slugs):
        raise ValueError("trackers must be a list of slugs")
    found = {tracker.slug: tracker for tracker in known.filter(slug__in=slugs)}
    missing = [slug for slug in slugs if slug not in found]
    if missing:
        raise ValueError(f"no tracker is named {', '.join(missing)}; list_trackers has the names")
    return [found[slug] for slug in dict.fromkeys(slugs)]


def _measure(trackers: list[Tracker], wanted: str | None) -> str:
    """The number every one of these trackers offers: the one asked for, or the first they share."""
    offered = {tracker.slug: list(measures(tracker)) for tracker in trackers}
    shared = [name for name in offered[trackers[0].slug] if all(name in names for names in offered.values())]
    if wanted in shared or (wanted is None and shared):
        return wanted or shared[0]
    listed = "; ".join(f"{slug}: {', '.join(names)}" for slug, names in offered.items())
    raise ValueError(f"these trackers do not all offer {wanted or 'one same number'} ({listed}). A topic offers "
                     "`reading` once its subject has reading and unit")


def validate(type_name: str, config: dict, known, *, fewest: int, most: int, options: tuple[str, ...]) -> dict:
    """The configuration of a type that draws trackers, as stored. options: which of measure, days and limit it takes."""
    trackers = _named(config.get("trackers", []), known)
    if not fewest <= len(trackers) <= most:
        raise ValueError(f"a {type_name} component takes {fewest if fewest == most else f'{fewest} to {most}'} trackers, got {len(trackers)}")
    life = [tracker.slug for tracker in trackers if tracker.kind in kinds.LIFE]
    if life:
        raise ValueError(f"life trackers are drawn on the Life screen and not by a component: {', '.join(life)}")
    stored = {"trackers": [tracker.slug for tracker in trackers]}
    if "measure" in options:
        stored["measure"] = _measure(trackers, config.get("measure"))
        units = {measures(tracker)[stored["measure"]]["unit"] for tracker in trackers}
        if len(units) > 1:
            raise ValueError(f"one chart has one scale, and these are in {', '.join(sorted(units))}: make a component for each unit")
    if "days" in options:
        stored["days"] = _whole(config.get("days", DEFAULT_DAYS), "days", MOST_DAYS)
    if "limit" in options:
        stored["limit"] = _whole(config.get("limit", DEFAULT_ROWS), "limit", MOST_ROWS)
    return stored


def trackers_of(config: dict) -> list[Tracker]:
    """The configuration's trackers that still exist, in its order."""
    found = {tracker.slug: tracker for tracker in Tracker.objects.filter(slug__in=config["trackers"])}
    return [found[slug] for slug in config["trackers"] if slug in found]


def opened(trackers: list[Tracker]) -> list[dict]:
    """What the screen needs to open a tracker from a component: its name and its view."""
    return [{"slug": tracker.slug, "view": tracker.view} for tracker in trackers]


def _rows(tracker: Tracker, measure: dict):
    """The rows that carry this number, oldest first, and how to read (when, value) off one."""
    if measure["from"] == "observation":
        rows = tracker.observations.filter(**{f"payload__{name}": value for name, value in measure.get("only", {}).items()})
        return rows.filter(payload__has_key=measure["field"]).order_by("observed_at"), "observed_at", "payload"
    return tracker.assessments.filter(state__has_key=measure["field"]).order_by("at"), "at", "state"


def series(tracker: Tracker, name: str, days: int | None) -> dict:
    """One tracker's number: its latest value whatever its age, and with days, its points in that window."""
    drawn = {"slug": tracker.slug, "title": tracker.title, "unit": "", "latest": None, "points": []}
    measure = measures(tracker).get(name)
    if measure is None:   # its subject changed since the component was made
        return drawn
    drawn["unit"] = measure["unit"]
    rows, when, holder = _rows(tracker, measure)

    def point(row) -> dict:
        return {"at": getattr(row, when), "value": getattr(row, holder)[measure["field"]]}
    latest = rows.last()
    drawn["latest"] = point(latest) if latest and point(latest)["value"] is not None else None
    if days:
        points = [point(row) for row in rows.filter(**{f"{when}__gte": timezone.now() - timedelta(days=days)})]
        points = [each for each in points if each["value"] is not None]
        if days > EVERY_POINT_DAYS:
            points = list({timezone.localdate(each["at"]): each for each in points}.values())
        drawn["points"] = points
    return drawn


def drawn_series(config: dict, *, window: bool) -> dict:
    """What number, line and bars draw: the configuration's number for each tracker, with its points when asked."""
    trackers = trackers_of(config)
    return {"trackers": opened(trackers),
            "series": [series(tracker, config["measure"], config["days"] if window else None) for tracker in trackers]}


def no_value(data: dict) -> bool:
    return not any(each["latest"] for each in data["series"])


def news_rows(trackers: list[Tracker]):
    """The observations that are news and not a number in a series, newest first."""
    rows = Observation.objects.filter(tracker__in=trackers).exclude(payload__has_any_keys=NUMBER_KEYS)
    return rows.select_related("tracker").order_by("-observed_at", "-pk")
