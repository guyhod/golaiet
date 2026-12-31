"""`bars`: one value for each name, side by side."""
from core.components import series

DESCRIPTION = "one value for each name side by side, the largest on top; group the source so that each name has one row"
WHEN = "comparing sizes between names: the sum for each category, the count for each tracker; over time it is a line"
EXAMPLE = {"config": {}, "source": {"query": {
    "from": "observations", "trackers": ["<journal>"], "columns": {"name": "payload.<text>", "value": {"field": "payload.<number>", "take": "sum"}},
    "group": {"by": ["payload.<text>"]}}}}
NEEDS = {"name": "what the bar stands for", "value": series.VALUE}
TAKES = {"at": series.AT, "unit": series.UNIT}
CONFIG = {"unit": series.UNIT_CONFIG}
FOCUS = ()
MOST_BARS = 20


def validate(config: dict, columns: list[str]) -> dict:
    return series.unit_config(config)


def draw(config: dict, result: dict) -> dict:
    drawn = [{**each, "points": []} for each in series.series(config, result["rows"]) if each["latest"]]
    drawn.sort(key=lambda each: each["latest"]["value"], reverse=True)
    return {"series": drawn[:MOST_BARS], "left_out": len(drawn[MOST_BARS:])}
