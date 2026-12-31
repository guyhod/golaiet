"""The deployed stack answers: run after `make stack` (and in CI against the
same compose file), pointed at the dashboard's port by SMOKE_URL. Everything
goes through nginx, so a broken proxy rule fails here and nowhere else."""
import os
import re

import httpx
import pytest

pytestmark = pytest.mark.smoke

BASE = os.environ.get("SMOKE_URL", "http://127.0.0.1:8003")


@pytest.fixture(scope="module")
def http():
    # A stack behind Cloudflare Access answers its login page to anyone without its service token.
    access = {"CF-Access-Client-Id": os.environ.get("CF_ACCESS_CLIENT_ID", ""), "CF-Access-Client-Secret": os.environ.get("CF_ACCESS_CLIENT_SECRET", "")}
    with httpx.Client(base_url=BASE, timeout=10, headers=access if all(access.values()) else None) as client:
        yield client


def test_health_reports_the_fields_the_dashboard_reads(http):
    body = http.get("/api/health").raise_for_status().json()
    assert body["status"] in ("ok", "stale")
    assert isinstance(body["trackers"], int) and isinstance(body["telegram_configured"], bool)


def test_what_is_tracked_is_refused_to_a_stranger(http):
    """What a signed-in user gets through nginx, the stream included, is the end-to-end scenarios' to show."""
    for path in ("trackers", "alerts", "life", "pages", "focus", "focus/stream"):
        assert http.get(f"/api/{path}").status_code == 401, path


def test_dashboard_serves_the_built_app(http):
    html = http.get("/").raise_for_status().text
    bundle = re.search(r'<script type="module"[^>]*src="(/assets/[^"]+\.js)"', html)
    assert bundle, "index.html names no bundle: the dashboard image was built without the app"
    script = http.get(bundle.group(1)).raise_for_status()
    assert "javascript" in script.headers["content-type"]


def test_admin_and_its_static_files_are_proxied(http):
    assert http.get("/admin/").headers["location"].startswith("/admin/login/")
    assert "Log in" in http.get("/admin/login/").raise_for_status().text
    assert "text/css" in http.get("/static/admin/css/base.css").raise_for_status().headers["content-type"]
