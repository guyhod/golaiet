"""The dashboard's pages and the components on them: what the agent's tools accept, what a component draws
from its trackers, where a focus lands, and the topic's reading, the number a component follows."""
from datetime import timedelta

import re
from pathlib import Path

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.utils import timezone

from agent import tools
from agent.flows import mcp_agent_reply, reply
from core import components
from core.admin import ComponentForm
from core.models import Assessment, Component, Focus, Observation, Page, Tracker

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
    """The components of the page named board, as the screen reads them."""
    return next(page["components"] for page in Client().get("/api/pages").json() if page["slug"] == "board")


def add(slug: str, type_name: str, trackers: list[str], page: str = "board", **more) -> dict:
    """A component of these trackers, on a page that is opened when it is not there yet."""
    if not Page.objects.filter(slug=page).exists():
        tools.add_page(page, page.title())
    config = {"trackers": trackers, **{name: more.pop(name) for name in ("measure", "days", "limit") if name in more}}
    return tools.add_component(slug, page, type_name, more.pop("title", slug), config, **more)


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


# ---------------- pages ----------------

@pytest.mark.django_db
def test_a_page_is_opened_renamed_moved_and_removed(monkeypatch):
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", "")
    assert Client().get("/api/pages").json() == []
    for slug in ("market", "world", "home"):
        tools.add_page(slug, slug.title())
    assert tools.add_page("first", "First", position=1)["position"] == 1
    assert tools.update_page("home", title="Home now", position=2)["title"] == "Home now"
    assert [(page["slug"], page["title"]) for page in Client().get("/api/pages").json()] == [
        ("first", "First"), ("home", "Home now"), ("market", "Market"), ("world", "World")]
    assert [page["position"] for page in tools.list_pages()] == [1, 2, 3, 4]
    assert tools.remove_page("world")["removed"]["slug"] == "world"
    for arguments, refusal in ((("market", "Again"), "already exists; use update_page"), (("Bad Slug", "T"), "slug must be"),
                               (("p", " "), "title must have"), (("p", "T", 0), "position must be")):
        with pytest.raises(ValueError, match=refusal):
            tools.add_page(*arguments)
    with pytest.raises(ValueError, match="no page is named"):
        tools.update_page("world", title="x")
    assert Page.objects.count() == 3


@pytest.mark.django_db
def test_a_page_that_holds_components_is_not_removed_unless_that_is_said():
    topic()
    add("a", "list", ["rate"], page="market"), add("b", "list", ["rate"], page="market")
    with pytest.raises(ValueError, match=r"holds 2 components \(a, b\): move them with update_component"):
        tools.remove_page("market")
    assert Component.objects.count() == 2
    assert tools.remove_page("market", with_components=True)["removed"]["components"] == ["a", "b"]
    assert not Component.objects.exists() and Tracker.objects.count() == 1


# ---------------- components ----------------

@pytest.mark.django_db
def test_a_component_is_added_drawn_changed_and_removed(monkeypatch):
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", "")
    rate = topic()
    added = add("dollar", "number", ["rate"], title="Dollar rate")
    assert added["config"] == {"trackers": ["rate"], "measure": "reading", "days": 30}
    assert (added["page"], added["width"], added["height"], added["has_data"]) == ("board", 1, "auto", False)
    assert board()[0]["empty"] is True
    read(rate, 3.5, days_ago=40), read(rate, 3.6, days_ago=10), read(rate, 3.7)
    assert tools.list_components()[0]["has_data"] is True
    [drawn] = board()
    assert (drawn["title"], drawn["type"], drawn["empty"], drawn["error"]) == ("Dollar rate", "number", False, None)
    assert drawn["data"]["trackers"] == [{"slug": "rate", "view": "feed"}]
    [series] = drawn["data"]["series"]
    assert [point["value"] for point in series["points"]] == [3.6, 3.7]
    assert series["latest"]["value"] == 3.7 and series["unit"] == "ILS"

    changed = tools.update_component("dollar", type="line", config={"days": 60}, width=3, height="large", title="Dollar")
    assert changed["config"] == {"trackers": ["rate"], "measure": "reading", "days": 60}
    assert (changed["type"], changed["width"], changed["height"], changed["title"]) == ("line", 3, "large", "Dollar")
    assert len(board()[0]["data"]["series"][0]["points"]) == 3
    assert tools.update_component("dollar", config={"days": None})["config"]["days"] == 30   # null: back to the default
    assert tools.update_component("dollar", type="list")["config"] == {"trackers": ["rate"], "limit": 6}

    tools.remove_component("dollar")
    assert board() == [] and rate.observations.count() == 3
    with pytest.raises(ValueError, match="no component is named"):
        tools.remove_component("dollar")


