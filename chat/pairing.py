"""Letting an agent in without carrying a token to it: the OAuth 2.0 device
authorization grant (RFC 8628). The agent asks for a code, the admin types that
code in the admin site and answers, and the agent, which asks again every few
seconds, is handed a token of its own.

The agent's side is two addresses of the door (chat/door.py). The admin's side
is a page of the admin site (chat/admin.py), so approving takes the admin's
login, and nothing of the admin site is reachable by the door's public name.

What a pairing gives is one scope, read: a new agent asks and collects answers
(agent/flows/mcp_agent_reply.py holds its session to that), and one that was
here before goes on as what it was. Full access is never asked for by an agent:
the admin gives it, in the list of agents or with add_mcp_agent.

An access token lasts an hour and is renewed with a refresh token, which is
replaced at each renewal and ends when it was not used for 30 days. A refresh
token that comes back after it was replaced is held by two, and nobody can tell
which is the agent: the connection ends. The one exception is a repeat of the
last renewal while nothing it gave was used, which is an answer lost on the way."""
import ipaddress
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.validators import slug_re
from django.db import transaction
from django.utils import timezone

from . import mcp_agents
from .models import MCPAgent, Pairing

log = logging.getLogger(__name__)

SCOPE = "read"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"

CODE_LASTS = timedelta(minutes=10)
ACCESS_LASTS = timedelta(hours=1)
REFRESH_LASTS = timedelta(days=30)
POLL_SEC = 5
# A client that waits exactly the interval can arrive a moment early.
POLL_EARLY = timedelta(seconds=0.5)
# Requests in the time one code lasts, from one address and from everywhere. The second only keeps the table
# small: it is far above the first, so that strangers do not use up what the admin's own agent needs.
MOST_FROM_ONE = 5
MOST_IN_ALL = 1000
# No vowels, so no words, and no letter that is taken for another (RFC 8628, 6.1): 25 billion codes.
LETTERS = "BCDFGHJKLMNPQRSTVWXZ"


class Refused(Exception):
    """An answer of the OAuth kind: a word the client's code reads, and a sentence for whoever reads its log."""
    def __init__(self, error: str, description: str, status: int = 400):
        super().__init__(description)
        self.error, self.description, self.status = error, description, status


def page() -> str:
    """The admin's page, at the address the admin site is reached by from outside."""
    outside = settings.CSRF_TRUSTED_ORIGINS
    return f"{outside[0] if outside else 'http://localhost:8003'}/admin/chat/mcpagent/pair/"


# ---------------- the agent's side ----------------

def start(client_id: str, scope: str, address: str) -> dict:
    if not slug_re.match(client_id) or len(client_id) > 40:
        raise Refused("invalid_request", "client_id is the name the agent goes by: letters, digits, hyphens and underscores, 40 at most")
    _check(scope)
    address = _network(address)
    now = timezone.now()
    Pairing.objects.filter(expires_at__lt=now - CODE_LASTS).delete()
    recent = Pairing.objects.filter(created_at__gt=now - CODE_LASTS)
    if recent.count() >= MOST_IN_ALL or recent.filter(address=address).count() >= MOST_FROM_ONE:
        raise Refused("temporarily_unavailable", "too many pairing requests: try again in ten minutes", status=429)
    device_code, device_hash = mcp_agents.new_token()
    code = "".join(secrets.choice(LETTERS) for _ in range(8))
    Pairing.objects.create(client_id=client_id, device_hash=device_hash, user_code=code, address=address,
                           interval_sec=POLL_SEC, expires_at=now + CODE_LASTS)
    return {"device_code": device_code, "user_code": f"{code[:4]}-{code[4:]}", "verification_uri": page(),
            "expires_in": int(CODE_LASTS.total_seconds()), "interval": POLL_SEC}


def _network(address: str) -> str:
    """The address, and of an IPv6 one its /64: whoever has one address of those has them all."""
    known = ipaddress.ip_address(address)
    return str(ipaddress.ip_network(f"{known}/64", strict=False).network_address) if known.version == 6 else str(known)


def redeem(client_id: str, device_code: str) -> dict:
    """The agent asks whether it was answered. The tokens, once; until then Refused with where it stands."""
    # Refused is returned and raised outside: raised inside, it would undo what this look wrote.
    with transaction.atomic():
        outcome = _redeem(client_id, device_code)
    if isinstance(outcome, Refused):
        raise outcome
    return outcome


