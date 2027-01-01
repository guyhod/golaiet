"""The schedule as rows. Job rows are the single source of truth for what
runs and when; the scheduler process derives APScheduler jobs from them every 30 s,
so editing a job in admin takes effect live. JobRun is the run log, the cost
ledger and the heartbeat: no run in N minutes is itself the alarm."""
from django.db import models

# How late a missed run may still fire. A session (a brief, a desk, a news collect) is worth running
# hours late: on 2026-10-30 and 10-31 the Mac slept through 07:00 and two daily news runs were dropped,
# and on Monday 2026-11-02 the 38 country briefs filled the scheduler's workers so 22 stock news
# sessions and the VRAM collect queued past a 5-minute grace were dropped too. A tick or a heartbeat
# is not: the next one is due within the hour.
SESSION_GRACE_SEC = 6 * 3600
TICK_GRACE_SEC = 300


class Job(models.Model):
    class Kind(models.TextChoices):
        REPLY = "reply"          # answer a Telegram message; executed off-schedule per message
        COLLECT = "collect"      # a tracker's collector
        ASSESS = "assess"        # a tracker's judge (next phase)
        DIGEST = "digest"        # cross-tracker summary (later phase)
        HEARTBEAT = "heartbeat"  # liveness record
        BACKUP = "backup"        # the nightly dump of the database
        REMINDER = "reminder"    # a text the admin asked to be sent at a time
        SCHEDULED_TASK = "scheduled_task"   # something he asked to have done at a time, by a session

    class Trigger(models.TextChoices):
        INTERVAL = "interval"
        CRON = "cron"
        ONCE = "once"            # one time; the row is switched off after it
        MANUAL = "manual"        # never scheduled; executed off-schedule by code (the reply job, per message)

    name = models.CharField(max_length=200, unique=True, help_text="e.g. collect:vram-supply, heartbeat")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    tracker = models.ForeignKey("core.Tracker", null=True, blank=True, on_delete=models.CASCADE, related_name="jobs")
    enabled = models.BooleanField(default=True)
    trigger = models.CharField(max_length=10, choices=Trigger.choices, default=Trigger.CRON)
    schedule = models.CharField(
        max_length=100,
        blank=True,
        help_text="interval: seconds (e.g. 1800) · cron: 'm h dom mon dow' in the Django time zone (e.g. '0 7 * * mon') · once: an ISO time with its offset · manual: empty")
    target = models.CharField(max_length=300, help_text="Dotted path to a callable: run(job, **params)")
    params = models.JSONField(default=dict, blank=True)
    misfire_grace_sec = models.PositiveIntegerField(
        default=SESSION_GRACE_SEC,
        help_text="How late a missed run may still fire (after the Mac slept, or queued behind other sessions). "
                  "Missed runs coalesce into one.")
    next_run_time = models.DateTimeField(null=True, blank=True,
                                         help_text="Written back by the scheduler process after each sync.")
    last_run = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=20, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class JobRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"
        SKIPPED = "skipped"

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="runs")
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    summary = models.TextField(blank=True)
    log = models.TextField(blank=True)
    cost_usd = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True,
                                   help_text="The CLI's estimate. Under plan auth nothing is billed per token; it is telemetry.")
    session_id = models.CharField(max_length=64, blank=True, help_text="The Claude session this run used, if any.")

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.job.name} @ {self.started_at:%Y-%m-%d %H:%M} · {self.status}"
