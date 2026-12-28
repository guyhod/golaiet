"""`list`: the newest observations of its trackers, the news and not the numbers."""
from core.components import tracked

DESCRIPTION = "the newest observations of its trackers, with their sources"
CONFIG = {"trackers": f"1 to 20: {tracked.TRACKERS}", "limit": tracked.LIMIT}
FOCUS = ("observation",)


def validate(config: dict, known) -> dict:
    return tracked.validate("list", config, known, fewest=1, most=20, options=("limit",))


def validate_focus(config: dict, params: dict) -> dict:
    """One of the rows the list shows now: the screen marks it."""
    if params["observation"] not in [item["id"] for item in draw(config)["news"]]:
        raise ValueError(f"{params['observation']} is not among the rows this list shows now; focus on its tracker instead")
    return params


def _item(row) -> dict:
    return {"id": row.pk, "slug": row.tracker.slug, "title": row.tracker.title, "observed_at": row.observed_at,
            "source_url": row.source_url, "summary": row.summary}


def draw(config: dict) -> dict:
    trackers = tracked.trackers_of(config)
    return {"trackers": tracked.opened(trackers), "news": [_item(row) for row in tracked.news_rows(trackers)[:config["limit"]]]}


def empty(data: dict) -> bool:
    return not data["news"]
