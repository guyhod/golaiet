"""Letting an agent in by a code: what the agent is answered at each step, the admin's page, the renewal of
its token and its end. The last test runs the example of docs/ops against a real door."""
import json
import os
import re
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.db.models import F
from django.test import Client
from django.utils import timezone

from chat import door as door_module
from chat import mcp_agents, pairing
from chat.admin import MCPAgentForm
from chat.models import Conversation, MCPAgent, Pairing
from scheduler.models import Job
from tests.test_mcp_agents import add, door  # noqa: F401  (door is a fixture)

PAGE = "/admin/chat/mcpagent/pair/"
EXAMPLE = Path(__file__).resolve().parent.parent / "docs/ops/pair_agent.py"


@pytest.fixture
def admin(db, settings):
    settings.STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
    client = Client()
    client.force_login(get_user_model().objects.create_superuser("operator"))
    return client


def ask(name="anna", address="203.0.113.5") -> dict:
    return pairing.start(name, "read", address)


def refusal(function, *arguments) -> str:
    with pytest.raises(pairing.Refused) as refused:
        function(*arguments)
    return refused.value.error


def poll(asked, name="anna"):
    Pairing.objects.update(polled_at=None)   # as after the wait
    return pairing.redeem(name, asked["device_code"])


def paired(name="anna") -> dict:
    asked = ask(name)
    assert pairing.approve(pairing.waiting(asked["user_code"]), None, name, "")
    return poll(asked, name)


def an_hour_passes():
    MCPAgent.objects.update(token_expires_at=F("token_expires_at") - timedelta(hours=1), last_seen_at=F("last_seen_at") - timedelta(hours=1))


# ---------------- the agent's side ----------------

@pytest.mark.django_db
def test_an_agent_is_let_in_once_the_admin_approves_and_its_code_works_once():
    asked = ask()
    assert re.fullmatch(r"[B-Z]{4}-[B-Z]{4}", asked["user_code"]) and asked["verification_uri"].endswith(PAGE)
    assert asked["device_code"] not in str(Pairing.objects.values().get())
    assert refusal(poll, asked) == "authorization_pending"
    pairing.approve(pairing.waiting(asked["user_code"].lower().replace("-", " ")), None, "anna", "Mine.")
    assert refusal(poll, asked, "somebody-else") == "invalid_grant"
    tokens = poll(asked)
    assert tokens["token_type"] == "Bearer" and tokens["scope"] == "read" and tokens["expires_in"] == 3600
    agent = mcp_agents.agent_of(tokens["access_token"])
    assert agent.name == "anna" and agent.about == "Mine." and not agent.speaks_for_admin
    assert Job.objects.filter(name="mcp_agent_reply").exists()
    kept = str(MCPAgent.objects.values().get())
    assert tokens["access_token"] not in kept and tokens["refresh_token"] not in kept
    assert refusal(poll, asked) == "invalid_grant"


@pytest.mark.django_db
def test_an_agent_is_told_when_it_was_refused_when_the_code_ran_out_and_when_it_asks_too_often():
    asked = ask()
    assert refusal(poll, asked) == "authorization_pending"
    assert refusal(pairing.redeem, "anna", asked["device_code"]) == "slow_down"
    assert Pairing.objects.get().interval_sec == 10, "each time it is early the wait grows, and stays grown"
    pairing.reject(pairing.waiting(asked["user_code"]))
    assert refusal(poll, asked) == "access_denied" and pairing.waiting(asked["user_code"]) is None
    late = ask()
    open_page = pairing.waiting(late["user_code"])
    Pairing.objects.update(expires_at=timezone.now())
    assert refusal(poll, late) == "expired_token"
    assert pairing.waiting(late["user_code"]) is None and pairing.approve(open_page, None, "anna", "") is None
    assert not MCPAgent.objects.exists()


