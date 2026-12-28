"""The board of widgets: what the agent's tools accept, what a widget draws from its trackers, and the
topic's reading, the number a widget follows."""
from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from agent import tools
from core.admin import WidgetForm
from core.models import Assessment, Focus, Observation, Tracker, Widget

PAGE = "https://rates.example/today"


def topic(slug="rate", unit="ILS", **subject) -> Tracker:
    fields = {"query": slug, **({"reading": f"the {slug}", "unit": unit} if unit else {}), **subject}
    return Tracker.objects.create(slug=slug, title=slug.title(), kind="topic", subject=fields, brief="Follow it.")


def stock(slug: str) -> Tracker:
    return Tracker.objects.create(slug=slug, title=slug.upper(), kind="stock", view="price", brief="A thesis.",
                                  subject={"ticker": slug.upper(), "good_below": 100.0})


def read(tracker: Tracker, value: float, days_ago: float = 0, field="figure") -> Observation:
    payload = {"figure": value, "reading": True} if field == "figure" else {"price": value}
    return Observation.objects.create(tracker=tracker, observed_at=timezone.now() - timedelta(days=days_ago), summary="s", payload=payload)


def board() -> list[dict]:
    return Client().get("/api/widgets").json()


# ---------------- a topic's reading ----------------

@pytest.mark.django_db
def test_one_page_is_read_again_and_again_and_news_from_a_page_is_filed_once():
    rate = topic()
    reading = {"figure": 3.7, "reading": True}
    first = tools.record_observation(rate.slug, "2026-10-08T07:00", PAGE, "The rate is 3.7.", reading)
    assert tools.record_observation(rate.slug, "2026-10-09T07:00", PAGE, "The rate is 3.7.", reading)["duplicate"] is False
    assert tools.record_observation(rate.slug, "2026-10-08T07:00", PAGE, "Again.", reading)["id"] == first["id"]
    assert tools.record_observation(rate.slug, "2026-10-08", "https://n.example/1", "The bank spoke.")["duplicate"] is False
    assert tools.record_observation(rate.slug, "2026-10-09", "https://n.example/1", "The bank spoke.")["duplicate"] is True
    assert rate.observations.count() == 3
    with pytest.raises(IntegrityError), transaction.atomic():
        Observation.objects.create(tracker=rate, observed_at=timezone.now(), source_url="https://n.example/1", summary="s")


@pytest.mark.django_db
def test_a_reading_is_refused_without_its_number_or_on_a_tracker_that_keeps_none():
    topic(), topic("news", unit=None)
    with pytest.raises(ValueError, match="payload.figure"):
        tools.record_observation("rate", "2026-10-08", PAGE, "s", {"reading": True})
    with pytest.raises(ValueError, match="keeps no reading"):
        tools.record_observation("news", "2026-10-08", PAGE, "s", {"figure": 1.0, "reading": True})
    with pytest.raises(ValueError, match="come together"):
        tools.create_tracker("other", "Other", "topic", {"query": "q", "reading": "a rate"}, "brief")


@pytest.mark.django_db
def test_the_collector_is_asked_for_the_reading_only_where_there_is_one():
    from agent.flows import collect
    assert '"reading": true' in collect.prompt(topic()) and "in ILS" in collect.prompt(Tracker.objects.get(slug="rate"))
    assert "reading" not in collect.prompt(topic("news", unit=None))


# ---------------- the tools ----------------

