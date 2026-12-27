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
from decimal import Decimal
from io import StringIO
from pathlib import Path

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from agent import tools
from agent.flows import brief, peer_reply, reply
from agent.runner import AgentResult
from chat import alerts, peers, telegram
from chat.models import Conversation, Message, Peer
from core import standing
from core.models import Alert, Tracker
from scheduler.dispatcher import execute_job
from scheduler.models import Job, JobRun

MANAGE = Path(__file__).resolve().parent.parent / "manage.py"
SESSION = "11111111-1111-1111-1111-111111111111"


def add(name="robot", **options) -> str:
    printed = StringIO()
    call_command("add_peer", name, stdout=printed, stderr=StringIO(), **options)
    return printed.getvalue().strip()


def peer(name="robot", **options) -> Peer:
    return peers.peer_of(add(name, **options))


@pytest.fixture
def session(monkeypatch):
    """The peer_reply flow with the CLI replaced: records how it was called."""
    calls = []

    def run(self, prompt, **kwargs):
        calls.append({"prompt": prompt, **kwargs})
        return AgentResult(text=f"Heard: {prompt.splitlines()[-1]}", session_id=SESSION, cost_usd=Decimal("0.01"))
    monkeypatch.setattr(peer_reply.ClaudeRunner, "run", run)
    monkeypatch.setattr(telegram, "send", lambda text, **kw: None)
    return calls


def answer_all():
    for message in list(peers._waiting().order_by("created_at")):
        peers.answer(message, Job.objects.get(name="peer_reply"))


# ---------------- tokens ----------------

@pytest.mark.django_db
def test_a_token_names_one_agent_and_only_its_hash_is_kept():
    token = add("robot", about="A robot.")
    known = peers.peer_of(token)
    assert known.name == "robot" and not known.may_record and not known.sees_life
    assert token not in str(Peer.objects.values().get()) and Peer.objects.get().last_seen_at
    assert peers.peer_of("guess") is None and peers.peer_of("") is None
    replaced = add("robot", new_token=True)
    assert peers.peer_of(token) is None and peers.peer_of(replaced).about == "A robot."
    Peer.objects.update(enabled=False)
    assert peers.peer_of(replaced) is None
    for name, options in (("robot", {}), ("nobody", {"new_token": True}), ("two words", {})):
        with pytest.raises(CommandError):
            add(name, **options)
    assert Job.objects.get().name == "peer_reply", "a database from before this code gets the job with its first agent"


# ---------------- a message in, a reply out ----------------

@pytest.mark.django_db
def test_each_agent_has_a_conversation_and_collects_its_own_replies_once(session):
    robot, laptop = peer("robot", about="Guy's\nrobot."), peer("laptop")
    first = peers.receive(robot, " Any news? ")
    assert first["golaiet_is_running"] is False
    peers.receive(laptop, "Hello")
    assert peers.collect(robot) == {"messages": [], "still_being_answered": 1}
    answer_all()
    [heard] = peers.collect(robot)["messages"]
    assert heard["text"] == "Heard: Any news?" and heard["answers_message_id"] == first["message_id"]
    assert peers.collect(robot) == {"messages": [], "still_being_answered": 0}
    assert peers.collect(robot, again=1)["messages"] == [heard]
    assert [message["text"] for message in peers.collect(laptop)["messages"]] == ["Heard: Hello"]
    assert Conversation.objects.count() == 2 and not Message.objects.filter(telegram_message_id__isnull=False).exists()
    asked = session[0]
    assert "time, by the agent robot: Guy's robot.]\nAny news?" in asked["prompt"] and asked["resume"] is None
    peers.receive(robot, "And now?")
    answer_all()
    assert session[-1]["resume"] == SESSION, "its next message goes on in its own session"


@pytest.mark.django_db
def test_what_is_refused_is_not_stored():
    robot = peer()
    for text, why in (("  ", "no text"), ("x" * (peers.LONGEST_TEXT + 1), "the most is")):
        with pytest.raises(ValueError, match=why):
            peers.receive(robot, text)
    standing.mark_as_copy("elsewhere", "2031-03-01")
    with pytest.raises(ValueError, match="is a copy"):
        peers.receive(robot, "Hello")
    assert not Message.objects.exists()


# ---------------- what an agent's session may reach ----------------

@pytest.mark.django_db
def test_an_agent_gets_the_tools_it_was_permitted(session):
    for options in ({}, {"may_record": True}):
        peers.receive(peer(f"agent-{len(options)}", **options), "Hello")
    answer_all()
    asks, records = ({name.rpartition("__")[2] for name in call["allowed_tools"]} for call in session)
    assert asks == {"list_trackers", "get_tracker", "search_observations"}
    assert records - asks == {"create_tracker", "update_tracker", "record_observation", "record_assessment", "raise_alert"}
    assert all(call["tools"] == [] for call in session)


