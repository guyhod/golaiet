"""The conversations with other agents: who a token is, what waits for whom, what an agent's session may
reach, and the listener that answers. The door is a real process, spoken to by a real MCP client."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.models import F

from agent import tools
from agent.flows import brief, mcp_agent_reply, reply
from agent.runner import AgentResult
from chat import alerts, mcp_agents, telegram
from chat.models import Conversation, Message, MCPAgent
from core import standing
from core.models import Alert, Focus, Page, Tracker
from scheduler.dispatcher import execute_job
from scheduler.models import Job, JobRun

MANAGE = Path(__file__).resolve().parent.parent / "manage.py"
SESSION = "11111111-1111-1111-1111-111111111111"


def add(name="robot", **options) -> str:
    printed = StringIO()
    call_command("add_mcp_agent", name, stdout=printed, stderr=StringIO(), **options)
    return printed.getvalue().strip()


def connect(name="robot", **options) -> MCPAgent:
    return mcp_agents.agent_of(add(name, **options))


@pytest.fixture
def session(monkeypatch):
    """The mcp_agent_reply flow with the CLI replaced: records how it was called."""
    calls = []

    def run(self, prompt, **kwargs):
        calls.append({"prompt": prompt, **kwargs})
        return AgentResult(text=f"Heard: {prompt.splitlines()[-1]}", session_id=SESSION, cost_usd=Decimal("0.01"))
    monkeypatch.setattr(mcp_agent_reply.ClaudeRunner, "run", run)
    monkeypatch.setattr(telegram, "send", lambda text, **kw: None)
    return calls


def answer_all():
    for message in list(mcp_agents._waiting().order_by("created_at")):
        mcp_agents.answer(message, Job.objects.get(name="mcp_agent_reply"))


# ---------------- tokens ----------------

@pytest.mark.django_db
def test_a_token_names_one_agent_and_only_its_hash_is_kept():
    token = add("robot", about="A robot.")
    known = mcp_agents.agent_of(token)
    assert known.name == "robot" and not known.speaks_for_admin
    assert token not in str(MCPAgent.objects.values().get()) and MCPAgent.objects.get().last_seen_at
    assert mcp_agents.agent_of("guess") is None and mcp_agents.agent_of("") is None
    replaced = add("robot", new_token=True)
    assert mcp_agents.agent_of(token) is None and mcp_agents.agent_of(replaced).about == "A robot."
    MCPAgent.objects.update(enabled=False)
    assert mcp_agents.agent_of(replaced) is None
    for name, options in (("robot", {}), ("nobody", {"new_token": True}), ("two words", {})):
        with pytest.raises(CommandError):
            add(name, **options)
    assert Job.objects.get().name == "mcp_agent_reply", "a database from before this code gets the job with its first agent"


# ---------------- a message in, a reply out ----------------

@pytest.mark.django_db
def test_each_agent_has_a_conversation_and_collects_its_own_replies_once(session):
    robot, laptop = connect("robot", about="The admin's\nrobot."), connect("laptop")
    first = mcp_agents.receive(robot, " Any news? ")
    assert first["golaiet_is_running"] is False
    mcp_agents.receive(laptop, "Hello")
    assert mcp_agents.collect(robot) == {"messages": [], "still_being_answered": 1}
    answer_all()
    [heard] = mcp_agents.collect(robot)["messages"]
    assert heard["text"] == "Heard: Any news?" and heard["answers_message_id"] == first["message_id"]
    assert mcp_agents.collect(robot) == {"messages": [], "still_being_answered": 0}
    assert mcp_agents.collect(robot, again=1)["messages"] == [heard]
    assert [message["text"] for message in mcp_agents.collect(laptop)["messages"]] == ["Heard: Hello"]
    assert Conversation.objects.count() == 2 and not Message.objects.filter(telegram_message_id__isnull=False).exists()
    asked = session[0]
    assert "time, by the agent robot: The admin's robot.]\nAny news?" in asked["prompt"] and asked["resume"] is None
    mcp_agents.receive(robot, "And now?")
    answer_all()
    assert session[-1]["resume"] == SESSION, "its next message goes on in its own session"


@pytest.mark.django_db
def test_what_is_refused_is_not_stored():
    robot = connect()
    for text, why in (("  ", "no text"), ("x" * (mcp_agents.LONGEST_TEXT + 1), "the most is")):
        with pytest.raises(ValueError, match=why):
            mcp_agents.receive(robot, text)
    standing.mark_as_copy("elsewhere", "2031-03-01")
    with pytest.raises(ValueError, match="is a copy"):
        mcp_agents.receive(robot, "Hello")
    assert not Message.objects.exists()


# ---------------- what an agent's session may reach ----------------

@pytest.mark.django_db
def test_an_agent_may_ask_and_change_nothing(session):
    mcp_agents.receive(connect(), "Hello")
    answer_all()
    [call] = session
    assert {name.rpartition("__")[2] for name in call["allowed_tools"]} == {"list_trackers", "get_tracker", "search_observations"}
    assert call["tools"] == []


@pytest.mark.django_db
def test_the_life_trackers_do_not_exist_for_an_agent(tracker, monkeypatch):
    tools.create_tracker("stretch", "Stretching", "practice", {"color": "red", "started": "2031-03-01"}, "Ten minutes count.")
    tools.record_observation("stretch", "2031-03-08", "", "Stretched at the news")
    tools.record_observation(tracker.slug, "2031-03-08", "https://n.example/1", "HBM news")
    sent = mcp_agents.receive(connect(), "Hello")
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(sent["message_id"]))
    assert [row["slug"] for row in tools.list_trackers()] == [tracker.slug] and tools.list_trackers(kind="practice") == []
    assert [found["summary"] for found in tools.search_observations("news")] == ["HBM news"]
    assert tools.search_observations("news", slug="stretch") == []
    with pytest.raises(Tracker.DoesNotExist):
        tools.get_tracker("stretch")


@pytest.mark.django_db
def test_full_access_is_not_changed_by_the_edit_page(admin_client, settings):
    settings.STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
    first, asks = connect("first", speaks_for_admin=True), connect("asks")
    for agent in (first, asks):   # a form that tries to turn each into the other, and to rename it
        admin_client.post(f"/admin/chat/mcpagent/{agent.pk}/change/", {
            "name": "renamed", "about": "", "enabled": "on", **({} if agent.speaks_for_admin else {"speaks_for_admin": "on"})})
    assert dict(MCPAgent.objects.values_list("name", "speaks_for_admin")) == {"first": True, "asks": False}
    admin_client.post(f"/admin/chat/mcpagent/{first.pk}/change/", {"about": ""})
    assert MCPAgent.admins() is None
    assert connect("second", speaks_for_admin=True) == MCPAgent.admins(), "one that is off leaves the place free"
    refused = admin_client.post(f"/admin/chat/mcpagent/{first.pk}/change/", {"about": "", "enabled": "on"})
    assert "second already speaks for the admin" in refused.content.decode()


@pytest.mark.django_db
def test_a_name_that_was_freed_can_be_used_by_another_agent():
    old = connect("robot")
    mcp_agents.receive(old, "Hello")
    MCPAgent.objects.filter(pk=old.pk).update(name="retired")
    new = connect("robot")
    mcp_agents.receive(new, "Hello")
    assert mcp_agents.conversation_with(new) != mcp_agents.conversation_with(old)


# ---------------- Golaiet writes first, and the agent the admin talks through ----------------

@pytest.mark.django_db
def test_golaiet_writes_to_an_agent_and_the_session_that_hears_the_answer_knows_what_was_asked(session, monkeypatch):
    robot = connect()
    with pytest.raises(ValueError, match="the agents that take one: robot"):
        tools.message_agent("rowbot", "Hello")
    tools.message_agent("robot", "Is the battery full?")
    [asked] = mcp_agents.collect(robot)["messages"]
    assert asked["text"] == "Is the battery full?" and asked["answers_message_id"] is None
    sent = mcp_agents.receive(robot, "Yes")
    answer_all()
    assert "you wrote to it on your own:\n<<<\nIs the battery full?\n>>>]\nYes" in session[0]["prompt"]
    mcp_agents.receive(robot, "Anything else?")
    answer_all()
    assert "on your own" not in session[1]["prompt"], "it was told once"
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(sent["message_id"]))
    with pytest.raises(ValueError, match="the agents that take one: none"):
        tools.message_agent("robot", "Its reply reaches it anyway")


@pytest.mark.django_db
def test_the_agent_the_admin_talks_through_reaches_what_his_own_conversation_does(session, monkeypatch):
    Conversation.objects.create(chat_id="6307", conventions="- Distances are in kilometres.")
    tools.create_tracker("stretch", "Stretching", "practice", {"color": "red", "started": "2031-03-01"}, "Ten minutes count.")
    secretary = connect("secretary", speaks_for_admin=True)
    sent = mcp_agents.receive(secretary, "He says: stretched this morning")
    answer_all()
    [call] = session
    assert call["allowed_tools"] == reply.ALLOWED_TOOLS and call["tools"] == reply.TOOLS
    assert "he talks through an agent" in call["system_prompt"] and "- Distances are in kilometres.]\nHe says" in call["prompt"]
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(sent["message_id"]))
    assert tools.get_tracker("stretch")["title"] == "Stretching"
    with pytest.raises(CommandError, match="already speaks for the admin"):
        add("second", speaks_for_admin=True)


@pytest.mark.django_db
def test_alerts_and_failure_notices_reach_the_admins_agent_and_a_copy_tells_nobody(tracker, monkeypatch):
    secretary, robot = connect("secretary", speaks_for_admin=True), connect("robot")
    monkeypatch.setattr(telegram, "send", lambda text, **kw: None)
    alert = Alert.objects.create(tracker=tracker, text="VRAM: quiet → watch.")
    assert alerts._send(Alert.objects.all()) == 1 and alerts._send(Alert.objects.all()) == 0
    alert.refresh_from_db()
    assert alert.delivered_at and alert.delivery_error == ""
    execute_job(Job.objects.create(name="broken", kind="collect", target="no.such.flow"))
    told = [message["text"] for message in mcp_agents.collect(secretary)["messages"]]
    assert told[0] == "🔔 VRAM: quiet → watch." and told[1].startswith("⚠️ broken failed")
    assert mcp_agents.collect(robot)["messages"] == []
    standing.mark_as_copy("elsewhere", "2031-03-01")
    assert mcp_agents.update_admin_agent("Hello") is None


@pytest.mark.django_db
def test_an_alert_is_retried_until_telegram_takes_it_and_is_left_with_the_agent_once(tracker, monkeypatch):
    secretary = connect("secretary", speaks_for_admin=True)
    Alert.objects.create(tracker=tracker, text="VRAM: quiet → watch.")
    monkeypatch.setattr(telegram, "configured", lambda: True)
    monkeypatch.setattr(telegram, "send", lambda text, **kw: None)
    assert alerts.retry() == 0 == alerts.retry()
    monkeypatch.setattr(telegram, "send", lambda text, **kw: 5)
    assert alerts.retry() == 1 and len(mcp_agents.collect(secretary)["messages"]) == 1
    monkeypatch.setattr(telegram, "configured", lambda: False)
    monkeypatch.setattr(telegram, "send", lambda text, **kw: None)
    Alert.objects.create(tracker=tracker, text="Written while the scheduler stopped.")
    assert alerts.retry() == 1, "with Telegram gone the agent alone is enough"


@pytest.fixture
def friday(monkeypatch):
    """The brief job, an admin's agent, and what each session was asked."""
    tools.create_tracker("stretch", "Stretching", "practice", {"color": "red", "started": "2031-03-01"}, "Ten minutes count.")
    monkeypatch.setattr(telegram, "send", lambda text, **kw: None)
    prompts, says = [], {"result": AgentResult(text="1. Stretch more?\nANSWERED: no", session_id=SESSION)}
    monkeypatch.setattr(brief.ClaudeRunner, "run", lambda self, prompt, **kw: prompts.append(prompt) or says["result"])
    job = Job.objects.create(name="brief", kind="digest", target="agent.flows.brief.run")
    return job, connect("secretary", speaks_for_admin=True), prompts, says


