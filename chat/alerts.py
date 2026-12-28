"""Alert delivery: to Telegram, and to the agent the admin talks through when there
is one. While Telegram is on, landing there is what counts as delivered: a
message left with an agent waits until it looks. A flow calls deliver(run) once its session has exited and
sends every alert that run raised; the tool server itself never talks to
Telegram, so a crashed session leaves rows in admin, not half-sent messages.
An alert that did not land keeps delivered_at empty and says why, and the
heartbeat retries it for a day: on 2026-10-24 France's first judgment hit one
transient TLS failure at sendMessage and would otherwise never have reached
Guy, since nothing looked at the row again."""
import logging
from datetime import timedelta

from django.utils import timezone

from core import versions
from core.models import Alert

from . import mcp_agents, telegram
from .models import MCPAgent

log = logging.getLogger(__name__)


RETRY_FOR = timedelta(hours=24)


def deliver(run) -> int:
    """Send this run's undelivered alerts, oldest first, with the one about what it changed on the dashboard by
    itself. Returns how many landed."""
    versions.announce(run)
    return _send(Alert.objects.filter(job_run=run))


def retry() -> int:
    """Send every alert that failed to land in the last day. Returns how many landed."""
    if not telegram.configured() and MCPAgent.admins() is None:
        return 0
    return _send(Alert.objects.filter(created_at__gte=timezone.now() - RETRY_FOR))


def _send(alerts) -> int:
    sent = 0
    for alert in alerts.filter(delivered_at__isnull=True).select_related("tracker").order_by("created_at"):
        text = f"🔔 {alert.text}"
        left = mcp_agents.update_admin_agent(text, once_since=alert.created_at)
        if telegram.send(text) is not None or (left is not None and not telegram.configured()):
            alert.delivered_at = timezone.now()
            alert.delivery_error = ""
            sent += 1
        else:
            alert.delivery_error = (
                "sendMessage failed; see the scheduler log" if telegram.configured()
                else "this database is a copy, or whether it is could not be read: a copy sends nothing" if telegram.has_credentials()
                else "telegram not configured")
            log.warning("alert %s for %s not delivered: %s", alert.pk, alert.tracker.slug if alert.tracker else "the dashboard", alert.delivery_error)
        alert.save(update_fields=["delivered_at", "delivery_error"])
    return sent
