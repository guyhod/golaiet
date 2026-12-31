"""`levels`: a word for each name, coloured by where it stands among the levels."""
from core import kinds
from core.components import series

DESCRIPTION = "a level for each name, one row each, coloured by how hot it is"
WHEN = "where each judged tracker stands now, side by side; a practice and a journal are not judged and have no level"
EXAMPLE = {"config": {}, "source": {"query": {
    "from": "trackers", "trackers": {"kind": "topic"}, "columns": {"name": "tracker.title", "level": "state.level", "at": "judged_at"},
    "where": [{"field": "state.level", "op": "exists"}]}}}
NEEDS = {"name": "what the row is about", "level": "the level, as judged (state.level of a trackers query)"}
TAKES = {"at": "when it was judged"}
CONFIG = {}
FOCUS = ("tracker",)


def validate(config: dict, columns: list[str]) -> dict:
    return {}


def _row(row: dict) -> dict:
    """The rank is the place among its tracker's kind's levels; a level that was written by hand is ranked as a topic's."""
    level, tracker = row["cells"]["level"], row["tracker"]
    levels = kinds.get(tracker.kind if tracker else "topic").LEVELS
    return {"slug": tracker.slug if tracker else None, "title": str(row["cells"]["name"] or ""), "level": level,
            "at": series.moment(row["cells"].get("at")), "level_rank": levels.index(level) if level in levels else -1}


def draw(config: dict, result: dict) -> dict:
    return {"levels": [_row(row) for row in result["rows"]]}
