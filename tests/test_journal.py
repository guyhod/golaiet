"""The journal: a tracker that names its own fields. What a definition may be, what an entry is checked against,
how one is corrected, what a query and a component read of it, and who may know of it. Invented content."""
import json
from datetime import timedelta

import pytest
from django.utils import timezone

from agent import tools
from chat.models import Conversation, MCPAgent, Message
from core.admin import TrackerForm
from core.models import Observation, Tracker

from .signed_in import signed_in

HOURS = {"name": "hours", "type": "number", "label": "שעות", "unit": "h", "min": 0, "max": 24, "required": True}
QUALITY = {"name": "quality", "type": "number", "min": 1, "max": 5}
SLEEP = {"fields": [HOURS, QUALITY]}
SPENT = {"fields": [{"name": "amount", "type": "number", "unit": "ILS"}, {"name": "category", "type": "text", "options": ["food", "books"]}]}
WORRY = {"fields": [{"name": "topic", "type": "text", "required": True}, {"name": "strength", "type": "number"}, {"name": "came_true", "type": "bool"}]}

pytestmark = pytest.mark.django_db


def journal(slug: str, subject: dict) -> dict:
    return tools.create_tracker(slug, slug.title(), "journal", subject, "One entry each time it is told.")


def tell(slug: str, payload: dict, days_ago: int = 0, words: str = "as told") -> dict:
    return tools.record_observation(slug, (timezone.now() - timedelta(days=days_ago)).isoformat(), "", words, payload)


def rows(table: str, slugs, columns: dict, **more) -> list:
    return tools.run_query({"from": table, "trackers": slugs, "columns": columns, **more})["rows"]


def test_a_journal_is_opened_with_its_own_fields_and_runs_nothing():
    made = journal("sleep", SLEEP)
    assert made["subject"] == SLEEP and made["jobs"] == [] and made["cadence"] is None
    assert Tracker.objects.get(slug="sleep").view == "journal"
    with pytest.raises(ValueError, match="a journal has no schedule"):
        tools.update_tracker("sleep", cadence="daily")
    with pytest.raises(ValueError, match="not judged"):
        tools.record_assessment("sleep", {"level": "watch"}, "Short nights.")


@pytest.mark.parametrize("fields, refusal", [
    ([], "1 to 12 fields"),
    ([QUALITY] * 13, "1 to 12 fields"),
    ([QUALITY, QUALITY], "names a field twice"),
    (["hours"], r"fields\[0\] must be an object"),
    ([{"name": "hours"}], "missing required field 'type'"),
    ([{"name": "hours", "type": "number", "colour": "red"}], "unknown fields: colour"),
    ([{"name": "שעות", "type": "number"}], "is its label"),
    ([{"name": "a.b", "type": "number"}], "lowercase latin letters"),
    ([{"name": "replaces", "type": "number"}], "not retracts or replaces"),
    ([{"name": "hours", "type": "float"}], "type must be one of number, text, bool, date"),
    ([{"name": "kind", "type": "text", "unit": "h"}], "unit is for a number field, and kind is text"),
    ([{"name": "hours", "type": "number", "options": ["1"]}], "options is for a text field"),
    ([{"name": "hours", "type": "number", "min": 5, "max": 1}], "min is larger than max"),
    ([{"name": "kind", "type": "text", "options": []}], "a list of different words"),
])
def test_a_definition_that_cannot_hold_is_refused_in_words(fields, refusal):
    with pytest.raises(ValueError, match=refusal):
        journal("sleep", {"fields": fields})
    assert not Tracker.objects.exists()


@pytest.mark.parametrize("subject, payload, refusal", [
    (SLEEP, {"hours": 25}, "payload.hours must be at most 24"),
    (SLEEP, {"hours": 6, "quality": 0}, "payload.quality must be at least 1"),
    (SLEEP, {"hours": "six"}, "payload.hours must be float"),
    (SLEEP, {"hours": True}, "payload.hours must be float"),
    (SLEEP, {"quality": 3}, "needs hours; when he did not say it, ask"),
    (SLEEP, {"hours": 6, "dreams": 2}, "unknown fields: dreams"),
    (SPENT, {"category": "rent"}, "must be one of food, books, got 'rent'"),
    (SPENT, {}, "at least one of amount, category"),
    (SPENT, {"amount": None}, "at least one of amount, category"),
    (WORRY, {"topic": "rain", "came_true": "yes"}, "payload.came_true must be bool"),
    (WORRY, {"replaces": 999, "came_true": True}, "must be the id of an entry of thing that still counts"),
])
def test_an_entry_is_checked_against_its_own_journals_fields(subject, payload, refusal):
    journal("thing", subject)
    with pytest.raises(ValueError, match=refusal):
        tell("thing", payload)
    assert not Observation.objects.exists()


