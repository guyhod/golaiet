"""API for the dashboard and for checking the system is alive. It reads, and changes one thing: a task that is
ticked on the screen. The agent never uses this; it has its tools. Everything but /health takes a signed-in user (access.py). Focus has a stream as well as a GET:
the dashboard holds the stream open and re-renders on each event."""
import json
import time
from datetime import timedelta

from django.db import close_old_connections
from django.db.models import Count, Max
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError

from chat import telegram
from core import kinds, life, pages
from core.components import tasks
from core.models import Alert, Assessment, Component, DashboardVersion, Focus, Observation, Tracker
from scheduler.models import JobRun

from . import access

api = NinjaAPI(title="Golaiet", version="0.1", auth=access.signed_in)

# Two heartbeat intervals without a run: stale.
STALE_AFTER = timedelta(minutes=65)
# The stream re-reads the focus row and the stamp of the data this often; when neither changed it sends a
# keep-alive comment instead of an event, so a proxy never closes an idle stream.
FOCUS_POLL_SEC = 1
FOCUS_KEEPALIVE_SEC = 15
# How often an open stream looks again whether its user is still signed in and may read.
ACCESS_CHECK_SEC = 15


@api.get("/health", auth=None)
def health(request):
    """Open to anyone, for the smoke test and a watcher: whether the system is alive, and nothing that is tracked."""
    latest_heartbeat = JobRun.objects.filter(job__name="heartbeat", status=JobRun.Status.DONE).order_by("-started_at").first()
    heartbeat_at = latest_heartbeat.started_at if latest_heartbeat else None
    return {
        "status": "ok" if heartbeat_at and heartbeat_at > timezone.now() - STALE_AFTER else "stale",
        "last_heartbeat": heartbeat_at,
        "telegram_configured": telegram.configured(),
        "trackers": Tracker.objects.filter(status=Tracker.Status.ACTIVE).count(),
    }


def _assessment(assessment: Assessment) -> dict:
    return {"id": assessment.pk, "at": assessment.at, "state": assessment.state, "reason": assessment.reason,
            "evidence_ids": [observation.pk for observation in assessment.evidence.all()]}


def _observations(tracker: Tracker):
    """A tracker's observations as a screen shows them: a journal's without what was taken back or replaced."""
    return tracker.observations.counted() if tracker.kind == "journal" else tracker.observations.all()


def _tracker(tracker: Tracker) -> dict:
    observations = _observations(tracker)
    latest = observations.order_by("-observed_at").first()
    judged = tracker.assessments.order_by("-at").first()
    levels = kinds.get(tracker.kind).LEVELS
    level = judged.level if judged else None
    return {"slug": tracker.slug, "title": tracker.title, "kind": tracker.kind, "status": tracker.status,
            "view": tracker.view, "subject": tracker.subject, "observations": observations.count(),
            "latest_observation_at": latest.observed_at if latest else None,
            "level": level, "level_rank": levels.index(level) if level in levels else -1,
            "latest_assessment": _assessment(judged) if judged else None}


def _observation(observation: Observation) -> dict:
    return {"id": observation.pk, "observed_at": observation.observed_at, "source_url": observation.source_url,
            "summary": observation.summary, "payload": observation.payload}


def _alert(alert: Alert) -> dict:
    return {"id": alert.pk, "tracker": alert.tracker.slug if alert.tracker else None, "level": alert.level, "text": alert.text,
            "created_at": alert.created_at, "delivered_at": alert.delivered_at}


def _focus() -> dict:
    focus = Focus.current()
    return {**pages.focused(focus), "set_at": focus.set_at.isoformat()}


@api.get("/trackers")
def trackers(request):
    return [_tracker(tracker) for tracker in Tracker.objects.all()]


