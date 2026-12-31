"""The dashboard's versions: every change leaves the state before it, going back restores all of it, and what a
scheduled run may do to the dashboard on its own."""
from datetime import timedelta

import pytest
from django.utils import timezone

from agent import tools
from agent.flows import assess, collect, research
from agent.runner import AgentResult
from chat import alerts
from chat.models import Conversation, Message
from core import versions
from core.models import Alert, Component, DashboardVersion, Focus, Page
from scheduler.dispatcher import execute_job
from scheduler.models import Job, JobRun

from .signed_in import signed_in

TABLE = {"values": {"columns": ["name", "value"], "rows": [["Kiln", 3.5], ["Loom", None]]}}
STOCKS = {"query": {"from": "trackers", "trackers": {"kind": "stock"}, "columns": {"name": "tracker.title", "price": "latest.price"}}}


@pytest.fixture
def asked(db, monkeypatch):
    """A new message of the admin's each time it is called, with a run of its own, as the reply flow sets them."""
    conversation = Conversation.objects.create(chat_id="1")
    job = Job.objects.create(name="reply", kind="reply", trigger="manual", target="x")

    def message() -> Message:
        given = Message.objects.create(conversation=conversation, direction="in", text="t")
        monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(given.pk))
        monkeypatch.setenv("GOLAIET_JOB_RUN_ID", str(JobRun.objects.create(job=job).pk))
        return given
    return message


@pytest.fixture
def scheduled(db, monkeypatch):
    """The session of a scheduled run: a run, and no message."""
    def run() -> JobRun:
        job, _ = Job.objects.get_or_create(name="assess:x", defaults={"kind": "assess", "trigger": "manual", "target": "x"})
        started = JobRun.objects.create(job=job)
        monkeypatch.delenv("GOLAIET_MESSAGE_ID", raising=False)
        monkeypatch.setenv("GOLAIET_JOB_RUN_ID", str(started.pk))
        return started
    return run


def filled() -> None:
    tools.add_page("market", "Market")
    tools.add_page("home", "Home", position=1)
    tools.add_component("stocks", "market", "table", "Stocks", {"headings": {"price": "Now"}}, STOCKS, width=3, height="large")
    tools.add_component("ideas", "market", "table", "Ideas", source=TABLE, position=1)
    tools.add_component("words", "home", "text", "Words", {"text": "Two\nlines"})


def everything() -> tuple:
    """Every column of every page and component but the times, with the keys: a restored row is the same row."""
    def rows(model):
        return [{name: value for name, value in row.items() if name not in ("created_at", "updated_at")} for row in model.objects.order_by("slug").values()]
    return rows(Page), rows(Component)


def test_going_back_restores_every_field_of_every_page_and_component(asked):
    asked()
    filled()
    before, drawn = everything(), signed_in().get("/api/pages").json()
    tools.set_focus(component="stocks")

    asked()   # one message, many changes: one version
    tools.update_page("market", title="Bazaar", position=1)
    tools.update_component("stocks", page="home", title="Shares", config={"headings": None}, source=TABLE, width=1, height="auto", position=1)
    tools.update_component("words", type="table", source=TABLE)
    tools.remove_component("ideas")
    tools.add_component("extra", "market", "text", "Extra", {"text": "x"})
    tools.remove_page("home", with_components=True)
    tools.add_page("other", "Other")
    changed = everything()
    listed = tools.list_dashboard_versions()
    assert len(listed) == 2 and listed[0]["pages_before"] == ["Home", "Market"] and not listed[0]["own_initiative"]
    assert listed[0]["changes"] == [
        "changed the page “Market”, now “Bazaar”", "changed “Stocks”, now “Shares”, moved to the page “Home”", "changed “Words”",
        "removed “Ideas” from the page “Bazaar”", "added “Extra” to the page “Bazaar”", "removed the page “Home”", "opened the page “Other”"]

    asked()
    result = tools.restore_dashboard(listed[0]["id"])
    assert result["undone"] == listed[0]["changes"]
    pages, components = everything()
    assert [{**row, "id": 0} for row in pages] == [{**row, "id": 0} for row in before[0]]
    assert [{**row, "id": 0, "page_id": 0} for row in components] == [{**row, "id": 0, "page_id": 0} for row in before[1]]
    assert signed_in().get("/api/pages").json() == drawn

    asked()   # and the way back can be taken back
    tools.restore_dashboard(tools.list_dashboard_versions()[0]["id"])
    assert [row["slug"] for row in everything()[1]] == [row["slug"] for row in changed[1]] == ["extra"]


def test_a_component_that_is_still_there_is_the_same_row_and_keeps_its_focus(asked):
    asked()
    filled()
    tools.set_focus(component="stocks")
    before = everything()
    asked()
    tools.update_component("stocks", width=1)
    asked()
    tools.restore_dashboard(tools.list_dashboard_versions()[0]["id"])
    assert everything() == before and Focus.current().component.slug == "stocks"


def test_a_change_that_failed_or_changed_nothing_leaves_no_version(asked):
    asked()
    filled()
    asked()
    tools.update_component("stocks", width=3)
    for refused in (lambda: tools.update_component("stocks", width=9), lambda: tools.remove_page("market"),
                    lambda: tools.add_page("market", "Again"), lambda: tools.restore_dashboard(10**6)):
        with pytest.raises(ValueError):
            refused()
    assert DashboardVersion.objects.count() == 1