@pytest.mark.django_db
def test_a_widget_is_added_drawn_changed_and_removed(monkeypatch):
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", "")
    rate = topic()
    added = tools.add_widget("dollar", "Dollar rate", "number", ["rate"])
    assert added["measure"] == "reading" and added["days"] == 30 and added["has_data"] is False
    read(rate, 3.5, days_ago=40), read(rate, 3.6, days_ago=10), read(rate, 3.7)
    assert tools.list_widgets()[0]["has_data"] is True
    [drawn] = board()
    assert drawn["title"] == "Dollar rate" and drawn["trackers"] == [{"slug": "rate", "view": "feed"}]
    assert [point["value"] for point in drawn["series"][0]["points"]] == [3.6, 3.7]
    assert drawn["series"][0]["latest"]["value"] == 3.7 and drawn["series"][0]["unit"] == "ILS"

    changed = tools.update_widget("dollar", kind="line", days=60, wide=True, title="Dollar")
    assert (changed["kind"], changed["days"], changed["measure"], changed["wide"], changed["title"]) == ("line", 60, "reading", True, "Dollar")
    assert len(board()[0]["series"][0]["points"]) == 3
    assert "measure" not in tools.update_widget("dollar", kind="list")

    tools.remove_widget("dollar")
    assert board() == [] and rate.observations.count() == 3
    with pytest.raises(ValueError, match="no widget is named"):
        tools.remove_widget("dollar")


@pytest.mark.django_db
def test_new_trackers_keep_the_measure_they_all_offer_and_change_the_one_they_do_not():
    topic(), topic("euro"), stock("abc")
    tools.add_widget("w", "W", "line", ["rate"], measure="score")
    assert tools.update_widget("w", trackers=["rate", "euro"])["measure"] == "score"
    changed = tools.update_widget("w", trackers=["abc"])
    assert changed["measure"] == "price" and changed["trackers"] == ["abc"]


@pytest.mark.django_db
@pytest.mark.parametrize("arguments, refusal", [
    (("w", "W", "pie", ["rate"]), "kind must be one of"),
    (("w", "W", "number", ["rate", "euro"]), "takes 1 trackers"),
    (("w", "W", "line", []), "takes 1 to 6 trackers"),
    (("w", "W", "line", ["nope"]), "no tracker is named nope"),
    (("w", "W", "line", ["rate", "abc"]), "do not all offer"),
    (("w", "W", "line", ["rate", "copper"]), "one chart has one scale"),
    (("w", "W", "line", ["news"], "reading"), "do not all offer reading"),
    (("w", "W", "line", ["rate"], None, 0), "days must be a whole number"),
    (("w", "W", "list", ["rate"], None, 5), "does not take days"),
    (("w", "W", "list", ["stretch"]), "Life screen"),
    (("Bad Slug", "W", "list", ["rate"]), "slug must be"),
    (("w", " ", "list", ["rate"]), "title must have"),
])
def test_a_widget_that_cannot_be_drawn_is_refused(arguments, refusal):
    topic(), topic("euro"), topic("copper", unit="USD"), topic("news", unit=None), stock("abc")
    Tracker.objects.create(slug="stretch", title="Stretch", kind="practice", brief="b", subject={"color": "red", "started": "2026-10-01"})
    with pytest.raises(ValueError, match=refusal):
        tools.add_widget(*arguments)
    assert not Widget.objects.exists()


@pytest.mark.django_db
def test_widgets_keep_their_order_when_one_is_put_between():
    topic()
    for slug in ("a", "b", "c"):
        tools.add_widget(slug, slug, "list", ["rate"])
    tools.add_widget("first", "first", "list", ["rate"], position=1)
    tools.update_widget("c", position=2)
    assert [widget["slug"] for widget in board()] == ["first", "c", "a", "b"]
    tools.remove_widget("c")
    tools.add_widget("last", "last", "list", ["rate"])
    assert [widget["slug"] for widget in board()] == ["first", "a", "b", "last"]


@pytest.mark.django_db
def test_the_screen_is_moved_to_the_board():
    topic()
    assert tools.set_focus(screen="board")["view"] == "board"
    assert Focus.current().tracker is None
    tools.add_widget("w", "W", "list", ["rate"])
    shown = tools.set_focus(widget="w")
    assert (shown["view"], shown["view_params"]) == ("board", {"widget": "w"})
    assert tools.set_focus()["view_params"] == {}


