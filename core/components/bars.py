"""`bars`: one value for each name, side by side."""
from core.components import series

DESCRIPTION = "one value for each name side by side, the largest on top; group the source so that each name has one row"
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