def test_a_message_that_is_gone_does_not_stand_in_the_way(asked):
    first = asked()
    filled()
    asked()
    tools.remove_page("market", with_components=True)
    first.delete()
    asked()
    tools.restore_dashboard(tools.list_dashboard_versions()[0]["id"])
    assert Component.objects.get(slug="stocks").created_by_message is None


def test_the_oldest_versions_are_deleted(asked, monkeypatch):
    monkeypatch.setattr(versions, "KEPT_VERSIONS", 3)
    for number in range(5):
        asked()
        tools.add_page(f"p{number}", f"P{number}")
    assert [version["changes"] for version in tools.list_dashboard_versions()] == [[f"opened the page “P{number}”"] for number in (4, 3, 2)]


def test_a_scheduled_run_removes_no_page_and_nothing_that_was_asked_for(asked, scheduled):
    asked()
    filled()
    before = everything()
    scheduled()
    for refused, words in ((lambda: tools.remove_page("home", with_components=True), "removes no page"),
                           (lambda: tools.remove_component("ideas", why="Old."), "not added by a scheduled run"),
                           (lambda: tools.restore_dashboard(DashboardVersion.objects.first().pk), "the admin asks for that"),
                           (lambda: tools.update_component("ideas", width=2), "why is required"),
                           (lambda: tools.add_page("mine", "Mine"), "why is required")):
        with pytest.raises(ValueError, match=words):
            refused()
    assert everything() == before


def test_a_scheduled_run_takes_off_what_a_scheduled_run_added_until_the_admin_changes_it(asked, scheduled):
    asked()
    filled()
    scheduled()
    for slug in ("mine", "his-now"):
        tools.add_component(slug, "home", "text", slug, {"text": "x"}, why="It is new.")
    asked()
    tools.update_component("his-now", width=2)
    scheduled()
    tools.remove_component("mine", why="It is old.")
    with pytest.raises(ValueError, match="not added by a scheduled run"):
        tools.remove_component("his-now", why="It is old.")


def test_what_a_run_changed_on_its_own_is_one_version_and_one_alert(tracker, asked, monkeypatch):
    asked()
    filled()
    monkeypatch.delenv("GOLAIET_MESSAGE_ID")
    sent = []
    monkeypatch.setattr(alerts.telegram, "send", lambda text, **kw: sent.append(text) or 1)
    monkeypatch.setattr(alerts.telegram, "configured", lambda: True)

    def session(self, prompt, **kwargs):
        monkeypatch.setenv("GOLAIET_JOB_RUN_ID", str(kwargs["env"]["GOLAIET_JOB_RUN_ID"]))
        assert "GOLAIET_MESSAGE_ID" not in kwargs["env"] and kwargs["tools"] == [], "nothing of the web in a session that reads the rows"
        assert {"mcp__golaiet__add_component", "mcp__golaiet__run_query"} <= set(kwargs["allowed_tools"])
        assert not {"mcp__golaiet__remove_page", "mcp__golaiet__restore_dashboard", "mcp__golaiet__set_focus"} & set(kwargs["allowed_tools"])
        tools.add_component("supply", "home", "text", "Supply", {"text": "Tight."}, why="It moves every day")
        tools.update_component("supply", width=2, why="It moves every day")
        return AgentResult(text="done", session_id="s-1", cost_usd=None)
    monkeypatch.setattr(assess.ClaudeRunner, "run", session)
    tools.record_observation(tracker.slug, "2026-10-08", "https://n.example/1", "Supply is tight", None)
    run = execute_job(Job.objects.create(name="assess:supply", kind="assess", tracker=tracker, trigger="manual", target="agent.flows.assess.run"))

    assert run.status == "done", run.summary
    version = DashboardVersion.objects.first()
    assert version.own_initiative and version.job_run == run and version.reasons == ["It moves every day"]
    assert sent == ["🔔 I changed the dashboard on my own: added “Supply” to the page “Home”; changed “Supply”. Why: It moves every day. "
                    f"To undo it, tell me: undo dashboard change {version.pk}."]
    alert = Alert.objects.get(tracker=None)
    assert alert.delivered_at and signed_in().get("/api/alerts").json()[0]["tracker"] is None
    assert alerts.deliver(run) == 0 and Alert.objects.filter(tracker=None).count() == 1

    asked()   # the undo the alert offers
    tools.restore_dashboard(version.pk)
    assert not Component.objects.filter(slug="supply").exists()


def test_a_session_with_the_web_cannot_arrange_the_dashboard():
    for flow in (collect, research):
        assert flow.TOOLS and not {tool for tool in flow.ALLOWED_TOOLS if "component" in tool or "page" in tool or "query" in tool}


def test_what_was_on_sunday_is_the_first_version_after_it(asked):
    asked()
    filled()
    sunday = everything()
    for day, width in ((3, 2), (1, 4)):
        asked()
        tools.update_component("stocks", width=width)
        DashboardVersion.objects.filter(pk=DashboardVersion.objects.first().pk).update(at=timezone.now() - timedelta(days=day))
    after = DashboardVersion.objects.filter(at__gt=timezone.now() - timedelta(days=4)).order_by("at").first()
    asked()
    tools.restore_dashboard(after.pk)
    assert everything() == sunday