def a_week_passes():
    Message.objects.update(created_at=F("created_at") - timedelta(days=7), read_at=F("read_at") - timedelta(days=7),
                           sent_at=F("sent_at") - timedelta(days=7))


@pytest.mark.django_db
def test_the_friday_brief_goes_to_the_admins_agent_and_is_judged_once_its_time_to_answer_is_over(friday):
    job, secretary, prompts, _ = friday
    assert "left with the agent" in execute_job(job).summary
    a_week_passes()
    execute_job(job)
    assert "No brief was delivered before this one" in prompts[1], "nobody collected the first"
    assert [message["text"] for message in mcp_agents.collect(secretary)["messages"]] == ["1. Stretch more?"] * 2
    mcp_agents.receive(secretary, "He says: yes, more")
    execute_job(job)
    assert "No brief was delivered before this one" in prompts[2], "collected a moment ago: there is still time to answer"
    a_week_passes()
    execute_job(job)
    assert "yes, more" in prompts[3]


@pytest.mark.django_db
def test_a_notice_that_the_brief_failed_is_not_a_brief_and_a_switch_off_starts_the_count_again(friday):
    job, secretary, prompts, says = friday
    brief_said, says["result"] = says["result"], AgentResult(text="usage limit reached", is_error=True)
    execute_job(job)
    assert mcp_agents.collect(secretary)["messages"][0]["text"].startswith("⚠️ brief failed")
    a_week_passes()
    says["result"] = brief_said
    for _ in range(3):
        execute_job(job)
        mcp_agents.collect(secretary)
        a_week_passes()
    # The notice is among the messages a new session is told of, and not where the previous brief stands.
    asked = prompts[1][prompts[1].index("[Scheduled: the Friday brief"):]
    assert "No brief was delivered before this one" in asked and "brief failed" not in asked
    execute_job(job)
    job.refresh_from_db()
    assert not job.enabled and Message.objects.filter(text=brief.SWITCHED_OFF, read_at__isnull=True).exists()
    job.enabled = True
    job.save()
    execute_job(job)
    assert "No brief was delivered before this one" in prompts[-1] and Job.objects.get(name="brief").enabled


