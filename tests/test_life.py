"""The life kinds, the board and the import, on an invented board: a garden,
a boat, a stretching habit. Nothing here comes from a real one."""
import datetime
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from agent import tools
from core import life
from core.kinds import practice, roadmap
from core.management.commands import import_life
from core.models import Tracker
from scheduler.models import Job, JobRun

from .signed_in import signed_in

DAY = datetime.date(2031, 3, 10)


def days(*iso):
    return {datetime.date.fromisoformat(day) for day in iso}


# ---------------- practice: arithmetic over event days ----------------

def red(**subject):
    return {"color": "red", "started": "2031-03-01", **subject}


def green(**subject):
    return {"color": "green", "started": "2031-03-01", **subject}


def test_a_red_practice_counts_days_since_the_last_occurrence():
    tile = practice.tile(red(alert_after=3), days("2031-03-02", "2031-03-08"), DAY)
    assert (tile["n"], tile["since"], tile["unit"], tile["state"]) == (2, "2031-03-08", "days since", "warn")
    assert tile["sub"] == "last Mar 8 · alert at 3"
    assert tile["dots"][-3:] == ["ok", "none", "none"] and len(tile["dots"]) == 14


@pytest.mark.parametrize("last, state", [("2031-03-10", "good"), ("2031-03-09", "good"), ("2031-03-08", "warn"),
                                         ("2031-03-07", "bad"), ("2031-03-01", "bad")])
def test_a_red_practice_warns_the_day_before_its_threshold(last, state):
    assert practice.tile(red(alert_after=3), days(last), DAY)["state"] == state


def test_a_red_practice_without_a_threshold_never_alerts():
    tile = practice.tile(red(alert_after=0), set(), DAY)
    assert (tile["n"], tile["state"], tile["sub"]) == (9, "good", "last Mar 1")


def test_a_green_practice_is_a_streak_since_the_last_failure():
    tile = practice.tile(green(), days("2031-03-04"), DAY)
    assert (tile["n"], tile["unit"], tile["state"], tile["sub"]) == (6, "days", "good", "streak · since Mar 4")
    assert tile["dots"].count("bad") == 1 and tile["dots"][-7] == "bad"


def test_a_failure_last_night_resets_the_streak_and_says_so():
    tile = practice.tile(green(), days("2031-03-04", "2031-03-10"), DAY)
    assert (tile["n"], tile["state"], tile["sub"]) == (0, "warn", "reset · last night failed")


def test_a_practice_started_today_is_day_one_not_a_failure():
    tile = practice.tile(green(started="2031-03-10"), set(), DAY)
    assert (tile["n"], tile["state"], tile["sub"]) == (0, "good", "day 1 · started Mar 10")


def test_one_day_is_singular_and_a_note_replaces_the_caption():
    tile = practice.tile(green(note="no screens after ten"), days("2031-03-09"), DAY)
    assert (tile["n"], tile["unit"], tile["sub"]) == (1, "day", "no screens after ten")


def test_a_practice_subject_is_checked():
    assert practice.validate_subject(red(alert_after=4))["alert_after"] == 4
    for subject in (red(color="blue"), red(started="1/3/2031"), green(alert_after=3), red(alert_after=-1), red(since="2031-03-01")):
        with pytest.raises(ValueError):
            practice.validate_subject(subject)


@pytest.fixture
def stretch(db):
    return tools.create_tracker("stretch", "Stretching", "practice", red(alert_after=3), "Any ten minutes count.", "weekly")


def test_the_tool_says_when_each_colour_is_the_one_to_choose():
    """The description is all the model has to choose by; the mechanics alone left it guessing."""
    described = " ".join(tools.create_tracker.__doc__.split())
    assert '"green" for days without something he wants to avoid' in described and '"red" for something he wants to happen' in described


def test_a_practice_has_no_jobs_and_is_not_judged(stretch):
    assert stretch["jobs"] == [] and Tracker.objects.get(slug="stretch").view == "roadmap"
    with pytest.raises(ValueError, match="not judged"):
        tools.record_assessment("stretch", {"level": "good"}, "It went well.")


