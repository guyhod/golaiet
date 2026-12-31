import pytest
from django.test import Client

from .signed_in import signed_in


@pytest.mark.django_db
def test_health_is_stale_without_heartbeat(settings):
    settings.TELEGRAM_BOT_TOKEN = ""
    body = Client().get("/api/health").json()   # open to anyone
    assert body["status"] == "stale" and body["telegram_configured"] is False and body["trackers"] == 0


@pytest.mark.django_db
def test_tracker_endpoints(tracker):
    from agent import tools
    tools.record_observation(tracker.slug, "2026-10-08", "https://n.example/1", "HBM supply tight", None)
    assert signed_in().get("/api/trackers").json()[0]["observations"] == 1
    detail = signed_in().get(f"/api/trackers/{tracker.slug}").json()
    assert detail["brief"] == tracker.brief and detail["recent_observations"][0]["source_url"] == "https://n.example/1"


@pytest.mark.django_db
def test_assessments_have_their_own_count_and_do_not_follow_limit(tracker):
    from agent import tools
    for number in range(12):
        tools.record_assessment(tracker.slug, {"level": "watch", "score": number}, "Still tight.")
    url = f"/api/trackers/{tracker.slug}"
    assert len(signed_in().get(f"{url}?limit=100").json()["recent_assessments"]) == 10
    assert len(signed_in().get(f"{url}?assessments=3").json()["recent_assessments"]) == 3
    assert len(signed_in().get(f"{url}?limit=1&assessments=12").json()["recent_assessments"]) == 12


@pytest.mark.django_db
def test_focus_alerts_and_stream(tracker):
    from agent import tools
    client = signed_in()
    assert client.get("/api/focus").json()["tracker"] is None
    tools.set_focus(tracker.slug)
    tools.raise_alert(tracker.slug, "elevated", "Shipments halted.")
    assert client.get("/api/focus").json() == {**client.get("/api/focus").json(), "tracker": tracker.slug, "view": "feed"}
    alerts = client.get("/api/alerts").json()
    assert alerts[0]["tracker"] == tracker.slug and alerts[0]["delivered_at"] is None
    listed = client.get("/api/trackers").json()[0]
    assert listed["level"] is None and listed["level_rank"] == -1
    stream = client.get("/api/focus/stream")
    assert stream["Content-Type"] == "text/event-stream"
    first = next(iter(stream.streaming_content)).decode()
    stream.close()
    assert first.startswith("event: focus\ndata: ") and f'"tracker": "{tracker.slug}"' in first


@pytest.mark.django_db
def test_the_stamp_changes_with_what_the_screens_draw(tracker):
    from agent import tools
    from api.api import _stamp
    from core.models import Component
    seen = [_stamp()]
    assert _stamp() == seen[0]
    tools.set_focus(tracker.slug)
    assert _stamp() == seen[0]   # a focus is its own event
    for change in (lambda: tools.record_observation(tracker.slug, "2031-03-08", "https://news.example/1", "Shipments resumed."),
                   lambda: tools.raise_alert(tracker.slug, "elevated", "Shipments halted."),
                   lambda: tools.update_tracker(tracker.slug, title="Renamed"),
                   lambda: tools.add_page("market", "Market"),
                   lambda: tools.add_component("ideas", "market", "table", "Ideas", source={"values": {"columns": ["name", "value"], "rows": [["Kiln", 3.5]]}}),
                   lambda: Component.objects.all().delete()):
        change()
        assert _stamp() not in seen
        seen.append(_stamp())
    stream = signed_in().get("/api/focus/stream")
    first = next(iter(stream.streaming_content)).decode()
    stream.close()
    assert first.endswith(f"event: data\ndata: {seen[-1]}\n\n")


@pytest.mark.django_db
def test_unknown_tracker_is_404():
    assert signed_in().get("/api/trackers/nope").status_code == 404
    assert signed_in().get("/api/trackers/nope/prices").status_code == 404
