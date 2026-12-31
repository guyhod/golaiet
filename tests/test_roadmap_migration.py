"""The migration that names the kind `campaign` and its view `roadmap`, on invented rows in the old form: forward,
what this code then reads off them, back to exactly what they were, and forward again."""
import json
from datetime import datetime, timezone

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from agent import tools
from core import components
from core import source as sources
from core.models import Component, DashboardVersion, Focus, Tracker

from .signed_in import signed_in

OLD, NEW = [("core", "0011_tracker_kind_journal")], [("core", "0012_campaign_is_named_roadmap")]
TABLES = ("Tracker", "Observation", "Assessment", "Alert", "Page", "Component", "DashboardVersion", "Focus")
LONG_AGO = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
STATE = {"level": "focus", "changed": ["dig"], "focus": True, "focus_why": "The campaign of the spring.", "tracks": [
    {"caption": "Beds", "stations": [{"id": "dig", "label": "Dig the beds", "state": "passed", "date": "2026-11-18"},
                                     {"id": "pier", "label": "Meet at the pier", "state": "ref", "ref": "boat.pier"}]}]}


def query(columns: list[tuple[str, str]], trackers, where=(), order=()) -> dict:
    """A query as core/query.py stores one."""
    return {"query": {"from": "trackers", "trackers": trackers, "where": list(where), "order": list(order), "limit": 100,
                      "columns": [{"name": name, "field": field} for name, field in columns]}}


NAMED = [("name", "tracker.title")]
MAP = {"type": "roadmap", "config": {"campaign": "garden"},
       "source": query([("campaign", "state.tracks"), ("focus", "state.focus")], {"kind": "campaign"}, order=["-campaign"])}
OTHERS = {
    "all": {"type": "table", "config": {"headings": {"campaign": "The campaign"}}, "source": query([("campaign", "tracker.title")], {"kind": "campaign"}, order=["campaign"])},
    "picked": {"type": "table", "config": {"headings": {}}, "source": query(NAMED, "all", where=[
        {"field": "tracker.kind", "op": "in", "value": ["campaign", "practice"]}, {"field": "tracker.title", "op": "ne", "value": "campaign"}])},
    "named": {"type": "table", "config": {"headings": {}}, "source": query(NAMED, ["garden"], where=[{"field": "tracker.kind", "op": "eq", "value": "campaign"}])},
    "words": {"type": "text", "config": {"text": "The campaign starts in spring."}, "source": {}},
    "written": {"type": "table", "config": {"headings": {}}, "source": {"values": {"columns": ["campaign"], "rows": [["campaign"]]}, "written_at": "2026-12-01T10:00:00+02:00"}},
}


def rows(apps) -> dict:
    return {name: list(apps.get_model("core", name).objects.order_by("pk").values()) for name in TABLES}


def migrate(target):
    executor = MigrationExecutor(connection)
    executor.migrate(target)
    return MigrationExecutor(connection).loader.project_state(target).apps


def written_in_the_old_form(apps) -> None:
    models = {name: apps.get_model("core", name) for name in TABLES}
    garden, boat, walk, news = (models["Tracker"].objects.create(slug=slug, title=title, kind=kind, view=view, subject=subject, brief=f"A campaign to follow: {title}.")
                                for slug, title, kind, view, subject in (
        ("garden", "Garden", "campaign", "campaign_map", {"short": "Garden"}), ("boat", "Boat", "campaign", "campaign_map", {}),
        ("walk", "Walk", "practice", "campaign_map", {"color": "red", "started": "2026-11-01"}), ("news", "Campaign news", "topic", "feed", {"query": "campaign"})))
    said = models["Observation"].objects.create(tracker=garden, observed_at=LONG_AGO, summary="The campaign began.", payload={"station": "dig"})
    models["Observation"].objects.create(tracker=walk, observed_at=LONG_AGO, summary="walked")
    models["Assessment"].objects.create(tracker=garden, state={"level": "steady", "changed": [], "tracks": []}, reason="Opened.")
    models["Assessment"].objects.create(tracker=garden, state=STATE, reason="He said the campaign began.").evidence.set([said])
    models["Alert"].objects.create(tracker=news, level="watch", text="A campaign was announced.")
    models["Tracker"].objects.update(created_at=LONG_AGO, updated_at=LONG_AGO)
    page = models["Page"].objects.create(slug="board", title="Board", position=1)
    for position, (slug, made) in enumerate({"map": MAP, **OTHERS}.items(), start=1):
        models["Component"].objects.create(slug=slug, page=page, title=f"campaign {slug}", position=position, **made)
    common = {"width": 1, "height": "auto", "created_by_message_id": None, "own_initiative": False}
    models["DashboardVersion"].objects.create(changes=["added “campaign map”"], reasons=[], before=[
        {"slug": "board", "title": "Board", "position": 1, "created_by_message_id": None, "components": [
            {"slug": slug, "title": f"campaign {slug}", "position": position, **made, **common}
            for position, (slug, made) in enumerate({"map": MAP, "all": OTHERS["all"]}.items(), start=1)]}])
    models["DashboardVersion"].objects.create(changes=["opened the page “Board”"], reasons=[], before=[])
    models["Focus"].objects.create(pk=1, tracker=garden, view="campaign_map", view_params={"station": "dig"}, note="the campaign")
    models["Focus"].objects.update(set_at=LONG_AGO)