def test_an_event_filed_by_its_date_comes_back_as_that_day_with_the_gap_between_event_days(stretch):
    first = tools.record_observation("stretch", "2031-03-04", "", "Stretched.")
    assert first["day"] == "2031-03-04" and first["observed_at"] == "2031-03-04T00:00:00+02:00", "not the evening before, as UTC has it"
    assert (first["previous_day"], first["days_between"]) == (None, None)
    wrong = tools.record_observation("stretch", "2031-03-06", "", "Stretched, I think.")
    tools.record_observation("stretch", "2031-03-06", "", "No, I did not.", {"retracts": wrong["id"]})
    late = tools.record_observation("stretch", "2031-03-08T22:30:00+00:00", "", "Stretched after midnight.")
    assert (late["day"], late["previous_day"], late["days_between"]) == ("2031-03-09", "2031-03-04", 5), "a retracted day is no event"
    again = tools.record_observation("stretch", "2031-03-09", "", "As I said.")
    assert (again["previous_day"], again["days_between"]) == ("2031-03-04", 5), "from the rows: the same day reported twice has the same gap"
    described = tools.get_tracker("stretch")
    assert described["latest_observation_at"].endswith("+02:00")
    listed = tools.search_observations("Stretched", "stretch")
    assert [found["day"] for found in listed] == ["2031-03-09", "2031-03-06", "2031-03-04"] and "previous_day" not in listed[0]
    assert "day" not in tools.search_observations("did not", "stretch")[0], "a retraction is not an event and has no event day"


def test_an_assessment_comes_back_in_the_stacks_time_zone(db):
    tools.create_tracker("garden", "Garden", "roadmap", {"short": "Garden"}, "Bed by bed.")
    said = tools.record_observation("garden", "2031-03-11", "", "The beds are dug.")
    assert "day" not in said and "previous_day" not in said, "only a practice has event days"
    judged = tools.record_assessment("garden", {"stations": [{"id": "dig", "label": "Dig the beds", "track": "Beds", "state": "current"}]},
                                     "He said so.", [said["id"]])
    assert datetime.datetime.fromisoformat(judged["at"]).utcoffset() > datetime.timedelta(0), "Jerusalem is never on UTC"


def test_the_event_day_is_the_jerusalem_day_not_the_utc_one(stretch):
    """A bare date is Jerusalem midnight, which is still the evening before in
    UTC; a report late in the UTC evening is already tomorrow in Jerusalem."""
    tools.record_observation("stretch", "2031-03-08", "", "Stretched before breakfast.")
    tools.record_observation("stretch", "2031-03-08T22:30:00+00:00", "", "Stretched after midnight.")
    tracker = Tracker.objects.get(slug="stretch")
    assert tracker.observations.order_by("observed_at").first().observed_at.date() == datetime.date(2031, 3, 7)
    assert practice.event_days(tracker.observations.all()) == days("2031-03-08", "2031-03-09")


def test_two_reports_of_one_day_count_once_and_a_retraction_removes_both(stretch):
    tools.record_observation("stretch", "2031-03-05", "", "Stretched.")
    tools.record_observation("stretch", "2031-03-05T18:00:00", "", "Stretched, said again.")
    wrong = tools.record_observation("stretch", "2031-03-09", "", "Stretched.")
    tools.record_observation("stretch", "2031-03-10", "", "That was not me.", {"retracts": wrong["id"]})
    assert practice.event_days(Tracker.objects.get(slug="stretch").observations.all()) == days("2031-03-05")


# ---------------- roadmap: a small change in, the whole lane out ----------------

LANE = {"check": "2031-03-20", "tracks": [{"caption": "Beds", "stations": [
    {"id": "dig", "label": "Dig the beds", "state": "passed", "date": "2031-03-06"},
    {"id": "fence", "label": "Mend the fence", "state": "current", "date": "2031-03-01"},
    {"id": "shed", "label": "Paint the shed", "state": "ahead"}]}]}


def lane():
    return roadmap.apply(None, LANE)


def station(state, station_id):
    return next(item for item in roadmap.stations_of(state) if item["id"] == station_id)


def test_a_change_names_only_what_changes_and_the_rest_is_untouched():
    before = lane()
    after = roadmap.apply(before, {"stations": [{"id": "fence", "state": "passed", "date": "2031-03-09"}]})
    assert station(after, "fence") == {"id": "fence", "label": "Mend the fence", "state": "passed", "date": "2031-03-09"}
    assert station(after, "dig") == station(before, "dig") and station(after, "shed") == station(before, "shed")
    assert after["changed"] == ["fence"] and after["check"] == "2031-03-20" and after["level"] == "steady"
    assert station(before, "fence")["state"] == "current", "the previous state is not edited in place"


