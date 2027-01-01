"""The thirty-four functions the agent may call. Registered as MCP
tools by `manage.py mcp_tools`; name, docstring and type hints become the tool
name, description and schema the model sees. Each call is one short unit of
ORM work; provenance (which run, which message) comes from the environment the
runner put in the per-run MCP config."""
from __future__ import annotations

import os
import re
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.validators import URLValidator, validate_slug
from django.utils import timezone

from chat import coding_agent, mcp_agents
from chat.models import Message, MCPAgent
from core import components, kinds, life, pages, versions
from core import query as queries
from core import source as sources
from core.kinds import practice
from core.models import Alert, Assessment, Component, DashboardVersion, Focus, Observation, Page, Tracker
from scheduler import crontab
from scheduler.models import Job, JobRun


PAGE_TITLE_LENGTH, COMPONENT_TITLE_LENGTH = 60, 120
# How much of a component's written values a listing repeats, and how many rows run_query hands back: a tool
# result has a ceiling (25,000 tokens).
SHOWN_WRITTEN_ROWS, SHOWN_QUERY_ROWS = 10, 50
SHOWN_VERSIONS = 30


def _run_id() -> int | None:
    value = os.environ.get("GOLAIET_JOB_RUN_ID")
    return int(value) if value else None


def _message_id() -> int | None:
    value = os.environ.get("GOLAIET_MESSAGE_ID")
    return int(value) if value else None


def _other_agent() -> MCPAgent | None:
    """The MCP agent this session answers, unless it speaks for the admin. Read from the message's own row
    and not from the prompt: what a session cannot reach it cannot be talked into telling."""
    return MCPAgent.objects.filter(conversation__messages=_message_id(), speaks_for_admin=False).first() if _message_id() else None


def _on_its_own() -> bool:
    """Whether nobody asked for what this session does: a scheduled run, which answers no message."""
    return _run_id() is not None and _message_id() is None


def _change(what: str, why: str):
    """Around a change to the dashboard: its version (core/versions.py), and a reason when nobody asked for it."""
    why = " ".join(why.split())
    if _on_its_own() and not why:
        raise ValueError("why is required in a scheduled run: one sentence that tells the admin what this is good for")
    return versions.change(what, message_id=_message_id(), job_run_id=_run_id(), why=why if _on_its_own() else "")


def _hides_private() -> bool:
    return _other_agent() is not None


def _trackers():
    """The trackers this session may know of: every one; for an agent that does not speak for the admin all but
    his life trackers and journals; and for the one that writes component types none."""
    other = _other_agent()
    if other is None:
        return Tracker.objects.all()
    return Tracker.objects.none() if other.writes_component_types else Tracker.objects.exclude(kind__in=kinds.PRIVATE)


def _local(moment: datetime) -> str:
    """A stored time as the tools hand it back: in the stack's time zone. A day filed by its date is
    midnight there, which is the evening before in UTC, and a model reads the day off the string."""
    return timezone.localtime(moment).isoformat()


def _tracker_dict(tracker: Tracker) -> dict:
    latest = tracker.observations.order_by("-observed_at").first()
    judged = tracker.assessments.order_by("-at").first()
    described = {
        "slug": tracker.slug, "title": tracker.title, "kind": tracker.kind, "status": tracker.status,
        "subject": tracker.subject, "cadence": cadence_of(tracker),
        "observations": tracker.observations.count(),
        "latest_observation_at": _local(latest.observed_at) if latest else None,
        "latest_assessment": _assessment_dict(judged) if judged else None,
    }
    if tracker.kind in kinds.LIFE:
        described["on_board"] = life.on_board(tracker.slug)
    return described


def _agent_subject(kind_module, subject: dict, stored: dict) -> None:
    """Refuses a subject from the agent that sets or changes a field the kind keeps for Guy.
    A subject that is not an object is left for the kind to refuse."""
    for field in getattr(kind_module, "OWNER_FIELDS", ()) if isinstance(subject, dict) else ():
        if field in subject and subject[field] != stored.get(field):
            raise ValueError(f"subject.{field} is Guy's to set, in admin: leave it out and tell him")


def _assessment_dict(assessment: Assessment) -> dict:
    return {
        "id": assessment.pk, "tracker": assessment.tracker.slug, "at": _local(assessment.at),
        "state": assessment.state, "reason": assessment.reason,
        "evidence_ids": list(assessment.evidence.values_list("pk", flat=True)),
    }


def _alert_dict(alert: Alert) -> dict:
    return {"id": alert.pk, "tracker": alert.tracker.slug, "level": alert.level, "text": alert.text,
            "created_at": _local(alert.created_at)}


def _focus_dict(focus: Focus) -> dict:
    return {**pages.focused(focus), "set_at": _local(focus.set_at)}


def _observation_dict(observation: Observation) -> dict:
    described = {
        "id": observation.pk, "tracker": observation.tracker.slug,
        "observed_at": _local(observation.observed_at), "source_url": observation.source_url,
        "summary": observation.summary, "payload": observation.payload,
    }
    if observation.tracker.kind == "practice" and "retracts" not in observation.payload:
        described["day"] = timezone.localdate(observation.observed_at).isoformat()
    return described


def _gap(observation: Observation) -> dict:
    """The event day before this practice event and the days between the two, from the rows and
    not from the clock: they hold for a report filed late, and the reply names them as given."""
    day = timezone.localdate(observation.observed_at)
    earlier = [event for event in practice.event_days(observation.tracker.observations.all()) if event < day]
    previous = max(earlier, default=None)
    return {"previous_day": previous.isoformat() if previous else None,
            "days_between": (day - previous).days if previous else None}


def _cadence_jobs(tracker: Tracker):
    """The tracker's jobs that follow the cadence: a kind's fixed schedules
    (the topic judge an hour after the Monday collect) are not among them."""
    following = [f"{spec['kind']}:{tracker.slug}" for spec in kinds.get(tracker.kind).jobs(tracker.subject)
                 if not spec.get("schedule")]
    return tracker.jobs.filter(name__in=following)


def cadence_of(tracker: Tracker) -> str | None:
    """The word for the tracker's schedule, or its crontab when no word says it."""
    job = _cadence_jobs(tracker).first() or tracker.jobs.first()
    if job is None:
        return None
    for word, schedule in kinds.CADENCES.items():
        if schedule == job.schedule:
            return word
    return job.schedule


