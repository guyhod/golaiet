"""`line`: a value over time, a line for each tracker."""
from core.components import tracked

DESCRIPTION = "a value over time, a line for each tracker"
# A chart's colours end at six.
CONFIG = {"trackers": f"1 to 6: {tracked.TRACKERS}", "measure": tracked.MEASURE, "days": tracked.DAYS}
FOCUS = ()


def validate(config: dict, known) -> dict:
    return tracked.validate("line", config, known, fewest=1, most=6, options=("measure", "days"))


def draw(config: dict) -> dict:
    return tracked.drawn_series(config, window=True)


empty = tracked.no_value