def _redeem(client_id: str, device_code: str) -> "dict | Refused":
    asked = Pairing.objects.select_for_update().filter(device_hash=mcp_agents.hash_of(device_code)).first()
    now = timezone.now()
    if asked is None or asked.client_id != client_id:
        return Refused("invalid_grant", "this device_code is unknown, was used already, or is another client's")
    if asked.expires_at <= now:
        return Refused("expired_token", "the code ran out: start again")
    early = asked.polled_at and now - asked.polled_at < timedelta(seconds=asked.interval_sec) - POLL_EARLY
    asked.polled_at = now
    asked.interval_sec += 5 if early else 0
    asked.save(update_fields=["polled_at", "interval_sec"])
    if early:
        return Refused("slow_down", f"wait {asked.interval_sec} seconds between requests")
    if asked.status == Pairing.Status.PENDING:
        return Refused("authorization_pending", "the admin has not answered yet")
    if asked.status == Pairing.Status.DENIED:
        return Refused("access_denied", "the admin refused")
    agent = MCPAgent.objects.select_for_update().get(pk=asked.agent_id)
    asked.delete()
    if not agent.enabled:
        return Refused("access_denied", "the agent was turned off")
    return _hand_over(agent)


def renew(refresh_token: str, scope: str = "") -> dict:
    _check(scope)
    with transaction.atomic():
        outcome = _renew(refresh_token)
    if isinstance(outcome, Refused):
        raise outcome
    return outcome


def _renew(refresh_token: str) -> "dict | Refused":
    given, now = mcp_agents.hash_of(refresh_token), timezone.now()
    family = _family_hash(refresh_token)
    agent = MCPAgent.objects.select_for_update().filter(refresh_family=family, enabled=True, refresh_expires_at__gt=now).first()
    if agent is None:
        return Refused("invalid_grant", "this refresh_token is unknown, ran out or was revoked: pair again")
    if agent.refresh_hash != given:
        renewed_at = agent.token_expires_at - ACCESS_LASTS
        used = agent.last_seen_at and agent.last_seen_at >= renewed_at
        if agent.replaced_refresh_hash != given or used:
            log.warning("a refresh token of the agent %s came back after it was replaced: disconnected", agent.name)
            mcp_agents.disconnect(agent)
            return Refused("invalid_grant", "this refresh_token was replaced already, so the connection was ended: pair again")
        # What replaced it was never used, so the answer that carried it was lost on the way: the agent asks again.
    return _hand_over(agent, family=refresh_token.partition(".")[0], replaced=given)


def _family_hash(refresh_token: str) -> str:
    return mcp_agents.hash_of(refresh_token.partition(".")[0])


def _hand_over(agent: MCPAgent, family: str | None = None, replaced: str | None = None) -> dict:
    access, access_hash = mcp_agents.new_token()
    refresh = f"{family or secrets.token_urlsafe(16)}.{secrets.token_urlsafe(32)}"
    now = timezone.now()
    mcp_agents.set_tokens(agent, token_hash=access_hash, token_expires_at=now + ACCESS_LASTS, refresh_family=_family_hash(refresh),
                          refresh_hash=mcp_agents.hash_of(refresh), replaced_refresh_hash=replaced, refresh_expires_at=now + REFRESH_LASTS)
    return {"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_LASTS.total_seconds()),
            "refresh_token": refresh, "scope": SCOPE}


def _check(scope: str) -> None:
    if set(scope.split()) - {SCOPE}:
        raise Refused("invalid_scope", f"the only scope a pairing gives is {SCOPE}")


# ---------------- the admin's side ----------------

def waiting(user_code: str) -> Pairing | None:
    """The request behind a code, however it was typed."""
    code = "".join(letter for letter in user_code.upper() if letter.isalpha())
    return Pairing.objects.filter(user_code=code, status=Pairing.Status.PENDING, expires_at__gt=timezone.now()).first()


def approve(asked: Pairing, agent: MCPAgent | None, name: str, about: str) -> MCPAgent | None:
    """Let it in, as an agent that is here or as a new one. None when the request ran out or was answered meanwhile."""
    with transaction.atomic():
        still = Pairing.objects.select_for_update().filter(pk=asked.pk, status=Pairing.Status.PENDING, expires_at__gt=timezone.now()).first()
        if still is None:
            return None
        if agent:
            agent.enabled = True
            mcp_agents.set_tokens(agent)
        still.agent = agent or mcp_agents.add(name, about=about)
        still.status = Pairing.Status.APPROVED
        still.save(update_fields=["agent", "status"])
        return still.agent


def reject(asked: Pairing) -> None:
    Pairing.objects.filter(pk=asked.pk, status=Pairing.Status.PENDING).update(status=Pairing.Status.DENIED)