# ---------------- when it goes wrong ----------------

@pytest.mark.django_db
def test_a_run_that_fails_still_answers_and_is_not_started_again(session, monkeypatch):
    robot = connect()
    mcp_agents.receive(robot, "Hello")
    monkeypatch.setattr(mcp_agent_reply.ClaudeRunner, "run", lambda self, prompt, **kw: AgentResult(text="usage limit reached", is_error=True))
    answer_all()
    mcp_agents.receive(robot, "Hello again")
    Job.objects.update(target="agent.flows.no_such_flow.run")
    answer_all()
    walled, broken = (message["text"] for message in mcp_agents.collect(robot)["messages"])
    assert "usage limit reached" in walled and broken == mcp_agents.NOT_ANSWERED
    assert not mcp_agents._waiting().exists() and JobRun.objects.filter(status="failed").count() == 2
    JobRun.objects.all().delete()
    assert not mcp_agents._waiting().exists(), "a message whose run was cleared away is still handled"


@pytest.mark.django_db
def test_the_admins_agent_is_told_when_its_message_was_half_handled_beside_the_failure_notice(session):
    secretary = connect("secretary", speaks_for_admin=True)
    sent = mcp_agents.receive(secretary, "Hello")
    Job.objects.update(target="agent.flows.no_such_flow.run")
    answer_all()
    notice, told = mcp_agents.collect(secretary)["messages"]
    assert notice["text"].startswith("⚠️ mcp_agent_reply failed") and notice["answers_message_id"] is None
    assert told["text"] == mcp_agents.NOT_ANSWERED and told["answers_message_id"] == sent["message_id"]


