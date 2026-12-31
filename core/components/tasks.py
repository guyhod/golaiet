"""`tasks`: things to do, the open ones first by the day they are due, and under them what was done."""
from django.utils import timezone

from core.components import series

DESCRIPTION = ("a task list: the open tasks with the nearest due day on top, one that is late marked, and under them "
               "the ones that were done, ticked and struck through")
WHEN = ("things to do that stand each on its own: a to-do list, a shopping list, errands; they are the entries of a journal, and he ticks "
        "one by telling you. Steps that come one after another are a roadmap, and a text to send him at an hour is a reminder")
EXAMPLE = {"config": {}, "source": {"query": {
    "from": "observations", "trackers": ["<tasks journal>"], "columns": {"task": "payload.task", "done": "payload.done", "due": "payload.due"},
    "order": ["done", "due"], "limit": 200}}}
NEEDS = {"task": "what is to be done", "done": "true when it is done, false while it is open (a bool field)"}
TAKES = {"due": "the day it is due, YYYY-MM-DD (a date field); empty when it has none", "name": "which list it is from, when the source holds several"}
CONFIG = {"done_shown": "how many of the done ones are shown under the open ones (5); 0 for none"}
FOCUS = ("observation", "tracker")
DONE_SHOWN, MOST_DONE_SHOWN = 5, 50


def validate(config: dict, columns: list[str]) -> dict:
    shown = config.get("done_shown", DONE_SHOWN)
    if not isinstance(shown, int) or isinstance(shown, bool) or not 0 <= shown <= MOST_DONE_SHOWN:
        raise ValueError(f"done_shown must be a whole number from 0 to {MOST_DONE_SHOWN}")
    return {"done_shown": shown}


def _task(row: dict) -> dict:
    cells = row["cells"]
    if cells["done"] is not None and not isinstance(cells["done"], bool):
        raise ValueError(f"the column done must hold true or false, and it holds {str(cells['done'])[:40]!r}")
    due = series.moment(cells.get("due") or None)
    return {"id": row["id"], "slug": row["tracker"].slug if row["tracker"] else None, "task": str(cells["task"] or ""), "name": str(cells.get("name") or ""),
            "done": bool(cells["done"]), "due": due, "late": bool(due and not cells["done"] and timezone.localdate(due) < timezone.localdate())}


def draw(config: dict, result: dict) -> dict:
    tasks = [_task(row) for row in result["rows"]]
    todo = sorted((task for task in tasks if not task["done"]), key=lambda task: (task["due"] is None, task["due"].timestamp() if task["due"] else 0))
    done = sorted((task for task in tasks if task["done"]), key=lambda task: task["due"].timestamp() if task["due"] else 0, reverse=True)
    return {"open": todo, "done": done[:config["done_shown"]], "done_in_all": len(done)}
