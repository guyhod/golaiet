"""Another agent's conversation through the whole running stack, run inside the end-to-end stack's
scheduler container (`python -m tests.e2e.mcp_agents_check`): a token is made, a message goes in by the
door, the scheduler hears of it at once and answers it with the (fake) CLI,
and the reply waits until the agent collects it. Then the admin's own agent asks for a reminder, which reaches Telegram, and an agent is paired, used, renewed and disconnected. MCP_AGENTS_CHECK_URL names another address."""
import json
import os
import time
from io import StringIO

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import httpx  # noqa: E402
from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402

from chat import pairing  # noqa: E402
from chat.mcp_agents import LOOK_AGAIN_SEC, disconnect  # noqa: E402
from chat.models import MCPAgent  # noqa: E402
from scheduler.jobs import SYNC_INTERVAL_SEC  # noqa: E402

ADDRESS = os.environ.get("MCP_AGENTS_CHECK_URL", "http://door:8004/mcp")


def call(token: str, tool: str, **arguments) -> dict:
    answered = httpx.post(ADDRESS, timeout=20, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"})
    answered.raise_for_status()
    result = answered.json()["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def post(path: str, **form) -> tuple[int, dict]:
    answered = httpx.post(ADDRESS.removesuffix("/mcp") + path, data=form, timeout=20)
    return answered.status_code, answered.json()


def check_the_pairing() -> None:
    assert post("/oauth/device_authorization", client_id="paired", scope="admin")[1]["error"] == "invalid_scope"
    _, asked = post("/oauth/device_authorization", client_id="paired", scope="read")
    poll = {"grant_type": pairing.DEVICE_GRANT, "client_id": "paired", "device_code": asked["device_code"]}
    assert post("/oauth/token", **poll)[1]["error"] == "authorization_pending"
    agent = pairing.approve(pairing.waiting(asked["user_code"]), None, "paired", "Paired by the end-to-end test.")
    time.sleep(asked["interval"])
    status, tokens = post("/oauth/token", **poll)
    assert status == 200, tokens
    assert call(tokens["access_token"], "read_messages")["messages"] == []
    _, renewed = post("/oauth/token", grant_type="refresh_token", refresh_token=tokens["refresh_token"])
    assert call(renewed["access_token"], "read_messages")["messages"] == []
    disconnect(agent)
    assert httpx.post(ADDRESS, json={}, headers={"Authorization": f"Bearer {renewed['access_token']}"}).status_code == 401
    print("mcp_agents: an agent was paired by a code, came in, renewed its token, and was disconnected")


def check_a_reminder() -> None:
    """Asked for through the agent that speaks for the admin; it rings in Telegram, once."""
    printed = StringIO()
    call_command("add_mcp_agent", "own", about="The admin's own agent.", speaks_for_admin=True, stdout=printed)
    call(printed.getvalue().strip(), "send_message", text="Remind Water the plants")
    began, rang = time.monotonic(), []
    while not rang and time.monotonic() - began < SYNC_INTERVAL_SEC + 30:
        time.sleep(1)
        rang = [sent["text"] for sent in httpx.get(f"{settings.TELEGRAM_API_BASE}/test/outbound").json() if "Water the plants" in sent["text"]]
    assert rang == ["⏰ Water the plants"], rang
    [answered] = call(printed.getvalue().strip(), "read_messages")["messages"]
    assert answered["text"] == "I will remind you: Water the plants."
    disconnect(MCPAgent.objects.get(name="own"))   # the scenarios after this one have no such agent
    print(f"mcp_agents: a reminder asked for through the admin's agent reached Telegram in {time.monotonic() - began:.1f} s")


def main() -> None:
    assert httpx.post(ADDRESS, json={}).status_code == 401, "the door asks for a token"
    printed = StringIO()
    call_command("add_mcp_agent", "robot", about="The end-to-end test's robot.", stdout=printed)
    token = printed.getvalue().strip()
    sent = call(token, "send_message", text="Hello")
    began = time.monotonic()
    assert sent["golaiet_is_running"] is True
    messages = []
    while not messages and time.monotonic() - began < LOOK_AGAIN_SEC / 2:
        time.sleep(0.5)
        messages = call(token, "read_messages")["messages"]
    # Well under the listener's own look: it was the message that woke it.
    assert [message["text"] for message in messages] == ["Nothing to do."], messages
    assert messages[0]["answers_message_id"] == sent["message_id"]
    assert call(token, "read_messages")["messages"] == []
    print(f"mcp_agents: a message through {ADDRESS} was answered in {time.monotonic() - began:.1f} s and collected once")
    check_a_reminder()
    check_the_pairing()


if __name__ == "__main__":
    main()
