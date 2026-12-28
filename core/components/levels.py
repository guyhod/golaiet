"""`levels`: the level each tracker was last judged at."""
from core import kinds
from core.components import tracked

DESCRIPTION = "the level each tracker was last judged at, one row for each"
CONFIG = {"trackers": f"1 to 20: {tracked.TRACKERS}"}
FOCUS = ()


def validate(config: dict, known) -> dict:
    return tracked.validate("levels", config, known, fewest=1, most=20, options=())


def _level(tracker) -> dict:
    judged = tracker.assessments.order_by("-at").first()
    levels = kinds.get(tracker.kind).LEVELS
    level = judged.level if judged else None
    return {"slug": tracker.slug, "title": tracker.title, "level": level, "at": judged.at if judged else None,
            "level_rank": levels.index(level) if level in levels else -1}


def draw(config: dict) -> dict:
    trackers = tracked.trackers_of(config)
    return {"trackers": tracked.opened(trackers), "levels": [_level(tracker) for tracker in trackers]}


def empty(data: dict) -> bool:
    return not any(each["level"] for each in data["levels"])
