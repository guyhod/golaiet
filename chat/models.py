"""The conversations: Guy's own over Telegram, and one with each agent that was
given a token (a Peer). Every Message in and out is a row. The conversation row
carries the Claude session id, so the agent resumes where the thread left off."""
from django.db import models
from django.utils import timezone


class Peer(models.Model):
    """Another agent that talks to Golaiet through the door (chat/door.py). Its token is what
    says who it is, and its permissions say what its messages may reach: all are off until
    Guy turns them on, since an agent's word is not his. One agent may be the one he talks through."""
    name = models.SlugField(max_length=40, unique=True)
    about = models.TextField(blank=True, help_text="Who this agent is, in a sentence. Golaiet reads it with every message.")
    # Only the hash is kept: a dump of this database opens nobody's door.
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    enabled = models.BooleanField(default=True, help_text="Off: the token opens nothing, and its waiting messages are not handled.")
    may_record = models.BooleanField(default=False, help_text="Its messages may lead to changes: observations, judgments, "
                                                              "new and changed trackers, alerts. Off: questions only.")
    sees_life = models.BooleanField(default=False, help_text="Its session sees Guy's life trackers (practices and campaigns). "
                                                             "Off: they do not exist for it.")
    speaks_for_guy = models.BooleanField(default=False, help_text="Guy talks with Golaiet through this agent: it brings his words, "
                                         "reaches everything his own conversation does, and gets the alerts and the "
                                         "Friday brief. One agent at most.")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["speaks_for_guy"], condition=models.Q(speaks_for_guy=True),
                                               name="one_agent_speaks_for_guy",
                                               violation_error_message="Another agent already speaks for Guy: turn that off first.")]

    def __str__(self):
        return self.name

    @classmethod
    def guys(cls) -> "Peer | None":
        """The agent Guy talks through, if there is one."""
        return cls.objects.filter(speaks_for_guy=True, enabled=True).first()


class Conversation(models.Model):
    channel = models.CharField(max_length=20, default="telegram")
    chat_id = models.CharField(max_length=64, unique=True)
    # PROTECT: a conversation that lost its peer would read as Guy's own. An agent is turned off, not deleted.
    peer = models.OneToOneField(Peer, null=True, blank=True, on_delete=models.PROTECT, related_name="conversation",
                                help_text="The agent on the other side; empty for Guy's own conversation.")
    session_id = models.CharField(max_length=64, blank=True, help_text="Claude CLI session for --resume.")
    # Guy's own rules for every report.
    # A row and not prompt text: they are his to edit, and a practice the agent creates in
    # conversation has no brief of its own to carry them yet.
    conventions = models.TextField(blank=True, default="", help_text="Standing rules for every report, one per line. "
                                   "Every reply reads them, under the line that says when the message was sent.")
    last_message_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.channel}:{self.chat_id}"


class Message(models.Model):
    class Direction(models.TextChoices):
        IN = "in"
        OUT = "out"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    direction = models.CharField(max_length=3, choices=Direction.choices)
    text = models.TextField()
    # When Guy sent it, by Telegram's clock (for a forwarded message, when the original was sent).
    # Not created_at: after an outage every queued message is stored in the minute the stack came
    # back, and a report of "this morning" would be dated to that minute.
    sent_at = models.DateTimeField(default=timezone.now)
    telegram_message_id = models.BigIntegerField(null=True, blank=True)
    # The poller resumes from the highest update id it has stored, so a restart
    # never re-reads an update and never skips one. The field is the offset.
    telegram_update_id = models.BigIntegerField(null=True, blank=True, unique=True)
    read_at = models.DateTimeField(null=True, blank=True, help_text="When the agent it was written to collected it. "
                                   "Unused for Telegram, which delivers.")
    job_run = models.ForeignKey("scheduler.JobRun", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="messages", help_text="The run that produced (out) or handled (in) it.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.direction} {self.created_at:%Y-%m-%d %H:%M}: {self.text[:60]}"