def _parse_when(value: str, label: str) -> datetime:
    """ISO date or datetime. A bare date is midnight in Guy's time zone."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be an ISO date or datetime, got {value!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(settings.TIME_ZONE))
    return parsed


def sync_jobs(tracker: Tracker, cadence: str | None = None) -> list[dict]:
    """The tracker's jobs as its kind derives them from the subject, at the cadence:
    missing ones are created (at the cadence, or the spec's own schedule), ones the
    subject no longer calls for are deleted (a country whose desk is dropped loses
    the daily session), and the ones that follow the cadence move to it, or stay when
    none is given. The
    agent's create and update tools and the admin's tracker form all go through here."""
    current = _cadence_jobs(tracker).first()
    schedule = kinds.schedule_of(cadence) if cadence else current.schedule if current else kinds.CADENCES["weekly"]
    wanted = {f"{spec['kind']}:{tracker.slug}": spec for spec in kinds.get(tracker.kind).jobs(tracker.subject)}
    tracker.jobs.exclude(name__in=wanted).delete()
    for name, spec in wanted.items():
        Job.objects.get_or_create(name=name, defaults=dict(
            kind=spec["kind"], tracker=tracker, trigger=Job.Trigger.CRON,
            schedule=spec.get("schedule") or schedule, target=spec["target"]))
    if cadence:
        _cadence_jobs(tracker).update(schedule=schedule)
    return [{"name": job.name, "schedule": job.schedule, "first_run_at": _next_fire(job.schedule)}
            for job in tracker.jobs.order_by("name")]


def _next_fire(schedule: str) -> str:
    fire = crontab.next_fire(schedule)
    return fire.isoformat() if fire else "unknown"


def list_trackers(kind: str | None = None) -> list[dict]:
    """List the trackers, one short row each: slug, title, kind, status and the level of the latest
    judgment. kind: only that kind (topic, country_risk, stock, practice, roadmap, journal). Use get_tracker
    for one tracker's brief, state and observations."""
    # One short row: with every tracker's whole latest state the listing outgrew what the CLI
    # accepts as a tool result (25,000 tokens) once the country records were in.
    if kind:
        kinds.get(kind)
    found = _trackers().filter(kind=kind) if kind else _trackers()
    rows = []
    for tracker in found:
        judged = tracker.assessments.order_by("-at").first()
        rows.append({"slug": tracker.slug, "title": tracker.title, "kind": tracker.kind, "status": tracker.status,
                     "level": judged.level if judged else None})
    return rows


def get_tracker(slug: str, observations: int = 20) -> dict:
    """One tracker in full: its brief, its last few assessments and its most recent observations (newest first)."""
    tracker = _trackers().get(slug=slug)
    recent = tracker.observations.select_related("tracker").order_by("-observed_at")[:max(0, observations)]
    judged = tracker.assessments.select_related("tracker").order_by("-at")[:5]
    return dict(_tracker_dict(tracker), brief=tracker.brief,
                recent_assessments=[_assessment_dict(assessment) for assessment in judged],
                recent_observations=[_observation_dict(observation) for observation in recent])


def create_tracker(slug: str, title: str, kind: str, subject: dict, brief: str, cadence: str = "weekly") -> dict:
    """Start tracking something new. slug: short, lowercase, hyphens (e.g. vram-supply, isr).
    kind: topic (a web-researched subject; also any number to follow over time, such as a rate or a price), country_risk (one country's war risk and peace score),
    stock (a listed company against a buy price), practice (a habit of Guy's, counted from his reports),
    roadmap (a lane of stations on his life map) or journal (anything else that is told and not looked up, each
    entry with fields that you define: numbers, words, yes or no, dates; a list of tasks is one). subject: the kind's fields (topic: {"query": ..., "regions": [...]},
    with "reading": the number to read on every run, in words, and "unit": its unit, when a number is to be followed;
    country_risk: {"iso3": "ISR"}, with "desk": ["security", "political_stability"] for a daily news desk on those
    lenses; stock: {"ticker": "CEG", "good_below": 170}; practice: {"color": "green" for days without something he
    wants to avoid (a streak that an event breaks; a long streak is good) or "red" for something he wants to happen
    (a gap that an event closes; a long gap is what the alert is for), "started": "YYYY-MM-DD", "alert_after": days,
    red only};
    roadmap: {"short": a short name for the map}, all optional; journal: {"fields": [{"name": "hours", "type":
    "number", "label": the word on the screen in his language, "unit": "h", "min": 0, "max": 24}, {"name": "kind",
    "type": "text", "options": the words it may be, when it is one of a few}, {"name": "alone", "type": "bool"}, {"name": "day",
    "type": "date"} (YYYY-MM-DD)]},
    where only name and type are needed and "required": true is for a field no entry makes sense without).
    brief: standing instructions in full sentences (for a stock: the thesis; for a practice or a journal: what counts as an
    event or an entry and how it is dated).
    cadence: hourly, daily, weekly, or, when he names an hour or a day, a crontab in his time zone, 'minute hour
    day-of-month month day-of-week' with the days by name ('0 18 * * wed', '30 9 * * sun,tue'), once an hour at most;
    a topic is judged on Mondays whatever its cadence (stock news: daily; prices tick on their own every 15 minutes). A practice,
    a roadmap and a journal have no schedule and ignore it.
    Creates the tracker and its jobs; returns when the first run is. For a practice or a roadmap the result
    carries on_board: false means it is recorded and not drawn (the pulse row and the map are full, or a lane
    has no stations yet); say so in the reply."""
    if Tracker.objects.filter(slug=slug).exists():
        raise ValueError(f"tracker {slug!r} already exists; use update_tracker")
    kind_module = kinds.get(kind)
    _agent_subject(kind_module, subject, {})
    subject = kind_module.validate_subject(subject)
    kinds.schedule_of(cadence)
    if not brief.strip():
        raise ValueError("brief must not be empty")
    tracker = Tracker.objects.create(slug=slug, title=title, kind=kind, subject=subject, brief=brief.strip(),
                                     view=kind_module.VIEW, created_by_message_id=_message_id())
    jobs = sync_jobs(tracker, cadence)
    return dict(_tracker_dict(tracker), jobs=jobs)


def update_tracker(slug: str, brief: str | None = None, cadence: str | None = None, status: str | None = None,
                   subject: dict | None = None, title: str | None = None) -> dict:
    """Change an existing tracker: a new brief (replaces the old one in full), a new cadence
    (hourly, daily, weekly or a crontab, as in create_tracker; a practice, a roadmap and a journal have none), its status (active; paused: off the board,
    still recorded; archived), a new subject (the kind's fields in full, e.g. a stock's new good_below, a
    country's desk lenses; for a practice or a roadmap only the fields that change, null to remove one; a
    journal's whole list of fields, where one that entries already hold keeps its name, type and unit), or a
    new title (a practice is renamed when its definition changes). Omitted fields are untouched. With a new
    subject or cadence the result carries jobs: when each runs next."""
    tracker = _trackers().get(slug=slug)
    kind_module = kinds.get(tracker.kind)
    changed = []
    if title is not None:
        if not title.strip():
            raise ValueError("title must not be empty")
        tracker.title = title.strip()
        changed.append("title")
    if subject is not None:
        _agent_subject(kind_module, subject, tracker.subject)
        if tracker.kind in kinds.LIFE and isinstance(subject, dict):
            # A life subject holds presentation the agent did not write (the lane's place on the map,
            # its short name), so a partial subject changes the fields it names and keeps the rest.
            subject = {field: value for field, value in {**tracker.subject, **subject}.items() if value is not None}
        subject = kind_module.validate_subject(subject)
        if hasattr(kind_module, "check_change"):
            kind_module.check_change(tracker, subject)
        tracker.subject = subject
        changed.append("subject")
    if brief is not None:
        if not brief.strip():
            raise ValueError("brief must not be empty")
        tracker.brief = brief.strip()
        changed.append("brief")
    if status is not None:
        if status not in Tracker.Status.values:
            raise ValueError(f"status must be one of {', '.join(Tracker.Status.values)}")
        tracker.status = status
        changed.append("status")
    if cadence is not None:
        kinds.schedule_of(cadence)
        if not kind_module.jobs(kind_module.validate_subject(tracker.subject)):
            raise ValueError(f"a {tracker.kind} has no schedule: nothing runs for it, so it has no cadence to change")
        changed.append("cadence")
    tracker.save()
    jobs = {"jobs": sync_jobs(tracker, cadence)} if subject is not None or cadence is not None else {}
    return dict(_tracker_dict(tracker), changed=changed, **jobs)


def record_observation(slug: str, observed_at: str, source_url: str, summary: str, payload: dict | None = None) -> dict:
    """File one fact for a tracker. observed_at: ISO date or datetime the fact was published or happened.
    source_url: where it comes from (required for web findings; empty for what Guy reports himself).
    summary: one or two sentences in your words with the figure if there is one; on a practice, a roadmap or
    a journal, Guy's own words. payload: only the fields the tracker kind allows (roadmap: {"station": id} when the fact
    is about one station; practice: {"retracts": id} to take back a wrong observation; journal: a value for each of its
    own fields that he told, and never one he did not. A journal's entry is not edited: {"replaces": id, and only the fields that
    change, null to empty one} puts another in its place, with observed_at the time the entry is for, and {"retracts": id} takes it back).
    A source_url already filed for this tracker is not filed again, except as a topic's reading (payload
    {"figure": number, "reading": true}), which is one page read again and again. For a practice the result carries day (the
    event day), previous_day (the event day before it) and days_between."""
    tracker = _trackers().get(slug=slug)
    kind_module = kinds.get(tracker.kind)
    if hasattr(kind_module, "entry"):   # the tracker's own fields, and not the kind's
        if source_url:
            raise ValueError(f"an entry of a {tracker.kind} has no source_url: leave it empty, and keep a link in a text field")
        payload = kind_module.entry(tracker, payload or {})
    else:
        payload = kind_module.validate_payload(payload or {})
    if not summary.strip():
        raise ValueError("summary must not be empty")
    if payload.get("reading") and not tracker.subject.get("reading"):
        raise ValueError(f"{slug} keeps no reading: its subject names none")
    if source_url:
        URLValidator()(source_url)
        filed = tracker.observations.filter(source_url=source_url)
        if payload.get("reading"):
            filed = filed.filter(payload__reading=True, observed_at=_parse_when(observed_at, "observed_at"))
        existing = filed.first()
        if existing is not None:
            return dict(_observation_dict(existing), duplicate=True)
    observation = Observation.objects.create(
        tracker=tracker, observed_at=_parse_when(observed_at, "observed_at"), source_url=source_url,
        summary=summary.strip(), payload=payload, job_run_id=_run_id())
    gap = _gap(observation) if tracker.kind == "practice" and "retracts" not in payload else {}
    return dict(_observation_dict(observation), duplicate=False, **gap)


def search_observations(query: str, slug: str | None = None, since: str | None = None, limit: int = 20) -> list[dict]:
    """Find observations whose summary contains the words in query (case-insensitive), across all
    trackers or one slug, optionally only since an ISO date. Newest first."""
    found = Observation.objects.filter(tracker__in=_trackers()).select_related("tracker")
    for word in query.split():
        found = found.filter(summary__icontains=word)
    if slug:
        found = found.filter(tracker__slug=slug)
    if since:
        found = found.filter(observed_at__gte=_parse_when(since, "since"))
    return [_observation_dict(observation) for observation in found.order_by("-observed_at")[:max(1, min(limit, 100))]]


def record_assessment(slug: str, state: dict, reason: str, evidence_ids: list[int] | None = None) -> dict:
    """Record your judgment of a tracker; judgments are kept, never edited. state: the kind's fields
    (topic: {"level": quiet|watch|elevated|critical, "score": 0-100 optional}; country_risk: the record the
    research request describes; roadmap: only what changes, e.g. {"stations": [{"id": "s2", "state": "passed",
    "date": "YYYY-MM-DD"}]}. A station's state is passed (with the date it happened), current, ahead, proposed,
    decision or ref. A new station is {"id", "label", "track": the caption of its track, "after": the id it
    follows, optional}. Lane fields: check, target_by, note, burning with burning_why, focus with focus_why,
    next {"text", "hot"}; a station takes burning and focus with their reasons too; null removes a field;
    "dropped": [ids] removes stations; "tracks": [{"caption", "stations": [...]}] replaces the whole lane, to
    regroup it. level and changed are derived: leave them out. The lane is stored whole, and a change must cite
    an observation of what Guy said, filed in this same turn). reason: two to four sentences
    citing dates and figures. evidence_ids: ids of this tracker's observations you relied on.
    A change of level raises an alert to Guy by the kind's rule; you need not raise one yourself. For a
    roadmap the result carries on_board: false means the lane is recorded and not drawn (the map is full,
    or the lane is paused); say so in the reply."""
    tracker = _trackers().get(slug=slug)
    kind_module = kinds.get(tracker.kind)
    previous = tracker.assessments.order_by("-at").first()
    state = kind_module.validate_state(state, previous)
    if not reason.strip():
        raise ValueError("reason must not be empty")
    wanted = set(evidence_ids or [])
    evidence = list(tracker.observations.filter(pk__in=wanted))
    missing = wanted - {observation.pk for observation in evidence}
    if missing:
        raise ValueError(f"evidence_ids are not observations of {slug}: {', '.join(map(str, sorted(missing)))}")
    if hasattr(kind_module, "check_evidence"):
        kind_module.check_evidence(evidence, _run_id())
    assessment, alert = judge(tracker, state, reason, evidence, job_run_id=_run_id())
    recorded = dict(_assessment_dict(assessment), alert=_alert_dict(alert) if alert else None)
    if tracker.kind in kinds.LIFE:
        recorded["on_board"] = life.on_board(slug)
    return recorded


def judge(tracker: Tracker, state: dict, reason: str, evidence: list[Observation], *,
          job_run_id: int | None) -> tuple[Assessment, Alert | None]:
    """The judgment itself, for the tool above and for scripts that judge
    without a session (scheduler.scripts.prices): the assessment row, and the
    alert row when the kind's rule says the change is news. The caller has
    validated state against the kind."""
    previous = tracker.assessments.order_by("-at").first()
    assessment = Assessment.objects.create(tracker=tracker, state=state, reason=reason.strip(), job_run_id=job_run_id)
    assessment.evidence.set(evidence)
    alert_text = kinds.get(tracker.kind).alert_for(tracker, previous, assessment)
    alert = None
    if alert_text:
        alert = Alert.objects.create(tracker=tracker, assessment=assessment, level=assessment.level, text=alert_text,
                                     job_run_id=job_run_id)
    return assessment, alert


def raise_alert(slug: str, level: str, text: str) -> dict:
    """Tell Guy something about a tracker now, outside the level rule: one or two sentences with the date
    and source. level: one of the kind's levels. Not raised again while the tracker's latest alert is at the
    same level; the existing one is returned instead."""
    tracker = _trackers().get(slug=slug)
    kind_module = kinds.get(tracker.kind)
    if level not in kind_module.LEVELS:
        raise ValueError(f"level must be one of {', '.join(kind_module.LEVELS)}")
    if not text.strip():
        raise ValueError("text must not be empty")
    latest = tracker.alerts.order_by("-created_at").first()
    if latest is not None and latest.level == level:
        return dict(_alert_dict(latest), duplicate=True)
    alert = Alert.objects.create(tracker=tracker, level=level, text=text.strip(), job_run_id=_run_id())
    return dict(_alert_dict(alert), duplicate=False)


def _view_params(tracker: Tracker, params: dict) -> dict:
    """What a focus points at inside the tracker's view, checked: a name the screen does not know would show nothing."""
    kind_module = kinds.get(tracker.kind)
    unknown = set(params) - set(kind_module.VIEW_PARAMS)
    if unknown:
        raise ValueError(f"the view of a {tracker.kind} takes {', '.join(kind_module.VIEW_PARAMS) or 'no parameters'}, not {', '.join(sorted(unknown))}")
    if "lens" in params and params["lens"] not in kind_module.LENSES:
        raise ValueError(f"lens must be one of {', '.join(kind_module.LENSES)}")
    if "observation" in params and not tracker.observations.filter(pk=params["observation"]).exists():
        raise ValueError(f"{params['observation']} is not an observation of {tracker.slug}")
    return params


def set_focus(slug: str | None = None, view_params: dict | None = None, note: str = "", component: str | None = None,
              page: str | None = None, screen: str | None = None, enlarge: bool = False) -> dict:
    """Move the dashboard; every open one changes at once. Name the most exact thing the question is about, one of:
    slug: this tracker in its own view, and in view_params the thing inside it: {"observation": id} one finding of a
    topic, a stock or a country, {"lens": name} one lens of a country (security, antisemitism...), {"station": id}
    one station of a roadmap.
    component: this component of a page: the screen goes to its page, scrolls to it and marks it; enlarge true opens
    it large over the page. In view_params the thing inside it, as list_component_types says its type takes
    ({"station": id} one station of a roadmap component).
    page: this page of the dashboard, as list_pages names it.
    screen: one of the fixed screens: stocks, news, life, globe or list.
    None of them: close what is open and return to the main screen. note: one short line shown on screen with it, e.g. what the admin asked."""
    if sum(map(bool, (slug, component, page, screen))) > 1:
        raise ValueError("slug, component, page and screen are four different things to show: give one")
    if view_params and not (slug or component):
        raise ValueError("view_params point inside a tracker's view or inside a component: give its slug, or the component")
    if enlarge and not component:
        raise ValueError("enlarge opens one component large: name the component")
    if screen and screen not in Focus.SCREENS:
        raise ValueError(f"screen must be one of {', '.join(Focus.SCREENS)}; a page that was added is shown with page")
    focus = Focus.current()
    focus.tracker = _trackers().get(slug=slug) if slug else None
    focus.component = _component(component) if component else None
    focus.page = _page(page) if page else None
    if focus.tracker:
        focus.view, focus.view_params = focus.tracker.view, _view_params(focus.tracker, view_params or {})
    elif focus.component:
        inside = components.validate_focus(focus.component, view_params or {})
        focus.view, focus.view_params = Focus.PAGE, {**inside, **({"enlarge": True} if enlarge else {})}
    else:
        focus.view, focus.view_params = Focus.PAGE if focus.page else screen or Focus.OVERVIEW, {}
    focus.note = note.strip()
    focus.set_by_message_id = _message_id()
    focus.save()
    return _focus_dict(focus)


def _page(slug: str) -> Page:
    page = Page.objects.filter(slug=slug).first()
    if page is None:
        raise ValueError(f"no page is named {slug!r}; list_pages has the names")
    return page


def _component(slug: str) -> Component:
    component = Component.objects.select_related("page").filter(slug=slug).first()
    if component is None:
        raise ValueError(f"no component is named {slug!r}; list_components has the names")
    return component


def _new_slug(slug: str, model, what: str) -> str:
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug) or len(slug) > 50:
        raise ValueError("slug must be lowercase letters, digits and hyphens, 50 at most")
    if model.objects.filter(slug=slug).exists():
        raise ValueError(f"{what} {slug!r} already exists; use update_{what}")
    return slug