@api.get("/trackers/{slug}")
def tracker_detail(request, slug: str, limit: int = 50, sourced: bool = False, assessments: int = 10,
                   including: int | None = None):
    """limit counts observations and `assessments` counts assessments: a
    country's assessment is its whole record, so a screen that wants many
    observations must not pull as many of those. sourced=true keeps only
    observations with a URL: a stock's news without its ticks, which the
    price view takes from /prices instead. including names one observation
    that is returned whatever its age: the one a focus points at."""
    tracker = get_object_or_404(Tracker, slug=slug)
    recent = _observations(tracker).order_by("-observed_at")
    if sourced:
        recent = recent.exclude(source_url="")
    recent = list(recent[:max(1, min(limit, 500))])
    if including and including not in [observation.pk for observation in recent]:
        recent += _observations(tracker).filter(pk=including)
    judged = tracker.assessments.prefetch_related("evidence").order_by("-at")[:max(1, min(assessments, 500))]
    return dict(_tracker(tracker), brief=tracker.brief,
                recent_assessments=[_assessment(assessment) for assessment in judged],
                recent_observations=[_observation(observation) for observation in recent])


@api.get("/trackers/{slug}/prices")
def prices(request, slug: str, days: int = 30):
    """The tracker's price ticks, oldest first, for the chart."""
    since = timezone.now() - timedelta(days=max(1, min(days, 366)))
    ticks = get_object_or_404(Tracker, slug=slug).observations.filter(observed_at__gte=since, payload__has_key="price").order_by("observed_at")
    return [{"at": tick.observed_at, "price": tick.payload["price"]} for tick in ticks]


@api.get("/pages")
def dashboard_pages(request):
    """The pages after the fixed screens, in the bar's order, each with its components and what they draw."""
    return pages.board()


class Tick(Schema):
    done: bool


@api.post("/components/{slug}/tasks/{task}")
def tick_task(request, slug: str, task: int, tick: Tick):
    """Mark a task of a task list as done, or as open again. 409 when it is no longer what the screen showed."""
    access.may_write(request)
    component = get_object_or_404(Component, slug=slug)
    try:
        return {"id": tasks.tick(component, task, tick.done).pk}
    except tasks.Changed as changed:
        raise HttpError(409, str(changed))
    except ValueError as refused:
        raise HttpError(422, str(refused))


@api.get("/life")
def life_board(request):
    """Everything the Life screen draws, built from the rows on every read."""
    return life.board(life.today())


@api.get("/alerts")
def alerts(request, limit: int = 20):
    return [_alert(alert) for alert in Alert.objects.select_related("tracker")[:max(1, min(limit, 200))]]


def _stamp() -> str:
    """What changes whenever something the screens draw was recorded or changed. Rows that are only ever added
    are told by the newest id; a tracker and a component are edited in place, and a component can be removed."""
    added = [model.objects.aggregate(newest=Max("pk"))["newest"] for model in (Observation, Assessment, Alert, DashboardVersion)]
    edited = [value for model in (Tracker, Component)
              for value in model.objects.aggregate(count=Count("pk"), last=Max("updated_at")).values()]
    return " ".join(str(value) for value in added + edited)


@api.get("/focus")
def focus(request):
    return _focus()


@api.get("/focus/stream")
def focus_stream(request):
    """Server-sent events: the current focus and the stamp of the data on connect, then one event per change
    of either. `data` says only that something was recorded: a screen then reads again what it shows. A sync
    generator under a threaded server; each tick is a few small queries."""
    def events():
        shown = stamped = None
        quiet_for = unchecked_for = 0
        while True:
            if unchecked_for >= ACCESS_CHECK_SEC:
                unchecked_for = 0
                if not access.still_signed_in(request):
                    return   # the browser connects again and is answered 401
            unchecked_for += FOCUS_POLL_SEC
            current, stamp = _focus(), _stamp()
            close_old_connections()
            events_now = ""
            if current != shown:
                shown = current
                events_now += f"event: focus\ndata: {json.dumps(current)}\n\n"
            if stamp != stamped:
                stamped = stamp
                events_now += f"event: data\ndata: {stamp}\n\n"
            if events_now:
                quiet_for = 0
                yield events_now
            else:
                quiet_for += FOCUS_POLL_SEC
                if quiet_for >= FOCUS_KEEPALIVE_SEC:
                    quiet_for = 0
                    yield ": keep-alive\n\n"
            time.sleep(FOCUS_POLL_SEC)

    response = StreamingHttpResponse(events(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
