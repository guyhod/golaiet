"""The query a component is filled by and the agent looks things up with: every filter and every way of taking a
group on invented rows, what is refused and in which words, and what an agent that is not the admin's cannot reach."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from agent import tools
from chat.models import Conversation, MCPAgent, Message
from core import kinds, query
from core.models import Alert, Assessment, Observation, Tracker

ZONE = ZoneInfo("Asia/Jerusalem")
NOW = datetime(2026, 10, 15, 12, 0, tzinfo=ZONE)   # a Thursday


@pytest.fixture
def recorded(db, monkeypatch):
    """Two stocks with a price at two hours of each of three days, a topic with a reading and news, a habit."""
    monkeypatch.setattr(query.timezone, "now", lambda: NOW)
    stocks = [Tracker.objects.create(slug=slug, title=slug.upper(), kind="stock", view="price", brief="b", subject={"ticker": slug.upper(), "good_below": line})
              for slug, line in (("abc", 9.0), ("xyz", 50.0))]
    for tracker, base in zip(stocks, (10, 60)):
        for back in (2, 1, 0):
            for hour, more in ((9, 0), (11, 0.5)):
                file(tracker, NOW.replace(hour=hour) - timedelta(days=back), payload={"price": base - back + more, "source": "x"})
    rate = Tracker.objects.create(slug="rate", title="Rate", kind="topic", brief="b", subject={"query": "q", "reading": "the rate", "unit": "ILS", "regions": ["north", "south"]})
    file(rate, NOW - timedelta(hours=1), payload={"figure": 3.7, "reading": True})
    file(rate, NOW - timedelta(days=3), "The bank spoke.", "https://n.example/1", {"region": "north", "severity": 2, "figure": 900})
    file(rate, NOW - timedelta(days=20), "Prices rose 10%.", "https://n.example/2", {"region": "south", "severity": 4})
    for tracker, level, more in ((stocks[0], "watch", {"price": 9.5, "good_below": 9.0}), (stocks[0], "opportunity", {"price": 8.0, "good_below": 9.0}), (rate, "elevated", {"score": 60})):
        Assessment.objects.create(tracker=tracker, state={"level": level, **more}, reason=f"it is {level}")
    Alert.objects.create(tracker=rate, level="elevated", text="Rate: quiet → elevated.")
    return stocks, rate


def file(tracker, at, summary="tick", url="", payload=None) -> Observation:
    return Observation.objects.create(tracker=tracker, observed_at=at, summary=summary, source_url=url, payload=payload or {})


def run(**written) -> dict:
    known = Tracker.objects.all()
    checked = query.check(written, known)
    assert query.check(query.written(checked), known) == checked   # what is read back can be sent again
    return query.run(checked, known)


def cells(**written) -> list:
    """The rows' cells; of a single column, the bare values."""
    rows = [row["cells"] for row in run(**written)["rows"]]
    return [row[0] for row in rows] if rows and len(rows[0]) == 1 else rows


def summaries(field: str, op: str, value=None, **more) -> list[str]:
    condition = {"field": field, "op": op, **({} if value is None else {"value": value})}
    return sorted(cells(**{"from": "observations"}, trackers=["rate"], columns={"s": "summary"}, where=[condition], **more))


# ---------------- the filters ----------------

@pytest.mark.parametrize("field, op, value, found", [
    ("payload.region", "eq", "north", ["The bank spoke."]),
    ("payload.region", "ne", "north", ["Prices rose 10%.", "tick"]),   # a row without the field is different too
    ("payload.region", "in", ["south", "west"], ["Prices rose 10%."]),
    ("payload.severity", "eq", 2, ["The bank spoke."]),
    ("payload.severity", "in", [2, 4], ["Prices rose 10%.", "The bank spoke."]),
    ("payload.severity", "gt", 2, ["Prices rose 10%."]),
    ("payload.severity", "gte", 2, ["Prices rose 10%.", "The bank spoke."]),
    ("payload.severity", "lt", 4, ["The bank spoke."]),
    ("payload.severity", "lte", 4, ["Prices rose 10%.", "The bank spoke."]),
    ("payload.reading", "eq", True, ["tick"]),
    ("payload.region", "exists", None, ["Prices rose 10%.", "The bank spoke."]),
    ("payload.region", "exists", False, ["tick"]),
    ("source_url", "exists", None, ["Prices rose 10%.", "The bank spoke."]),   # an empty text is none
    ("source_url", "exists", False, ["tick"]),
    ("summary", "contains", "BANK", ["The bank spoke."]),
    ("summary", "contains", "10%", ["Prices rose 10%."]),   # a sign of SQL's is a sign and nothing more
    ("payload.region", "contains", "out", ["Prices rose 10%."]),
    ("subject.regions", "contains", "south", ["Prices rose 10%.", "The bank spoke.", "tick"]),
    ("observed_at", "since_days", 7, ["The bank spoke.", "tick"]),
    ("observed_at", "lt", "2026-10-13", ["Prices rose 10%.", "The bank spoke."]),
    ("observed_at", "gte", "2026-10-15T11:00", ["tick"]),
    ("tracker.kind", "eq", "stock", []),
])
def test_each_filter(recorded, field, op, value, found):
    assert summaries(field, op, value) == found


