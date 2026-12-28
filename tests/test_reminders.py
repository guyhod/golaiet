"""Reminders and schedules of the admin's own choosing: made by the tools, run by the scheduler, sent to
Telegram, sent again when they did not land."""
import time
from datetime import datetime, timedelta

import pytest
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from django.utils import timezone

from agent import tools
from chat import mcp_agents
from core import kinds
from scheduler import crontab, dispatcher, jobs
from scheduler.models import Job, JobRun
from scheduler.scripts import reminder


@pytest.fixture
def sent(monkeypatch):
    """What Telegram got. `sent.down = True` makes every send fail."""
    class Sent(list):
        down = False
    messages = Sent()
    monkeypatch.setattr(reminder.telegram, "configured", lambda: True)
    monkeypatch.setattr(reminder.telegram, "send", lambda text, **options: None if messages.down else messages.append(text) or len(messages))
    return messages


def in_an_hour() -> str:
    return timezone.localtime(timezone.now() + timedelta(hours=1)).replace(tzinfo=None, microsecond=0).isoformat()


# ---------------- the crontab ----------------

def test_a_crontab_is_read_in_the_admins_time_zone():
    monday = datetime(2026, 12, 28, 12, tzinfo=timezone.get_default_timezone())
    assert crontab.next_fire(crontab.check("0 18 * * WED"), monday).isoformat() == "2026-12-30T18:00:00+02:00"
    assert crontab.next_fire(crontab.check("30 9 * * sun,thu"), monday).isoformat() == "2026-12-31T09:30:00+02:00"


@pytest.mark.parametrize("bad,why", [
    ("0 18 * * 3", "not numbers"), ("0 18 * * sun-thu", "not numbers or ranges"), ("0 18 * *", "five fields"),
    ("0 25 * * *", "is not a schedule"), ("0 9 30 feb *", "never comes"), ("every evening", "five fields")])
def test_a_crontab_that_would_mislead_is_refused(bad, why):
    with pytest.raises(ValueError, match=why):
        crontab.check(bad)


# ---------------- a tracker at any hour ----------------

@pytest.mark.django_db
def test_a_tracker_runs_at_a_chosen_day_and_hour_and_can_be_moved_again():
    created = tools.create_tracker("vram", "VRAM", "topic", {"query": "GDDR7"}, "Watch.", "0 18 * * wed")
    assert created["cadence"] == "0 18 * * wed"
    schedule = lambda name: Job.objects.get(name=name).schedule  # noqa: E731
    assert schedule("collect:vram") == "0 18 * * wed" and schedule("assess:vram") == "0 8 * * mon"
    tools.update_tracker("vram", subject={"query": "HBM"})
    assert schedule("collect:vram") == "0 18 * * wed", "a new subject leaves the hour he chose"
    moved = tools.update_tracker("vram", cadence="15 6 * * sun,tue")
    assert schedule("collect:vram") == "15 6 * * sun,tue" and "T06:15:00" in {job["name"]: job for job in moved["jobs"]}["collect:vram"]["first_run_at"]
    tools.update_tracker("vram", cadence="daily")
    assert schedule("collect:vram") == "0 7 * * *" and schedule("assess:vram") == "0 8 * * mon"


def test_a_tracker_runs_once_an_hour_at_most():
    assert kinds.schedule_of("5 9-17 * * *") == "5 9-17 * * *"
    for often in ("* * * * *", "*/10 * * * *", "0,30 * * * *"):
        with pytest.raises(ValueError, match="once an hour at most"):
            kinds.schedule_of(often)


# ---------------- the tools ----------------

@pytest.mark.django_db
def test_a_reminder_is_made_listed_changed_and_deleted():
    made = tools.create_reminder("water", "Water the plants", repeat="0 20 * * *")
    assert made["repeat"] == "0 20 * * *" and "T20:00:00" in made["next_at"]
    with pytest.raises(ValueError, match="already exists"):
        tools.create_reminder("water", "Again", repeat="0 21 * * *")
    changed = tools.update_reminder("water", repeat="0 21 * * fri")
    assert "T21:00:00" in changed["next_at"] and changed["text"] == "Water the plants"
    at = in_an_hour()
    once = tools.update_reminder("water", text="Only today", at=at)
    assert once["repeat"] is None and once["next_at"].startswith(at) and once["text"] == "Only today"
    assert tools.list_reminders() == [once]
    assert tools.delete_reminder("water")["deleted"] == "water" and tools.list_reminders() == []
    with pytest.raises(ValueError, match="no reminder is named"):
        tools.delete_reminder("water")