@pytest.mark.django_db
def test_requests_are_limited_and_only_the_read_scope_is_given():
    assert refusal(pairing.start, "anna", "read admin", "203.0.113.5") == "invalid_scope"
    assert refusal(pairing.start, "no spaces", "", "203.0.113.5") == "invalid_request"
    for _ in range(pairing.MOST_FROM_ONE):
        ask()
    assert refusal(ask) == "temporarily_unavailable"
    ask(address="203.0.113.6")
    for number in range(pairing.MOST_FROM_ONE):
        ask(address=f"2001:db8:1:2::{number}")
    assert refusal(ask, "anna", "2001:db8:1:2:ffff::1") == "temporarily_unavailable", "one network is one caller"
    Pairing.objects.update(created_at=F("created_at") - pairing.CODE_LASTS)
    ask()


@pytest.mark.django_db
def test_each_paired_agent_has_a_token_and_a_conversation_of_its_own():
    anna, laptop, fixed = paired("anna"), paired("laptop"), add("robot")
    known = [mcp_agents.agent_of(token) for token in (anna["access_token"], laptop["access_token"], fixed)]
    assert [agent.name for agent in known] == ["anna", "laptop", "robot"]
    assert len({mcp_agents.conversation_with(agent).pk for agent in known}) == 3


# ---------------- renewal and the end ----------------

@pytest.mark.django_db
def test_a_token_runs_out_and_is_renewed_and_the_one_before_it_stops():
    first = paired()
    an_hour_passes()
    assert mcp_agents.agent_of(first["access_token"]) is None
    assert refusal(pairing.renew, first["refresh_token"], "admin") == "invalid_scope"
    second = pairing.renew(first["refresh_token"])
    assert mcp_agents.agent_of(second["access_token"]).name == "anna"
    MCPAgent.objects.update(refresh_expires_at=timezone.now())
    assert refusal(pairing.renew, second["refresh_token"]) == "invalid_grant"


@pytest.mark.django_db
def test_a_renewal_whose_answer_was_lost_can_be_asked_again_and_a_copied_refresh_token_ends_the_connection():
    first = paired()
    mcp_agents.agent_of(first["access_token"])
    an_hour_passes()
    pairing.renew(first["refresh_token"])   # and the answer never arrived
    second = pairing.renew(first["refresh_token"])
    assert mcp_agents.agent_of(second["access_token"])
    assert refusal(pairing.renew, first["refresh_token"]) == "invalid_grant"
    assert mcp_agents.agent_of(second["access_token"]) is None
    assert refusal(pairing.renew, second["refresh_token"]) == "invalid_grant"


@pytest.mark.django_db
def test_a_refresh_token_older_than_the_last_one_ends_the_connection_too():
    first = paired()
    thiefs = pairing.renew(pairing.renew(first["refresh_token"])["refresh_token"])
    assert refusal(pairing.renew, first["refresh_token"]) == "invalid_grant"
    assert mcp_agents.agent_of(thiefs["access_token"]) is None and refusal(pairing.renew, thiefs["refresh_token"]) == "invalid_grant"
    assert refusal(pairing.renew, "") == "invalid_grant"


@pytest.mark.django_db
def test_a_token_made_by_hand_overrides_a_pairing_that_was_approved_and_not_collected():
    add("robot")
    asked = ask()
    pairing.approve(pairing.waiting(asked["user_code"]), MCPAgent.objects.get(), "", "")
    fixed = add("robot", new_token=True)
    assert refusal(poll, asked) == "invalid_grant" and mcp_agents.agent_of(fixed)


# ---------------- the admin's page ----------------

@pytest.mark.django_db
def test_the_page_asks_for_the_admins_login_and_for_the_right():
    assert Client().post(PAGE, {"code": "BBBB-BBBB"})["Location"].startswith("/admin/login/")
    staff = Client()
    staff.force_login(get_user_model().objects.create_user("staff", is_staff=True))
    assert staff.get(PAGE).status_code == 403
    guarded = Client(enforce_csrf_checks=True)
    guarded.force_login(get_user_model().objects.create_superuser("operator"))
    assert guarded.post(PAGE, {"code": "BBBB-BBBB", "answer": "approve"}).status_code == 403