def test_conditions_hold_together_and_a_number_that_is_not_one_is_not_compared(recorded):
    _, rate = recorded
    # Another kind keeps an object under the same key: it is not a number, and larger than none.
    file(rate, NOW, "odd", payload={"severity": {"high": 1}})
    assert summaries("payload.severity", "gt", 0) == ["Prices rose 10%.", "The bank spoke."]
    assert cells(**{"from": "observations"}, columns={"s": "summary"}, where=[{"field": "payload.severity", "op": "gte", "value": 1},
                                                                              {"field": "observed_at", "op": "since_days", "value": 7}]) == ["The bank spoke."]


# ---------------- the groups ----------------

@pytest.mark.parametrize("take, first_day", [("last", 8.5), ("first", 8), ("count", 2), ("sum", 16.5), ("avg", 8.25), ("min", 8), ("max", 8.5)])
def test_each_way_of_taking_a_group(recorded, take, first_day):
    grouped = {"from": "observations", "trackers": ["abc"], "columns": {"day": "bucket", "price": "price"}, "order": ["day"],
               "group": {"by": ["tracker.slug"], "bucket": "day", "take": take}}
    found = cells(**grouped)
    assert len(found) == 3 and found[0] == [datetime(2026, 10, 13, tzinfo=ZONE), first_day]
    own = cells(**{**grouped, "group": {"bucket": "day"}, "columns": {"price": {"field": "price", "take": take}, "day": "bucket"}})
    assert [row[0] for row in own] == [row[1] for row in found]


@pytest.mark.parametrize("bucket, rows", [("hour", 6), ("day", 3), ("week", 1), ("month", 1)])
def test_each_bucket(recorded, bucket, rows):
    assert len(cells(**{"from": "observations"}, trackers=["abc"], columns={"n": {"field": "price", "take": "count"}, "at": "bucket"}, group={"bucket": bucket})) == rows


def test_a_day_is_the_admins_day_and_not_the_one_in_utc(recorded):
    stocks, _ = recorded
    file(stocks[0], datetime(2026, 10, 16, 0, 30, tzinfo=ZONE), payload={"price": 99})   # still the 15th in UTC
    found = cells(**{"from": "observations"}, trackers=["abc"], columns={"day": "bucket", "p": "price"}, group={"bucket": "day"})
    assert found[:2] == [[datetime(2026, 10, 16, tzinfo=ZONE), 99], [datetime(2026, 10, 15, tzinfo=ZONE), 10.5]]


def test_a_group_by_any_field_and_a_row_that_names_its_tracker(recorded):
    result = run(**{"from": "observations"}, trackers="all", group={"by": ["tracker.slug"]}, order=["-n"],
                 columns={"name": "tracker.title", "n": {"field": "summary", "take": "count"}, "newest": {"field": "observed_at", "take": "max"}})
    assert [(row["tracker"], row["cells"][1]) for row in result["rows"]] == [("abc", 6), ("xyz", 6), ("rate", 3)] and result["rows"][0]["cells"][0] == "ABC"
    assert result["columns"] == [{"name": "name", "type": "text"}, {"name": "n", "type": "number"}, {"name": "newest", "type": "time"}]
    assert cells(**{"from": "assessments"}, group={"by": ["state.level"]}, order=["level"], columns={"level": "state.level", "n": {"field": "at", "take": "count"}}) == [
        ["elevated", 1], ["opportunity", 1], ["watch", 1]]


# ---------------- the tables ----------------

def test_a_trackers_row_has_its_latest_numbers_and_its_state(recorded):
    found = run(**{"from": "trackers"}, trackers={"kind": "stock"}, order=["-price"], columns={
        "name": "tracker.title", "price": "latest.price", "before": "previous.price", "change": "change.price", "level": "state.level", "line": "subject.good_below"})
    # Before is the last price of an earlier day, whatever the hour of the latest one.
    assert [row["cells"] for row in found["rows"]] == [["XYZ", 60.5, 59.5, 1, None, 50.0], ["ABC", 10.5, 9.5, 1, "opportunity", 9.0]]
    assert found["rows"][0]["tracker"] == "xyz"
    assert cells(**{"from": "trackers"}, trackers=["rate"], columns={"r": "latest.reading", "s": "latest.score", "c": "change.reading"}) == [[3.7, 60, None]]
    assert cells(**{"from": "trackers"}, columns={"s": "tracker.slug"}, where=[{"field": "latest.price", "op": "gt", "value": 20}]) == ["xyz"]


