"""The conversations with other agents, from the rows' side: who a token
belongs to, a message stored, the replies collected, and the listener that
answers.

A message arrives in one process (the door, chat/door.py) and is answered in
another (the scheduler, which alone runs sessions). Between them is the row,
and a Postgres notification that says it is there: the listener wakes on it at
once, and looks at the rows again every half minute in case one was missed. A
message nobody has taken up (read_at is empty) waits, so nothing is lost while the
scheduler is down."""
import hashlib
import logging
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
from django.db import close_old_connections, connection, transaction
from django.db.models import Q
from django.utils import timezone

from core import backup, standing
from scheduler.dispatcher import execute_job
from scheduler.management.commands.seed_jobs import SEED
from scheduler.models import Job, JobRun

from .models import Conversation, Message, MCPAgent

log = logging.getLogger(__name__)

NOTIFICATION = "mcp_agent_message"
LOOK_AGAIN_SEC = 30
RETRY_DELAY_SEC = 10
# Agents answered side by side; each is a CLI process with a tool server of its own.
AT_ONCE = 3
# The prompt is one argument of the CLI's command line, which Linux caps at 128 KB: these two fit together.
LONGEST_TEXT = 20_000
MOST_UNASKED = 10_000

NOT_ANSWERED = ("Golaiet stopped while it was handling this message. Part of what it asked for may have been recorded: "
                "ask before you send it again.")


def new_token() -> tuple[str, str]:
    """(the token, for the agent; its hash, for the row)."""
    token = secrets.token_urlsafe(32)
    return token, hash_of(token)


def hash_of(token: str) -> str:
    # A plain hash is enough for 32 random bytes: there is nothing to guess.
    return hashlib.sha256(token.encode()).hexdigest()


def agent_of(token: str) -> MCPAgent | None:
    agent = MCPAgent.objects.filter(Q(token_expires_at__isnull=True) | Q(token_expires_at__gt=timezone.now()),
                                    token_hash=hash_of(token), enabled=True).first()
    if agent:
        MCPAgent.objects.filter(pk=agent.pk).update(last_seen_at=timezone.now())
    return agent


def add(name: str, **fields) -> MCPAgent:
    # A database from before this code has no job for agents' messages until seed_jobs runs; without it they would wait for ever.
    job = next(fields for fields in SEED if fields["name"] == "mcp_agent_reply")
    Job.objects.get_or_create(name=job["name"], defaults=job)
    return MCPAgent.objects.create(name=name, **fields)


def give_fixed_token(agent: MCPAgent) -> str:
    """A token without an end, in place of whatever opened the door for this agent until now."""
    token, token_hash = new_token()
    set_tokens(agent, token_hash=token_hash)
    return token


def disconnect(agent: MCPAgent) -> None:
    """Nothing the agent holds opens the door any more, and turning it on again does not bring that back."""
    agent.enabled = False
    set_tokens(agent)


def give_full_access(agent: MCPAgent) -> None:
    """From now on it speaks for the admin. Raises ValueError with why not."""
    if not agent.enabled:
        raise ValueError(f"{agent} is turned off")
    if agent.writes_component_types:
        raise ValueError(f"{agent} writes component types, and that agent reaches no data: turn that off first")
    if MCPAgent.admins() not in (None, agent):
        raise ValueError(f"{MCPAgent.admins()} already speaks for the admin: turn that off first")
    MCPAgent.objects.filter(pk=agent.pk).update(speaks_for_admin=True)
    forget_session(agent)


def forget_session(agent: MCPAgent) -> None:
    """The next message opens a new session. For an agent whose standing changed: the one it had was told
    other rules, and holds what those let it see. Nor is the new one told what was said until now."""
    Conversation.objects.filter(mcp_agent=agent).update(session_id="", session_made_with="", remembered_from=timezone.now())


def set_tokens(agent: MCPAgent, **tokens) -> None:
    """What opens the door for it from now on. What is not named is emptied,
    and a pairing or a sign-in that was approved for it and not collected yet no longer counts."""
    agent.pairing_set.all().delete()
    agent.signin_set.all().delete()
    fields = ["token_hash", "token_expires_at", "refresh_family", "refresh_hash", "replaced_refresh_hash", "refresh_expires_at"]
    for field in fields:
        setattr(agent, field, tokens.get(field))
    agent.save(update_fields=[*fields, "enabled"])