def test_a_pass_says_which_day_and_an_old_date_does_not_stand_in():
    with pytest.raises(ValueError, match="give `date`"):
        roadmap.apply(lane(), {"stations": [{"id": "fence", "state": "passed"}]})


def test_a_new_station_needs_a_label_and_a_track_and_is_ahead():
    after = roadmap.apply(lane(), {"stations": [{"id": "gate", "label": "Hang the gate", "track": "Beds", "after": "dig"},
                                                 {"id": "pond", "label": "Dig a pond", "track": "Water", "state": "proposed"}]})
    assert [item["id"] for item in after["tracks"][0]["stations"]] == ["dig", "gate", "fence", "shed"]
    assert station(after, "gate")["state"] == "ahead" and after["tracks"][1] == {
        "caption": "Water", "stations": [{"state": "proposed", "id": "pond", "label": "Dig a pond"}]}
    with pytest.raises(ValueError, match="needs label"):
        roadmap.apply(lane(), {"stations": [{"id": "gate", "track": "Beds"}]})


def test_flags_carry_reasons_and_the_level_follows_them():
    with pytest.raises(ValueError, match="burning_why"):
        roadmap.apply(lane(), {"burning": True})
    burning = roadmap.apply(lane(), {"focus": True, "focus_why": "spring", "stations": [
        {"id": "shed", "burning": True, "burning_why": "rain is coming"}]})
    assert burning["level"] == "burning"
    cooled = roadmap.apply(burning, {"stations": [{"id": "shed", "burning": None, "burning_why": None}]})
    assert cooled["level"] == "focus" and "burning" not in station(cooled, "shed")
    assert roadmap.apply(cooled, {"focus": None, "focus_why": None})["level"] == "steady"


@pytest.mark.parametrize("change, message", [
    ({"stations": [{"id": "shed", "state": "current"}]}, "two current"),
    ({"stations": [{"id": "shed", "state": "done"}]}, "state must be one of"),
    ({"stations": [{"id": "shed", "colour": "red"}]}, "unknown fields"),
    ({"stations": [{"id": "shed", "check": "20/3"}]}, "YYYY-MM-DD"),
    ({"stations": [{"id": "shed", "track": "Beds"}]}, "new stations only"),
    ({"stations": [{"label": "Nameless"}]}, "needs an id"),
    ({"dropped": ["well"]}, "no station"),
    ({"level": "burning"}, "derived"),
    ({"changed": ["shed"]}, "derived"),
    ({"mood": "good"}, "unknown fields"),
    ({"next": {"text": ""}}, "state.next"),
    ({"next": {"text": "Buy paint", "hot": "no"}}, "state.next"),
    ({"next": "Buy paint"}, "state.next must be an object"),
    ({"stations": [{"id": "shed", "rank": "2"}]}, "rank must be a whole number"),
    ({"stations": [{"id": "shed", "rank": True}]}, "rank must be a whole number"),
    ({"focus": True, "focus_why": "spring", "focus_rank": "1"}, "focus_rank must be a whole number"),
    ({"burning": "yes", "burning_why": "rain"}, "burning must be true or false"),
    ({"note": 7}, "note must be text"),
    ({"stations": [{"id": "shed", "focus": True}]}, "in focus without a reason"),
    ({"stations": [{"id": "shed", "options": "paint or stain"}]}, "list of strings"),
    ({"stations": [{"id": "shed", "join": "xor"}]}, "join must be one of"),
    ({"stations": [{"id": "gate", "label": "Hang the gate", "track": 2}]}, "`track` must be text"),
    ({"stations": {"id": "shed"}}, "state.stations must be a list"),
    ({"stations": ["shed"]}, "state.stations must be a list"),
    ({"dropped": "shed"}, "state.dropped must be a list"),
    ({"tracks": {"stations": []}}, "state.tracks must be a list"),
    ({"tracks": [{"stations": "none"}], "dropped": ["dig", "fence", "shed"]}, "stations must be a list"),
    ({"tracks": [{"stations": ["dig"]}], "dropped": ["dig", "fence", "shed"]}, "must be an object"),
    ({"tracks": [{"caption": 3, "stations": []}], "dropped": ["dig", "fence", "shed"]}, "caption must be text"),
    ({"tracks": [{"stations": [{"id": "dig", "label": "Dig the beds", "state": "ahead"}]}]}, "would vanish"),
    ({"tracks": LANE["tracks"], "stations": []}, "not both"),
    ({"tracks": [{"stations": [{"id": "dig", "label": "A", "state": "ahead"}, {"id": "dig", "label": "B", "state": "ahead"}]}],
      "dropped": ["fence", "shed"]}, "duplicate"),
])
def test_a_bad_change_is_refused_in_words(change, message):
    with pytest.raises(ValueError, match=message):
        roadmap.apply(lane(), change)


