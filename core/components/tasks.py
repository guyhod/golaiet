"""`tasks`: things to do, the open ones first by the day they are due, and under them what was done.

The one type that a click can change something through: `tick` puts an entry in the place of a task's, as
the agent does when he says that it is done."""
from django.db import transaction
from django.utils import timezone

from core import source as sources
from core.components import series
from core.kinds import journal
from core.models import Component, Observation, Tracker

DESCRIPTION = ("a task list: the open tasks with the nearest due day on top, one that is late marked, and under them "
               "the ones that were done, ticked and struck through")
WHEN = ("things to do that stand each on its own: a to-do list, a shopping list, errands; they are the entries of a journal, and he ticks "
        "one on the screen or by telling you. Steps that come one after another are a roadmap, and a text to send him at an hour is a reminder")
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


class Changed(ValueError):
    """The task is not what the screen showed: it was changed or taken off meanwhile."""


def _done_field(component: Component) -> str:
    """The journal's field that the column done shows, which is what a tick writes."""
    query = component.source.get("query") if component.type == "tasks" else None
    column = next((column for column in query["columns"] if column["name"] == "done"), None) if query else None
    holder, _, name = column["field"].partition(".") if column else ("", "", "")
    if holder != "payload" or query.get("group"):
        raise ValueError(f"nothing can be ticked in {component.title}: it is not a list of a journal's entries")
    return name


def tick(component: Component, task: int, done: bool) -> Observation:
    """The task, marked as done or as open again: a new entry of its journal in the place of the one shown, with
    the same words and the same day. Only a task that this component shows. Returns the entry that counts now."""
    name = _done_field(component)
    shown = {row["id"]: row["tracker"] for row in sources.read(component.source)["rows"]}
    if task not in shown:
        raise Changed("this task was changed meanwhile")
    with transaction.atomic():
        # Two clicks on one task, from two screens: the second waits here, and then finds the entry replaced.
        tracker = Tracker.objects.select_for_update().get(slug=shown[task])
        entry = tracker.observations.counted().filter(pk=task).first()
        if entry is None:
            raise Changed("this task was changed meanwhile")
        if tracker.kind != "journal":
            raise ValueError(f"{tracker.title} is not a journal, so its rows cannot be ticked")
        if entry.payload.get(name, False) is done:
            return entry
        payload = journal.entry(tracker, {journal.REPLACES: task, name: done})
        return Observation.objects.create(tracker=tracker, observed_at=entry.observed_at, summary=entry.summary, payload=payload)