def conversation_with(agent: MCPAgent) -> Conversation:
    return Conversation.objects.get_or_create(mcp_agent=agent, defaults={"channel": "agent", "chat_id": f"agent:{agent.pk}"})[0]


def receive(agent: MCPAgent, text: str) -> dict:
    """Store one message from the agent and wake the listener. Raises ValueError with what to do about it."""
    text = text.strip()
    if not text:
        raise ValueError("the message has no text, so nothing was sent")
    if len(text) > LONGEST_TEXT:
        raise ValueError(f"the message has {len(text)} characters and the most is {LONGEST_TEXT}: nothing was sent")
    if standing.copy_mark() is not None:
        raise ValueError("this Golaiet is a copy that answers nobody: nothing was sent. Use the live one's address")
    with transaction.atomic():
        conversation = conversation_with(agent)
        message = Message.objects.create(conversation=conversation, direction=Message.Direction.IN, text=text)
        conversation.last_message_at = message.created_at
        conversation.save(update_fields=["last_message_at"])
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_notify(%s, '')", [NOTIFICATION])   # delivered when this commits
    return {"message_id": message.pk, "golaiet_is_running": standing.scheduler_alive()}


def write(agent: MCPAgent, text: str, run_id: int | None = None) -> Message:
    """A message from Golaiet that answers nothing: it waits like a reply, until the agent collects it."""
    return Message.objects.create(conversation=conversation_with(agent), direction=Message.Direction.OUT, text=text, job_run_id=run_id)


def update_admin_agent(text: str, once_since=None) -> Message | None:
    """Leave something for the admin with the agent he talks through. None when there is no such agent, or when
    this database is a copy, which tells nobody anything. `once_since`: when the same text was left since then,
    that one stands. No run is named on it: a message that names a run is that run's reply, or its brief."""
    agent = MCPAgent.admins()
    if agent is None or standing.copy_mark() is not None:
        return None
    if once_since:
        left = conversation_with(agent).messages.filter(direction=Message.Direction.OUT, text=text, created_at__gte=once_since).first()
        if left:
            return left
    return write(agent, text)


def written_unasked(message: Message) -> list[str]:
    """What Golaiet wrote in the conversation on its own between the agent's previous message and this one,
    oldest first. Another session wrote it, so the one that reads the answer has not seen it. The latest
    MOST_UNASKED characters of it: an agent that was silent for months would otherwise bring them all."""
    heard = message.conversation.messages.filter(direction=Message.Direction.IN)
    before = heard.filter(created_at__lt=message.created_at).order_by("-created_at").first()
    unasked = message.conversation.messages.filter(direction=Message.Direction.OUT, created_at__lt=message.created_at).exclude(
        job_run__in=heard.filter(job_run__isnull=False).values("job_run"))
    if before:
        unasked = unasked.filter(created_at__gt=before.created_at)
    texts, room = [], MOST_UNASKED
    for text in unasked.order_by("-created_at").values_list("text", flat=True).iterator():
        if room <= 0:
            break
        texts.append(text[:room])
        room -= len(text)
    return texts[::-1]


def collect(agent: MCPAgent, again: int = 0) -> dict:
    """Every message that waits for the agent, oldest first, marked as read; and, before them, the last
    `again` that it already collected."""
    conversation = conversation_with(agent)
    outgoing = conversation.messages.filter(direction=Message.Direction.OUT)
    with transaction.atomic():
        # Counted before the replies are read: a reply that lands in between is then collected and still
        # counted, which costs one empty look. The other way round it would be neither.
        unanswered = conversation.messages.filter(direction=Message.Direction.IN).filter(
            Q(read_at__isnull=True) | Q(job_run__status=JobRun.Status.RUNNING)).count()
        waiting = list(outgoing.filter(read_at__isnull=True).select_for_update().order_by("created_at"))
        earlier = list(outgoing.filter(read_at__isnull=False).order_by("-created_at")[:max(0, min(again, 50))])
        outgoing.filter(pk__in=[message.pk for message in waiting]).update(read_at=timezone.now())
    found = earlier[::-1] + waiting
    answered = dict(conversation.messages.filter(
        direction=Message.Direction.IN, job_run__in=[message.job_run_id for message in found]).values_list("job_run", "pk"))
    return {"messages": [{"id": message.pk, "text": message.text, "written_at": timezone.localtime(message.created_at).isoformat(),
                          "answers_message_id": answered.get(message.job_run_id)} for message in found],
            "still_being_answered": unanswered}


