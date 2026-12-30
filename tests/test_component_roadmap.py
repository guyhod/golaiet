"""The roadmap component: one invented campaign read from its rows, drawn as the Life screen's map takes it."""
import json

import pytest
from django.test import Client
from django.utils import timezone

from agent import tools
from chat.models import Conversation, MCPAgent, Message
from core.models import Assessment, Component, Tracker

STATE = {"tracks": [
    {"caption": "Hull", "stations": [{"id": "sand", "label": "Sand the hull", "state": "passed", "date": "2031-03-02"},
                                     {"id": "paint", "label": "Paint it", "state": "current"}]},
    {"caption": "Sails", "stations": [{"id": "sew", "label": "Sew the sail", "state": "current"},
                                      {"id": "route", "label": "Pick a route", "state": "decision", "rank": 2, "options": ["North", "South"],
                                       "requires": ["paint", "pack"]},
                                      {"id": "setup", "label": "Set up the mooring", "state": "ahead", "rank": 3}]},
    {"caption": "Crew", "stations": [{"id": "pack", "label": "Pack the galley", "state": "ahead"}]}]}


def campaign(slug: str, state: dict | None = STATE) -> Tracker:
    tracker = Tracker.objects.create(slug=slug, title=slug.title(), kind="campaign", view="campaign_map", brief="b")
    if state is not None:
        Assessment.objects.create(tracker=tracker, state={"level": "steady", "changed": [], **state}, reason="invented")
    return tracker


def source(trackers, **more) -> dict:
    return {"query": {"from": "trackers", "trackers": trackers, "columns": {"campaign": "state.tracks", **more}}}


def add(slug: str = "map", wanted="boat", held=None) -> dict:
    tools.add_page("board", "Board")
    return tools.add_component(slug, "board", "roadmap", "Map", config={"campaign": wanted}, source=held or source(["boat"]), width=4)


def drawn() -> dict:
    return Client().get("/api/pages").json()[0]["components"][0]


@pytest.mark.django_db
def test_one_campaign_is_drawn_with_every_station_and_follows_its_current_state():
    boat = campaign("boat")
    campaign("garden", {"tracks": []})
    assert add(held=source({"kind": "campaign"}, burning="state.burning", focus="state.focus"))["has_data"] is True
    shown = drawn()
    assert shown["error"] is None and {"slug": "boat", "view": "campaign_map"} in shown["trackers"]
    assert shown["data"]["lane"] == {"id": "boat", "title": "Boat", "tracks": STATE["tracks"], "burning": False, "focus": False}

    changed = json.loads(json.dumps(STATE))
    changed["tracks"][2]["stations"][0]["state"] = "current"
    Assessment.objects.create(tracker=boat, state={"level": "burning", "burning": True, "burning_why": "The tide.", **changed}, reason="invented")
    lane = drawn()["data"]["lane"]
    assert lane["tracks"] == changed["tracks"] and (lane["burning"], lane["focus"]) == (True, False)


@pytest.mark.django_db
@pytest.mark.parametrize("state", [None, {"tracks": []}, {"note": "opened today"}])
def test_a_campaign_without_stations_is_accepted_and_has_no_tracks(state):
    campaign("boat", state)
    add()
    assert drawn()["error"] is None and drawn()["data"]["lane"]["tracks"] == []


@pytest.mark.django_db
def test_a_campaign_that_is_gone_is_named_and_the_page_stands():
    boat = campaign("boat")
    add()
    boat.delete()
    assert (drawn()["empty"], drawn()["missing"], drawn()["error"]) == (True, ["boat"], None)


@pytest.mark.django_db
@pytest.mark.parametrize("wanted, held, refusal", [
    (None, None, "campaign must be the slug"),
    (7, None, "campaign must be the slug"),
    ("garden", None, "holds no campaign garden; the campaigns in it are: boat"),
    ("rate", source(["rate", "boat"]), "holds no campaign rate; the campaigns in it are: boat"),
    ("boat", {"query": {"from": "trackers", "trackers": ["boat"], "columns": {"campaign": "tracker.title"}}}, "campaign column must be state.tracks"),
    ("boat", {"values": {"columns": ["campaign"], "rows": [["boat"]]}}, "the campaigns in it are: none"),
    ("boat", {"query": {"from": "trackers", "trackers": ["boat"], "columns": {"name": "tracker.title"}}}, "this one lacks campaign"),
    ("boat", source(["boat"], colour="tracker.title"), "has colour, which it does not read"),
])
def test_what_cannot_be_drawn_is_refused_with_what_to_change(wanted, held, refusal):
    campaign("boat")
    Tracker.objects.create(slug="rate", title="Rate", kind="topic", brief="b", subject={"query": "q"})
    with pytest.raises(ValueError, match=refusal):
        add(wanted=wanted, held=held)
    assert not Component.objects.exists()


@pytest.mark.django_db
def test_a_focus_marks_the_campaign_inside_the_component():
    campaign("boat"), campaign("garden")
    add()
    assert tools.set_focus(component="map", view_params={"tracker": "boat"})["view_params"] == {"tracker": "boat"}
    with pytest.raises(ValueError, match="'garden' is not a tracker that this component shows now; there is: boat"):
        tools.set_focus(component="map", view_params={"tracker": "garden"})


@pytest.mark.django_db
def test_a_focus_points_at_one_station_that_the_component_shows_now():
    boat = campaign("boat")
    campaign("garden", {"tracks": [{"stations": [{"id": "dig", "label": "Dig", "state": "current"}]}]})
    add(held=source({"kind": "campaign"}))
    shown = tools.set_focus(component="map", view_params={"station": "route"})
    assert (shown["view"], shown["page"], shown["component"], shown["view_params"]) == ("page", "board", "map", {"station": "route"})
    assert Client().get("/api/focus").json()["view_params"] == {"station": "route"}
    assert tools.set_focus(component="map", view_params={"tracker": "boat", "station": "pack"}, enlarge=True)["view_params"] == {
        "tracker": "boat", "station": "pack", "enlarge": True}
    # A station of another campaign that the source holds is not drawn, and neither is a word that is no station.
    for station in ("dig", "nowhere", 7, None, ["route"]):
        with pytest.raises(ValueError, match="is not a station that this component shows now; there is: sand, paint, sew, route, setup, pack"):
            tools.set_focus(component="map", view_params={"station": station})
    with pytest.raises(ValueError, match="a focus takes tracker, station, not lens"):
        tools.set_focus(component="map", view_params={"lens": "x"})
    boat.delete()
    with pytest.raises(ValueError, match="holds no campaign boat"):
        tools.set_focus(component="map", view_params={"station": "route"})


@pytest.mark.django_db
def test_the_stations_do_not_exist_for_an_agent_that_does_not_speak_for_the_admin(monkeypatch):
    campaign("boat")
    query = {"from": "trackers", "columns": {"campaign": "state.tracks"}}
    assert json.loads(tools.run_query(query)["rows"][0][0]) == STATE["tracks"]
    agent = MCPAgent.objects.create(name="robot", speaks_for_admin=False)
    message = Message.objects.create(conversation=Conversation.objects.create(mcp_agent=agent), direction="in", text="?", sent_at=timezone.now())
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(message.pk))
    assert tools.run_query(query)["rows"] == [] and "campaign" not in tools.describe_data()["fields_by_kind"]
    with pytest.raises(ValueError, match="no tracker is named boat"):
        tools.run_query({**query, "trackers": ["boat"]})
    with pytest.raises(ValueError, match="no tracker is named boat"):
        add()