def test_dropping_and_regrouping():
    assert [item["id"] for item in roadmap.stations_of(roadmap.apply(lane(), {"dropped": ["shed"]}))] == ["dig", "fence"]
    regrouped = roadmap.apply(lane(), {"dropped": ["shed"], "tracks": [
        {"stations": [LANE["tracks"][0]["stations"][1]]}, {"caption": "Done", "stations": [LANE["tracks"][0]["stations"][0]]}]})
    assert [track.get("caption") for track in regrouped["tracks"]] == [None, "Done"] and regrouped["changed"] == ["shed"]


def test_the_tool_stores_the_whole_lane_from_a_small_change(db):
    tools.create_tracker("garden", "Garden", "roadmap", {"short": "Garden"}, "The garden, bed by bed.", "weekly")
    plan = tools.record_observation("garden", "2031-03-01", "", "Three jobs: dig, mend the fence, paint the shed.")
    tools.record_assessment("garden", LANE, "First state.", [plan["id"]])
    fact = tools.record_observation("garden", "2031-03-09", "", "The fence is mended.", {"station": "fence"})
    with pytest.raises(ValueError, match="only on what Guy said"):
        tools.record_assessment("garden", {"stations": [{"id": "fence", "state": "passed", "date": "2031-03-09"}]}, "He said so.")
    stored = tools.record_assessment("garden", {"stations": [{"id": "fence", "state": "passed", "date": "2031-03-09"}],
                                                "next": {"text": "Buy paint", "hot": True}}, "He said so.", [fact["id"]])
    assert stored["alert"] is None and stored["state"]["changed"] == ["fence"]
    assert len(roadmap.stations_of(Tracker.objects.get(slug="garden").assessments.first().state)) == 3
    with pytest.raises(ValueError):
        roadmap.validate_subject({"layout": "tall"})


def test_a_lane_that_was_accepted_can_always_be_drawn(db):
    """Every field the board sorts or compares, filled in: what the validator lets through, the board draws."""
    tools.create_tracker("garden", "Garden", "roadmap", {"short": "Garden"}, "The garden, bed by bed.")
    said = tools.record_observation("garden", "2031-03-01", "", "Everything about the garden at once.")
    tools.record_assessment("garden", {
        **LANE, "target_by": "2031-04-01", "note": "south side first", "focus": True, "focus_rank": 2, "focus_why": "spring",
        "burning": True, "burning_rank": 1, "burning_since": "Mar 1", "burning_why": "frost", "next": {"text": "Buy lime"},
        "tracks": [{"caption": "Beds", "mini": True, "stations": [
            {**LANE["tracks"][0]["stations"][0], "rank": 0, "note": "done early"},
            {**LANE["tracks"][0]["stations"][1], "rank": 2, "check": "2031-03-05", "burning": True, "burning_why": "it leans",
             "burning_title": "The fence", "focus": True, "focus_why": "the goats", "focus_title": "Fence first"},
            {**LANE["tracks"][0]["stations"][2], "options": ["paint", "stain"], "requires": ["fence"], "join": "and",
             "join_next": "or", "state": "decision"}]}]}, "He said all of it.", [said["id"]])
    for bad in ({"stations": [{"id": "fence", "rank": "2"}]}, {"focus_rank": "1"}, {"next": {"text": "Buy lime", "hot": "no"}}):
        with pytest.raises(ValueError):
            tools.record_assessment("garden", bad, "A slip.", [said["id"]])
    assert signed_in().get("/api/life").status_code == 200
    drawn = life.board(DAY)
    assert drawn["lanes"][0]["_meta"] == "1 / 3 · by Apr 1" and drawn["burning"][0]["since"] == "Mar 1"
    tools.record_assessment("garden", {"burning": None, "burning_why": None, "focus": None, "focus_why": None},
                            "It passed.", [said["id"]])
    assert [(item["title"], item["why"]) for item in life.board(DAY)["focus"]] == [("Fence first", "the goats")]


