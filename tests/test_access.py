"""Who may read the dashboard's API: the admin site's users who may view trackers, and nobody else."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client
from django.utils import timezone

from api import access, api as api_module

OPEN = {"/api/health", "/api/openapi.json", "/api/docs"}   # the last two describe the API, whose code is public


def user(name="viewer", may_view=True, **fields):
    made = get_user_model().objects.create_user(name, password="a long password", **{"is_staff": True, **fields})
    if may_view:
        made.user_permissions.add(Permission.objects.get(codename="view_tracker", content_type__app_label="core"))
    return made


def browser_of(someone) -> Client:
    client = Client()
    client.force_login(someone)
    return client


def test_a_stranger_reads_nothing_but_the_health(tracker):
    routes = [(method, f"/api{path}".replace("{slug}", tracker.slug).replace("{task}", "1"))
              for path, methods in api_module.api.get_openapi_schema(path_prefix="")["paths"].items() for method in methods]
    assert len(routes) > 8
    for method, path in routes:
        assert getattr(Client(), method)(path).status_code == (200 if path in OPEN else 401), (method, path)


def test_a_user_of_the_admin_site_who_may_view_trackers_reads(tracker):
    assert browser_of(user()).get("/api/trackers").json()[0]["slug"] == tracker.slug


def test_a_user_without_the_permission_or_outside_the_staff_is_refused_and_not_sent_to_the_login(tracker):
    for refused in (user("no-permission", may_view=False), user("not-staff", is_staff=False)):
        assert browser_of(refused).get("/api/trackers").status_code == 403


def test_the_login_of_the_admin_site_returns_to_the_dashboard(db):
    user()
    client = Client()
    answer = client.post("/admin/login/?next=/life", {"username": "viewer", "password": "a long password", "next": "/life"})
    assert answer.status_code == 302 and answer["Location"] == "/life"
    assert client.get("/api/life").status_code == 200


def test_a_login_in_use_is_renewed_once_a_day(db, monkeypatch):
    client = browser_of(user())
    assert "sessionid" in client.get("/api/trackers").cookies
    assert "sessionid" not in client.get("/api/trackers").cookies
    tomorrow = timezone.localdate() + timedelta(days=1)
    monkeypatch.setattr(access.timezone, "localdate", lambda: tomorrow)
    assert "sessionid" in client.get("/api/trackers").cookies


@pytest.mark.parametrize("ended", ["signed out", "turned off", "permission taken"])
def test_an_open_stream_ends_when_its_user_may_no_longer_read(db, monkeypatch, ended):
    monkeypatch.setattr(api_module, "FOCUS_POLL_SEC", 0.01)
    monkeypatch.setattr(api_module, "ACCESS_CHECK_SEC", 0.02)
    monkeypatch.setattr(api_module, "FOCUS_KEEPALIVE_SEC", 0.01)
    monkeypatch.setattr(api_module, "close_old_connections", lambda: None)
    viewer = user()
    client = browser_of(viewer)
    stream = iter(client.get("/api/focus/stream").streaming_content)
    assert [next(stream) for _ in range(6)][0].startswith(b"event: focus")
    if ended == "signed out":
        client.logout()
    elif ended == "turned off":
        get_user_model().objects.filter(pk=viewer.pk).update(is_active=False)
    else:
        viewer.user_permissions.clear()
    assert len([event for _, event in zip(range(50), stream)]) < 50