@pytest.mark.django_db(transaction=True)
def test_every_row_that_holds_the_old_name_gets_the_new_one_and_can_get_the_old_one_back():
    try:
        apps = migrate(OLD)
        written_in_the_old_form(apps)
        old = rows(apps)
        new = rows(migrate(NEW))

        # The rows are the same rows: what differs is the kind, the view, and what a component reads by.
        assert [row["id"] for row in new["Tracker"]] == [row["id"] for row in old["Tracker"]]
        for name in ("Observation", "Assessment", "Alert", "Page"):
            assert new[name] == old[name] and old[name]
        assert [(row["slug"], row["kind"], row["view"]) for row in new["Tracker"]] == [
            ("garden", "roadmap", "roadmap"), ("boat", "roadmap", "roadmap"), ("walk", "practice", "roadmap"), ("news", "topic", "feed")]
        for name, moved in (("Tracker", ("kind", "view")), ("Focus", ("view",)), ("Component", ("config", "source")), ("DashboardVersion", ("before",))):
            without = lambda row: {field: value for field, value in row.items() if field not in moved}
            assert [without(row) for row in new[name]] == [without(row) for row in old[name]]   # titles, briefs and times too
        assert new["Focus"][0]["view"] == "roadmap"
        made = {row["slug"]: row for row in new["Component"]}
        assert made["map"]["config"] == {"roadmap": "garden"}
        assert made["map"]["source"] == query([("roadmap", "state.tracks"), ("focus", "state.focus")], {"kind": "roadmap"}, order=["-roadmap"])
        assert made["all"]["source"] == query([("campaign", "tracker.title")], {"kind": "roadmap"}, order=["campaign"])   # a column that a person named
        assert made["all"]["config"] == OTHERS["all"]["config"]
        assert made["picked"]["source"]["query"]["where"] == [{"field": "tracker.kind", "op": "in", "value": ["roadmap", "practice"]},
                                                             {"field": "tracker.title", "op": "ne", "value": "campaign"}]
        assert made["named"]["source"]["query"]["where"][0]["value"] == "roadmap"
        for slug in ("words", "written"):
            assert (made[slug]["config"], made[slug]["source"]) == (OTHERS[slug]["config"], OTHERS[slug]["source"])
        [version] = [row["before"] for row in new["DashboardVersion"] if row["before"]]
        assert [(row["config"], row["source"]) for row in version[0]["components"]] == [(made[slug]["config"], made[slug]["source"]) for slug in ("map", "all")]

        assert rows(migrate(OLD)) == old   # back, to the last field
        assert rows(migrate(NEW)) == new
    finally:
        migrate(NEW)


@pytest.mark.django_db(transaction=True)
def test_what_was_recorded_under_the_old_name_is_read_by_this_code():
    try:
        written_in_the_old_form(migrate(OLD))
    finally:
        migrate(NEW)
    garden = tools.get_tracker("garden")
    assert (garden["kind"], garden["observations"], garden["on_board"]) == ("roadmap", 1, True)
    assert [lane["id"] for lane in signed_in().get("/api/life").json()["lanes"]] == ["garden"]
    assert signed_in().get("/api/focus").json()["view"] == "roadmap" and Focus.current().set_at == LONG_AGO
    for component in Component.objects.all():   # each is what today's check would store
        if "query" in component.source:
            source = sources.check(sources.written(component.source), Tracker.objects.all())
            assert components.validate(component.type, component.config, source, Tracker.objects.all()) == (component.config, component.source)
    drawn = {component["slug"]: component for component in signed_in().get("/api/pages").json()[0]["components"]}
    assert not [slug for slug, component in drawn.items() if component["error"]]
    assert drawn["map"]["data"]["lane"]["tracks"] == STATE["tracks"] and drawn["map"]["data"]["lane"]["focus"] is True
    assert [[row["cells"] for row in drawn[slug]["data"]["rows"]] for slug in ("all", "picked", "named")] == [
        [["Boat"], ["Garden"]], [["Boat"], ["Garden"], ["Walk"]], [["Garden"]]]
    # The lane goes on from its state, and the dashboard goes back to a version from before the migration.
    said = tools.record_observation("garden", "2026-12-30", "", "The fence is next.")
    changed = tools.record_assessment("garden", {"stations": [{"id": "fence", "label": "Mend the fence", "track": "Beds"}]}, "He said so.", [said["id"]])
    assert [station["id"] for station in changed["state"]["tracks"][0]["stations"]] == ["dig", "pier", "fence"]
    tools.remove_component("map")
    tools.restore_dashboard(next(version.pk for version in DashboardVersion.objects.order_by("pk") if version.before))
    assert Component.objects.get(slug="map").config == {"roadmap": "garden"} and len(Component.objects.all()) == 2
    back = next(component for component in signed_in().get("/api/pages").json()[0]["components"] if component["slug"] == "map")
    assert back["error"] is None and json.dumps(back["data"]).count('"id": "fence"') == 1


@pytest.mark.django_db(transaction=True)
def test_an_empty_database_goes_both_ways():
    try:
        migrate(OLD)
    finally:
        apps = migrate(NEW)
    assert not any(rows(apps).values())
