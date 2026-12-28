"""A reminder: the text the admin asked for, sent when its time comes, with no
session and no cost. The row is the reminder (kind `reminder`, made by
create_reminder in agent/tools.py): its text in params, its time in the
schedule, once or repeating.

It goes to Telegram, which rings. An agent the admin talks through only
collects what waits for it, hours later perhaps, so it gets the reminder only
when there is no Telegram. One that did not land is a failed run, and the
heartbeat sends it again until it lands."""
from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from chat import mcp_agents, telegram
from chat.models import MCPAgent
from scheduler import crontab
from scheduler.dispatcher import execute_job
from scheduler.models import Job, JobRun

LATE_AFTER = timedelta(minutes=5)


def _due(job: Job) -> datetime | None:
    """When this one should have gone out, if that has passed."""
    if job.trigger == Job.Trigger.ONCE:
        return datetime.fromisoformat(job.schedule)
    now, due = timezone.now(), job.next_run_time
    if due is None or due > now:
        return None
    # After days of downtime the row still holds the first time that was missed; what goes out is the last.
    while (following := crontab.next_fire(job.schedule, due + timedelta(seconds=1))) and following <= now:
        due = following
    return due


def run(job, run, *, text: str, resent: bool = False) -> dict:
    due = _due(job)
    late = ""
    if due and timezone.now() - due > LATE_AFTER:
        late = f"\n(was due {timezone.localtime(due):%a %Y-%m-%d %H:%M})"
    elif resent:
        late = "\n(sent late)"
    message = f"⏰ {text}{late}"
    landed = (telegram.send(message) if telegram.configured() else mcp_agents.update_admin_agent(message)) is not None
    # After the send, so that a process that dies in between sends it twice and not never. Only while the row
    # still holds this time: the admin may have moved it to a later one meanwhile.
    Job.objects.filter(pk=job.pk, trigger=Job.Trigger.ONCE, schedule=job.schedule).update(enabled=False)
    return {"summary": f"{'sent' if landed else 'not delivered'}: {text}", "failed": not landed}


def retry() -> int:
    """Send again every reminder whose last run did not land. Returns how many landed."""
    if not telegram.configured() and MCPAgent.admins() is None:
        return 0
    failed = Job.objects.filter(Q(enabled=True) | Q(trigger=Job.Trigger.ONCE),
                                kind=Job.Kind.REMINDER, last_status=JobRun.Status.FAILED)
    return sum(execute_job(job, resent=True).status == JobRun.Status.DONE for job in failed)