def test_a_country_offers_its_score_and_what_each_lens_says(db):
    isr = Tracker.objects.create(slug="isr", title="Israel", kind="country_risk", view="globe", brief="b", subject={"iso3": "ISR"})
    Assessment.objects.create(tracker=isr, state={"level": "warm", "peace_score": 35, "lenses": {"security": {"heat": "warm"}}}, reason="r")
    assert cells(**{"from": "assessments"}, trackers=["isr"], columns={"s": "score", "h": "state.lenses.security.heat"}) == [[35, "warm"]]


def test_a_new_tracker_of_the_kind_is_a_new_row_and_an_archived_one_is_not_shown_unless_named(recorded):
    every = {"from": "trackers", "trackers": {"kind": "stock"}, "columns": {"s": "tracker.slug"}}
    Tracker.objects.create(slug="new", title="NEW", kind="stock", brief="b", subject={"ticker": "NEW", "good_below": 1.0})
    assert cells(**every) == ["abc", "new", "xyz"]
    Tracker.objects.filter(slug="abc").update(status="archived"), Tracker.objects.filter(slug="xyz").update(status="paused")
    assert cells(**every) == ["new", "xyz"] and cells(**{**every, "trackers": ["abc"]}) == ["abc"]


def test_alerts_and_assessments_are_read_newest_first_and_the_limit_says_that_it_cut(recorded):
    assert cells(**{"from": "alerts"}, columns={"t": "text", "l": "level"}) == [["Rate: quiet → elevated.", "elevated"]]
    result = run(**{"from": "assessments"}, trackers=["abc"], columns={"why": "reason"}, limit=1)
    assert ([row["cells"] for row in result["rows"]], result["more"]) == ([["it is opportunity"]], True)
    assert run(**{"from": "assessments"}, trackers=["abc"], columns={"why": "reason"}, limit=2)["more"] is False


def test_a_tracker_that_is_gone_is_named_and_the_rest_is_shown(recorded):
    checked = query.check({"from": "trackers", "trackers": ["abc", "rate"], "columns": {"s": "tracker.slug"}}, Tracker.objects.all())
    Tracker.objects.filter(slug="abc").delete()
    result = query.run(checked, Tracker.objects.all())
    assert (result["missing"], [row["tracker"] for row in result["rows"]]) == (["abc"], ["rate"])


def test_an_event_that_was_taken_back_does_not_count(db):
    walk = Tracker.objects.create(slug="walk", title="Walk", kind="practice", brief="b", subject={"color": "red", "started": "2026-10-01"})
    wrong = file(walk, NOW, "wrong day")
    file(walk, NOW, "a walk"), file(walk, NOW, "not that day", payload={"retracts": wrong.pk})
    assert cells(**{"from": "observations"}, trackers=["walk"], columns={"s": "summary"}) == ["a walk"]


# ---------------- what is refused ----------------

GOOD = {"from": "observations", "trackers": ["rate"], "columns": {"s": "summary"}}