@pytest.mark.django_db
def test_a_component_moves_to_another_page_and_keeps_its_name():
    topic()
    add("a", "list", ["rate"]), add("b", "list", ["rate"]), add("c", "list", ["rate"], page="market")
    moved = tools.update_component("a", page="market")
    assert (moved["page"], moved["position"]) == ("market", 2)
    assert tools.update_component("b", page="market", position=1)["position"] == 1
    assert [component["slug"] for component in tools.list_components("market")] == ["b", "c", "a"]
    assert tools.list_components("board") == [] and [page["components"] for page in tools.list_pages()] == [[], ["b", "c", "a"]]
    with pytest.raises(ValueError, match="no page is named .nowhere."):
        tools.update_component("a", page="nowhere")
    with pytest.raises(ValueError, match="already exists; use update_component"):
        add("a", "list", ["rate"])   # one name across the whole dashboard, whatever the page


@pytest.mark.django_db
def test_new_trackers_keep_the_measure_they_all_offer_and_the_one_they_do_not_is_named_again():
    topic(), topic("euro"), stock("abc")
    add("w", "line", ["rate"], measure="score")
    assert tools.update_component("w", config={"trackers": ["rate", "euro"]})["config"]["measure"] == "score"
    with pytest.raises(ValueError, match=r"do not all offer score \(abc: price\)"):
        tools.update_component("w", config={"trackers": ["abc"]})
    changed = tools.update_component("w", config={"trackers": ["abc"], "measure": None})
    assert changed["config"] == {"trackers": ["abc"], "measure": "price", "days": 30}


@pytest.mark.django_db
@pytest.mark.parametrize("arguments, refusal", [
    (("w", "board", "pie", "W", {"trackers": ["rate"]}), "unknown component type 'pie'; known: number, line"),
    (("w", "board", "number", "W", {"trackers": ["rate", "euro"]}), "takes 1 trackers"),
    (("w", "board", "line", "W", {"trackers": []}), "takes 1 to 6 trackers"),
    (("w", "board", "line", "W", {}), "takes 1 to 6 trackers"),
    (("w", "board", "line", "W", {"trackers": "rate"}), "trackers must be a list of slugs"),
    (("w", "board", "line", "W", {"trackers": ["nope"]}), "no tracker is named nope"),
    (("w", "board", "line", "W", {"trackers": ["rate", "abc"]}), "do not all offer"),
    (("w", "board", "line", "W", {"trackers": ["rate", "copper"]}), "one chart has one scale"),
    (("w", "board", "line", "W", {"trackers": ["news"], "measure": "reading"}), "do not all offer reading"),
    (("w", "board", "line", "W", {"trackers": ["rate"], "days": 0}), "days must be a whole number"),
    (("w", "board", "list", "W", {"trackers": ["rate"], "days": 5}), "a list component does not take days; it takes trackers, limit"),
    (("w", "board", "list", "W", {"trackers": ["stretch"]}), "Life screen"),
    (("w", "board", "list", "W", ["rate"]), "config must be an object"),
    (("w", "nowhere", "list", "W", {"trackers": ["rate"]}), "no page is named 'nowhere'"),
    (("w", "board", "list", "W", {"trackers": ["rate"]}, 5), "width must be a whole number of columns from 1 to 4"),
    (("w", "board", "list", "W", {"trackers": ["rate"]}, 1, "huge"), "height must be one of auto, small"),
    (("w", "board", "list", "W", {"trackers": ["rate"]}, 1, "auto", 0), "position must be"),
    (("Bad Slug", "board", "list", "W", {"trackers": ["rate"]}), "slug must be"),
    (("w", "board", "list", " ", {"trackers": ["rate"]}), "title must have"),
])
def test_a_component_that_cannot_be_drawn_is_refused_with_what_to_change(arguments, refusal):
    topic(), topic("euro"), topic("copper", unit="USD"), topic("news", unit=None), stock("abc")
    Tracker.objects.create(slug="stretch", title="Stretch", kind="practice", brief="b", subject={"color": "red", "started": "2026-10-01"})
    tools.add_page("board", "Board")
    with pytest.raises(ValueError, match=refusal):
        tools.add_component(*arguments)
    assert not Component.objects.exists()