@pytest.mark.django_db
def test_a_time_that_cannot_be_meant_is_refused():
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    for when, why in (({}, "give at for one time"), ({"at": in_an_hour(), "repeat": "0 9 * * *"}, "not both"),
                      ({"at": tomorrow}, "needs an hour"), ({"at": "2026-01-01T09:00"}, "has passed"), ({"at": "tomorrow"}, "ISO date")):
        with pytest.raises(ValueError, match=why):
            tools.create_reminder("call", "Call", **when)
    assert not Job.objects.exists()


# ---------------- sending ----------------

@pytest.mark.django_db
def test_a_one_time_reminder_goes_out_once_and_can_be_put_off(sent):
    tools.create_reminder("call", "Call the garage", at=in_an_hour())
    run = dispatcher.execute_job(Job.objects.get())
    assert run.status == JobRun.Status.DONE and sent == ["⏰ Call the garage"]
    [listed] = tools.list_reminders()
    assert listed["next_at"] is None and listed["last_sent_at"]
    with pytest.raises(ValueError, match="already sent"):
        tools.update_reminder("call", text="Call them")
    assert tools.update_reminder("call", at=in_an_hour())["next_at"]
    assert Job.objects.get().enabled
    dispatcher.execute_job(Job.objects.get())
    tools.create_reminder("call", "Call the bank", at=in_an_hour())
    assert tools.list_reminders()[0]["text"] == "Call the bank", "the name of one that was sent is free again"


@pytest.mark.django_db
def test_what_did_not_land_is_sent_again_until_it_does(sent):
    tools.create_reminder("call", "Call", at=in_an_hour())
    tools.create_reminder("water", "Water", repeat="0 20 * * *")
    sent.down = True
    for job in Job.objects.all():
        assert dispatcher.execute_job(job).status == JobRun.Status.FAILED
    assert reminder.retry() == 0 and all(row["last_not_delivered"] for row in tools.list_reminders())
    sent.down = False
    assert reminder.retry() == 2 and sorted(sent) == ["⏰ Call\n(sent late)", "⏰ Water\n(sent late)"]
    assert reminder.retry() == 0


@pytest.mark.django_db
def test_a_late_one_says_when_it_was_due(sent):
    now = timezone.localtime()
    three_days = now - timedelta(days=3)
    Job.objects.create(name="reminder:a", kind="reminder", trigger="cron", params={"text": "Water"}, target="scheduler.scripts.reminder.run",
                       schedule=f"{(now - timedelta(hours=1)).minute} {(now - timedelta(hours=1)).hour} * * *",
                       next_run_time=(three_days - timedelta(hours=1)).replace(second=0, microsecond=0))
    dispatcher.execute_job(Job.objects.get())
    assert sent == [f"⏰ Water\n(was due {now - timedelta(hours=1):%a %Y-%m-%d %H:%M})"], "the last one missed, not the first"


@pytest.mark.django_db
def test_without_telegram_it_waits_with_the_admins_agent(monkeypatch):
    from chat.models import MCPAgent
    monkeypatch.setattr(reminder.telegram, "configured", lambda: False)
    agent = MCPAgent.objects.create(name="own", speaks_for_admin=True)
    tools.create_reminder("call", "Call", at=in_an_hour())
    assert dispatcher.execute_job(Job.objects.get()).status == JobRun.Status.DONE
    assert [message["text"] for message in mcp_agents.collect(agent)["messages"]] == ["⏰ Call"]


# ---------------- the scheduler ----------------

@pytest.fixture
def scheduler():
    running = BackgroundScheduler(timezone=jobs.timezone())
    running.add_executor(ThreadPoolExecutor(1), jobs.QUICK)
    yield running
    if running.running:
        running.shutdown()


@pytest.mark.django_db(transaction=True)
def test_the_scheduler_sends_a_one_time_reminder_however_late_and_only_once(scheduler, sent):
    long_ago = timezone.localtime(timezone.now() - timedelta(days=2))
    Job.objects.create(name="reminder:call", kind="reminder", trigger="once", schedule=long_ago.isoformat(), next_run_time=long_ago,
                       params={"text": "Call"}, target="scheduler.scripts.reminder.run")
    scheduler.start()
    for _ in range(20):
        jobs.sync_jobs(scheduler)
        time.sleep(0.05)
    assert sent == [f"⏰ Call\n(was due {long_ago:%a %Y-%m-%d %H:%M})"]
    assert JobRun.objects.count() == 1 and not Job.objects.get().enabled and not scheduler.get_jobs()


@pytest.mark.django_db
def test_a_reminder_deleted_and_made_again_between_two_syncs_is_the_new_row(scheduler):
    scheduler.start(paused=True)
    tools.create_reminder("water", "Water", repeat="0 20 * * *")
    jobs.sync_jobs(scheduler)
    tools.delete_reminder("water")
    tools.create_reminder("water", "Water the plants", repeat="0 20 * * *")
    assert jobs.sync_jobs(scheduler)["replaced"] == 1
    assert scheduler.get_jobs()[0].args[0] == Job.objects.get().pk