def test_the_admin_types_the_code_sees_who_asks_and_answers(admin):
    asked = ask()
    assert "Connect an agent" in admin.get("/admin/chat/mcpagent/").content.decode()
    assert "Type the code" in admin.get(PAGE).content.decode()
    assert "No request waits under this code" in admin.post(PAGE, {"code": "BBBB-BBBB"}).content.decode()
    shown = admin.post(PAGE, {"code": asked["user_code"]}).content.decode()
    assert "calls itself <strong>anna</strong>" in shown and "203.0.113.5" in shown and "changes nothing" in shown
    assert not MCPAgent.objects.exists(), "typing the code approves nothing"
    assert "needs a name" in admin.post(PAGE, {"code": asked["user_code"], "answer": "approve", "name": ""}).content.decode()
    assert admin.post(PAGE, {"code": asked["user_code"], "answer": "approve", "name": "anna"}).status_code == 302
    assert "paired; ends if unused" not in admin.get("/admin/chat/mcpagent/").content.decode()
    tokens = poll(asked)
    listed = admin.get("/admin/chat/mcpagent/").content.decode()
    assert "paired; ends if unused" in listed and tokens["access_token"] not in listed

    refused = ask()
    admin.post(PAGE, {"code": refused["user_code"], "answer": "reject"})
    assert refusal(poll, refused) == "access_denied"


def test_an_agent_is_disconnected_in_the_list_and_connected_again_with_its_conversation(admin):
    tokens = paired()
    agent = MCPAgent.objects.get()
    conversation = mcp_agents.conversation_with(agent)
    admin.post("/admin/chat/mcpagent/", {"action": "disconnect", "_selected_action": [agent.pk]})
    assert mcp_agents.agent_of(tokens["access_token"]) is None and refusal(pairing.renew, tokens["refresh_token"]) == "invalid_grant"
    MCPAgent.objects.update(enabled=True)
    assert mcp_agents.agent_of(tokens["access_token"]) is None, "turning it on again does not bring the tokens back"

    asked = ask()
    assert "There is an agent of that name" in admin.post(PAGE, {"code": asked["user_code"], "answer": "approve", "name": "anna"}).content.decode()
    admin.post(PAGE, {"code": asked["user_code"], "answer": "approve", "agent": agent.pk})
    again = mcp_agents.agent_of(poll(asked)["access_token"])
    assert again == agent and mcp_agents.conversation_with(again) == conversation and Conversation.objects.count() == 1


def test_editing_an_agent_leaves_alone_a_token_that_was_renewed_meanwhile(admin, monkeypatch):
    first, renewed = paired(), []
    clean = MCPAgentForm.clean
    monkeypatch.setattr(MCPAgentForm, "clean", lambda form: (renewed.append(pairing.renew(first["refresh_token"])), clean(form))[1])
    admin.post(f"/admin/chat/mcpagent/{MCPAgent.objects.get().pk}/change/", {"about": "Edited.", "enabled": "on"})
    assert mcp_agents.agent_of(renewed[0]["access_token"]).about == "Edited."


def test_the_admin_gives_one_agent_full_access_and_its_connection_goes_on(admin):
    tokens, other = paired("anna"), paired("laptop")
    anna, laptop = MCPAgent.objects.get(name="anna"), MCPAgent.objects.get(name="laptop")
    Conversation.objects.filter(pk=mcp_agents.conversation_with(anna).pk).update(session_id="of-questions-only")

    def give(*agents):
        return admin.post("/admin/chat/mcpagent/", {"action": "full_access", "_selected_action": [agent.pk for agent in agents]}, follow=True).content.decode()
    assert "Choose one agent" in give(anna, laptop) and MCPAgent.admins() is None
    assert "speaks for you from now on" in give(anna) and MCPAgent.admins() == anna
    assert mcp_agents.conversation_with(anna).session_id == ""
    assert mcp_agents.agent_of(tokens["access_token"]).speaks_for_admin and pairing.renew(tokens["refresh_token"])
    assert "anna already speaks for the admin" in give(laptop)
    assert not mcp_agents.agent_of(other["access_token"]).speaks_for_admin