@pytest.mark.django_db
def test_components_keep_their_order_when_one_is_put_between():
    topic()
    for slug in ("a", "b", "c"):
        add(slug, "list", ["rate"])
    add("first", "list", ["rate"], position=1)
    tools.update_component("c", position=2)
    assert [component["slug"] for component in board()] == ["first", "c", "a", "b"]
    tools.remove_component("c")
    add("last", "list", ["rate"])
    assert [component["slug"] for component in board()] == ["first", "a", "b", "last"]


@pytest.mark.django_db
def test_every_type_is_described_by_its_own_module_and_drawn_by_a_file_of_its_name():
    described = {each["type"]: each for each in tools.list_component_types()}
    assert tuple(described) == components.NAMES
    for name, each in described.items():
        assert each["draws"] and "trackers" in each["config"] and each["focus"] == components.get(name).FOCUS
    assert described["list"]["focus"] == ("observation",) and set(described["bars"]["config"]) == {"trackers", "measure"}
    # A type is a module here and a file of the same name in the dashboard; the frame and the registry are not types.
    drawn = Path(__file__).resolve().parent.parent / "dashboard" / "src" / "components"
    assert {path.stem for path in drawn.glob("*.tsx") if path.stem.islower()} == set(components.NAMES)


# ---------------- the focus ----------------

@pytest.mark.django_db
def test_the_screen_is_moved_to_a_page_and_to_one_component_on_it():
    rate = topic()
    add("w", "list", ["rate"], page="market")
    shown = tools.set_focus(page="market")
    assert (shown["view"], shown["page"], shown["component"], shown["view_params"]) == ("page", "market", None, {})
    shown = tools.set_focus(component="w", enlarge=True, note="what he asked")
    assert (shown["view"], shown["page"], shown["component"], shown["view_params"]) == ("page", "market", "w", {"enlarge": True})
    assert Client().get("/api/focus").json() == {**shown, "set_at": Focus.current().set_at.isoformat()}
    # A component that was moved since is found on the page it is on now, and one that was removed leaves the overview's nothing.
    tools.add_page("world", "World"), tools.update_component("w", page="world")
    assert Client().get("/api/focus").json()["page"] == "world"
    item = Observation.objects.create(tracker=rate, observed_at=timezone.now(), source_url="https://n.example/1", summary="News.")
    assert tools.set_focus(component="w", view_params={"observation": item.pk})["view_params"] == {"observation": item.pk}
    tools.remove_component("w")
    gone = Client().get("/api/focus").json()
    assert (gone["component"], gone["page"], gone["tracker"]) == (None, None, None)
    assert tools.set_focus(screen="stocks")["view"] == "stocks" and tools.set_focus()["view"] == "overview"


@pytest.mark.django_db
def test_a_focus_points_at_one_thing_inside_a_view():
    rate, other = topic(), topic("other")
    old = read(rate, 3.5, days_ago=90)
    read(rate, 3.6), read(rate, 3.7)
    Tracker.objects.create(slug="isr", title="Israel", kind="country_risk", view="globe", subject={"iso3": "ISR"}, brief="b")
    add("line", "line", ["rate"]), add("news", "list", ["rate"])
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
            ({"slug": "rate", "screen": "stocks"}, "give one"), ({"component": "line", "page": "board"}, "give one"),
            ({"view_params": {"lens": "security"}}, "give its slug, or the component"),
            ({"page": "board", "enlarge": True}, "name the component"),
            ({"component": "line", "view_params": {"observation": old.pk}}, "inside a line component a focus takes nothing, not observation"),
            ({"component": "news", "view_params": {"observation": old.pk}}, "not among the rows this list shows now"),
            ({"component": "nope"}, "no component is named"), ({"page": "nope"}, "no page is named"),
            ({"screen": "board"}, "screen must be one of globe, stocks, news, life, list; a page that was added is shown with page")):
        with pytest.raises(ValueError, match=refusal):
            tools.set_focus(**arguments)
    assert Focus.current().set_at == before


