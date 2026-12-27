"""The door other agents come in by: an MCP server over HTTP with two tools,
send_message and read_messages. The token in the Authorization header says
which agent is speaking; without one that is known, nothing is served, not
even the list of tools.

It is not the tool server (agent/management/commands/mcp_tools.py). That one
gives Golaiet's own sessions the database, over a pipe; this one gives another
agent a conversation with Golaiet and nothing else.

It runs no session and holds nothing between requests (stateless): a message
becomes a row, and the scheduler answers it (chat/mcp_agents.py)."""
import anyio.to_thread
from django.conf import settings
from django.db import close_old_connections
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from . import mcp_agents
from .models import MCPAgent

INSTRUCTIONS = """Golaiet is a tracking agent: it follows subjects, countries and stocks for its admin and records what it finds. You talk with it in messages, in a conversation of your own that it remembers. send_message wakes it, and its answer takes from a few seconds to a few minutes. read_messages hands you every message that waits for you: its answers, and what it wrote to you on its own. Nothing calls you when it writes, so look from time to time."""


class Tokens(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        agent = await anyio.to_thread.run_sync(_on_a_fresh_connection, mcp_agents.agent_of, token)
        return AccessToken(token=token, client_id=str(agent.pk), scopes=[]) if agent else None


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


def app():
    """The ASGI application, at /mcp."""
    server = MCPServer(
        "golaiet", instructions=INSTRUCTIONS, token_verifier=Tokens(),
        # The package checks tokens only when it is also told who issues them. Nobody does over the network:
        # The admin hands them out (manage.py add_mcp_agent), so the address is a name, and no sign-in is advertised.
        auth=AuthSettings(issuer_url="https://golaiet.invalid", resource_server_url=None))
    server.add_tool(send_message)
    server.add_tool(read_messages)
    hosts = [name for host in settings.ALLOWED_HOSTS for name in (host, f"{host}:*")]
    return server.streamable_http_app(stateless_http=True, json_response=True,
                                      transport_security=TransportSecuritySettings(allowed_hosts=hosts))
