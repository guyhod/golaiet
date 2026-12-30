"""`roadmap`: one campaign's stations, drawn by the map of the Life screen."""
import json

from core.kinds import campaign

DESCRIPTION = ("a live map of one campaign's stations along their tracks, as the Life screen draws it: a station that requires "
               "several others has a line from each, solid when all are needed and dashed when one is enough")
NEEDS = {"campaign": "the campaign whose current state is drawn: its stations by track (state.tracks of a trackers query)"}
TAKES = {"burning": "whether the whole campaign is burning (state.burning)", "focus": "whether the whole campaign is in focus (state.focus)"}
CONFIG = {"campaign": "the slug of the campaign to draw, one that the source holds; required"}
FOCUS = ("tracker", "station")


def validate(config: dict, columns: list[str]) -> dict:
    slug = config.get("campaign")
    if not isinstance(slug, str) or not slug:
        raise ValueError("campaign must be the slug of the campaign to draw")
    return {"campaign": slug}


def _tracks(cell) -> list:
    """The tracks out of their cell, where a query puts a nested value as JSON text; a campaign with none yet has an empty cell."""
    try:
        tracks = json.loads(cell) if cell else []
    except (TypeError, ValueError):
        tracks = None
    if not isinstance(tracks, list) or not all(isinstance(track, dict) for track in tracks):
        raise ValueError("the campaign column must be state.tracks of a trackers query")
    return tracks


def draw(config: dict, result: dict) -> dict:
    """The lane as the map takes it. The first row of the campaign is drawn, and a trackers query has one for each."""
    campaigns = {}
    for row in result["rows"]:
        if row["tracker"] and row["tracker"].kind == "campaign":
            campaigns.setdefault(row["tracker"].slug, row)
    if not result["rows"]:   # the frame says that there is nothing, and which tracker is gone
        return {"lane": None}
    row = campaigns.get(config["campaign"])
    if row is None:
        raise ValueError(f"the source holds no campaign {config['campaign']}; the campaigns in it are: {', '.join(campaigns) or 'none'}")
    cells = row["cells"]
    return {"lane": {"id": row["tracker"].slug, "title": row["tracker"].title, "tracks": _tracks(cells["campaign"]),
                     "burning": bool(cells.get("burning")), "focus": bool(cells.get("focus"))}}


def inside(config: dict, result: dict) -> dict:
    """What a focus can point at now: the campaign that is drawn, and the ids of its stations."""
    lane = draw(config, result)["lane"]
    return {"tracker": [lane["id"]] if lane else [], "station": [station["id"] for station in campaign.stations_of(lane or {})]}