def test_an_agent_with_full_access_is_paired_again_as_itself_and_not_beside_another(admin):
    add("secretary", speaks_for_admin=True)
    secretary = MCPAgent.objects.get()
    asked = ask()
    assert "with FULL access: it speaks for you" in admin.post(PAGE, {"code": asked["user_code"]}).content.decode()
    mcp_agents.disconnect(secretary)
    add("second", speaks_for_admin=True)
    answer = {"code": asked["user_code"], "answer": "approve", "agent": secretary.pk}
    assert "second already speaks for the admin" in admin.post(PAGE, answer).content.decode()
    mcp_agents.disconnect(MCPAgent.admins())
    admin.post(PAGE, answer)
    assert mcp_agents.agent_of(poll(asked)["access_token"]) == secretary == MCPAgent.admins()


# ---------------- the door ----------------

def test_the_doors_addresses_take_forms_and_keep_nothing(door):  # noqa: F811
    base = door.removesuffix("/mcp")
    asked = httpx.post(f"{base}/oauth/device_authorization", data={"client_id": "anna"}, headers={"CF-Connecting-IP": "203.0.113.9"})
    assert asked.status_code == 200 and asked.headers["cache-control"] == "no-store" and Pairing.objects.get().address == "203.0.113.9"
    pending = httpx.post(f"{base}/oauth/token", data={"grant_type": pairing.DEVICE_GRANT, "client_id": "anna", "device_code": asked.json()["device_code"]})
    assert pending.status_code == 400 and pending.json()["error"] == "authorization_pending"
    assert httpx.post(f"{base}/oauth/token", data={"grant_type": "password"}).json()["error"] == "unsupported_grant_type"
    assert httpx.post(f"{base}/oauth/token", json={"grant_type": "refresh_token"}).json()["error"] == "invalid_request"
    assert httpx.post(f"{base}/oauth/token", data={"grant_type": "x" * 5000}).status_code == 413
    assert httpx.post(f"{base}/oauth/token", data={}, headers={"Host": "elsewhere.example"}).status_code == 421
    assert httpx.get(f"{base}/oauth/device_authorization").status_code == 405
    assert httpx.get(f"{base}/admin/").status_code == 404, "the admin site is not behind the door"
    for _ in range(pairing.MOST_FROM_ONE):
        last = httpx.post(f"{base}/oauth/device_authorization", data={"client_id": "anna"}, headers={"CF-Connecting-IP": "203.0.113.9"})
    assert last.status_code == 429 and last.headers["retry-after"] == "600"


@pytest.mark.django_db(transaction=True)
def test_a_token_without_the_scope_is_refused(monkeypatch):
    from starlette.testclient import TestClient
    token, ask_tools = add("robot"), {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream", "Host": "localhost"}
    with TestClient(door_module.app()) as client:
        assert client.post("/mcp", json=ask_tools, headers=headers).status_code == 200
        monkeypatch.setattr(door_module.pairing, "SCOPE", "another")
        refused = client.post("/mcp", json=ask_tools, headers=headers)
    assert refused.status_code == 403 and "insufficient_scope" in refused.headers["www-authenticate"]


def test_the_example_pairs_comes_in_renews_by_itself_and_is_shut_out_once_disconnected(door, tmp_path):  # noqa: F811
    command = [sys.executable, str(EXAMPLE), door.removesuffix("/mcp"), "anna"]
    environment = dict(os.environ, GOLAIET_TOKENS=str(tmp_path))
    first = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        code = first.stdout.readline().split()[-1]
        pairing.approve(pairing.waiting(code), None, "anna", "")
        said, _ = first.communicate(timeout=30)
    finally:
        first.kill()
    assert "Connected to golaiet" in said and "Tools: read_messages, send_message" in said, said
    [kept] = tmp_path.glob("*.json")
    assert kept.stat().st_mode & 0o777 == 0o600
    tokens = json.loads(kept.read_text())
    assert tokens["access_token"] not in said

    an_hour_passes()
    kept.write_text(json.dumps({**tokens, "renew_at": time.time() - 1}))
    again = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=30)
    assert "Connected to golaiet" in again.stdout and json.loads(kept.read_text())["access_token"] != tokens["access_token"]

    mcp_agents.disconnect(MCPAgent.objects.get())
    shut = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=30)
    assert shut.returncode and "initialize was refused (401)" in shut.stderr