# ---------------- the import and the board ----------------

PROGRESS = {
    "meta": {},
    "practices": [
        {"id": "stretch", "label": "Stretching", "color": "red", "since": "2031-03-08", "alert_after": 3,
         "events": ["2031-03-02", "2031-03-08"], "show": True},
        {"id": "no_snacks", "label": "No snacks", "color": "green", "since": "2031-03-05", "events": ["2031-03-05"], "show": True},
        {"id": "early_walk", "label": "Early walk", "color": "green", "since": "2031-03-01", "events": [], "show": False},
    ],
    "campaigns": [
        {"id": "garden", "title": "Garden", "short": "Garden", "check": "2031-03-12", "focus": True, "focus_rank": 1,
         "focus_why": "spring", "burning": False, "burning_why": "", "tracks": LANE["tracks"]},
        {"id": "boat", "title": "Boat repair", "short": "Boat", "hidden": True,
         "tracks": [{"caption": "", "stations": [{"id": "hull", "label": "Sand the hull", "state": "ahead", "check": "2031-03-15"}]}]},
    ],
    "watches": [{"id": "permit", "label": "Harbour permit", "since": "2031-02-01", "due": "2031-03-11",
                 "consequence": "no mooring without it", "source": "the harbour office", "burning": False},
                {"id": "paint", "label": "Paint the shed", "since": "2031-02-01"}],
    "next": [{"text": "Order timber", "source": "Garden", "hot": True}],
    "events": [{"date": "2031-03-14", "label": "Plant fair"}],
    "log": [
        {"at": "2031-02-20", "campaign": "Health", "station": "stretch", "label": "Stretching added", "from": "none", "to": "practice"},
        {"at": "2031-03-08", "campaign": "Health", "station": "stretch", "label": "Stretched for ten minutes", "from": "gap", "to": "event"},
        {"at": "2031-03-06", "campaign": "Garden", "station": "dig", "label": "The beds are dug", "from": "current", "to": "passed"},
        {"at": "2031-03-07", "campaign": "Kiln", "station": "glaze", "label": "First glaze fired", "from": "ahead", "to": "passed"},
        {"label": "a line with no date"},
    ],
}
EXTRAS = {"practices": {"stretch": "Any ten minutes count."}, "default_lane_brief": "Record what he reports.",
          "lanes": {"garden": {"brief": "Bed by bed.", "file": "Garden.md"}}}


@pytest.fixture
def vault(tmp_path):
    progress = tmp_path / "progress.md"
    progress.write_text("# the board\n\n```json\n" + json.dumps(PROGRESS) + "\n```\n", encoding="utf-8")
    extras = tmp_path / "extras.json"
    extras.write_text(json.dumps(EXTRAS), encoding="utf-8")
    return progress, extras


@pytest.fixture
def imported(db, vault):
    progress, extras = vault
    call_command("import_life", str(progress), "--extras", str(extras), verbosity=0)
    return progress, extras


def test_a_dry_run_says_what_it_would_do_and_writes_nothing(db, vault, capsys):
    call_command("import_life", str(vault[0]), "--extras", str(vault[1]), "--dry-run")
    printed = capsys.readouterr().out
    assert Tracker.objects.count() == 0
    assert "practice early_walk" in printed and "NO BRIEF" in printed
    for reason in ("without a date", "watch paint", "1 timeline events"):
        assert reason in printed


