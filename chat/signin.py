"""Letting an agent in by a sign-in through the browser: OAuth 2.1's authorization code with PKCE, as MCP's
authorization asks for it. For agents that cannot show a code or be handed a token, such as the Claude apps.

The agent finds its way from the door: a call without a token is answered 401 with the address of a document
that names the door (chat/door.py), and a second document (metadata, below) says where to sign in. That is a
page of the admin site (chat/admin.py, connect), so the login is the admin's own, there is none on the door,
and a stranger who follows the same way gets no further than it. The admin sees who asks, answers, and the
browser goes back to the agent with a code, which the agent trades for a token at the door.

Who asks is not the caller's word. client_id is the address of a document that the client itself publishes
(a Client ID Metadata Document), which says its name and where its codes may be sent. Only the addresses of
CLIENT are read, so nobody can make this server fetch an address of theirs, or have a code sent to them.

What it gives is what a pairing gives (chat/pairing.py): the same scope, the same tokens, the same renewal.
An agent that speaks for the admin is not connected this way."""
import base64
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import mcp_agents, pairing
from .models import MCPAgent, SignIn
from .pairing import Refused

# The clients known: Claude's apps and Claude Code. Another maker's is added here once its agent is wanted.
CLIENT = re.compile(r"https://claude\.ai/oauth/[a-z0-9-]+")
CODE_LASTS = timedelta(minutes=5)
FETCH_SEC = 8
LOOPBACK = ("localhost", "127.0.0.1")


def resource() -> str:
    """The door as a token's audience: the address an agent is given."""
    return f"{settings.DOOR_URL}/mcp"


def metadata() -> dict:
    """What a client reads to learn how to sign in (RFC 8414)."""
    return {
        "issuer": settings.DOOR_URL,
        "authorization_endpoint": pairing.page("connect"),
        "token_endpoint": f"{settings.DOOR_URL}/oauth/token",
        "device_authorization_endpoint": f"{settings.DOOR_URL}/oauth/device_authorization",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token", pairing.DEVICE_GRANT],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": [pairing.SCOPE],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


@dataclass
class Asked:
    """A request to sign in whose client is known and whose return address is the client's own."""
    client_id: str
    client_name: str
    redirect_uri: str
    state: str
    code_challenge: str

    @property
    def returns_to(self) -> str:
        return urlsplit(self.redirect_uri).hostname

    @property
    def on_this_computer(self) -> bool:
        return self.returns_to in LOOPBACK

    def back(self, **answer) -> str:
        """The address that takes the browser back to the client with an answer."""
        fields = {**answer, "iss": settings.DOOR_URL, **({"state": self.state} if self.state else {})}
        return f"{self.redirect_uri}{'&' if '?' in self.redirect_uri else '?'}{urlencode(fields)}"


# ---------------- the admin's side ----------------

def read(query) -> Asked:
    """The request in the page's address. ValueError when it is not known who asks or where the answer goes:
    then nothing is sent back, since the return address is what cannot be trusted."""
    client_id, redirect_uri = query.get("client_id", ""), query.get("redirect_uri", "")
    client = _client(client_id)
    if not any(_same_address(redirect_uri, registered) for registered in client["redirect_uris"]):
        raise ValueError("the address to go back to is not one that this client publishes")
    return Asked(client_id, client["client_name"], redirect_uri, query.get("state", ""), query.get("code_challenge", ""))


def check(query) -> None:
    """The rest of the request. Refused when the client asks for what there is not: that is sent back to it."""
    if query.get("response_type") != "code":
        raise Refused("unsupported_response_type", "response_type is code")
    if query.get("code_challenge_method") != "S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", query.get("code_challenge", "")):
        raise Refused("invalid_request", "a code_challenge with the method S256 is needed")
    pairing.check_scope(query.get("scope", ""))
    _check_resource(query.get("resource", ""))


def _client(client_id: str) -> dict:
    if not CLIENT.fullmatch(client_id):
        raise ValueError("this client is not one that Golaiet knows")
    try:
        published = httpx.get(client_id, timeout=FETCH_SEC, follow_redirects=False, headers={"Accept": "application/json"})
        published.raise_for_status()
        document = published.json()
    except (httpx.HTTPError, ValueError) as failure:
        raise ValueError(f"what the client publishes about itself could not be read ({type(failure).__name__}): try again") from failure
    if not isinstance(document, dict) or document.get("client_id") != client_id:
        raise ValueError("what the client publishes about itself is about another client")
    if not isinstance(document.get("client_name"), str) or not isinstance(document.get("redirect_uris"), list):
        raise ValueError("what the client publishes about itself lacks its name or its addresses")
    return document


def _same_address(given: str, registered: str) -> bool:
    """The same to the letter; for a program on the admin's own computer any port, which it picks as it starts (RFC 8252, 7.3)."""
    if given == registered:
        return True
    ours, theirs = urlsplit(registered), urlsplit(given)
    return (ours.scheme == "http" and ours.hostname in LOOPBACK and theirs.port is not None
            and given == f"http://{ours.hostname}:{theirs.port}{ours.path}")


def _check_resource(named: str) -> None:
    if named and named.rstrip("/") != resource():
        raise Refused("invalid_target", f"the only resource here is {resource()}")


def approve(asked: Asked, agent: MCPAgent | None, name: str, about: str) -> str:
    """Let it in, as an agent that is here or as a new one. The address the browser goes back to, with the code."""
    code, code_hash = mcp_agents.new_token()
    now = timezone.now()
    SignIn.objects.filter(expires_at__lt=now).delete()
    with transaction.atomic():
        SignIn.objects.create(agent=pairing.let_in(agent, name, about), code_hash=code_hash, client_id=asked.client_id,
                              redirect_uri=asked.redirect_uri, code_challenge=asked.code_challenge, expires_at=now + CODE_LASTS)
    return asked.back(code=code)


# ---------------- the agent's side ----------------

def redeem(form: dict) -> dict:
    """The tokens for a code, once."""
    _check_resource(form.get("resource", ""))
    # Refused is returned and raised outside: raised inside, it would bring back the code this look used up.
    with transaction.atomic():
        outcome = _redeem(form)
    if isinstance(outcome, Refused):
        raise outcome
    return outcome


def _redeem(form: dict) -> "dict | Refused":
    signed_in = SignIn.objects.select_for_update().filter(code_hash=mcp_agents.hash_of(form.get("code", ""))).first()
    if signed_in is None:
        return Refused("invalid_grant", "this code is unknown or was used already: sign in again")
    signed_in.delete()
    if signed_in.expires_at <= timezone.now():
        return Refused("invalid_grant", "the code ran out: sign in again")
    if form.get("client_id") != signed_in.client_id or form.get("redirect_uri") != signed_in.redirect_uri:
        return Refused("invalid_grant", "the code was given to another client or for another address")
    proof = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
    if not secrets.compare_digest(proof, signed_in.code_challenge):
        return Refused("invalid_grant", "the code_verifier does not fit the code_challenge")
    agent = MCPAgent.objects.select_for_update().get(pk=signed_in.agent_id)
    if not agent.enabled:
        return Refused("invalid_grant", "the agent was turned off")
    return pairing.hand_over(agent)