@pytest.mark.django_db
def test_a_long_silence_brings_the_latest_messages_and_not_all_of_them():
    robot = connect()
    for number in range(30):
        mcp_agents.write(robot, f"{number:02} " + "x" * 997)
    mcp_agents.receive(robot, "Hello")
    unasked = mcp_agents.written_unasked(Message.objects.get(direction="in"))
    assert [text[:2] for text in unasked] == [str(number) for number in range(20, 30)]


@pytest.mark.django_db
def test_a_message_a_stopped_scheduler_left_half_handled_is_answered_and_not_run_again():
    robot = connect()
    mcp_agents.receive(robot, "Half handled")
    run = JobRun.objects.create(job=Job.objects.get(), status="running")
    Message.objects.update(job_run=run, read_at=run.started_at)
    mcp_agents.receive(robot, "Still waits")
    mcp_agents.close_interrupted()
    run.refresh_from_db()
    assert run.status == "failed" and [found.text for found in mcp_agents._waiting()] == ["Still waits"]
    collected = mcp_agents.collect(robot)
    assert [message["text"] for message in collected["messages"]] == [mcp_agents.NOT_ANSWERED] and collected["still_being_answered"] == 1


# ---------------- the listener ----------------

@pytest.mark.django_db(transaction=True)
def test_the_desk_keeps_a_conversation_in_order_and_two_side_by_side(monkeypatch):
    robot, laptop = connect("robot"), connect("laptop")
    both_in = threading.Barrier(2, timeout=10)
    order, in_hand, overlapped = [], [], []

    def flow(message, job):
        if message.text in ("robot 1", "laptop 1"):
            both_in.wait()   # breaks unless the two conversations are answered at the same time
        order.append(message.text)
        overlapped.append(message.conversation_id in in_hand)
        in_hand.append(message.conversation_id)
        time.sleep(0.05)
        in_hand.remove(message.conversation_id)
        Message.objects.filter(pk=message.pk).update(read_at=message.created_at)
    monkeypatch.setattr(mcp_agents, "answer", flow)
    for text in ("robot 1", "robot 2", "robot 3"):
        mcp_agents.receive(robot, text)
    mcp_agents.receive(laptop, "laptop 1")
    desk = mcp_agents.Desk()
    desk.look(), desk.look()
    deadline = time.monotonic() + 10
    while desk.busy and time.monotonic() < deadline:
        time.sleep(0.02)
    desk.pool.shutdown()
    assert [text for text in order if text.startswith("robot")] == ["robot 1", "robot 2", "robot 3"]
    assert len(order) == 4 and not any(overlapped) and not mcp_agents._waiting().exists()