@pytest.mark.parametrize("change, refusal", [
    ({"from": "chat_message"}, "query.from must be one of observations, assessments, alerts, trackers"),
    ({"having": 1}, "query has unknown keys: having; it takes from, trackers, where"),
    ({"trackers": ["nope"]}, "no tracker is named nope"),
    ({"trackers": {"kind": "bond"}}, "unknown tracker kind 'bond'"),
    ({"trackers": {"status": "x"}}, "query.trackers has unknown keys: status; it takes kind"),
    ({"trackers": "rate"}, "or a list of slugs"),
    ({"columns": {}}, "query.columns must be an object of 1 to 12 columns"),
    ({"columns": {"s": "payload.price"}}, "query.columns.s names 'payload.price', which observations of these trackers do not have; there is: .*payload.figure, payload.reading"),
    ({"columns": {"s": "tracker__brief"}}, "names 'tracker__brief', which observations"),
    ({"columns": {"s": {"field": "summary", "take": "last"}}}, "take is for a query with group"),
    ({"where": {"field": "summary"}}, "query.where must be a list"),
    ({"where": [{"field": "summary", "op": "regex", "value": "x"}]}, r"query.where\[0\].op must be one of eq, ne, in"),
    ({"where": [{"field": "summary", "is": "x"}]}, r"query.where\[0\] has unknown keys: is; it takes field, op, value"),
    ({"where": [{"field": "colour", "op": "eq", "value": "x"}]}, "names 'colour'"),
    ({"where": [{"field": "summary", "op": "since_days", "value": 3}]}, "since_days is for a time, and summary is text"),
    ({"where": [{"field": "observed_at", "op": "since_days", "value": 0}]}, "whole number of days"),
    ({"where": [{"field": "observed_at", "op": "gt", "value": "soon"}]}, "an ISO date or datetime, got 'soon'"),
    ({"where": [{"field": "payload.severity", "op": "gt", "value": "2"}]}, "payload.severity is a number, got '2'"),
    ({"where": [{"field": "payload.reading", "op": "gt", "value": True}]}, "gt needs a number, a text or a time"),
    ({"where": [{"field": "summary", "op": "in", "value": "x"}]}, "in takes a list"),
    ({"where": [{"field": "summary", "op": "eq", "value": {"x": 1}}]}, "summary is a text"),
    ({"group": {"take": "last"}}, "needs by"),
    ({"group": {"by": ["tracker.slug"], "bucket": "year"}}, "bucket must be one of hour, day, week, month"),
    ({"group": {"by": ["tracker.slug"], "take": "median"}}, "take must be one of last, first, count"),
    ({"group": {"by": ["tracker.slug"], "take": "sum"}}, "sum needs a number, and summary is text"),
    ({"group": {"by": ["colour"]}}, "query.group.by names 'colour'"),
    ({"order": ["-day"]}, "query.order must be a list of columns, .* the columns are s"),
    ({"limit": 5001}, "query.limit must be a whole number from 1 to 5000"),
])
def test_what_a_query_cannot_say_is_refused_with_what_there_is(recorded, change, refusal):
    with pytest.raises(ValueError, match=refusal):
        query.check({**GOOD, **change}, Tracker.objects.all())


# ---------------- the agent's two tools ----------------

@pytest.mark.django_db
def test_every_field_that_is_described_can_be_queried():
    described = tools.describe_data()
    assert set(described["fields_by_kind"]) == set(kinds.NAMES)
    for kind, tables in described["fields_by_kind"].items():
        for table, names in ((table, names) for table, names in tables.items() if table != "levels"):
            for start in range(0, len(names), query.MOST_COLUMNS):
                part = list(names)[start:start + query.MOST_COLUMNS]
                assert cells(**{"from": table}, trackers={"kind": kind}, columns={name[-40:]: name for name in part}) == []
    assert set(tools.describe_data("stock")["fields_by_kind"]) == {"stock"}
    with pytest.raises(ValueError, match="unknown tracker kind"):
        tools.describe_data("bond")


def test_run_query_shows_the_first_rows_and_counts_them_all(recorded):
    stocks, _ = recorded
    for minute in range(60):
        file(stocks[0], NOW - timedelta(minutes=minute), payload={"price": 1.0})
    found = tools.run_query({"from": "observations", "trackers": ["abc"], "columns": {"at": "observed_at", "p": "price"}, "limit": 65})
    assert (len(found["rows"]), found["rows_in_all"], found["more"]) == (50, 65, True)
    assert found["columns"] == ["at", "p"] and found["rows"][0] == ["2026-10-15T12:00:00+03:00", 1.0]


@pytest.mark.parametrize("admins, seen", [(True, ["abc", "rate", "walk", "xyz"]), (False, ["abc", "rate", "xyz"])])
def test_an_agent_that_does_not_speak_for_the_admin_is_shown_no_life_tracker(recorded, monkeypatch, admins, seen):
    walk = Tracker.objects.create(slug="walk", title="Walk", kind="practice", brief="b", subject={"color": "red", "started": "2026-10-01"})
    file(walk, NOW, "a walk")
    agent = MCPAgent.objects.create(name="robot", speaks_for_admin=admins)
    message = Message.objects.create(conversation=Conversation.objects.create(mcp_agent=agent), direction="in", text="?", sent_at=NOW)
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(message.pk))
    every = {"from": "trackers", "columns": {"s": "tracker.slug"}, "order": ["s"]}
    assert [row[0] for row in tools.run_query(every)["rows"]] == seen
    words = tools.run_query({"from": "observations", "columns": {"s": "summary"}, "where": [{"field": "summary", "op": "contains", "value": "walk"}]})
    assert (words["rows"] == [["a walk"]]) is admins and ("practice" in tools.describe_data()["fields_by_kind"]) is admins
    assert (tools.run_query({**every, "trackers": {"kind": "practice"}})["rows"] == [["walk"]]) is admins
    if not admins:
        with pytest.raises(ValueError, match="no tracker is named walk"):
            tools.run_query({**every, "trackers": ["walk"]})