def test_what_was_not_said_is_left_out_and_a_source_is_refused():
    journal("sleep", SLEEP)
    assert tell("sleep", {"hours": 6, "quality": None})["payload"] == {"hours": 6}
    with pytest.raises(ValueError, match="an entry of a journal has no source_url"):
        tools.record_observation("sleep", "2031-03-08", "https://n.example/1", "Slept", {"hours": 6})


def test_a_mark_that_comes_later_replaces_the_entry_and_carries_the_rest_over():
    journal("worries", WORRY)
    first = tell("worries", {"topic": "rain", "strength": 4}, 3)
    second = tell("worries", {"replaces": first["id"], "came_true": False}, 3)
    assert second["payload"] == {"topic": "rain", "strength": 4, "came_true": False, "replaces": first["id"]}
    third = tell("worries", {"replaces": second["id"], "strength": None}, 3)
    assert third["payload"] == {"topic": "rain", "came_true": False, "replaces": second["id"]}
    with pytest.raises(ValueError, match="that still counts"):   # it was replaced already
        tell("worries", {"replaces": first["id"], "came_true": True})
    assert Observation.objects.count() == 3, "nothing is edited"
    assert rows("observations", ["worries"], {"t": "payload.topic", "s": "payload.strength", "c": "payload.came_true"}) == [["rain", None, False]]
    with pytest.raises(ValueError, match="stands alone"):
        tell("worries", {"retracts": third["id"], "topic": "wind"})
    tell("worries", {"retracts": third["id"]})
    assert rows("observations", ["worries"], {"t": "payload.topic"}) == []


def test_an_entry_of_another_journal_is_not_replaced():
    journal("sleep", SLEEP)
    journal("naps", SLEEP)
    night = tell("sleep", {"hours": 6})
    with pytest.raises(ValueError, match="an entry of naps"):
        tell("naps", {"retracts": night["id"]})


def test_the_numbers_are_averaged_grouped_and_compared_with_an_earlier_day():
    journal("sleep", SLEEP)
    journal("spent", SPENT)
    for days_ago, hours in ((2, 6), (1, 8)):
        tell("sleep", {"hours": hours, "quality": 3}, days_ago)
    wrong = tell("sleep", {"hours": 20}, 0)
    tell("sleep", {"replaces": wrong["id"], "hours": 7}, 0)
    for amount, category in ((40, "food"), (60, "food"), (90, "books")):
        tell("spent", {"amount": amount, "category": category})
    assert rows("observations", ["sleep"], {"h": {"field": "payload.hours", "take": "avg"}}, group={"by": ["tracker.slug"]}) == [[7]]
    assert rows("observations", ["spent"], {"c": "payload.category", "sum": {"field": "payload.amount", "take": "sum"}},
                group={"by": ["payload.category"]}, order=["-sum"]) == [["food", 100], ["books", 90]]
    assert rows("trackers", ["sleep"], {"now": "latest.hours", "before": "previous.hours", "change": "change.hours", "q": "latest.quality"}) == [[7, 8, -1, 3]]
    # Every journal at once: one that has no such field has nothing under it.
    assert rows("trackers", {"kind": "journal"}, {"s": "tracker.slug", "h": "latest.hours", "a": "latest.amount"}, order=["s"]) == [["sleep", 7, None], ["spent", None, 90]]
    assert rows("observations", "all", {"h": "payload.hours"}, where=[{"field": "payload.hours", "op": "gte", "value": 7}]) == [[7], [8]]
    with pytest.raises(ValueError, match="payload.hours', which observations of these trackers do not have"):
        rows("observations", ["spent"], {"h": "payload.hours"})


def test_a_field_named_like_a_number_of_another_kind_stays_apart():
    journal("shop", {"fields": [{"name": "price", "type": "number"}, {"name": "score", "type": "text"}]})
    stock = Tracker.objects.create(slug="abc", title="ABC", kind="stock", view="price", brief="b", subject={"ticker": "ABC", "good_below": 9.0})
    Observation.objects.create(tracker=stock, observed_at=timezone.now(), summary="tick", payload={"price": 10.0})
    tell("shop", {"price": 3, "score": "good"})
    assert rows("observations", "all", {"p": "price"}, where=[{"field": "price", "op": "exists"}]) == [[10]]
    assert rows("trackers", "all", {"s": "tracker.slug", "p": "latest.price"}, order=["s"]) == [["abc", 10], ["shop", 3]]
    assert "latest.score" not in tools.describe_data("journal")["fields_by_kind"]["journal"]["trackers"]