@pytest.mark.django_db(transaction=True)
def test_a_stored_message_notifies_the_listener():
    robot = connect()
    with mcp_agents.backup.session() as listening:
        listening.execute(f"LISTEN {mcp_agents.NOTIFICATION}")
        mcp_agents.receive(robot, "Hello")
        assert [heard.channel for heard in listening.notifies(timeout=5, stop_after=1)] == [mcp_agents.NOTIFICATION]


# ---------------- the door ----------------

@pytest.fixture
def door(transactional_db):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    process = subprocess.Popen([sys.executable, str(MANAGE), "agent_door", "--port", str(port)], stderr=subprocess.PIPE,
                               env=dict(os.environ, DB_NAME=connection.settings_dict["NAME"], DJANGO_ALLOWED_HOSTS="127.0.0.1"))
    address = f"http://127.0.0.1:{port}/mcp"
    try:
        for _ in range(100):
            try:
                httpx.get(address)
                break
            except httpx.TransportError:
                time.sleep(0.1)
        yield address
    finally:
        process.terminate()
        process.communicate(timeout=10)


def through(address, token, *calls):
    """The calls as an agent makes them, with the MCP package's own client; the results."""
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    async def talk():
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
            async with Client(streamable_http_client(address, http_client=http)) as client:
                listed = {tool.name for tool in (await client.list_tools()).tools}
                return listed, [await client.call_tool(name, arguments) for name, arguments in calls]
    return asyncio.run(talk())


def said(result) -> dict:
    return json.loads(result.content[0].text)


def test_two_agents_come_in_by_the_door_and_each_is_known_by_its_token(door, session):
    robot, laptop = add("robot"), add("laptop")
    listed, [sent, refused] = through(door, robot, ("send_message", {"text": "Any news?"}), ("send_message", {"text": " "}))
    assert listed == {"send_message", "read_messages"}
    assert said(sent)["golaiet_is_running"] is False
    assert refused.is_error and "no text" in refused.content[0].text
    assert Message.objects.get().conversation.mcp_agent.name == "robot"
    answer_all()
    _, [nothing] = through(door, laptop, ("read_messages", {}))
    _, [collected, empty] = through(door, robot, ("read_messages", {}), ("read_messages", {}))
    assert said(nothing)["messages"] == [] == said(empty)["messages"]
    assert [message["text"] for message in said(collected)["messages"]] == ["Heard: Any news?"]


