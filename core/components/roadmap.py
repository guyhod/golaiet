"""`roadmap`: one roadmap's stations, drawn by the map of the Life screen."""
import json

from core.kinds import roadmap

DESCRIPTION = ("a live map of one roadmap's stations along their tracks, as the Life screen draws it: a station that requires "
               "several others has a line from each, solid when all are needed and dashed when one is enough")
WHEN = "a plan whose steps come one after another, to see how far it is; it draws one roadmap, and only a tracker of that kind"
EXAMPLE = {"config": {"roadmap": "<roadmap>"}, "source": {"query": {
    "from": "trackers", "trackers": ["<roadmap>"], "columns": {"roadmap": "state.tracks", "burning": "state.burning", "focus": "state.focus"}}}}
NEEDS = {"roadmap": "the roadmap whose current state is drawn: its stations by track (state.tracks of a trackers query)"}
TAKES = {"burning": "whether the whole roadmap is burning (state.burning)", "focus": "whether the whole roadmap is in focus (state.focus)"}
CONFIG = {"roadmap": "the slug of the roadmap to draw, one that the source holds; required"}
FOCUS = ("tracker", "station")


def validate(config: dict, columns: list[str]) -> dict:
    slug = config.get("roadmap")
    if not isinstance(slug, str) or not slug:
        raise ValueError("roadmap must be the slug of the roadmap to draw")
    return {"roadmap": slug}


def _tracks(cell) -> list:
    """The tracks out of their cell, where a query puts a nested value as JSON text; a roadmap with none yet has an empty cell."""
    try:
        tracks = json.loads(cell) if cell else []
    except (TypeError, ValueError):
        tracks = None
    if not isinstance(tracks, list) or not all(isinstance(track, dict) for track in tracks):
        raise ValueError("the roadmap column must be state.tracks of a trackers query")
    return tracks


def draw(config: dict, result: dict) -> dict:
    """The lane as the map takes it. The first row of the roadmap is drawn, and a trackers query has one for each."""
    roadmaps = {}
    for row in result["rows"]:
        if row["tracker"] and row["tracker"].kind == "roadmap":
            roadmaps.setdefault(row["tracker"].slug, row)
    if not result["rows"]:   # the frame says that there is nothing, and which tracker is gone
        return {"lane": None}
    row = roadmaps.get(config["roadmap"])
    if row is None:
        raise ValueError(f"the source holds no roadmap {config['roadmap']}; the roadmaps in it are: {', '.join(roadmaps) or 'none'}")
    cells = row["cells"]
    return {"lane": {"id": row["tracker"].slug, "title": row["tracker"].title, "tracks": _tracks(cells["roadmap"]),
                     "burning": bool(cells.get("burning")), "focus": bool(cells.get("focus"))}}


def inside(config: dict, result: dict) -> dict:
    """What a focus can point at now: the roadmap that is drawn, and the ids of its stations."""
    lane = draw(config, result)["lane"]
    return {"tracker": [lane["id"]] if lane else [], "station": [station["id"] for station in roadmap.stations_of(lane or {})]}