def _title(title: str, longest: int) -> str:
    title = title.strip()
    if not title or len(title) > longest:
        raise ValueError(f"title must have 1 to {longest} characters")
    return title


def _page_dict(page: Page) -> dict:
    return {"slug": page.slug, "title": page.title, "position": page.position,
            "components": list(page.components.values_list("slug", flat=True))}


def _component_dict(component: Component) -> dict:
    drawn = components.draw(component)
    source = sources.written(component.source)
    if len(source.get("values", {}).get("rows", ())) > SHOWN_WRITTEN_ROWS:   # a listing of every component stays short
        rows = source["values"]["rows"]
        source = {**source, "values": {**source["values"], "rows": rows[:SHOWN_WRITTEN_ROWS]}, "rows_in_all": len(rows)}
    described = {"slug": component.slug, "page": component.page.slug, "type": component.type, "title": component.title,
                 "position": component.position, "width": component.width, "height": component.height,
                 "config": component.config, "source": source, "has_data": not drawn["empty"] and not drawn["error"]}
    for name, words in (("error", drawn["error"]), ("trackers_that_are_gone", drawn["missing"])):
        if words:
            described[name] = words
    return described


def _filled(type_name: str, config: dict, source: dict | None, stored: dict | None = None) -> tuple[dict, dict]:
    """A component's config and source, checked: the source as it was given, or the one that was stored."""
    known = _trackers()
    return components.validate(type_name, config, stored or {} if source is None else sources.check(source, known), known)


