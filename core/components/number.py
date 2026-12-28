"""`number`: one tracker's latest value, large, with how far it moved in the window."""
from core.components import tracked

DESCRIPTION = "one tracker's latest value, large, with its change over the days"
CONFIG = {"trackers": "one tracker's slug, in a list", "measure": tracked.MEASURE, "days": tracked.DAYS}
FOCUS = ()


def validate(config: dict, known) -> dict:
    return tracked.validate("number", config, known, fewest=1, most=1, options=("measure", "days"))


def draw(config: dict) -> dict:
    return tracked.drawn_series(config, window=True)


empty = tracked.no_value
