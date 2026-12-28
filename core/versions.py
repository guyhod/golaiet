"""The dashboard's versions: what its pages and components were before each change, and the way back.

One conversation turn or one scheduled run is one change, however many tools it called, so it leaves one
row: the whole dashboard as it was before the first of them, what was changed, and who changed it. Going
back is itself a change and leaves a row of its own, so it can be taken back too.

A row says what stood until its moment. What the dashboard was at some time is therefore the first version
after that time, or what is there now when there is none."""
from contextlib import contextmanager

from django.db import transaction

from chat.models import Message
from core.models import Alert, Component, DashboardVersion, Page

# The oldest go first. At a few changes a day this is about a month.
KEPT_VERSIONS = 100
ALERT_LEVEL = "dashboard"

PAGE_FIELDS = ("slug", "title", "position", "created_by_message_id")
COMPONENT_FIELDS = ("slug", "type", "title", "config", "source", "width", "height", "position", "created_by_message_id", "own_initiative")


def snapshot() -> list[dict]:
    """Every page in order, each with its components in theirs, with every field that somebody chose."""
    return [{**{field: getattr(page, field) for field in PAGE_FIELDS},
             "components": [{field: getattr(component, field) for field in COMPONENT_FIELDS} for component in page.components.all()]}
            for page in Page.objects.prefetch_related("components")]


@contextmanager
def change(what: str, *, message_id: int | None = None, job_run_id: int | None = None, why: str = ""):
    """Around every change to the pages and components: the change and its version are written together or not
    at all, and a change that changed nothing leaves none. what, why: one sentence each, for the admin."""
    with transaction.atomic():
        before = snapshot()
        yield
        if snapshot() == before:
            return
        turn = {"job_run_id": job_run_id} if job_run_id else {"message_id": message_id} if message_id else None
        version = DashboardVersion.objects.filter(**turn).first() if turn else None
        if version is None:
            version = DashboardVersion(message_id=message_id, job_run_id=job_run_id, before=before, changes=[], reasons=[],
                                       own_initiative=bool(job_run_id and not message_id))
        version.changes.append(what)
        if why and why not in version.reasons:
            version.reasons.append(why)
        version.save()
        kept = DashboardVersion.objects.values_list("pk", flat=True)[:KEPT_VERSIONS]
        DashboardVersion.objects.exclude(pk__in=list(kept)).delete()


def restore(version: DashboardVersion) -> None:
    """Make the pages and components what they were before this version's change. A row that is still there is
    changed and not replaced, so a focus on it holds. Call it inside `change`."""
    pages, components = version.before, [component for page in version.before for component in page["components"]]
    asked = {row["created_by_message_id"] for row in (*pages, *components)} - {None}
    messages = set(Message.objects.filter(pk__in=asked).values_list("pk", flat=True))   # one may have been deleted since

    def fields(row: dict) -> dict:
        return {**{name: value for name, value in row.items() if name not in ("slug", "components")},
                "created_by_message_id": row["created_by_message_id"] if row["created_by_message_id"] in messages else None}

    for page in pages:   # the pages first: a component may go back to one that has to be made again
        home, _ = Page.objects.update_or_create(slug=page["slug"], defaults=fields(page))
        for component in page["components"]:
            Component.objects.update_or_create(slug=component["slug"], defaults={**fields(component), "page": home})
    Component.objects.exclude(slug__in=[component["slug"] for component in components]).delete()
    Page.objects.exclude(slug__in=[page["slug"] for page in pages]).delete()


def announce(run) -> Alert | None:
    """The one alert about what this run changed on the dashboard by itself, raised after its session has ended,
    so that it tells all of it. Nothing when it changed nothing."""
    version = DashboardVersion.objects.filter(job_run=run, own_initiative=True).first()
    if version is None or Alert.objects.filter(job_run=run, tracker=None, level=ALERT_LEVEL).exists():
        return None
    reasons = " ".join(f"{reason.rstrip('.')}." for reason in version.reasons)
    text = (f"I changed the dashboard on my own: {'; '.join(version.changes)}. Why: {reasons} "
            f"To undo it, tell me: undo dashboard change {version.pk}.")
    return Alert.objects.create(tracker=None, level=ALERT_LEVEL, text=text, job_run=run)