def list_pages() -> list[dict]:
    """The pages the dashboard has after its fixed screens, in the bar's order, each with the names of its components."""
    return [_page_dict(page) for page in Page.objects.prefetch_related("components")]


def add_page(slug: str, title: str, position: int | None = None, why: str = "") -> dict:
    """Open a new page on the dashboard: a tab in the bar, after the fixed screens, empty until components are put
    on it. slug: short, lowercase, hyphens. title: the word on the tab, in the admin's language. position: among
    the added pages, 1 is first; left out, last. why: in a scheduled run only, and required there: one sentence for
    the admin, who did not ask, in his language."""
    pages.check_position(position)
    page = Page(slug=_new_slug(slug, Page, "page"), title=_title(title, PAGE_TITLE_LENGTH), created_by_message_id=_message_id())
    with _change(f"opened the page “{page.title}”", why):
        page.save()
        pages.place(page, position)
    return _page_dict(page)


def update_page(slug: str, title: str | None = None, position: int | None = None, why: str = "") -> dict:
    """Rename a page or move it in the bar; an omitted field is untouched. why: as in add_page."""
    page = _page(slug)
    pages.check_position(position)
    known_as = page.title
    if title is not None:
        page.title = _title(title, PAGE_TITLE_LENGTH)
    renamed = f", now “{page.title}”" if page.title != known_as else ""
    with _change(f"changed the page “{known_as}”{renamed}", why):
        page.save(update_fields=["title"])
        if position is not None:
            pages.place(page, position)
    return _page_dict(page)


