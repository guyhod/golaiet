"""A conversation's session (agent/session.py): resumed while the code is what it was opened with, and opened
again, with the latest messages, once the prompt or a tool changed."""
import pytest

from agent import session, tools
from agent.runner import AgentResult
from chat import mcp_agents
from chat.models import Conversation, MCPAgent, Message
from scheduler.models import Job, JobRun

pytestmark = pytest.mark.django_db


class Runner:
    def __init__(self):
        self.calls = []

    def run(self, prompt, **kwargs):
        self.calls.append({"prompt": prompt, **kwargs})
        return AgentResult(text="Yes.", session_id=kwargs["resume"] or f"session-{len(self.calls)}")


@pytest.fixture
def conversation():
    return Conversation.objects.create(chat_id="6307")


def exchange(conversation, asked, answered):
    run = JobRun.objects.create(job=Job.objects.get_or_create(name="reply", defaults={"kind": "reply", "trigger": "manual", "schedule": "", "target": "x"})[0])
    said = Message.objects.create(conversation=conversation, direction="in", text=asked, job_run=run)
    Message.objects.create(conversation=conversation, direction="out", text=answered, job_run=run)
    return said


def test_a_session_is_resumed_until_the_prompt_or_a_tool_changes(conversation, monkeypatch):
    runner = Runner()

    def talk(text, system_prompt="Rules."):
        conversation.refresh_from_db()
        session.talk(runner, conversation, text, system_prompt=system_prompt)
        return runner.calls[-1]
    assert talk("One")["resume"] is None
    exchange(conversation, "Show me the news", "I have no way to show a screen.")
    assert talk("Two") == {"prompt": "Two", "system_prompt": "Rules.", "resume": "session-1"}

    changed = talk("Three", "Other rules.")
    assert changed["resume"] is None and changed["prompt"].endswith("]\nThree")
    assert "to you:\n<<<\nShow me the news\n>>>" in changed["prompt"] and "go by the tools you have now" in changed["prompt"]
    assert changed["prompt"].index("Show me the news") < changed["prompt"].index("I have no way")
    assert talk("Four", "Other rules.")["resume"] == "session-3"

    def set_focus(slug: str, screen: str):
        """Another docstring."""
    monkeypatch.setattr(tools, "ALL", tuple(set_focus if tool.__name__ == "set_focus" else tool for tool in tools.ALL))
    assert talk("Five", "Other rules.")["resume"] is None
    assert talk("Six", "Other rules.")["resume"] == "session-5"


def test_a_session_from_before_the_mark_was_kept_is_opened_again(conversation):
    conversation.session_id = "from-before"
    conversation.save()
    runner = Runner()
    session.talk(runner, conversation, "One", system_prompt="Rules.")
    assert runner.calls[0]["resume"] is None and Conversation.objects.get().session_made_with == session.made_with("Rules.")


def test_what_a_new_session_is_told_is_bounded_and_leaves_out_what_waits(conversation, monkeypatch):
    for number in range(4):
        exchange(conversation, f"Asked {number}", "x" * 50)
    now = exchange(conversation, "The one it is about", "")
    Message.objects.create(conversation=conversation, direction="in", text="Not handled yet")
    monkeypatch.setattr(session, "MOST_MESSAGES", 4)
    monkeypatch.setattr(session, "MOST_OF_ONE", 10)
    told = session.so_far(conversation, now)
    assert told.count("<<<") == 4 and "Asked 2" in told and "Asked 1" not in told and "x" * 11 not in told
    assert "The one it is about" not in told and "Not handled yet" not in told
    monkeypatch.setattr(session, "MOST_IN_ALL", 12)
    assert session.so_far(conversation, now).count("<<<") == 2


def test_an_agent_whose_standing_changed_starts_with_nothing(settings):
    agent = MCPAgent.objects.create(name="robot")
    conversation = mcp_agents.conversation_with(agent)
    exchange(conversation, "Said under other rules", "Answered under other rules")
    mcp_agents.forget_session(agent)
    conversation.refresh_from_db()
    assert session.so_far(conversation, None) == ""
    exchange(conversation, "Said since", "Answered since")
    told = session.so_far(conversation, None)
    assert "Said since" in told and "other rules" not in told