@pytest.mark.django_db
def test_a_focus_points_at_one_thing_inside_a_view():
    rate, other = topic(), topic("other")
    old = read(rate, 3.5, days_ago=90)
    read(rate, 3.6), read(rate, 3.7)
    Tracker.objects.create(slug="isr", title="Israel", kind="country_risk", view="globe", subject={"iso3": "ISR"}, brief="b")
    assert tools.set_focus("rate", {"observation": old.pk})["view_params"] == {"observation": old.pk}
    assert tools.set_focus("isr", {"lens": "security"})["view"] == "globe"
    # The one pointed at is returned however old it is.
    detail = Client().get(f"/api/trackers/rate?limit=1&including={old.pk}").json()
    assert [row["id"] for row in detail["recent_observations"]][1:] == [old.pk]
    assert len(Client().get(f"/api/trackers/other?including={old.pk}").json()["recent_observations"]) == 0

    before = Focus.current().set_at
    for arguments, refusal in (
            ({"slug": "other", "view_params": {"observation": old.pk}}, "not an observation of other"),
            ({"slug": "isr", "view_params": {"lens": "weather"}}, "lens must be one of"),
            ({"slug": "rate", "view_params": {"station": "s"}}, "takes observation, not station"),
            ({"slug": "rate", "screen": "board"}, "give one"), ({"view_params": {"lens": "security"}}, "give its slug"),
            ({"widget": "nope"}, "no widget is named"), ({"screen": "wall"}, "screen must be one of")):
        with pytest.raises(ValueError, match=refusal):
            tools.set_focus(**arguments)
    assert Focus.current().set_at == before


# ---------------- what is drawn ----------------

@pytest.mark.django_db
def test_bars_and_levels_and_news():
    abc, xyz = stock("abc"), stock("xyz")
    read(abc, 90.0, field="price"), read(abc, 95.0, field="price")
    Observation.objects.create(tracker=xyz, observed_at=timezone.now(), source_url="https://n.example/1", summary="Results are out.")
    Assessment.objects.create(tracker=abc, state={"level": "opportunity", "price": 95.0, "good_below": 100.0}, reason="r")
    tools.add_widget("bars", "Bars", "bars", ["abc", "xyz"])
    tools.add_widget("levels", "Levels", "levels", ["abc", "xyz"])
    tools.add_widget("list", "News", "list", ["abc", "xyz"])
    bars, levels, news = board()
    assert [series["latest"] and series["latest"]["value"] for series in bars["series"]] == [95.0, None]
    assert [(row["level"], row["level_rank"]) for row in levels["levels"]] == [("opportunity", 1), (None, -1)]
    assert [item["summary"] for item in news["news"]] == ["Results are out."]   # price ticks are not news


@pytest.mark.django_db
def test_a_long_line_keeps_the_last_point_of_each_day():
    abc = stock("abc")
    noon = timezone.localtime().replace(hour=12, minute=0) - timedelta(days=3)
    for hours, price in ((0, 1.0), (1, 2.0), (24, 3.0)):
        Observation.objects.create(tracker=abc, observed_at=noon + timedelta(hours=hours), summary="s", payload={"price": price})
    tools.add_widget("w", "W", "line", ["abc"], days=90)
    assert [point["value"] for point in board()[0]["series"][0]["points"]] == [2.0, 3.0]
    tools.update_widget("w", days=7)
    assert len(board()[0]["series"][0]["points"]) == 3


@pytest.mark.django_db
def test_the_board_stands_when_a_tracker_loses_its_reading_or_is_deleted():
    rate = topic()
    read(rate, 3.7)
    tools.add_widget("w", "W", "number", ["rate"])
    tools.update_tracker("rate", subject={"query": "rate"})
    assert board()[0]["series"][0]["latest"] is None
    rate.delete()
    assert board()[0]["series"] == []


@pytest.mark.django_db
def test_the_admin_form_goes_by_the_same_rules():
    form = {"slug": "w", "title": "W", "kind": "line", "trackers": [topic().pk], "options": "{}", "position": 1}
    refused = WidgetForm({**form, "options": '{"limit": 3}'})
    assert not refused.is_valid() and "does not take limit" in str(refused.errors)
    WidgetForm(form).save()
    assert Widget.objects.get().options == {"measure": "reading", "days": 30}