def test_the_agent_is_told_each_journals_fields():
    journal("sleep", SLEEP)
    journal("worries", WORRY)
    described = tools.describe_data("journal")["fields_by_kind"]["journal"]
    assert described["payload_of_each"] == {"sleep": ["hours", "quality"], "worries": ["topic", "strength", "came_true"]}
    assert described["observations"] == {"subject.fields": "json", "payload.hours": "number", "payload.quality": "number",
                                         "payload.topic": "text", "payload.strength": "number", "payload.came_true": "bool"}


def test_a_field_with_entries_keeps_its_meaning_and_everything_else_may_change():
    journal("sleep", SLEEP)
    tell("sleep", {"hours": 6})
    minutes, words = {**HOURS, "unit": "min"}, {"name": "hours", "type": "text"}
    for fields in ([minutes, QUALITY], [words, QUALITY], [QUALITY]):
        with pytest.raises(ValueError, match="already hold 'hours'"):
            tools.update_tracker("sleep", subject={"fields": fields})
        form = TrackerForm(instance=Tracker.objects.get(slug="sleep"), data={
            "slug": "sleep", "title": "Sleep", "kind": "journal", "subject": '{"fields": %s}' % json.dumps(fields), "brief": "b",
            "status": "active", "view": "journal", "view_params": "{}", "cadence": "weekly"})
        assert "already hold" in str(form.errors["subject"]), "the admin site goes by the same rule"
    dream = {"name": "dream", "type": "text"}
    tools.update_tracker("sleep", subject={"fields": [{**HOURS, "label": "Hours", "max": 16}, dream]})   # no entry holds quality
    assert tell("sleep", {"hours": 7, "dream": "a boat"})["payload"] == {"hours": 7, "dream": "a boat"}


def test_a_component_draws_a_journal_and_says_so_when_the_field_is_gone():
    journal("sleep", SLEEP)
    tell("sleep", {"hours": 6}, 1)
    tell("sleep", {"hours": 8})
    tools.add_page("night", "Night")
    source = {"query": {"from": "observations", "trackers": ["sleep"], "columns": {"at": "observed_at", "value": "payload.hours"}}}
    assert tools.add_component("hours", "night", "line", "Hours", {"unit": "h"}, source)["has_data"]
    drawn = signed_in().get("/api/pages").json()[0]["components"][0]
    assert [point["value"] for point in drawn["data"]["series"][0]["points"]] == [6, 8]
    Tracker.objects.get(slug="sleep").delete()
    drawn = signed_in().get("/api/pages").json()[0]["components"][0]
    assert drawn["error"] == "no tracker of this query has payload.hours any more"


def test_the_screen_reads_a_journal_without_what_was_taken_back():
    journal("sleep", SLEEP)
    wrong = tell("sleep", {"hours": 20})
    right = tell("sleep", {"replaces": wrong["id"], "hours": 7})
    detail = signed_in().get("/api/trackers/sleep").json()
    assert detail["observations"] == 1 and [each["id"] for each in detail["recent_observations"]] == [right["id"]]
    focus = tools.set_focus("sleep", {"observation": right["id"]})
    assert focus["view"] == "journal"


def test_an_agent_that_does_not_speak_for_the_admin_knows_of_no_journal(monkeypatch):
    journal("sleep", SLEEP)
    tell("sleep", {"hours": 6}, words="slept badly")
    robot = MCPAgent.objects.create(name="robot")
    message = Message.objects.create(conversation=Conversation.objects.create(mcp_agent=robot), direction="in", text="?", sent_at=timezone.now())
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(message.pk))
    assert tools.list_trackers() == [] and tools.search_observations("slept") == []
    assert "journal" not in tools.describe_data()["fields_by_kind"] and "journal" not in tools.describe_data("journal")["fields_by_kind"]
    assert rows("observations", "all", {"s": "summary"}) == []
    with pytest.raises(ValueError, match="'payload.hours'"):
        rows("observations", "all", {"h": "payload.hours"})
    with pytest.raises(Tracker.DoesNotExist):
        tools.get_tracker("sleep")


def test_a_request_to_the_coding_agent_does_not_name_a_journal():
    journal("piano", SLEEP)
    MCPAgent.objects.create(name="coder", writes_component_types=True)
    with pytest.raises(ValueError, match="the request says 'Piano'"):
        tools.request_component_type("dial", "A dial of the hours of piano", {}, {"value": "the number"})
