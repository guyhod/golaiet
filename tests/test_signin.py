"""Letting an agent in by a sign-in through the browser: how it finds its way, the admin's page, the code and
the token, and the limit on failed logins. What the client publishes about itself is a stand-in here."""
import base64
import hashlib
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.db.models import F
from django.test import Client
from django.utils import timezone
from starlette.testclient import TestClient

from chat import door, login, mcp_agents, pairing, signin
from chat.models import FailedLogin, MCPAgent, SignIn
from tests.test_mcp_agents import add
from tests.test_pairing import admin, refusal  # noqa: F401  (admin is a fixture)

PAGE = "/admin/chat/mcpagent/connect/"
DOOR = "https://door.example"
APPS, CODE = "https://claude.ai/oauth/apps", "https://claude.ai/oauth/code"
BACK = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
PUBLISHED = {APPS: {"client_id": APPS, "client_name": "Claude", "redirect_uris": [BACK]},
             CODE: {"client_id": CODE, "client_name": "Claude Code", "redirect_uris": ["http://localhost/callback", "http://127.0.0.1/callback"]}}


@pytest.fixture(autouse=True)
def published(settings, monkeypatch):
    settings.DOOR_URL = DOOR
    monkeypatch.setattr(signin.httpx, "get", lambda url, **options: httpx.Response(200, json=PUBLISHED[url], request=httpx.Request("GET", url)))


def address(**changed) -> str:
    fields = {"response_type": "code", "client_id": APPS, "redirect_uri": BACK, "code_challenge": CHALLENGE,
              "code_challenge_method": "S256", "state": "a state&more", "scope": "read", "resource": f"{DOOR}/mcp", **changed}
    return f"{PAGE}?{urlencode({name: value for name, value in fields.items() if value is not None})}"


def sent_back(response) -> dict:
    assert response.status_code == 302 and response["Location"].startswith(f"{BACK}?"), response
    return dict(parse_qsl(urlsplit(response["Location"]).query))


def approved(admin, **answer) -> str:  # noqa: F811
    return sent_back(admin.post(address(), {"answer": "approve", "name": "duet", **answer}))["code"]


def trade(code, **changed) -> dict:
    return signin.redeem({"code": code, "client_id": APPS, "redirect_uri": BACK, "code_verifier": VERIFIER, "resource": f"{DOOR}/mcp", **changed})


# ---------------- finding the way ----------------

@pytest.mark.django_db(transaction=True)
def test_a_caller_without_a_token_is_led_to_the_admins_page(settings):
    settings.CSRF_TRUSTED_ORIGINS = ["https://admin.example"]
    hello = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    with TestClient(door.app(), base_url="http://localhost") as client:
        turned_away = client.post("/mcp", json=hello)
        document = f"{DOOR}/.well-known/oauth-protected-resource/mcp"
        assert turned_away.status_code == 401 and f'resource_metadata="{document}"' in turned_away.headers["www-authenticate"]
        named = client.get(urlsplit(document).path).json()
        assert named["resource"] == f"{DOOR}/mcp" and named["authorization_servers"] == [DOOR] and named["scopes_supported"] == ["read"]
        told = client.get("/.well-known/oauth-authorization-server").json()
    assert told["issuer"] == DOOR and told["authorization_endpoint"] == f"https://admin.example{PAGE}" and told["token_endpoint"] == f"{DOOR}/oauth/token"
    # What Claude's client asks for before it signs in by the document it publishes.
    assert told["client_id_metadata_document_supported"] and "none" in told["token_endpoint_auth_methods_supported"]
    assert told["code_challenge_methods_supported"] == ["S256"]


def test_without_an_address_of_its_own_the_door_offers_no_sign_in(settings, admin):  # noqa: F811
    settings.DOOR_URL = ""
    with TestClient(door.app(), base_url="http://localhost") as client:
        assert "resource_metadata" not in client.post("/mcp", json={}).headers["www-authenticate"]
        assert client.get("/.well-known/oauth-authorization-server").status_code == 404
    assert admin.get(address()).status_code == 404


# ---------------- the admin's page ----------------

