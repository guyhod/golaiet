"""The widgets of the dashboard's board: what each kind may show, and the data it draws.

A widget is a row that names trackers and a form; it holds no figure of its own. What it shows is read
from the trackers' observations and assessments each time the board is, so a widget cannot go stale
beside its tracker. Which numbers a tracker offers is its kind's to say (`measures(subject)`); a kind
without them (the life kinds, which have a screen of their own) cannot be put on the board."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core import kinds
from core.models import Observation, Tracker, Widget

# How many trackers each form takes, fewest and most: a chart's colours end at six.
TRACKERS = {"number": (1, 1), "line": (1, 6), "bars": (2, 12), "levels": (1, 20), "list": (1, 20)}
# The options each form takes: which number, how many days back, how many rows.
OPTIONS = {"number": ("measure", "days"), "line": ("measure", "days"), "bars": ("measure",), "levels": (), "list": ("limit",)}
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


def _measure(trackers: list[Tracker], wanted: str | None) -> str:
    """The number every one of these trackers offers: the one asked for, or the first they share."""
    offered = {tracker.slug: list(measures(tracker)) for tracker in trackers}
    shared = [name for name in offered[trackers[0].slug] if all(name in names for names in offered.values())]
    if wanted in shared or (wanted is None and shared):
        return wanted or shared[0]
    listed = "; ".join(f"{slug}: {', '.join(names)}" for slug, names in offered.items())
    raise ValueError(f"these trackers do not all offer {wanted or 'one same number'} ({listed}). A topic offers "
                     "`reading` once its subject has reading and unit")


def validate(kind: str, trackers: list[Tracker], options: dict) -> dict:
    """The options as stored, defaults filled in, or a refusal that says what to change."""
    if kind not in TRACKERS:
        raise ValueError(f"kind must be one of {', '.join(TRACKERS)}")
    fewest, most = TRACKERS[kind]
    if not fewest <= len(trackers) <= most:
        raise ValueError(f"a {kind} widget takes {fewest if fewest == most else f'{fewest} to {most}'} trackers, got {len(trackers)}")
    life = [tracker.slug for tracker in trackers if tracker.kind in kinds.LIFE]
    if life:
        raise ValueError(f"life trackers are drawn on the Life screen and not on the board: {', '.join(life)}")
    if not isinstance(options, dict):
        raise ValueError("options must be an object")
    given = {name: value for name, value in options.items() if value is not None}
    unknown = set(given) - set(OPTIONS[kind])
    if unknown:
        raise ValueError(f"a {kind} widget does not take {', '.join(sorted(unknown))}")
    stored = {}
    if "measure" in OPTIONS[kind]:
        stored["measure"] = _measure(trackers, given.get("measure"))
        units = {measures(tracker)[stored["measure"]]["unit"] for tracker in trackers}
        if len(units) > 1:
            raise ValueError(f"one chart has one scale, and these are in {', '.join(sorted(units))}: make a widget for each unit")
    if "days" in OPTIONS[kind]:
        stored["days"] = _whole(given.get("days", DEFAULT_DAYS), "days", MOST_DAYS)
    if "limit" in OPTIONS[kind]:
        stored["limit"] = _whole(given.get("limit", DEFAULT_ROWS), "limit", MOST_ROWS)
    return stored


@transaction.atomic
def place(widget: Widget, position: int | None) -> None:
    """Put the widget at a place, 1 first, and number the rest around it; no position is the end."""
    others = list(Widget.objects.exclude(pk=widget.pk))
    others.insert(len(others) if position is None else max(0, position - 1), widget)
    for number, each in enumerate(others, start=1):
        if each.position != number:
            each.position = number
            each.save(update_fields=["position"])


def _rows(tracker: Tracker, measure: dict):
    """The rows that carry this number, oldest first, and how to read (when, value) off one."""
    if measure["from"] == "observation":
        rows = tracker.observations.filter(**{f"payload__{name}": value for name, value in measure.get("only", {}).items()})
        return rows.filter(payload__has_key=measure["field"]).order_by("observed_at"), "observed_at", "payload"
    return tracker.assessments.filter(state__has_key=measure["field"]).order_by("at"), "at", "state"


def _series(tracker: Tracker, name: str, days: int | None) -> dict:
    """One tracker's number: its latest value whatever its age, and with days, its points in that window."""
    drawn = {"slug": tracker.slug, "title": tracker.title, "unit": "", "latest": None, "points": []}
    measure = measures(tracker).get(name)
    if measure is None:   # its subject changed since the widget was made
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


def _level(tracker: Tracker) -> dict:
    judged = tracker.assessments.order_by("-at").first()
    levels = kinds.get(tracker.kind).LEVELS
    level = judged.level if judged else None
    return {"slug": tracker.slug, "title": tracker.title, "level": level, "at": judged.at if judged else None,
            "level_rank": levels.index(level) if level in levels else -1}


def _news(trackers: list[Tracker], limit: int) -> list[dict]:
    rows = Observation.objects.filter(tracker__in=trackers).exclude(payload__has_any_keys=NUMBER_KEYS)
    return [{"id": row.pk, "slug": row.tracker.slug, "title": row.tracker.title, "observed_at": row.observed_at,
             "source_url": row.source_url, "summary": row.summary}
            for row in rows.select_related("tracker").order_by("-observed_at", "-pk")[:limit]]


def draw(widget: Widget) -> dict:
    """The widget with everything the screen needs for it."""
    trackers = list(widget.trackers.all())
    options = widget.options
    drawn = {"slug": widget.slug, "title": widget.title, "kind": widget.kind, "wide": widget.wide, "options": options,
             "trackers": [{"slug": tracker.slug, "view": tracker.view} for tracker in trackers],
             "series": [], "levels": [], "news": []}
    if "measure" in OPTIONS[widget.kind]:
        drawn["series"] = [_series(tracker, options.get("measure"), options.get("days")) for tracker in trackers]
    elif widget.kind == "levels":
        drawn["levels"] = [_level(tracker) for tracker in trackers]
    else:
        drawn["news"] = _news(trackers, options.get("limit", DEFAULT_ROWS))
    return drawn


def has_data(drawn: dict) -> bool:
    return bool(drawn["news"] or any(each["latest"] for each in drawn["series"]) or any(each["level"] for each in drawn["levels"]))