def test_the_import_writes_trackers_events_and_one_state_per_lane(imported):
    stretch = Tracker.objects.get(slug="stretch")
    assert stretch.subject == {"color": "red", "started": "2031-02-20", "alert_after": 3, "rank": 0}
    assert stretch.brief == "Any ten minutes count." and stretch.view == "roadmap"
    assert sorted(stretch.observations.values_list("summary", flat=True)) == [
        "(imported: an event day with no text in the log)", "Stretched for ten minutes"]
    assert Tracker.objects.get(slug="early_walk").status == "paused"
    garden = Tracker.objects.get(slug="garden")
    assert garden.subject == {"short": "Garden", "file": "Garden.md", "rank": 0} and garden.brief == "Bed by bed."
    state = garden.assessments.get().state
    assert state["level"] == "focus" and state["changed"] == [] and state["next"] == {"text": "Order timber", "hot": True}
    assert "burning" not in state and garden.assessments.get().evidence.get().payload == {"station": "dig"}
    tasks = Tracker.objects.get(slug="tasks")
    assert tasks.status == "paused" and tasks.brief == "Record what he reports."
    assert {item["id"]: item["state"] for item in roadmap.stations_of(tasks.assessments.get().state)} == {
        "glaze": "passed", "permit": "ahead"}


def test_the_board_is_built_from_the_rows(imported):
    board = life.board(DAY)
    assert [(tile["id"], tile["n"], tile["state"]) for tile in board["pulse"]] == [("stretch", 2, "warn"), ("no_snacks", 5, "good")]
    assert [lane["id"] for lane in board["lanes"]] == ["garden"] and board["quiet"] == ["Boat", "Tasks"]
    garden = board["lanes"][0]
    assert (garden["_meta"], garden["_wide"], garden["short"]) == ("1 / 3 · chk Mar 12", False, "Garden")
    assert "next" not in garden and "level" not in garden
    assert board["focus"] == [{"title": "Garden", "why": "spring", "rank": 1, "roadmap": "garden"}]
    assert board["burning"] == [] and board["burning_more"] == 0
    assert board["next"] == [{"text": "Order timber", "source": "Garden", "lane": "garden", "hot": True}]
    assert [(item["station"], item["roadmap"], item["lane"]) for item in board["trail"]] == [
        ("glaze", "Tasks", "tasks"), ("dig", "Garden", "garden")]
    assert [(day["date"], [item["label"] for item in day["items"]]) for day in board["horizon"]] == [
        ("2031-03-11", ["Tasks: Harbour permit"]), ("2031-03-12", ["Garden"]), ("2031-03-15", ["Boat: Sand the hull"])]


def test_a_check_date_that_has_gone_by_burns_until_it_is_moved(imported):
    late = life.board(datetime.date(2031, 3, 16))
    assert [(item["roadmap"], item.get("station"), item["since"], item["why"]) for item in late["burning"]] == [
        ("garden", None, "Mar 12", life.OVERDUE), ("boat", "hull", "Mar 15", life.OVERDUE),
        ("tasks", "permit", "Mar 11", life.OVERDUE)]
    garden = Tracker.objects.get(slug="garden")
    tools.record_observation("garden", "2031-03-16", "", "Look again at the end of the month.")
    tools.record_assessment("garden", {"check": "2031-03-30"}, "He moved the date.",
                            [garden.observations.order_by("-id").first().pk])
    assert "garden" not in [item["roadmap"] for item in life.board(datetime.date(2031, 3, 16))["burning"]]


def test_a_second_import_is_refused_and_replace_starts_over(imported, tracker):
    progress, extras = imported
    with pytest.raises(CommandError, match="already exist"):
        call_command("import_life", str(progress), verbosity=0)
    tools.record_observation("stretch", "2031-03-09", "", "Stretched.")
    call_command("import_life", str(progress), "--replace", "--events-until", "2031-03-05", verbosity=0)
    assert Tracker.objects.get(slug="stretch").observations.count() == 1
    assert Tracker.objects.get(slug="no_snacks").observations.count() == 1
    assert Tracker.objects.filter(slug=tracker.slug).exists(), "replace drops life trackers only"