@pytest.mark.django_db
def test_guys_life_does_not_exist_for_an_agent_that_was_not_given_it(tracker, monkeypatch):
    tools.create_tracker("stretch", "Stretching", "practice", {"color": "red", "started": "2031-03-01"}, "Ten minutes count.")
    tools.record_observation("stretch", "2031-03-08", "", "Stretched at the news")
    tools.record_observation(tracker.slug, "2031-03-08", "https://n.example/1", "HBM news")

    def as_agent(name, **options):
        sent = peers.receive(peer(name, **options), "Hello")
        monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(sent["message_id"]))
    as_agent("robot", may_record=True)
    assert [row["slug"] for row in tools.list_trackers()] == [tracker.slug] and tools.list_trackers(kind="practice") == []
    assert [found["summary"] for found in tools.search_observations("news")] == ["HBM news"]
    assert tools.search_observations("news", slug="stretch") == []
    for reach in (lambda: tools.get_tracker("stretch"), lambda: tools.update_tracker("stretch", status="paused"),
                  lambda: tools.record_observation("stretch", "2031-03-09", "", "Stretched"),
                  lambda: tools.record_assessment("stretch", {}, "r"), lambda: tools.raise_alert("stretch", "quiet", "t"),
                  lambda: tools.set_focus("stretch"), lambda: tools.add_note("stretch", "t")):
        with pytest.raises(Tracker.DoesNotExist):
            reach()
    with pytest.raises(ValueError, match="was not given them"):
        tools.create_tracker("walk", "Walking", "practice", {"color": "red", "started": "2031-03-01"}, "Any walk.")
    as_agent("trusted", sees_life=True)
    assert len(tools.list_trackers()) == 2 and tools.get_tracker("stretch")["title"] == "Stretching"


# ---------------- Golaiet writes first, and the agent Guy talks through ----------------

@pytest.mark.django_db
def test_golaiet_writes_to_an_agent_and_the_session_that_hears_the_answer_knows_what_was_asked(session, monkeypatch):
    robot = peer()
    with pytest.raises(ValueError, match="the ones known: robot"):
        tools.message_agent("rowbot", "Hello")
    tools.message_agent("robot", "Is the battery full?")
    [asked] = peers.collect(robot)["messages"]
    assert asked["text"] == "Is the battery full?" and asked["answers_message_id"] is None
    sent = peers.receive(robot, "Yes")
    answer_all()
    assert "you wrote to it on your own:\n<<<\nIs the battery full?\n>>>]\nYes" in session[0]["prompt"]
    peers.receive(robot, "Anything else?")
    answer_all()
    assert "on your own" not in session[1]["prompt"], "it was told once"
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(sent["message_id"]))
    with pytest.raises(ValueError, match="the ones known: none"):
        tools.message_agent("robot", "Its reply reaches it anyway")


@pytest.mark.django_db
def test_the_agent_guy_talks_through_reaches_what_his_own_conversation_does(session, monkeypatch):
    Conversation.objects.create(chat_id="6307", conventions="- Distances are in kilometres.")
    tools.create_tracker("stretch", "Stretching", "practice", {"color": "red", "started": "2031-03-01"}, "Ten minutes count.")
    secretary = peer("secretary", speaks_for_guy=True)
    sent = peers.receive(secretary, "Guy says: stretched this morning")
    answer_all()
    [call] = session
    assert call["allowed_tools"] == reply.ALLOWED_TOOLS and call["tools"] == reply.TOOLS
    assert "he talks through an agent" in call["system_prompt"] and "- Distances are in kilometres.]\nGuy says" in call["prompt"]
    monkeypatch.setenv("GOLAIET_MESSAGE_ID", str(sent["message_id"]))
    assert tools.get_tracker("stretch")["title"] == "Stretching"
    with pytest.raises(CommandError, match="already speaks for Guy"):
        add("second", speaks_for_guy=True)


@pytest.mark.django_db
def test_alerts_and_failure_notices_reach_guys_agent_and_a_copy_tells_nobody(tracker, monkeypatch):
    secretary, robot = peer("secretary", speaks_for_guy=True), peer("robot")
    monkeypatch.setattr(telegram, "send", lambda text, **kw: None)
    alert = Alert.objects.create(tracker=tracker, text="VRAM: quiet → watch.")
    assert alerts._send(Alert.objects.all()) == 1 and alerts._send(Alert.objects.all()) == 0
    alert.refresh_from_db()
    assert alert.delivered_at and alert.delivery_error == ""
    execute_job(Job.objects.create(name="broken", kind="collect", target="no.such.flow"))
    told = [message["text"] for message in peers.collect(secretary)["messages"]]
    assert told[0] == "🔔 VRAM: quiet → watch." and told[1].startswith("⚠️ broken failed")
    assert peers.collect(robot)["messages"] == []
    standing.mark_as_copy("elsewhere", "2031-03-01")
    assert peers.tell_guys_agent("Hello") is None