def test_the_admins_agent_moves_the_dashboard_itself(door):
    """No session is run: the call answers with what is shown."""
    token = add("own", speaks_for_admin=True)
    Page.objects.create(slug="morning", title="Every Morning")
    for slug in ("one", "two"):
        Page.objects.create(slug=slug, title="Twice")
    listed, results = through(door, token, *(("show_screen", {"name": name}) for name in ("news", "every morning", "Morning", "Stocks")))
    assert listed == {"send_message", "read_messages", "show_screen"}
    assert [said(result)["shown"] for result in results] == ["news", "morning", "morning", "stocks"]
    assert "life" in said(results[0])["screens"] and {"slug": "morning", "title": "Every Morning"} in said(results[0])["pages"]
    assert Focus.current().view == "stocks"
    _, [unknown, unclear] = through(door, token, ("show_screen", {"name": "weather"}), ("show_screen", {"name": "twice"}))
    assert unknown.is_error and "news" in unknown.content[0].text and "morning (Every Morning)" in unknown.content[0].text
    assert unclear.is_error and "more than one" in unclear.content[0].text
    assert Focus.current().view == "stocks"
    _, [closed] = through(door, token, ("show_screen", {}))
    assert said(closed)["shown"] == Focus.current().view == Focus.OVERVIEW
    assert not Message.objects.exists()


def test_no_other_agent_moves_the_dashboard(door):
    """Nor learns from the refusal what pages there are. A permission taken back ends with the next call."""
    Page.objects.create(slug="morning", title="Every Morning")
    robot, coder, own = add("robot"), add("coder"), add("own", speaks_for_admin=True)
    MCPAgent.objects.filter(name="coder").update(writes_component_types=True)
    through(door, own, ("show_screen", {"name": "news"}))
    MCPAgent.objects.filter(name="own").update(speaks_for_admin=False)
    for token in (robot, coder, own):
        listed, results = through(door, token, *(("show_screen", {"name": name}) for name in ("life", "morning", "weather", "")))
        assert listed == {"send_message", "read_messages"}
        assert all(result.is_error and "only the agent that speaks for the admin" in result.content[0].text for result in results)
        assert not any("Every Morning" in result.content[0].text for result in results)
    assert Focus.current().view == "news"


def test_the_door_serves_nothing_without_a_known_token(door):
    token = add("robot")
    ask = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    accept = {"Accept": "application/json, text/event-stream"}
    bearer = {"Authorization": f"Bearer {token}"}
    assert httpx.post(door, json=ask, headers=accept).status_code == 401
    assert httpx.post(door, json=ask, headers={**accept, "Authorization": "Bearer guess"}).status_code == 401
    assert httpx.post(door, json=ask, headers={**accept, **bearer}).status_code == 200
    assert httpx.post(door, json=ask, headers={**accept, **bearer, "Host": "elsewhere.example"}).status_code == 421
    assert httpx.post(door, json=ask, headers={**accept, **bearer, "Origin": "https://elsewhere.example"}).status_code == 403
    MCPAgent.objects.update(enabled=False)
    assert httpx.post(door, json=ask, headers={**accept, **bearer}).status_code == 401


@pytest.mark.django_db
def test_schedules_and_reminders_are_the_admins_agents_to_set_and_nobody_elses(session):
    """The door hands both a message; what differs is the tools their sessions get."""
    for agent in (connect("own", speaks_for_admin=True), connect("robot")):
        mcp_agents.receive(agent, "Remind me at eight")
    answer_all()
    reached = [asked["allowed_tools"] for asked in session]
    assert "mcp__golaiet__*" in reached[0]
    assert reached[1] == mcp_agent_reply.QUESTION_TOOLS and not any("reminder" in tool or "update" in tool for tool in reached[1])