def remove_page(slug: str, with_components: bool = False) -> dict:
    """Take a page off the dashboard. A page that holds components is refused: move them to another page first
    (update_component), or say with_components true when the admin wants them gone with it. Trackers and
    everything they recorded stay. A scheduled run removes no page."""
    if _on_its_own():
        raise ValueError("a scheduled run removes no page: say in your closing words that you would, and why; the admin decides")
    page = _page(slug)
    removed = _page_dict(page)
    if removed["components"] and not with_components:
        raise ValueError(f"page {slug!r} holds {len(removed['components'])} components ({', '.join(removed['components'])}): move them "
                         "with update_component, or call again with with_components true to remove them with the page")
    with _change(f"removed the page “{page.title}”", ""):
        page.delete()
    return {"removed": removed}


def list_component_types() -> dict:
    """What a component can be. For each type: what it draws, when to pick it, an example to start from (put your own
    names where it says <...>), the config it takes, the columns it reads off its
    source, and what a focus can point at inside it; then the two sources that can fill one. Read this before
    add_component or update_component."""
    return components.describe()


def describe_data(kind: str | None = None) -> dict:
    """What a query can name, before you write one: the tables (observations, assessments, alerts, trackers), their
    fields for every kind of tracker and for each kind, the filters and what a group can take. kind: that kind alone,
    which is much shorter. A query is an object:
    {"from": "observations", "trackers": {"kind": "stock"}, "where": [{"field": "price", "op": "exists"},
    {"field": "observed_at", "op": "since_days", "value": 90}], "columns": {"at": "observed_at", "name":
    "tracker.title", "value": "price"}, "group": {"by": ["tracker.slug"], "bucket": "day", "take": "last"},
    "order": ["-at"], "limit": 1000}
    from and columns are required. trackers: a list of slugs, {"kind": ...} (it grows by itself when one is added) or
    "all"; one that was archived is only in a list of slugs. columns: a name of yours for each field; in a grouped query also {"field": ..., "take": ...} for a
    column of its own take, and "bucket" is the start of the hour, day, week or month. order: columns, - for largest
    first; the limit keeps the first rows of the order, so put the newest first. A list with one row for each
    tracker and its latest numbers is from trackers: latest.price, change.price, state.level. A journal's fields are
    its own: payload.<field> on observations, and latest.<field> on trackers for a number."""
    names = (kind,) if kind else kinds.NAMES
    for name in names:
        kinds.get(name)
    return queries.describe([name for name in names if name not in kinds.PRIVATE or not _hides_private()], _trackers())


def run_query(query: dict) -> dict:
    """Run a query and see its rows, to answer a question from what is recorded or to check a query before a
    component is given it. describe_data has the grammar and the fields. The first 50 rows are shown; rows_in_all says
    how many it found, and more: true that its limit cut it."""
    known = _trackers()
    found = queries.run(queries.check(query, known), known)
    rows = [[_local(cell) if isinstance(cell, datetime) else cell for cell in row["cells"]] for row in found["rows"][:SHOWN_QUERY_ROWS]]
    return {"columns": [column["name"] for column in found["columns"]], "rows": rows, "rows_in_all": len(found["rows"]), "more": found["more"]}


