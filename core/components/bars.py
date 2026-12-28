"""`bars`: the latest value of several trackers side by side."""
from core.components import tracked

DESCRIPTION = "the latest value of several trackers side by side, the largest on top"
CONFIG = {"trackers": f"2 to 12: {tracked.TRACKERS}", "measure": tracked.MEASURE}
FOCUS = ()


def validate(config: dict, known) -> dict:
    return tracked.validate("bars", config, known, fewest=2, most=12, options=("measure",))


def draw(config: dict) -> dict:
    return tracked.drawn_series(config, window=False)


empty = tracked.no_value