# ---------------- who may arrange the dashboard ----------------

def test_only_the_admins_own_sessions_are_given_the_tools_that_arrange_the_dashboard():
    arranging = {"add_page", "update_page", "remove_page", "add_component", "update_component", "remove_component", "set_focus"}
    assert arranging <= {function.__name__ for function in tools.ALL}
    assert reply.ALLOWED_TOOLS[0] == "mcp__golaiet__*"   # the admin's conversation, and his own agent's, which is given the same list
    assert not arranging & {name.removeprefix("mcp__golaiet__") for name in mcp_agent_reply.QUESTION_TOOLS}


@pytest.mark.django_db
def test_a_tracker_that_this_session_may_not_know_of_cannot_be_named(monkeypatch):
    monkeypatch.setattr(tools, "_trackers", lambda: Tracker.objects.exclude(slug="rate"))
    topic()
    tools.add_page("board", "Board")
    with pytest.raises(ValueError, match="no tracker is named rate"):
        tools.add_component("w", "board", "list", "W", {"trackers": ["rate"]})


# ---------------- what is drawn ----------------

@pytest.mark.django_db
def test_bars_and_levels_and_news():
    abc, xyz = stock("abc"), stock("xyz")
    read(abc, 90.0, field="price"), read(abc, 95.0, field="price")
    Observation.objects.create(tracker=xyz, observed_at=timezone.now(), source_url="https://n.example/1", summary="Results are out.")
    Assessment.objects.create(tracker=abc, state={"level": "opportunity", "price": 95.0, "good_below": 100.0}, reason="r")
    add("bars", "bars", ["xyz", "abc"]), add("levels", "levels", ["abc", "xyz"]), add("list", "list", ["abc", "xyz"])
    bars, levels, news = (component["data"] for component in board())
    assert [series["latest"] and series["latest"]["value"] for series in bars["series"]] == [None, 95.0]   # in the order given
    assert [(row["level"], row["level_rank"]) for row in levels["levels"]] == [("opportunity", 1), (None, -1)]
    assert [item["summary"] for item in news["news"]] == ["Results are out."]   # price ticks are not news
    assert [component["empty"] for component in board()] == [False, False, False]


@pytest.mark.django_db
def test_a_long_line_keeps_the_last_point_of_each_day():
    abc = stock("abc")
    noon = timezone.localtime().replace(hour=12, minute=0) - timedelta(days=3)
    for hours, price in ((0, 1.0), (1, 2.0), (24, 3.0)):
        Observation.objects.create(tracker=abc, observed_at=noon + timedelta(hours=hours), summary="s", payload={"price": price})
    add("w", "line", ["abc"], days=90)
    assert [point["value"] for point in board()[0]["data"]["series"][0]["points"]] == [2.0, 3.0]
    tools.update_component("w", config={"days": 7})
    assert len(board()[0]["data"]["series"][0]["points"]) == 3


@pytest.mark.django_db
def test_the_page_stands_when_a_tracker_loses_its_reading_or_is_deleted_or_a_row_is_broken():
    rate = topic()
    read(rate, 3.7)
    add("w", "number", ["rate"])
    tools.update_tracker("rate", subject={"query": "rate"})
    assert board()[0]["data"]["series"][0]["latest"] is None and board()[0]["empty"] is True
    rate.delete()
    assert board()[0]["data"]["series"] == []
    # Rows written around the check: a type this code does not have, and a config without what the type reads.
    Component.objects.create(slug="x", page=Page.objects.get(), type="hologram", title="X", position=2)
    Component.objects.create(slug="y", page=Page.objects.get(), type="list", title="Y", position=3)
    _, unknown, unconfigured = board()
    assert "unknown component type 'hologram'" in unknown["error"] and unknown["data"] is None
    assert unconfigured["error"] and tools.list_components()[2]["has_data"] is False


