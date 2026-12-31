"""`list`: texts one under the other, with their day, their source and what they are about."""
from core.components import series

DESCRIPTION = "texts one under the other, each with its day, its source and whom it is about"
WHEN = "things to read one by one: findings with their links, a journal's entries, alerts; with more to say of each row than a day and a name, a table"
EXAMPLE = {"config": {}, "source": {"query": {
    "from": "observations", "trackers": ["<topic>"], "columns": {"text": "summary", "at": "observed_at", "url": "source_url", "name": "tracker.title"},
    "order": ["-at"], "limit": 20}}}
NEEDS = {"text": "the text"}
TAKES = {"at": "its day", "url": "where it comes from: an https address, shown as a link with the site's name", "name": "whom it is about"}
CONFIG = {}
FOCUS = ("observation", "tracker")


def validate(config: dict, columns: list[str]) -> dict:
    return {}


def _row(row: dict) -> dict:
    cells = row["cells"]
    return {"id": row["id"], "slug": row["tracker"].slug if row["tracker"] else None, "title": str(cells.get("name") or ""),
            "at": series.moment(cells.get("at")), "url": str(cells.get("url") or ""), "text": str(cells["text"] or "")}


def draw(config: dict, result: dict) -> dict:
    return {"items": [_row(row) for row in result["rows"]]}