def list_components(page: str | None = None) -> list[dict]:
    """The components on the dashboard's pages, or on one page, in their order, each with its config and its source.
    has_data false: nothing is recorded yet for it to draw. error: why it cannot be drawn."""
    found = Component.objects.select_related("page").order_by("page__position", "page__pk", "position", "pk")
    return [_component_dict(component) for component in (found.filter(page=_page(page)) if page else found)]


def add_component(slug: str, page: str, type: str, title: str, config: dict | None = None, source: dict | None = None,
                  width: int = 1, height: str = "auto", position: int | None = None, why: str = "") -> dict:
    """Put a component on a page. slug: its name across the whole dashboard: short, lowercase, hyphens. page: a
    page's slug (add_page opens one). type, config and source: as list_component_types describes them; source is
    {"query": a query, tried with run_query first} or {"values": {"columns": [...], "rows": [[...]]}} for what you
    write yourself. What is recorded is shown with a query and never copied into values. title: the words above it. width: columns out of four, 1 to 4; a phone gives every component the whole width. height: auto (as tall
    as what it shows), small, medium, large or full (the whole screen). position: on its page, 1 is first; left out,
    last. In the result has_data false means that nothing is recorded yet and the component fills with the
    tracker's next run; say so in the reply. why: as in add_page."""
    pages.check_position(position)
    components.validate_size(width, height)
    config, source = _filled(type, config or {}, source)
    component = Component(slug=_new_slug(slug, Component, "component"), page=_page(page), type=type, width=width, height=height,
                          title=_title(title, COMPONENT_TITLE_LENGTH), config=config, source=source,
                          created_by_message_id=_message_id(), own_initiative=_on_its_own())
    with _change(f"added “{component.title}” to the page “{component.page.title}”", why):
        component.save()
        pages.place(component, position)
    return _component_dict(component)


def update_component(slug: str, page: str | None = None, type: str | None = None, title: str | None = None,
                     config: dict | None = None, source: dict | None = None, width: int | None = None,
                     height: str | None = None, position: int | None = None, why: str = "") -> dict:
    """Change a component; the fields are add_component's, and an omitted one is untouched. page moves it to another
    page, to the end unless position is given. config holds only the keys that change, and null puts a key back to
    its default. source replaces the whole source. A new type keeps the config keys that it takes too and drops the
    rest, and keeps the source when its columns are the ones that the type reads. why: as in add_page."""
    component = _component(slug)
    known_as = component.title
    pages.check_position(position)
    components.validate_size(component.width if width is None else width, component.height if height is None else height)
    moved = page is not None and page != component.page.slug
    if moved:
        component.page = _page(page)
    if title is not None:
        component.title = _title(title, COMPONENT_TITLE_LENGTH)
    if type is not None or config is not None or source is not None:
        if config is not None and not isinstance(config, dict):
            raise ValueError("config must be an object")
        kept = {name: value for name, value in component.config.items() if name in components.get(type or component.type).CONFIG}
        stored = component.source if components.has_source(components.get(type or component.type)) else {}
        component.config, component.source = _filled(type or component.type, {**kept, **(config or {})}, source, stored)
        component.type = type or component.type
    component.width = component.width if width is None else width
    component.height = component.height if height is None else height
    if _message_id():   # the admin has a say in it now, so a scheduled run may no longer take it off
        component.own_initiative = False
    told = [f"now “{component.title}”"] if component.title != known_as else []
    told += [f"moved to the page “{component.page.title}”"] if moved else []
    with _change(", ".join([f"changed “{known_as}”", *told]), why):
        component.save()
        if moved or position is not None:
            pages.place(component, position)
    return _component_dict(component)


def remove_component(slug: str, why: str = "") -> dict:
    """Take a component off its page. Its trackers and everything they recorded stay. A scheduled run removes only
    what a scheduled run added. why: as in add_page."""
    component = _component(slug)
    if _on_its_own() and not component.own_initiative:
        raise ValueError(f"{slug!r} was not added by a scheduled run, so one does not remove it: say in your closing words that you would, "
                         "and why; the admin decides")
    removed = _component_dict(component)
    with _change(f"removed “{component.title}” from the page “{component.page.title}”", why):
        component.delete()
    return {"removed": removed}


def request_component_type(name: str, draws: str, config: dict | None = None, needs: dict | None = None,
                           takes: dict | None = None) -> dict:
    """Ask the coding agent for a component type that the dashboard lacks, when the admin wants to see something that no
    type in list_component_types can draw. The agent collects the request when it next looks, writes the type and opens a
    pull request; the type exists only after the admin has merged and deployed it, and then add_component can use it.
    The request goes to a public repository: describe the kind of thing it draws, in plain English sentences, with no
    address, no code, and nothing of what the admin tracks or said. name: one lowercase word (calendar). draws: what
    it shows and how it is read, 600 characters at most. config: the settings it takes, needs: the columns its source must
    have, takes: the columns it may have; each an object of name to sentence, in the way list_component_types shows
    them. Asking again for the same name replaces the earlier request."""
    asked = coding_agent.request(name, draws, config or {}, needs or {}, takes or {}, asked_by=_message_id(), run_id=_run_id())
    agent = asked.message.conversation.mcp_agent
    return {"id": asked.pk, "name": asked.name, "agent": agent.name, "agent_last_seen_at": _local(agent.last_seen_at) if agent.last_seen_at else None,
            "still_to_come": ["the agent collects the request", "it opens a pull request", "the admin merges and deploys it"]}


def request_change(now: str, wanted: str) -> dict:
    """Ask the coding agent for any change to Golaiet's own code, when the admin asks for it: a fix, a new ability or
    feature, how it behaves, how the dashboard looks and is used. To pass work on to the agent that writes code,
    whatever he calls that agent, is this. The agent collects the
    request when it next looks and opens a pull request; nothing changes until the admin has merged and deployed it. The
    request goes to a public repository: plain sentences, with no address, file name or code, and nothing of what the
    admin tracks or said. now: what there is today, or what goes wrong, where and after what, 600 characters at most.
    wanted: what should be there or happen instead, and how he will see that it does, 1500 at most. One change in a request. A component type that is missing is request_component_type instead."""
    if _on_its_own():
        raise ValueError("a scheduled run asks for no change to the code; the admin asks for that")
    message = coding_agent.request_change(now, wanted, run_id=_run_id())
    agent = message.conversation.mcp_agent
    return {"message_id": message.pk, "agent": agent.name, "agent_last_seen_at": _local(agent.last_seen_at) if agent.last_seen_at else None,
            "still_to_come": ["the agent collects the request", "it opens a pull request", "the admin merges and deploys it"]}


