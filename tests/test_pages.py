"""The dashboard's pages and the components on them: what the agent's tools accept, what a component draws
from its source, where a focus lands, and the topic's reading, the number a component follows. The query
itself is tests/test_query.py."""
from datetime import timedelta

import json
from pathlib import Path

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from agent import tools
from agent.flows import mcp_agent_reply, reply
from core import components
from core import source as sources
from core.admin import ComponentForm
from core.models import Assessment, Component, Focus, Observation, Page, Tracker

from .signed_in import signed_in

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
    return next(page["components"] for page in signed_in().get("/api/pages").json() if page["slug"] == "board")


def numbers(trackers: list[str], field="reading", **more) -> dict:
    """A query for the number of these trackers, newest first."""
    columns = {"at": "observed_at", "name": "tracker.title", "value": field, "unit": "subject.unit"}
    if field == "price":
        columns.pop("unit")
    return {"query": {"from": "observations", "trackers": trackers, "where": [{"field": field, "op": "exists"}], "columns": columns,
                      "order": ["-at"], **more}}


def news(trackers: list[str], **more) -> dict:
    return {"query": {"from": "observations", "trackers": trackers, "order": ["-at"], **more,
                      "columns": {"at": "observed_at", "text": "summary", "url": "source_url", "name": "tracker.title"}}}


def values(columns: list[str], *rows) -> dict:
    return {"values": {"columns": columns, "rows": [list(row) for row in rows]}}


