"""The door other agents come in by: an MCP server over HTTP with two tools,
send_message and read_messages. The token in the Authorization header says
which agent is speaking; without one that is known, nothing is served, not
even the list of tools.

Beside /mcp it answers the two addresses an agent is paired at
(chat/pairing.py), which take no token since they are how one is got.

It is not the tool server (agent/management/commands/mcp_tools.py). That one
gives Golaiet's own sessions the database, over a pipe; this one gives another
agent a conversation with Golaiet and nothing else.

It runs no session and holds nothing between requests (stateless): a message
becomes a row, and the scheduler answers it (chat/mcp_agents.py)."""
import ipaddress
from urllib.parse import parse_qsl

import anyio.to_thread
from django.conf import settings
from django.db import close_old_connections
from django.http.request import split_domain_port, validate_host
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import mcp_agents, pairing
from .models import MCPAgent

LONGEST_FORM = 4096

INSTRUCTIONS = """Golaiet is a tracking agent: it follows subjects, countries and stocks for its admin and records what it finds. You talk with it in messages, in a conversation of your own that it remembers. send_message wakes it, and its answer takes from a few seconds to a few minutes. read_messages hands you every message that waits for you: its answers, and what it wrote to you on its own. Nothing calls you when it writes, so look from time to time. When you speak for the admin, ask it in the same way for what he wants done: to show him something on his dashboard (the screen changes by itself; say what he asked about, as exactly as he did), to track something new or change how it is tracked, to open a page on the dashboard and put on it, change or remove a component (a chart, a number, a list), and to set, change or delete a reminder."""


class Tokens(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        agent = await anyio.to_thread.run_sync(_on_a_fresh_connection, mcp_agents.agent_of, token)
        return AccessToken(token=token, client_id=str(agent.pk), scopes=[pairing.SCOPE]) if agent else None


def _on_a_fresh_connection(function, *arguments):
    """No request of Django's opens and closes the connection here, so each call does."""
    close_old_connections()
    try:
        return function(*arguments)
    finally:
        close_old_connections()


def _speaking() -> MCPAgent:
    return MCPAgent.objects.get(pk=int(get_access_token().client_id), enabled=True)


def send_message(text: str) -> dict:
    """Send Golaiet one message. It starts working on it at once; this call does not wait for the answer.
    Collect the answer with read_messages. Write the message so that it stands on its own: what you ask or
    report, with dates and sources. When you pass on what a person said, say who said it and when. Returns message_id, which the answer will name, and golaiet_is_running:
    false means that the message is kept and will be answered when Golaiet is up again."""
    try:
        return _on_a_fresh_connection(lambda: mcp_agents.receive(_speaking(), text))
    except ValueError as refusal:
        raise ToolError(str(refusal)) from refusal


def read_messages(again: int = 0) -> dict:
    """Collect every message from Golaiet that waits for you, oldest first. Each is handed over once.
    answers_message_id is the message of yours that it answers, and is empty when Golaiet wrote on its own. still_being_answered is how many of your
    messages have no answer yet: when it is not 0, come back in half a minute or so.
    again: also return the last so many that you already collected, for when an earlier result was lost."""
    return _on_a_fresh_connection(lambda: mcp_agents.collect(_speaking(), again))


async def _form(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
        raise pairing.Refused("invalid_request", "send the fields as application/x-www-form-urlencoded")
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > LONGEST_FORM:
            raise pairing.Refused("invalid_request", "the request is too long", status=413)
    return dict(parse_qsl(body.decode("utf-8", "replace")))


def _answers_a_form(answer):
    """An address of the pairing: a form in, JSON out, and no copy of it kept on the way."""
    async def endpoint(request: Request) -> JSONResponse:
        kept_nowhere = {"Cache-Control": "no-store", "Pragma": "no-cache"}
        try:
            if not validate_host(split_domain_port(request.headers.get("host", ""))[0], settings.ALLOWED_HOSTS):
                raise pairing.Refused("invalid_request", "unknown host", status=421)
            form = await _form(request)
            return JSONResponse(await anyio.to_thread.run_sync(_on_a_fresh_connection, answer, form, _address(request)),
                                headers=kept_nowhere)
        except pairing.Refused as refusal:
            if refusal.status == 429:
                kept_nowhere["Retry-After"] = str(int(pairing.CODE_LASTS.total_seconds()))
            return JSONResponse({"error": refusal.error, "error_description": refusal.description},
                                status_code=refusal.status, headers=kept_nowhere)
    return endpoint


def _address(request: Request) -> str:
    # Cloudflare writes this header itself, over whatever the caller sent; the port is open to this machine alone.
    said = request.headers.get("cf-connecting-ip", "")
    try:
        return str(ipaddress.ip_address(said))
    except ValueError:
        return request.client.host


def device_authorization(form: dict, address: str) -> dict:
    return pairing.start(form.get("client_id", ""), form.get("scope", ""), address)


def token(form: dict, address: str) -> dict:
    grant = form.get("grant_type")
    if grant == pairing.DEVICE_GRANT:
        return pairing.redeem(form.get("client_id", ""), form.get("device_code", ""))
    if grant == "refresh_token":
        return pairing.renew(form.get("refresh_token", ""), form.get("scope", ""))
    raise pairing.Refused("unsupported_grant_type" if grant else "invalid_request", f"grant_type is {pairing.DEVICE_GRANT} or refresh_token")


def app():
    """The ASGI application, at /mcp."""
    server = MCPServer(
        "golaiet", instructions=INSTRUCTIONS, token_verifier=Tokens(),
        # The package checks tokens only when it is also told who issues them. Nobody does over the network:
        # The admin hands them out (manage.py add_mcp_agent) or approves a pairing, so the address is a name,
        # and no sign-in through a browser is advertised.
        auth=AuthSettings(issuer_url="https://golaiet.invalid", resource_server_url=None, required_scopes=[pairing.SCOPE]))
    server.add_tool(send_message)
    server.add_tool(read_messages)
    server.custom_route("/oauth/device_authorization", methods=["POST"])(_answers_a_form(device_authorization))
    server.custom_route("/oauth/token", methods=["POST"])(_answers_a_form(token))
    hosts = [name for host in settings.ALLOWED_HOSTS for name in (host, f"{host}:*")]
    return server.streamable_http_app(stateless_http=True, json_response=True,
                                      transport_security=TransportSecuritySettings(allowed_hosts=hosts))