def list_dashboard_versions() -> list[dict]:
    """What was changed on the dashboard's pages and components, newest first: each version with its id, when, what
    changed, and whether you did it on your own in a scheduled run (with why) or were asked. A version holds the
    whole dashboard as it was until that change: to undo the last change restore the first one listed, and to
    have the dashboard as it was at some time restore the earliest version after that time."""
    return [{"id": version.pk, "at": _local(version.at), "changes": version.changes, "own_initiative": version.own_initiative,
             **({"why": version.reasons} if version.reasons else {}),
             "pages_before": [page["title"] for page in version.before]}
            for version in DashboardVersion.objects.all()[:SHOWN_VERSIONS]]


def restore_dashboard(version: int) -> dict:
    """Put every page and component back as it was before one change; version is its id in
    list_dashboard_versions. Every later change goes with it, so when there are some, say which. Going back is a
    version too and can be undone the same way. Trackers and what they recorded are not touched. Only when the
    admin asks."""
    if _on_its_own():
        raise ValueError("a scheduled run does not take the dashboard back; the admin asks for that")
    wanted = DashboardVersion.objects.filter(pk=version).first()
    if wanted is None:
        raise ValueError(f"there is no version {version}; list_dashboard_versions has the ones that are kept")
    undone = [each for later in DashboardVersion.objects.filter(pk__gte=wanted.pk).order_by("pk") for each in later.changes]
    with _change(f"took the dashboard back to before change {wanted.pk} ({'; '.join(wanted.changes)})", ""):
        versions.restore(wanted)
    return {"restored": wanted.pk, "undone": undone, "pages": list_pages()}


def add_note(slug: str, text: str) -> dict:
    """Append one line, dated the day his message was sent, to the lane's own file in Guy's vault. Only when he
    asks for a note: what a tracker records is not copied there. slug: a roadmap whose subject names its file
    (Guy sets it; you cannot). text: the note, his words."""
    tracker = _trackers().get(slug=slug)
    if not text.strip():
        raise ValueError("text must not be empty")
    if not settings.VAULT_DIR:
        raise ValueError("notes to the vault are switched off, and this note was not written")
    if not tracker.subject.get("file"):
        raise ValueError(f"{slug} names no vault file (subject.file); ask Guy which file its notes go to")
    vault = Path(settings.VAULT_DIR).resolve()
    target = (vault / tracker.subject["file"]).resolve()
    if not target.is_relative_to(vault) or not target.is_file() or target.suffix != ".md":
        raise ValueError(f"{tracker.subject['file']} is not an existing .md file inside the vault")
    before = target.read_bytes()
    # Dated like everything else Guy reports: by when he sent the message, not by when it was handled.
    message = Message.objects.filter(pk=_message_id()).first()
    day = message.sent_at.astimezone(ZoneInfo(settings.TIME_ZONE)).date() if message else life.today()
    line = f"- {day.isoformat()}: {' '.join(text.split())}\n"
    written = (("" if not before or before.endswith(b"\n") else "\n") + line).encode("utf-8")
    with target.open("ab") as handle:
        handle.write(written)
    # A file layer between a container and the Mac once handed back an empty file for a full one,
    # so the write is believed only when the file grew by exactly what was written.
    grown = target.stat().st_size - len(before)
    if grown != len(written):
        raise ValueError(f"the note may not have landed: {tracker.subject['file']} grew by {grown} bytes, "
                         f"{len(written)} were written; tell Guy")
    return {"file": tracker.subject["file"], "line": line.strip()}


def message_agent(name: str, text: str) -> dict:
    """Leave a message with another agent that Golaiet knows, when the admin asks for it. The agent collects it the next
    time it looks; nothing wakes it. name: the agent's name (a name that is not known is refused, with the ones that
    are). text: complete in itself, since the agent sees nothing else of this conversation."""
    if not text.strip():
        raise ValueError("text must not be empty")
    # The coding agent hears from Golaiet through its two requests alone, which check what is said (chat/coding_agent.py).
    known = MCPAgent.objects.filter(enabled=True, writes_component_types=False).exclude(
        conversation__in=Message.objects.filter(pk=_message_id()).values("conversation"))
    agent = known.filter(name=name).first()
    if agent is None:
        coder = coding_agent.the_agent()
        raise ValueError(f"no message was left for {name!r}; the agents that take one: {', '.join(known.values_list('name', flat=True)) or 'none'}"
                         + (f". {coder.name} is connected too and writes code: ask it with request_change, or with request_component_type for a "
                            "component type that is missing" if coder else ""))
    written = mcp_agents.write(agent, text.strip(), _run_id())
    return {"agent": agent.name, "message_id": written.pk, "last_seen_at": _local(agent.last_seen_at) if agent.last_seen_at else None}


def _timed(kind: str, slug: str) -> Job:
    """The reminder or the scheduled task of that name."""
    found = Job.objects.filter(kind=kind, name=f"{kind}:{slug}").first()
    if found is None:
        raise ValueError(f"no {kind} is named {slug!r}; list_{kind}s has the names")
    return found


def _time_of(at: str | None, repeat: str | None) -> dict:
    """The trigger and the schedule of a reminder's or a scheduled task's time."""
    if bool(at) == bool(repeat):
        raise ValueError("give at for one time, or repeat for a repeating one, and not both")
    if repeat:
        return {"trigger": Job.Trigger.CRON, "schedule": crontab.check(repeat)}
    due = _parse_when(at, "at")
    if "T" not in at.upper() and " " not in at.strip():
        raise ValueError(f"at needs an hour as well as a day, got {at!r}")
    if due <= timezone.now():
        raise ValueError(f"{_local(due)} has passed: it is {_local(timezone.now())} now")
    return {"trigger": Job.Trigger.ONCE, "schedule": _local(due)}


def _timed_dict(job: Job) -> dict:
    once = job.trigger == Job.Trigger.ONCE
    return {
        "slug": job.name.removeprefix(f"{job.kind}:"), "text": job.params["text"],
        "repeat": None if once else job.schedule,
        "next_at": None if not job.enabled else job.schedule if once else _next_fire(job.schedule),
        "last_sent_at": _local(job.last_run) if job.last_run and job.last_status == JobRun.Status.DONE else None,
        "last_not_delivered": job.last_status == JobRun.Status.FAILED,
    }


