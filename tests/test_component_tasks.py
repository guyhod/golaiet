"""The component type `tasks`, on a journal of invented tasks: what is open and in which order, what is late, and
what becomes of a task that is done."""
from datetime import timedelta

import pytest
from django.utils import timezone

from agent import tools
from core import components
from core.models import Component

FIELDS = [{"name": "task", "type": "text", "required": True}, {"name": "done", "type": "bool", "required": True}, {"name": "due", "type": "date"}]


def day(ahead: int) -> str:
    return (timezone.localdate() + timedelta(days=ahead)).isoformat()


def task(words: str, due: str | None = None, **more) -> int:
    payload = {"task": words, "done": False, **({"due": due} if due else {}), **more}
    return tools.record_observation("to-do", timezone.now().isoformat(), "", words, payload)["id"]


def tick(pk: int) -> dict:
    return tools.record_observation("to-do", timezone.now().isoformat(), "", "Did it.", {"replaces": pk, "done": True})


def add(config=None, **columns) -> dict:
    source = {"query": {"from": "observations", "trackers": ["to-do"], "order": ["done"], "limit": 200,
                        "columns": {"task": "payload.task", "done": "payload.done", "due": "payload.due", **columns}}}
    return tools.add_component("mine", "home", "tasks", "Tasks", config, source)


def drawn() -> dict:
    return components.draw(Component.objects.get(slug="mine"))["data"]


@pytest.fixture
def todo(db):
    tools.create_tracker("to-do", "To do", "journal", {"fields": FIELDS}, "One entry for each task.")
    tools.add_page("home", "Home")


def test_the_open_ones_come_by_their_day_and_one_that_is_late_is_marked(todo):
    task("Some day"), task("Next week", day(7)), task("Yesterday", day(-1)), task("Today", day(0))
    add()
    assert [(each["task"], each["late"]) for each in drawn()["open"]] == [("Yesterday", True), ("Today", False), ("Next week", False), ("Some day", False)]


def test_a_task_that_is_done_moves_down_by_itself_and_is_not_late(todo):
    pk = task("Buy paint", day(-2))
    task("Sand the hull")
    add()
    tick(pk)
    now = drawn()
    assert [each["task"] for each in now["open"]] == ["Sand the hull"]
    assert [(each["task"], each["late"]) for each in now["done"]] == [("Buy paint", False)] and now["done_in_all"] == 1


def test_only_some_of_the_done_ones_are_shown_and_all_are_counted(todo):
    for place in range(4):
        tick(task(f"Errand {place}"))
    add({"done_shown": 1})
    assert (len(drawn()["done"]), drawn()["done_in_all"], drawn()["open"]) == (1, 4, [])


def test_a_focus_marks_one_task(todo):
    pk = task("Buy paint")
    add()
    assert tools.set_focus(component="mine", view_params={"observation": pk})["view_params"] == {"observation": pk}


def test_what_cannot_be_drawn_is_refused(todo):
    task("Buy paint")
    with pytest.raises(ValueError, match="done must hold true or false"):
        add(done="payload.task")
    with pytest.raises(ValueError, match="done_shown must be a whole number"):
        add({"done_shown": -1})
    assert not Component.objects.exists()


def test_a_date_field_takes_a_real_day_alone(todo):
    for wrong in ("tomorrow", "10/11", "2031-02-30"):
        with pytest.raises(ValueError, match="payload.due"):
            task("Buy paint", wrong)