def add(slug: str, type_name: str, source: dict | None = None, page: str = "board", **more) -> dict:
    """A component on a page that is opened when it is not there yet."""
    if not Page.objects.filter(slug=page).exists():
        tools.add_page(page, page.title())
    return tools.add_component(slug, page, type_name, more.pop("title", slug), source=source, **more)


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
    assert signed_in().get("/api/pages").json() == []
    for slug in ("market", "world", "home"):
        tools.add_page(slug, slug.title())
    assert tools.add_page("first", "First", position=1)["position"] == 1
    assert tools.update_page("home", title="Home now", position=2)["title"] == "Home now"
    assert [(page["slug"], page["title"]) for page in signed_in().get("/api/pages").json()] == [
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
    add("a", "list", news(["rate"]), page="market"), add("b", "text", config={"text": "b"}, page="market")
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
    source = numbers(["rate"])
    added = add("dollar", "number", source, title="Dollar rate")
    assert added["config"] == {"days": 30} and added["source"] == {"query": {**source["query"], "limit": 100, "where": [{"field": "reading", "op": "exists", "value": True}]}}
    assert (added["page"], added["width"], added["height"], added["has_data"]) == ("board", 1, "auto", False)
    assert board()[0]["empty"] is True
    read(rate, 3.5, days_ago=40), read(rate, 3.6, days_ago=10), read(rate, 3.7)
    assert tools.list_components()[0]["has_data"] is True
    [drawn] = board()
    assert (drawn["title"], drawn["type"], drawn["empty"], drawn["error"], drawn["written_at"]) == ("Dollar rate", "number", False, None, None)
    assert drawn["trackers"] == [{"slug": "rate", "view": "feed"}]
    [series] = drawn["data"]["series"]
    assert [point["value"] for point in series["points"]] == [3.6, 3.7]   # the change is counted over the days
    assert (series["latest"]["value"], series["unit"], series["slug"]) == (3.7, "ILS", "rate")

    with pytest.raises(ValueError, match="a line component does not take days"):
        tools.update_component("dollar", type="line", config={"days": 60})
    changed = tools.update_component("dollar", type="line", width=3, height="large", title="Dollar")
    assert changed["config"] == {} and changed["source"] == added["source"]   # what the new type does not take is dropped
    assert (changed["type"], changed["width"], changed["height"], changed["title"]) == ("line", 3, "large", "Dollar")
    assert len(board()[0]["data"]["series"][0]["points"]) == 3
    with pytest.raises(ValueError, match="the source of a list component names its columns text and may add at, url, name; this one lacks text"):
        tools.update_component("dollar", type="list")
    assert tools.update_component("dollar", type="list", source=news(["rate"], limit=2))["source"]["query"]["limit"] == 2
    assert tools.update_component("dollar", type="text", config={"text": "gone"})["source"] == {}

    tools.remove_component("dollar")
    assert board() == [] and rate.observations.count() == 3
    with pytest.raises(ValueError, match="no component is named"):
        tools.remove_component("dollar")


@pytest.mark.django_db
def test_a_config_key_goes_back_to_its_default_with_null_and_the_others_stay():
    topic()
    add("w", "number", numbers(["rate"]), config={"days": 7, "unit": "x"})
    assert tools.update_component("w", config={"days": None})["config"] == {"days": 30, "unit": "x"}


@pytest.mark.django_db
def test_a_component_moves_to_another_page_and_keeps_its_name():
    for slug, page in (("a", "board"), ("b", "board"), ("c", "market")):
        add(slug, "text", page=page, config={"text": slug})
    moved = tools.update_component("a", page="market")
    assert (moved["page"], moved["position"]) == ("market", 2)
    assert tools.update_component("b", page="market", position=1)["position"] == 1
    assert [component["slug"] for component in tools.list_components("market")] == ["b", "c", "a"]
    assert tools.list_components("board") == [] and [page["components"] for page in tools.list_pages()] == [[], ["b", "c", "a"]]
    with pytest.raises(ValueError, match="no page is named .nowhere."):
        tools.update_component("a", page="nowhere")
    with pytest.raises(ValueError, match="already exists; use update_component"):
        add("a", "text", config={"text": "a"})   # one name across the whole dashboard, whatever the page


@pytest.mark.django_db
@pytest.mark.parametrize("type_name, more, refusal", [
    ("pie", {}, "unknown component type 'pie'; known: number, line"),
    ("line", {}, "a line component needs a source: query, or values"),
    ("line", {"source": {"sql": "select 1"}}, "one key: query, or values"),
    ("line", {"source": {**news(["rate"]), **values(["at"], ["x"])}}, "one key: query, or values"),
    ("line", {"source": numbers(["nope"])}, "no tracker is named nope"),
    ("line", {"source": news(["rate"])}, "this one lacks value"),
    ("line", {"source": numbers(["rate"], columns={"at": "observed_at", "value": "reading", "colour": "summary"})}, "has colour, which it does not read"),
    ("line", {"source": numbers(["rate", "copper"])}, "one component has one scale, and these are in ILS, USD"),
    ("line", {"source": values(["at", "value"], ["soon", 1])}, "at must hold ISO dates"),
    ("line", {"source": values(["at", "value"], [None, 1])}, "a line needs a time in every row"),
    ("line", {"source": values(["at", "value"], ["2026-10-01", "many"])}, "value must hold numbers"),
    ("number", {"source": numbers(["rate", "euro"])}, "a number shows one value, and its source names Euro, Rate"),
    ("number", {"source": numbers(["rate"]), "config": {"days": 0}}, "days must be a whole number"),
    ("list", {"source": news(["rate"]), "config": {"days": 5}}, "a list component does not take days; it takes no config"),
    ("list", {"source": news(["rate"]), "config": ["rate"]}, "config must be an object"),
    ("table", {"source": news(["rate"]), "config": {"link": "address"}}, "the source has no column address; it has at, text, url, name"),
    ("table", {"source": news(["rate"]), "config": {"headings": {"at": 5}}}, "headings must be an object of words"),
    ("table", {"source": values(["a", "b"], [1])}, "must be a list of 2 cells"),
    ("table", {"source": values(["a", "a"], [1, 2])}, "different names"),
    ("table", {"source": values(["a"])}, "1 to 200 rows"),
    ("table", {"source": values(["a"], [{"html": "x"}])}, "a cell is a text of up to 500 characters"),
    ("text", {"config": {"text": " "}}, "text must have 1 to 4000 characters"),
    ("text", {"config": {"text": "x"}, "source": news(["rate"])}, "a text component has no source"),
    ("text", {"config": {"text": "x"}, "width": 5}, "width must be a whole number of columns from 1 to 4"),
    ("text", {"config": {"text": "x"}, "height": "huge"}, "height must be one of auto, small"),
    ("text", {"config": {"text": "x"}, "position": 0}, "position must be"),
    ("text", {"config": {"text": "x"}, "title": " "}, "title must have"),
    ("text", {"config": {"text": "x"}, "slug": "Bad Slug"}, "slug must be"),
])
def test_a_component_that_cannot_be_drawn_is_refused_with_what_to_change(type_name, more, refusal):
    for tracker, value in ((topic(), 3.7), (topic("euro"), 4.1), (topic("copper", unit="USD"), 4.2)):
        read(tracker, value)
    with pytest.raises(ValueError, match=refusal):
        add(more.pop("slug", "w"), type_name, more.pop("source", None), **more)
    assert not Component.objects.exists()


@pytest.mark.django_db
def test_components_keep_their_order_when_one_is_put_between():
    for slug in ("a", "b", "c"):
        add(slug, "text", config={"text": slug})
    add("first", "text", config={"text": "first"}, position=1)
    tools.update_component("c", position=2)
    assert [component["slug"] for component in board()] == ["first", "c", "a", "b"]
    tools.remove_component("c")
    add("last", "text", config={"text": "last"})
    assert [component["slug"] for component in board()] == ["first", "a", "b", "last"]


@pytest.mark.django_db
def test_every_type_is_described_by_its_own_module_and_drawn_by_a_file_of_its_name():
    described = {each["type"]: each for each in tools.list_component_types()["types"]}
    assert tuple(described) == components.NAMES and set(tools.list_component_types()["source"]) == {"query", "values"}
    for name, each in described.items():
        assert each["draws"] and each["config"] == components.get(name).CONFIG and each["focus"] == components.get(name).FOCUS
    assert set(described["line"]["source_columns"]["needed"]) == {"at", "value"} and described["table"]["source_columns"] == "any"
    assert described["text"]["source"] == "none"
    # A type is a module here and a file of the same name in the dashboard; the frame and the registry are not types.
    drawn = Path(__file__).resolve().parent.parent / "dashboard" / "src" / "components"
    assert {path.stem for path in drawn.glob("*.tsx") if path.stem.islower()} == set(components.NAMES)


@pytest.mark.django_db
@pytest.mark.parametrize("name", components.NAMES)
def test_the_example_of_every_type_fills_a_component_once_its_names_are_put_in(name):
    """What Golaiet copies from works as it is written, on a tracker of the kind it names."""
    now = timezone.now()
    rate = Tracker.objects.create(slug="rate", title="Rate", kind="topic", brief="b", subject={"query": "q", "reading": "the rate", "unit": "ILS"})
    Observation.objects.create(tracker=rate, observed_at=now, source_url="https://n.example/1", summary="Read.", payload={"figure": 3.5, "reading": True})
    Assessment.objects.create(tracker=rate, state={"level": "watch"}, reason="r")
    spent = Tracker.objects.create(slug="spent", title="Spent", kind="journal", brief="b", subject={"fields": [
        {"name": "amount", "type": "number"}, {"name": "what", "type": "text"}]})
    Observation.objects.create(tracker=spent, observed_at=now, summary="Paint.", payload={"amount": 12, "what": "paint"})
    todo = Tracker.objects.create(slug="to-do", title="To do", kind="journal", brief="b", subject={"fields": [
        {"name": "task", "type": "text"}, {"name": "done", "type": "bool"}, {"name": "due", "type": "date"}]})
    Observation.objects.create(tracker=todo, observed_at=now, summary="Buy paint.", payload={"task": "Buy paint", "done": False})
    boat = Tracker.objects.create(slug="boat", title="Boat", kind="roadmap", brief="b", subject={})
    Assessment.objects.create(tracker=boat, reason="r", state={"level": "steady", "tracks": [
        {"stations": [{"id": "sand", "label": "Sand", "state": "current"}]}]})
    example = json.dumps(next(each["example"] for each in tools.list_component_types()["types"] if each["type"] == name))
    for word, own in (("tasks journal", "to-do"), ("topic", "rate"), ("journal", "spent"), ("roadmap", "boat"), ("number", "amount"), ("text", "what")):
        example = example.replace(f"<{word}>", own)
    assert "<" not in example
    tools.add_page("examples", "Examples")
    added = tools.add_component("example", "examples", name, "Example", **json.loads(example))
    assert "error" not in added and added["has_data"]


# ---------------- the focus ----------------

@pytest.mark.django_db
def test_the_screen_is_moved_to_a_page_and_to_one_component_on_it():
    rate = topic()
    add("w", "list", news(["rate"]), page="market")
    shown = tools.set_focus(page="market")
    assert (shown["view"], shown["page"], shown["component"], shown["view_params"]) == ("page", "market", None, {})
    shown = tools.set_focus(component="w", enlarge=True, note="what he asked")
    assert (shown["view"], shown["page"], shown["component"], shown["view_params"]) == ("page", "market", "w", {"enlarge": True})
    assert signed_in().get("/api/focus").json() == {**shown, "set_at": Focus.current().set_at.isoformat()}
    # A component that was moved since is found on the page it is on now, and one that was removed leaves the overview's nothing.
    tools.add_page("world", "World"), tools.update_component("w", page="world")
    assert signed_in().get("/api/focus").json()["page"] == "world"
    item = Observation.objects.create(tracker=rate, observed_at=timezone.now(), source_url="https://n.example/1", summary="News.")
    assert tools.set_focus(component="w", view_params={"observation": item.pk})["view_params"] == {"observation": item.pk}
    tools.remove_component("w")
    gone = signed_in().get("/api/focus").json()
    assert (gone["component"], gone["page"], gone["tracker"]) == (None, None, None)
    assert tools.set_focus(screen="stocks")["view"] == "stocks" and tools.set_focus()["view"] == "overview"


@pytest.mark.django_db
def test_a_focus_points_at_one_thing_inside_a_view():
    rate, other = topic(), topic("other")
    old = read(rate, 3.5, days_ago=90)
    read(rate, 3.6), read(rate, 3.7)
    Tracker.objects.create(slug="isr", title="Israel", kind="country_risk", view="globe", subject={"iso3": "ISR"}, brief="b")
    add("line", "line", numbers(["rate"])), add("news", "list", news(["rate"], where=[{"field": "payload.reading", "op": "exists", "value": False}]))
    assert tools.set_focus("rate", {"observation": old.pk})["view_params"] == {"observation": old.pk}
    assert tools.set_focus("isr", {"lens": "security"})["view"] == "globe"
    # The one pointed at is returned however old it is.
    detail = signed_in().get(f"/api/trackers/rate?limit=1&including={old.pk}").json()
    assert [row["id"] for row in detail["recent_observations"]][1:] == [old.pk]
    assert len(signed_in().get(f"/api/trackers/other?including={old.pk}").json()["recent_observations"]) == 0

    before = Focus.current().set_at
    for arguments, refusal in (
            ({"slug": "other", "view_params": {"observation": old.pk}}, "not an observation of other"),
            ({"slug": "isr", "view_params": {"lens": "weather"}}, "lens must be one of"),
            ({"slug": "rate", "view_params": {"station": "s"}}, "takes observation, not station"),
            ({"slug": "rate", "screen": "stocks"}, "give one"), ({"component": "line", "page": "board"}, "give one"),
            ({"view_params": {"lens": "security"}}, "give its slug, or the component"),
            ({"page": "board", "enlarge": True}, "name the component"),
            ({"component": "line", "view_params": {"observation": old.pk}}, "inside a line component a focus takes nothing, not observation"),
            ({"component": "news", "view_params": {"observation": old.pk}}, "not among the rows this component shows now"),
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
    with pytest.raises(ValueError, match="no tracker is named rate"):
        add("w", "list", news(["rate"]))


# ---------------- what is drawn ----------------

@pytest.mark.django_db
def test_bars_and_levels_and_news():
    abc, xyz = stock("abc"), stock("xyz")
    read(abc, 90.0, field="price"), read(abc, 95.0, field="price"), read(xyz, 99.0, field="price")
    results = Observation.objects.create(tracker=xyz, observed_at=timezone.now(), source_url="https://n.example/1", summary="Results are out.")
    Assessment.objects.create(tracker=abc, state={"level": "opportunity", "price": 95.0, "good_below": 100.0}, reason="r")
    add("bars", "bars", numbers(["abc", "xyz"], "price", group={"by": ["tracker.slug"]}))
    add("levels", "levels", {"query": {"from": "trackers", "trackers": {"kind": "stock"}, "columns": {"name": "tracker.title", "level": "state.level"}}})
    add("list", "list", news(["abc", "xyz"], where=[{"field": "source_url", "op": "exists"}]))
    bars, levels, listed = (component["data"] for component in board())
    assert [(series["title"], series["latest"]["value"]) for series in bars["series"]] == [("XYZ", 99.0), ("ABC", 95.0)]
    assert [(row["level"], row["level_rank"]) for row in levels["levels"]] == [("opportunity", 1), (None, -1)]
    assert [(item["text"], item["url"], item["slug"], item["id"]) for item in listed["items"]] == [("Results are out.", "https://n.example/1", "xyz", results.pk)]
    assert [component["empty"] for component in board()] == [False, False, False]
    assert tools.set_focus(component="levels", view_params={"tracker": "xyz"})["view_params"] == {"tracker": "xyz"}


@pytest.mark.django_db
def test_written_values_are_shown_with_the_day_they_were_written_and_keep_it_until_they_are_written_again():
    added = add("plan", "table", values(["what", "cost"], ["Kiln", 3.5], ["Loom", None]), config={"headings": {"cost": "Cost, USD"}})
    written_at = added["source"]["written_at"]
    [drawn] = board()
    assert drawn["written_at"] == written_at and drawn["trackers"] == []
    assert drawn["data"]["columns"] == [{"heading": "what", "type": "text"}, {"heading": "Cost, USD", "type": "number"}]
    assert [row["cells"] for row in drawn["data"]["rows"]] == [["Kiln", 3.5], ["Loom", None]]
    assert tools.update_component("plan", config={"headings": None}, title="New")["source"]["written_at"] == written_at
    assert tools.update_component("plan", source=values(["what"], ["Kiln"]))["source"]["written_at"] > written_at
    add("line", "line", values(["at", "name", "value"], ["2026-10-02", "a", 2], ["2026-10-01T09:00", "a", 1], ["2026-10-01", "b", 5]), config={"unit": "kg"})
    a, b = board()[1]["data"]["series"]
    assert ([point["value"] for point in a["points"]], a["unit"], a["slug"], b["latest"]["value"]) == ([1, 2], "kg", None, 5)
    add("levels", "levels", values(["name", "level"], ["Dam", "critical"], ["Road", "unheard of"]))
    assert [row["level_rank"] for row in board()[2]["data"]["levels"]] == [3, -1]
    long = tools.update_component("plan", source=values(["n"], *([place] for place in range(40))))
    assert len(long["source"]["values"]["rows"]) == 10 and long["source"]["rows_in_all"] == 40 and len(board()[0]["data"]["rows"]) == 40


@pytest.mark.django_db
def test_more_names_than_a_chart_has_colours_or_room_for_are_counted_and_not_drawn():
    names = [[f"n{place:02}", place, "2026-10-01"] for place in range(1, 24)]
    add("line", "line", values(["name", "value", "at"], *names)), add("bars", "bars", values(["name", "value"], *(row[:2] for row in names)))
    line, bars = (component["data"] for component in board())
    assert (len(line["series"]), line["left_out"]) == (6, 17)
    assert (len(bars["series"]), bars["left_out"], bars["series"][0]["title"]) == (20, 3, "n23")


@pytest.mark.django_db
def test_a_life_tracker_can_stand_beside_the_others():
    """The admin's own trackers reach a page like any other; the days that were taken back do not count."""
    walk = Tracker.objects.create(slug="walk", title="Walk", kind="practice", view="roadmap", brief="b", subject={"color": "red", "started": "2026-10-01"})
    first = Observation.objects.create(tracker=walk, observed_at=timezone.now(), summary="walked")
    Observation.objects.create(tracker=walk, observed_at=timezone.now(), summary="walked again")
    Observation.objects.create(tracker=walk, observed_at=timezone.now(), summary="wrong", payload={"retracts": first.pk})
    add("walks", "bars", {"query": {"from": "observations", "trackers": ["walk"], "group": {"by": ["tracker.slug"]},
                                    "columns": {"name": "tracker.title", "value": {"field": "summary", "take": "count"}}}})
    [drawn] = board()
    assert drawn["data"]["series"][0]["latest"]["value"] == 1 and drawn["trackers"] == [{"slug": "walk", "view": "roadmap"}]


@pytest.mark.django_db
def test_the_page_stands_when_a_tracker_loses_its_reading_or_is_deleted_or_a_row_is_broken():
    rate = topic()
    topic("euro")
    read(rate, 3.7)
    add("w", "line", numbers(["rate", "euro"]))
    tools.update_tracker("rate", subject={"query": "rate"})
    assert board()[0]["data"]["series"][0]["latest"]["value"] == 3.7 and board()[0]["error"] is None
    rate.delete()
    assert (board()[0]["empty"], board()[0]["missing"]) == (True, ["rate"])
    assert tools.list_components()[0]["trackers_that_are_gone"] == ["rate"]
    # Rows written around the check: a type this code does not have, and a source without what the type reads.
    Component.objects.create(slug="x", page=Page.objects.get(), type="hologram", title="X", position=2)
    Component.objects.create(slug="y", page=Page.objects.get(), type="list", title="Y", position=3)
    _, unknown, unfilled = board()
    assert "unknown component type 'hologram'" in unknown["error"] and unknown["data"] is None
    assert unfilled["error"] and tools.list_components()[2]["has_data"] is False


@pytest.mark.django_db
def test_the_admin_form_goes_by_the_same_rules():
    topic()
    tools.add_page("board", "Board")
    form = {"slug": "w", "page": Page.objects.get().pk, "type": "table", "title": "W", "config": "{}", "width": 1, "height": "auto", "position": 1,
            "source": json.dumps(values(["a"], ["x"]))}
    refused = ComponentForm({**form, "config": '{"limit": 3}'})
    assert not refused.is_valid() and "does not take limit" in str(refused.errors)
    assert not ComponentForm({**form, "width": 9}).is_valid() and not ComponentForm({**form, "type": "pie"}).is_valid()
    assert not ComponentForm({**form, "source": "{}"}).is_valid()
    ComponentForm(form).save()
    written_at = Component.objects.get().source["written_at"]
    again = ComponentForm({**form, "title": "New", "source": json.dumps(ComponentForm(instance=Component.objects.get()).initial["source"])},
                          instance=Component.objects.get())
    assert again.is_valid(), again.errors
    again.save()
    assert Component.objects.get().title == "New" and Component.objects.get().source["written_at"] == written_at
    query = ComponentForm({**form, "slug": "q", "source": json.dumps(news(["rate"]))})
    query.save()
    shown = ComponentForm(instance=Component.objects.get(slug="q")).initial["source"]
    assert list(shown["query"]["columns"]) == ["at", "text", "url", "name"]
    assert ComponentForm({**form, "slug": "q", "source": json.dumps(shown)}, instance=Component.objects.get(slug="q")).is_valid()


# ---------------- the widgets that were there ----------------

WIDGETS, LATEST = [("core", "0007_widgets")], [("core", "0010_dashboard_versions")]


@pytest.mark.django_db(transaction=True)
def test_the_widgets_of_before_come_through_the_migrations_as_components_that_draw_the_same():
    """Back to the schema that had widgets, invented rows in it, and forward again through the migrations."""
    executor = MigrationExecutor(connection)
    executor.migrate(WIDGETS)
    try:
        old = executor.loader.project_state(WIDGETS).apps
        Widget, OldTracker, OldFocus = (old.get_model("core", name) for name in ("Widget", "Tracker", "Focus"))
        rate, euro = (OldTracker.objects.create(slug=slug, title=slug.title(), kind="topic", brief="b", subject={"query": "q", "reading": slug, "unit": "ILS"})
                      for slug in ("rate", "euro"))
        abc = OldTracker.objects.create(slug="abc", title="ABC", kind="stock", view="price", brief="b", subject={"ticker": "ABC", "good_below": 9.0})
        isr = OldTracker.objects.create(slug="isr", title="Israel", kind="country_risk", view="globe", brief="b", subject={"iso3": "ISR"})
        for place, (slug, kind, options, trackers) in enumerate((
                ("now", "number", {"measure": "reading", "days": 30}, [rate]), ("rates", "line", {"measure": "reading", "days": 60}, [rate, euro]),
                ("ticks", "line", {"measure": "price", "days": 7}, [abc]), ("scores", "bars", {"measure": "score"}, [rate, isr]),
                ("levels", "levels", {}, [rate, abc]), ("news", "list", {"limit": 2}, [rate, abc, isr])), start=1):
            Widget.objects.create(slug=slug, title=slug.title(), kind=kind, options=options, wide=slug == "rates", position=place).trackers.set(trackers)
        OldFocus.objects.create(pk=1, view="board", view_params={"widget": "rates"}, note="the rates")
        pointed_at = OldFocus.objects.get().set_at
    finally:
        MigrationExecutor(connection).migrate(LATEST)

    rate, euro, abc, isr = (Tracker.objects.get(slug=slug) for slug in ("rate", "euro", "abc", "isr"))
    read(rate, 3.5, days_ago=45), read(rate, 3.7), read(euro, 4.1), read(abc, 8.0, days_ago=9, field="price"), read(abc, 8.5, field="price")
    Observation.objects.create(tracker=abc, observed_at=timezone.now(), source_url="https://n.example/1", summary="Results are out.")
    Assessment.objects.create(tracker=rate, state={"level": "watch", "score": 40}, reason="r")
    Assessment.objects.create(tracker=isr, state={"level": "hot", "peace_score": 20}, reason="r")

    assert [page["title"] for page in signed_in().get("/api/pages").json()] == ["Board"]
    drawn = {component["slug"]: component for component in board()}
    assert list(drawn) == ["now", "rates", "ticks", "scores", "levels", "news"] and not any(each["error"] for each in drawn.values())
    assert [(slug, each["type"], each["width"]) for slug, each in drawn.items()][:2] == [("now", "number", 1), ("rates", "line", 2)]

    def points(slug: str) -> dict:
        return {series["title"]: [point["value"] for point in series["points"]] or [series["latest"]["value"]] for series in drawn[slug]["data"]["series"]}
    assert points("now") == {"Rate": [3.7]} and points("rates") == {"Euro": [4.1], "Rate": [3.5, 3.7]} and points("ticks") == {"ABC": [8.5]}
    assert points("scores") == {"Rate": [40], "Israel": [20]} and drawn["rates"]["data"]["series"][0]["unit"] == "ILS"
    assert [(row["title"], row["level"]) for row in drawn["levels"]["data"]["levels"]] == [("ABC", None), ("Rate", "watch")]
    assert [item["text"] for item in drawn["news"]["data"]["items"]] == ["Results are out."]

    for component in Component.objects.all():   # what the migration wrote is what the check of today would store
        source = sources.check(sources.written(component.source), Tracker.objects.all())
        assert components.validate(component.type, component.config, source, Tracker.objects.all()) == (component.config, component.source)
    focus = signed_in().get("/api/focus").json()
    assert (focus["view"], focus["component"], focus["page"], focus["view_params"], focus["note"]) == ("page", "rates", "board", {}, "the rates")
    assert Focus.current().set_at == pointed_at   # an open dashboard is not moved by the migration


@pytest.mark.django_db(transaction=True)
def test_a_database_without_widgets_gets_no_row_from_the_migration():
    executor = MigrationExecutor(connection)
    executor.migrate(WIDGETS)
    try:
        executor.loader.project_state(WIDGETS).apps.get_model("core", "Focus").objects.create(pk=1, view="board")
    finally:
        MigrationExecutor(connection).migrate(LATEST)
    assert not Page.objects.exists() and not Component.objects.exists()
    assert Focus.current().view == "overview"