def _create_timed(kind: str, target: str, slug: str, text: str, when: dict) -> dict:
    validate_slug(slug)
    if not text.strip():
        raise ValueError("text must not be empty")
    name = f"{kind}:{slug}"
    if Job.objects.filter(name=name, enabled=True).exists():
        raise ValueError(f"{kind} {slug!r} already exists; use update_{kind}, or another slug")
    Job.objects.filter(name=name).delete()   # a one-time one that was sent
    return _timed_dict(Job.objects.create(name=name, kind=kind, params={"text": text.strip()}, target=target, **when))


def _list_timed(kind: str) -> list[dict]:
    recent = Job.objects.filter(kind=kind).exclude(enabled=False, last_run__lt=timezone.now() - timedelta(days=2))
    return [_timed_dict(job) for job in recent.order_by("name")]


def _update_timed(kind: str, slug: str, text: str | None, when: dict | None) -> dict:
    job = _timed(kind, slug)
    changes = {}
    if text is not None:
        if not text.strip():
            raise ValueError("text must not be empty")
        changes["params"] = {"text": text.strip()}
    if when:
        # next_run_time is emptied: a scheduler that starts before its next sync would take up the old time from it.
        # last_status too: the one that did not land gives way to the new time.
        changes.update(when, enabled=True, next_run_time=None, last_status="")
    elif not job.enabled:
        raise ValueError(f"{kind} {slug!r} was already sent; give it a new time")
    if not changes:
        raise ValueError("nothing to change: give text, at or repeat")
    Job.objects.filter(pk=job.pk).update(**changes)
    job.refresh_from_db()
    return _timed_dict(job)


def _delete_timed(kind: str, slug: str) -> dict:
    job = _timed(kind, slug)
    removed = _timed_dict(job)
    job.delete()
    return {"deleted": removed["slug"], "text": removed["text"]}


def create_reminder(slug: str, text: str, at: str | None = None, repeat: str | None = None) -> dict:
    """Send the admin a text at a time he names; nothing is looked up or judged then, the text goes out as it is.
    It arrives in Telegram, also when he asks through an agent (with no Telegram it waits with that agent).
    slug: short, lowercase, hyphens (take-pills). text: what he will read, complete in itself, in his language.
    Give one of the two: at, for one time, an ISO datetime with the hour in his time zone (2026-03-01T17:00);
    or repeat, a crontab in his time zone, 'minute hour day-of-month month day-of-week', with the days by name,
    separated by commas ('0 20 * * *' every evening, '30 9 * * sun,tue'). When he names no hour, ask.
    The result's next_at is when it goes out: name it in the reply."""
    return _create_timed(Job.Kind.REMINDER, "scheduler.scripts.reminder.run", slug, text, _time_of(at, repeat))


def list_reminders() -> list[dict]:
    """The admin's reminders: the ones to come, and the one-time ones sent in the last two days (next_at is
    empty). repeat: the crontab of a repeating one. last_not_delivered: it did not land and is being sent again."""
    return _list_timed(Job.Kind.REMINDER)


def update_reminder(slug: str, text: str | None = None, at: str | None = None, repeat: str | None = None) -> dict:
    """Change a reminder's text, or its time: at or repeat as in create_reminder, and either replaces the time it
    had. A one-time reminder that was sent goes out again at the new time ("remind me again in an hour").
    Omitted fields are untouched."""
    return _update_timed(Job.Kind.REMINDER, slug, text, _time_of(at, repeat) if at or repeat else None)


def delete_reminder(slug: str) -> dict:
    """Remove a reminder for good, when the admin asks for it."""
    return _delete_timed(Job.Kind.REMINDER, slug)


def _scheduled_task_time(at: str | None, repeat: str | None) -> dict:
    when = _time_of(at, repeat)
    if repeat and not when["schedule"].split()[0].isdigit():
        raise ValueError("a scheduled task runs once an hour at most, so the minute is one number")
    return when


def create_scheduled_task(slug: str, text: str, at: str | None = None, repeat: str | None = None) -> dict:
    """Have something done at a time the admin names, by a session of its own that thinks: "every morning go over my
    tasks and tell me where to start", "on Sunday look up what opens this week and compare it with my plans". The
    session reads the web and everything that is tracked, changes nothing, and writes one report. The report waits
    with the agent he talks through (with no such agent it goes to Telegram).
    slug: short, lowercase, hyphens (morning-plan). text: the whole request, complete in itself and in his language,
    since the session sees nothing of this conversation: what to look at, what to find out, what the report says.
    at or repeat: as in create_reminder, once an hour at most. When he names no hour, ask.
    The result's next_at is when it runs: name it in the reply."""
    return _create_timed(Job.Kind.SCHEDULED_TASK, "agent.flows.scheduled_task.run", slug, text, _scheduled_task_time(at, repeat))


def list_scheduled_tasks() -> list[dict]:
    """The admin's scheduled tasks: the ones to come, and the one-time ones that ran in the last two days (next_at is empty).
    repeat: the crontab of a repeating one. last_not_delivered: the last run failed, and it is not run again by itself."""
    return _list_timed(Job.Kind.SCHEDULED_TASK)


def update_scheduled_task(slug: str, text: str | None = None, at: str | None = None, repeat: str | None = None) -> dict:
    """Change what a scheduled task does (text, which replaces the whole request) or its time (at or repeat, as in
    create_scheduled_task). A one-time scheduled task that ran runs again at the new time. Omitted fields are untouched."""
    return _update_timed(Job.Kind.SCHEDULED_TASK, slug, text, _scheduled_task_time(at, repeat) if at or repeat else None)


def delete_scheduled_task(slug: str) -> dict:
    """Remove a scheduled task for good, when the admin asks for it."""
    return _delete_timed(Job.Kind.SCHEDULED_TASK, slug)


ALL = (list_trackers, get_tracker, create_tracker, update_tracker, record_observation, search_observations,
       record_assessment, raise_alert, set_focus, list_pages, add_page, update_page, remove_page, list_component_types,
       describe_data, run_query, list_components, add_component, update_component, remove_component,
       list_dashboard_versions, restore_dashboard, request_component_type, request_change, add_note,
       message_agent, create_reminder, list_reminders, update_reminder, delete_reminder,
       create_scheduled_task, list_scheduled_tasks, update_scheduled_task, delete_scheduled_task)
