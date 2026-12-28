"""`line`: a value over time, a line for each name."""
from core.components import series

DESCRIPTION = "a value over time, a line for each name; how far back is the source's to say (since_days)"
NEEDS = {"at": series.AT, "value": series.VALUE}
TAKES = {"name": series.NAME, "unit": series.UNIT}
CONFIG = {"unit": series.UNIT_CONFIG}
FOCUS = ()
# A chart's colours end at six.
MOST_LINES = 6


def validate(config: dict, columns: list[str]) -> dict:
    return series.unit_config(config)


def draw(config: dict, result: dict) -> dict:
    drawn = series.series(config, result["rows"])
    if any(point["at"] is None for each in drawn for point in each["points"]):
        raise ValueError("a line needs a time in every row, in the column at")
    return {"series": drawn[:MOST_LINES], "left_out": len(drawn[MOST_LINES:])}