@pytest.mark.django_db
def test_the_page_asks_for_the_admins_login_and_for_the_right_and_reads_nothing_before(monkeypatch):
    monkeypatch.setattr(signin.httpx, "get", lambda *a, **k: pytest.fail("a stranger made the server fetch"))
    stranger = Client().get(address())
    assert stranger["Location"].startswith("/admin/login/") and "code_challenge" in stranger["Location"], "the request is there after the login"
    staff = Client()
    staff.force_login(get_user_model().objects.create_user("staff", is_staff=True))
    assert staff.get(address()).status_code == 403
    guarded = Client(enforce_csrf_checks=True)
    guarded.force_login(get_user_model().objects.create_superuser("operator"))
    assert guarded.post(address(), {"answer": "approve", "name": "duet"}).status_code == 403


def test_the_admin_sees_who_asks_and_the_agent_comes_in_with_questions_only(admin):  # noqa: F811
    shown = admin.get(address())
    assert "<strong>Claude</strong> asks to connect" in shown.content.decode() and "<strong>claude.ai</strong>" in shown.content.decode()
    assert shown["X-Frame-Options"] == "DENY" and not MCPAgent.objects.exists() and not SignIn.objects.exists()
    assert "needs a name" in admin.post(address(), {"answer": "approve", "name": ""}).content.decode()
    back = sent_back(admin.post(address(), {"answer": "approve", "name": "duet", "about": "Mine."}))
    assert back["state"] == "a state&more" and back["iss"] == DOOR and back["code"] not in str(SignIn.objects.values().get())
    tokens = trade(back["code"])
    agent = mcp_agents.agent_of(tokens["access_token"])
    assert agent.name == "duet" and agent.about == "Mine." and not agent.speaks_for_admin and tokens["expires_in"] == 3600
    assert mcp_agents.agent_of(pairing.renew(tokens["refresh_token"])["access_token"]) == agent
    assert refusal(trade, back["code"]) == "invalid_grant", "a code works once"


def test_a_refusal_and_a_wrong_request_go_back_to_the_client(admin):  # noqa: F811
    assert sent_back(admin.post(address(), {"answer": "reject"}))["error"] == "access_denied"
    for changed, error in (({"scope": "admin"}, "invalid_scope"), ({"code_challenge": None}, "invalid_request"),
                           ({"code_challenge_method": "plain"}, "invalid_request"), ({"response_type": "token"}, "unsupported_response_type"),
                           ({"resource": "https://elsewhere.example/mcp"}, "invalid_target")):
        back = sent_back(admin.post(address(**changed), {"answer": "approve", "name": "duet"}))
        assert back["error"] == error and "code" not in back and back["iss"] == DOOR
    assert not MCPAgent.objects.exists()


@pytest.mark.parametrize("changed", [
    {"client_id": "https://evil.example/oauth/apps"}, {"client_id": "http://claude.ai/oauth/apps"}, {"client_id": "https://claude.ai/oauth/../share/x"},
    {"client_id": "https://claude.ai@evil.example/oauth/apps"}, {"client_id": None},
    {"redirect_uri": "https://evil.example/api/mcp/auth_callback"}, {"redirect_uri": f"{BACK}/more"}, {"redirect_uri": None},
    {"redirect_uri": "http://localhost:3118/callback"},
    {"client_id": CODE, "redirect_uri": "http://localhost:3118@evil.example/callback"},
    {"client_id": CODE, "redirect_uri": "http://localhost:3118/elsewhere"}, {"client_id": CODE, "redirect_uri": "http://localhost:99999999/callback"}])
def test_an_unknown_client_or_return_address_is_sent_nothing(admin, changed):  # noqa: F811
    answered = admin.post(address(**changed), {"answer": "approve", "name": "duet"})
    assert answered.status_code == 400 and "Nobody was connected" in answered.content.decode() and not MCPAgent.objects.exists()


def test_what_the_client_publishes_must_be_its_own_and_readable(admin, monkeypatch):  # noqa: F811
    for answer in (httpx.Response(200, json=PUBLISHED[CODE]), httpx.Response(200, json=[]), httpx.Response(200, text="<html>"), httpx.Response(302),
                   httpx.Response(200, json={"client_id": APPS})):
        answer.request = httpx.Request("GET", APPS)
        monkeypatch.setattr(signin.httpx, "get", lambda url, answer=answer, **options: answer)
        assert admin.get(address()).status_code == 400


