"""The component type `tasks`, on a journal of invented tasks: what is open and in which order, what is late, and
what becomes of a task that is done, in a conversation or by a click."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client
from django.utils import timezone

from agent import tools
from core import components
from core.models import Component, Observation

from .signed_in import signed_in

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


# ---------------- a click on the screen ----------------

def click(client, pk: int, done: bool = True, slug: str = "mine", **headers):
    return client.post(f"/api/components/{slug}/tasks/{pk}", {"done": done}, content_type="application/json", **headers)


def test_a_click_files_an_entry_in_the_place_of_the_task_and_a_second_opens_it_again(todo):
    pk = task("Buy paint", day(3))
    add()
    before = Observation.objects.get(pk=pk)
    answer = click(signed_in(), pk)
    assert answer.status_code == 200 and (drawn()["open"], len(drawn()["done"])) == ([], 1)
    ticked = Observation.objects.get(pk=answer.json()["id"])
    assert ticked.payload == {"task": "Buy paint", "due": day(3), "done": True, "replaces": pk}
    assert (ticked.summary, ticked.observed_at) == (before.summary, before.observed_at)
    assert click(signed_in(), ticked.pk, done=False).status_code == 200
    assert [each["task"] for each in drawn()["open"]] == ["Buy paint"] and drawn()["done"] == []


def test_a_click_on_what_is_already_so_records_nothing_and_one_on_an_old_entry_is_refused(todo):
    pk = task("Buy paint")
    add()
    assert click(signed_in(), pk, done=False).json() == {"id": pk} and Observation.objects.count() == 1
    tick(pk)
    assert click(signed_in(), pk).status_code == 409 and Observation.objects.count() == 2


def test_a_click_reaches_only_what_the_task_list_shows(todo):
    shown = task("Buy paint")
    tools.create_tracker("other", "Other", "journal", {"fields": FIELDS}, "One entry for each task.")
    elsewhere = tools.record_observation("other", timezone.now().isoformat(), "", "x", {"task": "x", "done": False})["id"]
    add()
    tools.add_component("words", "home", "text", "Words", {"text": "x"})
    tools.add_component("typed", "home", "tasks", "Typed", None, {"values": {"columns": ["task", "done"], "rows": [["x", False]]}})
    assert click(signed_in(), elsewhere).status_code == 409
    assert [click(signed_in(), shown, slug=slug).status_code for slug in ("words", "typed", "nowhere")] == [422, 422, 404]
    assert Observation.objects.count() == 2


def test_only_a_signed_in_user_who_may_record_ticks_and_only_from_the_dashboard(todo):
    pk = task("Buy paint")
    add()
    assert click(Client(), pk).status_code == 401
    reader = get_user_model().objects.create_user("looks", is_staff=True)
    reader.user_permissions.add(Permission.objects.get(codename="view_tracker"))
    client = Client()
    client.force_login(reader)
    assert client.get("/api/pages").status_code == 200 and click(client, pk).status_code == 403
    # Another site can make the browser send the login's cookie, and not the value that goes with it.
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(get_user_model().objects.create_superuser("boss"))
    assert click(strict, pk).status_code == 403
    assert not Observation.objects.filter(payload__done=True).exists()
    strict.cookies["csrftoken"] = "a" * 32
    assert click(strict, pk, HTTP_X_CSRFTOKEN="a" * 32).status_code == 200