def test_replace_is_refused_once_the_conversation_has_recorded(imported, monkeypatch):
    progress, extras = imported
    turn = JobRun.objects.create(job=Job.objects.create(name="reply", kind="reply", trigger="manual", schedule="", target="x"))
    monkeypatch.setenv("GOLAIET_JOB_RUN_ID", str(turn.pk))
    tools.record_observation("stretch", "2031-03-09", "", "Stretched.")
    said = tools.record_observation("garden", "2031-03-10", "", "The shed is up.")
    tools.record_assessment("garden", {"note": "shed up"}, "He said the shed is up.", [said["id"]])
    with pytest.raises(CommandError) as refused:
        call_command("import_life", str(progress), "--replace", verbosity=0)
    listed = str(refused.value).splitlines()
    assert listed[1:4] == ["  stretch 2031-03-09 said: Stretched.", "  garden 2031-03-10 said: The shed is up.",
                           f"  garden {life.today()} lane change: He said the shed is up."]
    assert listed[4].startswith("2 observation(s) and 1 lane change(s). Nothing was changed")
    assert Tracker.objects.get(slug="stretch").observations.count() == 3
    call_command("import_life", str(progress), "--replace", "--force", verbosity=0)
    assert Tracker.objects.get(slug="stretch").observations.count() == 2


def test_the_replays_starting_state_leaves_out_what_did_not_exist_yet(db, vault, capsys):
    call_command("import_life", str(vault[0]), "--events-until", "2031-03-03")
    assert "left out: practice no_snacks: it was added after 2031-03-03" in capsys.readouterr().out
    assert not Tracker.objects.filter(slug="no_snacks").exists()
    assert [tile["n"] >= 0 for tile in life.board(datetime.date(2031, 3, 3))["pulse"]] == [True]
    assert Tracker.objects.get(slug="stretch").observations.count() == 1
    # Added on the 4th with an occurrence from the 2nd: on the 3rd it was not on the board, whatever its first event.
    later = json.loads(json.dumps(PROGRESS))
    later["log"][0]["at"] = "2031-03-04"
    vault[0].write_text("```json\n" + json.dumps(later) + "\n```\n", encoding="utf-8")
    call_command("import_life", str(vault[0]), "--replace", "--events-until", "2031-03-03")
    assert "left out: practice stretch: it was added after 2031-03-03" in capsys.readouterr().out
    assert not Tracker.objects.filter(kind="practice", status="active").exists()
    with pytest.raises(CommandError, match="--force goes with --replace"):
        call_command("import_life", str(vault[0]), "--force")


def test_an_extras_key_nothing_reads_and_a_lane_that_is_not_valid_are_refused(db, vault):
    progress, extras = vault
    extras.write_text(json.dumps({**EXTRAS, "rules": ["be kind"], "practices": {"strech": "typo"},
                                  "lanes": {"garden": {"notes": "x"}, "orchard": {}}}))
    with pytest.raises(CommandError, match="does not read: rules, practices.strech, lanes.garden.notes, lanes.orchard"):
        call_command("import_life", str(progress), "--extras", str(extras), verbosity=0)
    broken = json.loads(json.dumps(PROGRESS))
    broken["campaigns"][0]["tracks"][0]["stations"][2]["rank"] = "3"
    progress.write_text("```json\n" + json.dumps(broken) + "\n```\n", encoding="utf-8")
    with pytest.raises(CommandError, match="nothing was imported: station 'shed'.rank must be a whole number"):
        call_command("import_life", str(progress), verbosity=0)
    assert Tracker.objects.count() == 0


def test_the_conventions_go_to_the_conversations_row_and_are_left_alone_without_the_key(db, vault, settings, capsys):
    from chat.models import Conversation
    progress, extras = vault
    extras.write_text(json.dumps({**EXTRAS, "conventions": ["Distances are given in kilometres.", " Ask when the day is unclear. "]}))
    settings.TELEGRAM_CHAT_ID = ""
    with pytest.raises(CommandError, match="TELEGRAM_CHAT_ID is not set"):
        call_command("import_life", str(progress), "--extras", str(extras))
    settings.TELEGRAM_CHAT_ID = "6307"
    call_command("import_life", str(progress), "--extras", str(extras), "--dry-run")
    assert "convention: Ask when the day is unclear." in capsys.readouterr().out and not Conversation.objects.exists()
    call_command("import_life", str(progress), "--extras", str(extras), verbosity=0)
    written = "- Distances are given in kilometres.\n- Ask when the day is unclear."
    assert Conversation.objects.get(chat_id="6307").conventions == written
    extras.write_text(json.dumps(EXTRAS))
    call_command("import_life", str(progress), "--extras", str(extras), "--replace", verbosity=0)
    assert Conversation.objects.get().conventions == written, "an extras file without the key does not empty the row"
    extras.write_text(json.dumps({**EXTRAS, "conventions": "one long string"}))
    with pytest.raises(CommandError, match="must be a list of sentences"):
        call_command("import_life", str(progress), "--extras", str(extras), "--replace", verbosity=0)