def test_a_program_on_the_admins_computer_picks_its_port_and_the_page_warns(admin):  # noqa: F811
    asked = address(client_id=CODE, redirect_uri="http://localhost:3118/callback")
    assert "a program on the computer you are at" in admin.get(asked).content.decode()
    assert admin.post(asked, {"answer": "approve", "name": "code"})["Location"].startswith("http://localhost:3118/callback?code=")


def test_an_agent_that_is_here_signs_in_again_and_the_one_with_full_access_is_not_offered(admin):  # noqa: F811
    held, admins = add("duet"), add("secretary", speaks_for_admin=True)
    assert "secretary" not in admin.get(address()).content.decode()
    refused = admin.post(address(), {"answer": "approve", "agent": MCPAgent.objects.get(name="secretary").pk})
    assert refused.status_code == 200 and mcp_agents.agent_of(admins), "nothing changed for it"
    code = approved(admin, agent=MCPAgent.objects.get(name="duet").pk, name="")
    assert mcp_agents.agent_of(held) is None
    assert mcp_agents.agent_of(trade(code)["access_token"]).name == "duet" and MCPAgent.objects.count() == 2


# ---------------- the code ----------------

def test_a_code_is_worth_nothing_to_another_or_later(admin):  # noqa: F811
    for changed in ({"code_verifier": "w" * 50}, {"code_verifier": ""}, {"client_id": CODE}, {"redirect_uri": "http://localhost/callback"}):
        code = approved(admin, agent="", name=f"duet{MCPAgent.objects.count()}")
        assert refusal(lambda: trade(code, **changed)) == "invalid_grant"
        assert refusal(trade, code) == "invalid_grant", "a wrong try uses it up"
    late = approved(admin, name="late")
    SignIn.objects.update(expires_at=timezone.now())
    assert refusal(trade, late) == "invalid_grant"
    gone = approved(admin, name="gone")
    mcp_agents.disconnect(MCPAgent.objects.get(name="gone"))
    assert refusal(trade, gone) == "invalid_grant" and not MCPAgent.objects.exclude(token_hash=None).exists()


@pytest.mark.django_db(transaction=True)
def test_the_doors_token_address_takes_the_code(admin):  # noqa: F811
    form = {"grant_type": "authorization_code", "code": approved(admin), "client_id": APPS, "redirect_uri": BACK, "code_verifier": VERIFIER}
    with TestClient(door.app(), base_url="http://localhost") as client:
        assert client.post("/oauth/token", data={**form, "resource": "https://elsewhere.example"}).json()["error"] == "invalid_target"
        traded = client.post("/oauth/token", data=form)
        assert traded.status_code == 200 and traded.headers["cache-control"] == "no-store"
        headers = {"Authorization": f"Bearer {traded.json()['access_token']}", "Accept": "application/json, text/event-stream"}
        assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers).status_code == 200


# ---------------- the login ----------------

@pytest.mark.django_db
def test_failed_logins_are_limited_for_each_address_and_a_good_one_clears_them(settings):
    settings.STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
    get_user_model().objects.create_superuser("operator", password="right")

    def attempt(password, caller="203.0.113.5"):
        return Client().post("/admin/login/", {"username": "operator", "password": password}, headers={"CF-Connecting-IP": caller})
    for _ in range(login.MOST_FAILED - 1):
        attempt("wrong")
    assert attempt("right").status_code == 302 and not FailedLogin.objects.exists()
    for _ in range(login.MOST_FAILED):
        assert "Too many" not in attempt("wrong").content.decode()
    assert "Too many failed tries" in attempt("right").content.decode(), "the right password too, until the wait is over"
    assert FailedLogin.objects.count() == login.MOST_FAILED
    assert attempt("right", "203.0.113.6").status_code == 302, "nobody else is locked out"
    FailedLogin.objects.update(at=F("at") - login.COUNTED_FOR - timedelta(seconds=1))
    assert attempt("right").status_code == 302