@pytest.mark.django_db
def test_the_friday_brief_goes_to_guys_agent_and_one_that_was_not_collected_is_not_judged(monkeypatch):
    secretary = peer("secretary", speaks_for_guy=True)
    tools.create_tracker("stretch", "Stretching", "practice", {"color": "red", "started": "2031-03-01"}, "Ten minutes count.")
    monkeypatch.setattr(telegram, "send", lambda text, **kw: pytest.fail("Guy talks through his agent"))
    prompts = []
    monkeypatch.setattr(brief.ClaudeRunner, "run", lambda self, prompt, **kw: prompts.append(prompt) or AgentResult(
        text="1. Stretch more?\nANSWERED: no", session_id=SESSION))
    job = Job.objects.create(name="brief", kind="digest", target="agent.flows.brief.run")
    assert "left with the agent" in execute_job(job).summary
    execute_job(job)
    assert "No brief was delivered before this one" in prompts[1]
    assert [message["text"] for message in peers.collect(secretary)["messages"]] == ["1. Stretch more?"] * 2
    peers.receive(secretary, "Guy says: yes, more")
    execute_job(job)
    assert "yes, more" in prompts[2]


# ---------------- when it goes wrong ----------------

@pytest.mark.django_db
def test_a_run_that_fails_still_answers_and_is_not_started_again(session, monkeypatch):
    robot = peer()
    peers.receive(robot, "Hello")
    monkeypatch.setattr(peer_reply.ClaudeRunner, "run", lambda self, prompt, **kw: AgentResult(text="usage limit reached", is_error=True))
    answer_all()
    peers.receive(robot, "Hello again")
    Job.objects.update(target="agent.flows.no_such_flow.run")
    answer_all()
    walled, broken = (message["text"] for message in peers.collect(robot)["messages"])
    assert "usage limit reached" in walled and broken == peers.NOT_ANSWERED
    assert not peers._waiting().exists() and JobRun.objects.filter(status="failed").count() == 2


@pytest.mark.django_db
def test_a_message_a_stopped_scheduler_left_half_handled_is_answered_and_not_run_again():
    robot = peer()
    peers.receive(robot, "Half handled")
    run = JobRun.objects.create(job=Job.objects.get(), status="running")
    Message.objects.update(job_run=run)
    peers.receive(robot, "Still waits")
    peers.close_interrupted()
    run.refresh_from_db()
    assert run.status == "failed" and [found.text for found in peers._waiting()] == ["Still waits"]
    collected = peers.collect(robot)
    assert [message["text"] for message in collected["messages"]] == [peers.NOT_ANSWERED] and collected["still_being_answered"] == 1


# ---------------- the listener ----------------

@pytest.mark.django_db(transaction=True)
def test_the_desk_keeps_a_conversation_in_order_and_two_side_by_side(monkeypatch):
    robot, laptop = peer("robot"), peer("laptop")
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
        Message.objects.filter(pk=message.pk).update(job_run=JobRun.objects.create(job=job, status="done"))
    monkeypatch.setattr(peers, "answer", flow)
    for text in ("robot 1", "robot 2", "robot 3"):
        peers.receive(robot, text)
    peers.receive(laptop, "laptop 1")
    desk = peers.Desk()
    desk.look(), desk.look()
    deadline = time.monotonic() + 10
    while desk.busy and time.monotonic() < deadline:
        time.sleep(0.02)
    desk.pool.shutdown()
    assert [text for text in order if text.startswith("robot")] == ["robot 1", "robot 2", "robot 3"]
    assert len(order) == 4 and not any(overlapped) and not peers._waiting().exists()


@pytest.mark.django_db(transaction=True)
def test_a_stored_message_notifies_the_listener():
    robot = peer()
    with peers.backup.session() as listening:
        listening.execute(f"LISTEN {peers.NOTIFICATION}")
        peers.receive(robot, "Hello")
        assert [heard.channel for heard in listening.notifies(timeout=5, stop_after=1)] == [peers.NOTIFICATION]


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
    assert Message.objects.get().conversation.peer.name == "robot"
    answer_all()
    _, [nothing] = through(door, laptop, ("read_messages", {}))
    _, [collected, empty] = through(door, robot, ("read_messages", {}), ("read_messages", {}))
    assert said(nothing)["messages"] == [] == said(empty)["messages"]
    assert [message["text"] for message in said(collected)["messages"]] == ["Heard: Any news?"]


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
    Peer.objects.update(enabled=False)
    assert httpx.post(door, json=ask, headers={**accept, **bearer}).status_code == 401