def test_the_import_never_takes_another_trackers_slug(db, vault):
    Tracker.objects.create(slug="garden", title="Garden centres", kind="topic", subject={"query": "garden centres"}, brief="-")
    with pytest.raises(CommandError, match="already exist"):
        call_command("import_life", str(vault[0]), "--replace", verbosity=0)
    assert Tracker.objects.count() == 1


def test_the_api_serves_the_board_and_lists_the_new_kinds(imported, monkeypatch):
    monkeypatch.setattr(life, "today", lambda: DAY)
    board = signed_in().get("/api/life").json()
    assert board["today"] == "2031-03-10" and board == json.loads(json.dumps(life.board(DAY)))
    listed = {row["slug"]: row for row in signed_in().get("/api/trackers").json()}
    assert listed["garden"]["level"] == "focus" and listed["stretch"]["level"] is None


# ---------------- the check against the vault's renderer ----------------

RENDERER = '''
import json, pathlib
CAPS = {}
def validate(data): pass
def derive(data, today): return json.loads((pathlib.Path(__file__).parent / "board.json").read_text())
def jsonable(view): return view
'''


def test_the_check_passes_on_the_known_differences_and_fails_on_any_other(imported, tmp_path, capsys):
    progress, _ = imported
    old = json.loads(json.dumps(life.board(DAY)).replace('"roadmap": ', '"campaign": '))   # the vault's word for it
    old["quiet"] = ["Boat"]
    old["next"] = [{"text": action["text"], "source": action["source"], "hot": action["hot"]} for action in old["next"]]
    old["trail"] = [{**item, "label": "the log's own wording", "station": "garden." + item["station"]} for item in old["trail"]]
    old["lanes"][0].update(burning=False, burning_why="", note=None)
    renderer = tmp_path / "renderer.py"
    renderer.write_text(RENDERER)
    (tmp_path / "board.json").write_text(json.dumps(old))
    call_command("import_life", str(progress), "--check", "--on", "2031-03-10", "--renderer", str(renderer))
    printed = capsys.readouterr().out
    assert "quiet         equal plus the tasks lane" in printed and "trail         same stations and dates" in printed
    assert "lanes         equal" in printed and "DIFFERENT" not in printed
    old["pulse"][0]["n"] = 7
    (tmp_path / "board.json").write_text(json.dumps(old))
    with pytest.raises(CommandError, match="differ"):
        call_command("import_life", str(progress), "--check", "--on", "2031-03-10", "--renderer", str(renderer))
    assert "pulse         DIFFERENT" in capsys.readouterr().out


def test_overdue_checks_are_a_known_difference():
    late = {"title": "Garden", "since": "Mar 12", "why": life.OVERDUE, "path": "Garden", "rank": 100, "roadmap": "garden"}
    flagged = {"title": "Boat", "since": "", "why": "leaks", "path": "Boat", "rank": 1, "roadmap": "boat"}
    empty = {key: [] for key in ("pulse", "focus", "horizon", "trail", "next", "lanes", "quiet")}
    in_the_vault = {"title": "Boat", "since": "", "why": "leaks", "path": "Boat", "rank": 1, "campaign": "boat"}
    old = {**empty, "today": "2031-03-16", "burning": [in_the_vault], "burning_more": 0, "focus_more": 0}
    new = {**old, "burning": [flagged, late]}
    verdicts = {key: (verdict, acceptable) for key, verdict, acceptable in import_life.compare(old, new)}
    assert verdicts["burning"] == ("equal, 1 overdue check(s) derived at read set aside", True)
    missing = {**flagged, "title": "Kiln", "roadmap": "kiln"}
    assert not import_life.compare({**old, "burning": [flagged, missing]}, new)[2][2], "an overdue item does not stand in for a real one"
    assert not import_life.compare(old, {**old, "burning": [late, flagged, {**flagged, "why": "other"}]})[2][2]
