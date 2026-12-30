"""Another agent's conversation through the whole running stack, run inside the end-to-end stack's
scheduler container (`python -m tests.e2e.mcp_agents_check`): a token is made, a message goes in by the
door, the scheduler hears of it at once and answers it with the (fake) CLI,
and the reply waits until the agent collects it. Then the admin's own agent asks for a reminder, which reaches Telegram, an agent is paired, used, renewed and disconnected, another signs in the way a browser does, and the coding agent is asked for a component type. MCP_AGENTS_CHECK_URL names another address."""
import base64
import hashlib
import json
import os
import re
import time
from io import StringIO
from urllib.parse import parse_qs, urlsplit

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import httpx  # noqa: E402
from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402

from chat import pairing, signin  # noqa: E402
from chat.mcp_agents import LOOK_AGAIN_SEC, disconnect  # noqa: E402
from chat.models import ComponentTypeRequest, MCPAgent  # noqa: E402
from core.models import Focus  # noqa: E402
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


def check_the_sign_in() -> None:
    """The way a client goes that knows the door's address alone. The admin's page itself, which reads what the
    client publishes on the internet, is in the unit tests: here its answer is given for it."""
    base = ADDRESS.removesuffix("/mcp")
    turned_away = httpx.post(ADDRESS, json={})
    document = re.search(r'resource_metadata="([^"]+)"', turned_away.headers["www-authenticate"])[1]
    named = httpx.get(document).json()
    assert named["resource"] == ADDRESS and named["authorization_servers"] == [base], named
    told = httpx.get(f"{base}/.well-known/oauth-authorization-server").json()
    assert told["issuer"] == base and told["client_id_metadata_document_supported"], told
    verifier, back = "v" * 64, "https://client.example/back"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    asked = signin.Asked("https://client.example/oauth", "Client", back, "state", challenge)
    code = parse_qs(urlsplit(signin.approve(asked, None, "signed-in", "Signed in by the end-to-end test.")).query)["code"][0]
    trade = {"grant_type": "authorization_code", "code": code, "client_id": asked.client_id, "redirect_uri": back,
             "code_verifier": verifier, "resource": ADDRESS}
    status, tokens = post("/oauth/token", **trade)
    assert status == 200, tokens
    assert call(tokens["access_token"], "read_messages")["messages"] == []
    assert post("/oauth/token", **trade)[1]["error"] == "invalid_grant"
    disconnect(MCPAgent.objects.get(name="signed-in"))
    print("mcp_agents: an agent found the sign-in from the door's address alone, traded its code for a token, and came in")


def check_the_coding_agent(token: str) -> None:
    """The admin wants what no component type draws; the request is a row, and a message waits for the coding agent."""
    coder = token_of("coder", about="The end-to-end test's coding agent.")
    MCPAgent.objects.filter(name="coder").update(writes_component_types=True)
    refused = answer_to(token, "Request calendar: What https://pages.example says.")
    assert "looks like an address" in refused, refused
    assert answer_to(token, "Request calendar: A month as a grid of days.") == "The type calendar was asked for."
    assert ComponentTypeRequest.objects.get().name == "calendar"
    [waiting] = call(coder, "read_messages")["messages"]
    assert "Name: calendar" in waiting["text"] and "A month as a grid of days." in waiting["text"], waiting
    assert answer_to(token, "Change The window stays open: The window closes.") == "The change was asked for."
    [waiting] = call(coder, "read_messages")["messages"]
    assert "The window stays open" in waiting["text"] and "The window closes." in waiting["text"], waiting
    disconnect(MCPAgent.objects.get(name="coder"))
    print("mcp_agents: a component type and a change were asked for, and each request waited for the coding agent at the door")


def token_of(name: str, **options) -> str:
    printed = StringIO()
    call_command("add_mcp_agent", name, stdout=printed, **options)
    return printed.getvalue().strip()


def answer_to(token: str, text: str) -> str:
    call(token, "send_message", text=text)
    began = time.monotonic()
    while time.monotonic() - began < 30:
        if messages := call(token, "read_messages")["messages"]:
            return messages[0]["text"]
        time.sleep(0.5)
    raise AssertionError(f"no answer to {text!r}")


def check_the_screen(token: str) -> None:
    """The admin asks his agent, the agent asks Golaiet to show it, and the dashboard's focus moves."""
    assert answer_to(token, "Show screen stocks") == "The stocks is on screen."
    assert Focus.current().view == "stocks"
    assert answer_to(token, "Show everything") == "Showing everything."
    assert Focus.current().view == "overview"
    began = time.monotonic()
    assert call(token, "show_screen", name="news")["shown"] == Focus.current().view == "news"
    assert call(token, "show_screen")["shown"] == Focus.current().view == "overview"
    print(f"mcp_agents: the agent that speaks for the admin moved the dashboard, and twice by itself in {time.monotonic() - began:.1f} s")


def check_the_admins_agent() -> None:
    """A reminder is asked for through the agent that speaks for the admin; it rings in Telegram, once."""
    token = token_of("own", about="The admin's own agent.", speaks_for_admin=True)
    call(token, "send_message", text="Remind Water the plants")
    began, rang = time.monotonic(), []
    while not rang and time.monotonic() - began < SYNC_INTERVAL_SEC + 30:
        time.sleep(1)
        rang = [sent["text"] for sent in httpx.get(f"{settings.TELEGRAM_API_BASE}/test/outbound").json() if "Water the plants" in sent["text"]]
    assert rang == ["⏰ Water the plants"], rang
    [answered] = call(token, "read_messages")["messages"]
    assert answered["text"] == "I will remind you: Water the plants."
    print(f"mcp_agents: a reminder asked for through the admin's agent reached Telegram in {time.monotonic() - began:.1f} s")
    check_the_screen(token)
    check_the_coding_agent(token)
    disconnect(MCPAgent.objects.get(name="own"))   # the scenarios after this one have no such agent


def main() -> None:
    assert httpx.post(ADDRESS, json={}).status_code == 401, "the door asks for a token"
    token = token_of("robot", about="The end-to-end test's robot.")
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
    check_the_admins_agent()
    check_the_pairing()
    check_the_sign_in()


if __name__ == "__main__":
    main()