@pytest.mark.django_db
def test_the_admin_form_goes_by_the_same_rules():
    tools.add_page("board", "Board")
    form = {"slug": "w", "page": Page.objects.get().pk, "type": "line", "title": "W", "config": '{"trackers": ["%s"]}' % topic().slug,
            "width": 1, "height": "auto", "position": 1}
    refused = ComponentForm({**form, "config": '{"trackers": ["rate"], "limit": 3}'})
    assert not refused.is_valid() and "does not take limit" in str(refused.errors)
    assert not ComponentForm({**form, "width": 9}).is_valid() and not ComponentForm({**form, "type": "pie"}).is_valid()
    ComponentForm(form).save()
    assert Component.objects.get().config == {"trackers": ["rate"], "measure": "reading", "days": 30}


# ---------------- the widgets that were there ----------------

@pytest.mark.django_db(transaction=True)
def test_the_widgets_of_before_come_through_the_migration_as_components_that_draw_the_same():
    """Back to the schema that had widgets, invented rows in it, and forward again through the migration."""
    before, after = [("core", "0007_widgets")], [("core", "0008_pages_and_components")]
    executor = MigrationExecutor(connection)
    executor.migrate(before)
    try:
        old = executor.loader.project_state(before).apps
        Widget, OldTracker, OldFocus = (old.get_model("core", name) for name in ("Widget", "Tracker", "Focus"))
        rate = OldTracker.objects.create(slug="rate", title="Rate", kind="topic", brief="b", subject={"query": "q", "reading": "the rate", "unit": "ILS"})
        euro = OldTracker.objects.create(slug="euro", title="Euro", kind="topic", brief="b", subject={"query": "q", "reading": "the euro", "unit": "ILS"})
        line = Widget.objects.create(slug="rates", title="Rates", kind="line", options={"measure": "reading", "days": 60}, wide=True, position=2)
        line.trackers.set([rate, euro])
        Widget.objects.create(slug="now", title="Now", kind="number", options={"measure": "reading", "days": 30}, position=1).trackers.set([rate])
        OldFocus.objects.create(pk=1, view="board", view_params={"widget": "rates"}, note="the rates")
        pointed_at = OldFocus.objects.get().set_at
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(after)
    read(Tracker.objects.get(slug="rate"), 3.7), read(Tracker.objects.get(slug="euro"), 4.1)
    now, rates = board()
    assert [page["title"] for page in Client().get("/api/pages").json()] == ["Board"]
    assert (now["slug"], now["type"], now["width"], now["config"]) == ("now", "number", 1, {"trackers": ["rate"], "measure": "reading", "days": 30})
    assert (rates["title"], rates["type"], rates["width"], rates["height"]) == ("Rates", "line", 2, "auto")
    assert rates["config"] == {"trackers": ["euro", "rate"], "measure": "reading", "days": 60}
    assert [series["latest"]["value"] for series in rates["data"]["series"]] == [4.1, 3.7]
    for component in Component.objects.all():   # what the migration wrote is what the check of today would store
        assert components.validate(component.type, component.config, Tracker.objects.all()) == component.config
    focus = Client().get("/api/focus").json()
    assert (focus["view"], focus["component"], focus["page"], focus["view_params"], focus["note"]) == ("page", "rates", "board", {}, "the rates")
    assert Focus.current().set_at == pointed_at   # an open dashboard is not moved by the migration


@pytest.mark.django_db(transaction=True)
def test_a_database_without_widgets_gets_no_row_from_the_migration():
    executor = MigrationExecutor(connection)
    executor.migrate([("core", "0007_widgets")])
    try:
        old = executor.loader.project_state([("core", "0007_widgets")]).apps
        old.get_model("core", "Focus").objects.create(pk=1, view="board")
    finally:
        MigrationExecutor(connection).migrate([("core", "0008_pages_and_components")])
    assert not Page.objects.exists() and not Component.objects.exists()
    assert Focus.current().view == "overview"