# ---------------- the listener, in the scheduler ----------------

def _waiting():
    return Message.objects.filter(direction=Message.Direction.IN, read_at__isnull=True, conversation__mcp_agent__enabled=True)


def answer(message: Message, job: Job) -> None:
    """Run the job for one message, and leave the message handled and answered whatever became of the run."""
    run = execute_job(job, message_id=message.pk)
    # The flow does both itself; this is for a run that broke before it could, which would otherwise be
    # started again on every look and leave the agent waiting for a reply nobody writes.
    Message.objects.filter(pk=message.pk, read_at__isnull=True).update(job_run=run, read_at=timezone.now())
    if run.status == JobRun.Status.FAILED and not run.messages.filter(
            direction=Message.Direction.OUT, conversation=message.conversation_id).exists():
        Message.objects.create(conversation=message.conversation, direction=Message.Direction.OUT, text=NOT_ANSWERED, job_run=run)


def close_interrupted() -> None:
    """The messages a scheduler that was stopped left half handled. Called when this one starts, holding the
    scheduler's lock, so no run is alive. They are not run again: what was recorded would be recorded twice."""
    for message in Message.objects.filter(direction=Message.Direction.IN, conversation__mcp_agent__isnull=False,
                                          job_run__status=JobRun.Status.RUNNING).select_related("job_run"):
        JobRun.objects.filter(pk=message.job_run_id).update(
            status=JobRun.Status.FAILED, finished_at=timezone.now(), summary="error: the scheduler stopped during this run")
        if not message.job_run.messages.filter(direction=Message.Direction.OUT, conversation=message.conversation_id).exists():
            Message.objects.create(conversation_id=message.conversation_id, direction=Message.Direction.OUT,
                                   text=NOT_ANSWERED, job_run=message.job_run)


class Desk:
    """Who is being answered now: one message at a time in a conversation, in the order they came, and up to
    AT_ONCE conversations side by side."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(AT_ONCE, thread_name_prefix="mcp-agent-reply")
        self.busy: set[int] = set()
        self.lock = threading.Lock()

    def look(self) -> None:
        """Give every conversation that has a message waiting, and nobody on it, to the pool."""
        with self.lock:
            for conversation_id in set(_waiting().values_list("conversation", flat=True)) - self.busy:
                self.busy.add(conversation_id)
                self.pool.submit(self.work_through, conversation_id)

    def work_through(self, conversation_id: int) -> None:
        close_old_connections()
        try:
            while (next_up := self.take(conversation_id)) is not None:
                answer(*next_up)
        except Exception:
            log.exception("answering conversation %s failed; the next look takes it up again", conversation_id)
            with self.lock:
                self.busy.discard(conversation_id)
        finally:
            close_old_connections()

    def take(self, conversation_id: int) -> tuple[Message, Job] | None:
        """The conversation's next message and the job for it. With none, the conversation is let go under the
        same lock as the look: a message stored a moment later finds it free."""
        with self.lock:
            message = _waiting().filter(conversation=conversation_id).select_related("conversation").order_by("created_at").first()
            job = Job.objects.filter(name="mcp_agent_reply", enabled=True).first()
            if message and job is None:
                log.error("no enabled 'mcp_agent_reply' job, so messages from agents wait; run `manage.py seed_jobs`")
            if message and job:
                return message, job
            self.busy.discard(conversation_id)
            return None


def listen_forever() -> None:
    desk = Desk()
    started = False
    while True:
        close_old_connections()
        try:
            if not started:
                close_interrupted()
                started = True
            with backup.session() as session:
                session.execute(f"LISTEN {NOTIFICATION}")
                while True:
                    # Looked at after LISTEN and before the wait: what was stored while nobody listened is found here.
                    close_old_connections()
                    desk.look()
                    for _ in session.notifies(timeout=LOOK_AGAIN_SEC, stop_after=1):
                        pass
        except psycopg.OperationalError as failure:
            log.warning("listening for agents' messages failed (%s); retrying in %ss", type(failure).__name__, RETRY_DELAY_SEC)
        except Exception:
            log.exception("listening for agents' messages failed; retrying in %ss", RETRY_DELAY_SEC)
        time.sleep(RETRY_DELAY_SEC)
