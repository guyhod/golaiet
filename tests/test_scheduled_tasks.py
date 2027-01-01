"""Scheduled tasks: what a session does at a time the admin named. What it may reach, where its report goes, and that
one that runs for minutes is not taken up twice."""
from datetime import timedelta

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from django.utils import timezone

from agent import tools
from agent.flows import scheduled_task
from agent.prompts import SCHEDULED_TASK_SYSTEM_PROMPT
from agent.runner import AgentResult
from chat import mcp_agents
from chat.models import MCPAgent, Message
from scheduler import dispatcher, jobs
from scheduler.models import Job, JobRun

pytestmark = pytest.mark.django_db


@pytest.fixture
def session(monkeypatch):
    """What each session was given. `answer` is what the next one returns, `during` is called while it runs."""
    class Session(list):
        answer, during = AgentResult(text="Start with the boat."), None
    asked = Session()

    def run(self, prompt, **options):
        asked.append(dict(options, prompt=prompt))
        if asked.during:
            asked.during()
        return asked.answer
    monkeypatch.setattr(scheduled_task.ClaudeRunner, "run", run)
    return asked


@pytest.fixture
def telegram(monkeypatch):
    sent = []
    monkeypatch.setattr(scheduled_task.telegram, "send", lambda text, **options: sent.append(text) or len(sent))
    return sent


def in_an_hour() -> str:
    return timezone.localtime(timezone.now() + timedelta(hours=1)).replace(tzinfo=None, microsecond=0).isoformat()


def admins_agent() -> MCPAgent:
    return MCPAgent.objects.create(name="own", token_hash="own", speaks_for_admin=True)


def test_a_scheduled_task_is_made_listed_changed_and_deleted_beside_a_reminder_of_its_name():
    tools.create_reminder("morning", "Get up", repeat="0 7 * * *")
    made = tools.create_scheduled_task("morning", "Go over my tasks", repeat="0 8 * * *")
    assert made["repeat"] == "0 8 * * *" and "T08:00:00" in made["next_at"]
    with pytest.raises(ValueError, match="use update_scheduled_task"):
        tools.create_scheduled_task("morning", "Again", repeat="0 9 * * *")
    changed = tools.update_scheduled_task("morning", text="Go over my plans", repeat="0 9 * * sun")
    assert changed["text"] == "Go over my plans" and tools.list_scheduled_tasks() == [changed]
    assert tools.delete_scheduled_task("morning")["deleted"] == "morning" and tools.list_scheduled_tasks() == []
    assert [row["text"] for row in tools.list_reminders()] == ["Get up"]
    with pytest.raises(ValueError, match="no scheduled_task is named"):
        tools.update_scheduled_task("morning", text="x")


def test_a_scheduled_task_runs_once_an_hour_at_most():
    with pytest.raises(ValueError, match="once an hour at most"):
        tools.create_scheduled_task("often", "Look", repeat="*/5 * * * *")
    tools.create_scheduled_task("often", "Look", repeat="5 * * * *")
    with pytest.raises(ValueError, match="once an hour at most"):
        tools.update_scheduled_task("often", repeat="* * * * *")


def test_its_session_reads_and_cannot_change_and_the_report_waits_with_the_admins_agent(session, telegram):
    agent = admins_agent()
    tools.create_scheduled_task("morning", "Go over my tasks", repeat="0 8 * * *")
    run = dispatcher.execute_job(Job.objects.get())
    assert run.status == JobRun.Status.DONE
    [asked] = session
    assert "Go over my tasks" in asked["prompt"] and asked["system_prompt"] == SCHEDULED_TASK_SYSTEM_PROMPT and "resume" not in asked
    assert set(asked["allowed_tools"]) == {"WebSearch", "WebFetch", *(f"mcp__golaiet__{name}" for name in (
        "list_trackers", "get_tracker", "search_observations", "describe_data", "run_query"))}
    assert asked["tools"] == ["WebSearch", "WebFetch"]
    report = Message.objects.get()
    assert report.conversation.mcp_agent == agent and report.read_at is None and report.job_run == run
    assert report.text.startswith("[Report of the scheduled task morning.") and report.text.endswith("Start with the boat.")
    assert telegram == [], "it goes to his agent alone"


def test_the_next_run_is_shown_the_report_before_it_and_the_agents_conversation_too(session, telegram):
    agent = admins_agent()
    tools.create_scheduled_task("morning", "Go over my tasks", repeat="0 8 * * *")
    for _ in range(2):
        dispatcher.execute_job(Job.objects.get())
    assert "previous report" not in session[0]["prompt"] and "Start with the boat." in session[1]["prompt"]
    mcp_agents.receive(agent, "Do what it says")
    assert any("Start with the boat." in text for text in mcp_agents.written_unasked(Message.objects.get(direction="in")))


def test_with_no_agent_it_goes_to_telegram_and_one_that_did_not_land_is_a_failed_run(session, telegram, monkeypatch):
    tools.create_scheduled_task("morning", "Go over my tasks", repeat="0 8 * * *")
    dispatcher.execute_job(Job.objects.get())
    assert len(telegram) == 1 and "Start with the boat." in telegram[0]
    monkeypatch.setattr(scheduled_task.telegram, "send", lambda text, **options: None)
    assert dispatcher.execute_job(Job.objects.get()).status == JobRun.Status.FAILED


@pytest.mark.parametrize("answer", [AgentResult(text="usage limit reached", is_error=True), AgentResult(text="  ")])
def test_a_session_that_failed_or_wrote_nothing_leaves_no_report(session, telegram, answer):
    admins_agent()
    session.answer = answer
    tools.create_scheduled_task("morning", "Go over my tasks", repeat="0 8 * * *")
    assert dispatcher.execute_job(Job.objects.get()).status == JobRun.Status.FAILED
    assert not Message.objects.filter(text__startswith="[Report").exists()
    assert Message.objects.filter(text__contains="scheduled_task:morning failed").exists(), "he is told"


def test_a_one_time_scheduled_task_is_not_taken_up_again_while_its_session_runs(session, telegram):
    admins_agent()
    tools.create_scheduled_task("once", "Look it up", at=in_an_hour())
    scheduler = BackgroundScheduler()
    session.during = lambda: jobs.sync_jobs(scheduler)
    dispatcher.execute_job(Job.objects.get())
    assert scheduler.get_jobs() == []
    assert tools.list_scheduled_tasks()[0]["next_at"] is None and tools.list_scheduled_tasks()[0]["last_sent_at"]
    assert tools.update_scheduled_task("once", at=in_an_hour())["next_at"]


def test_the_prompt_forbids_exposing_and_sends_a_conflict_for_advice():
    assert "Never expose what is tracked" in SCHEDULED_TASK_SYSTEM_PROMPT and '"For advice:"' in SCHEDULED_TASK_SYSTEM_PROMPT
