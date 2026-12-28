"""The conversations: the admin's own over Telegram, and one with each agent that
was given a token (an MCPAgent). Every Message in and out is a row. The
conversation row carries the Claude session id, so the agent resumes where the
thread left off."""
from django.db import models
from django.utils import timezone


class MCPAgent(models.Model):
    """An agent that may talk to Golaiet over MCP (chat/door.py). Its token is what says who it is.
    One agent may speak for the admin, and it reaches everything he does. Every other one asks
    questions: it changes nothing, and the life trackers do not exist for it.
    An agent that asks can be given full access (mcp_agents.give_full_access), and never the other way:
    a session and a conversation that had it hold what they were shown. To take it back, disconnect the agent."""
    name = models.SlugField(max_length=40, unique=True)
    about = models.TextField(blank=True, help_text="Who this agent is, in a sentence. Golaiet reads it with every message.")
    # Only hashes are kept: a dump of this database opens nobody's door. Empty: nothing opens the door for it.
    token_hash = models.CharField(max_length=64, unique=True, null=True, editable=False)
    # The rest is of an agent that was paired (chat/pairing.py). A token made by add_mcp_agent has no end and no renewal.
    token_expires_at = models.DateTimeField(null=True, blank=True, editable=False)
    # Every refresh token of one pairing begins with the same part, whose hash this is, so that any of them is recognised after it was replaced.
    refresh_family = models.CharField(max_length=64, unique=True, null=True, editable=False)
    refresh_hash = models.CharField(max_length=64, unique=True, null=True, editable=False)
    replaced_refresh_hash = models.CharField(max_length=64, null=True, editable=False, help_text="The refresh token before this one.")
    refresh_expires_at = models.DateTimeField(null=True, blank=True, editable=False)
    enabled = models.BooleanField(default=True, help_text="Off: the token opens nothing, and its waiting messages are not handled.")
    speaks_for_admin = models.BooleanField(default=False, help_text="The admin talks with Golaiet through this agent: full access, and "
                                           "it gets the alerts and the Friday brief. One agent at most. Off: questions only, "
                                           "and nothing of the life trackers.")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "MCP agent"
        constraints = [models.UniqueConstraint(fields=["speaks_for_admin"], condition=models.Q(speaks_for_admin=True, enabled=True),
                                               name="one_agent_speaks_for_admin",
                                               violation_error_message="Another agent already speaks for the admin: turn that off first.")]

    def __str__(self):
        return self.name

    @classmethod
    def admins(cls) -> "MCPAgent | None":
        """The agent the admin talks through, if there is one."""
        return cls.objects.filter(speaks_for_admin=True, enabled=True).first()


class Pairing(models.Model):
    """An agent that asked to be let in and waits for the admin's answer (chat/pairing.py). Minutes long:
    it is gone once the agent has its token."""
    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        DENIED = "denied"

    client_id = models.CharField(max_length=40, help_text="What the agent calls itself. Nothing vouches for it.")
    device_hash = models.CharField(max_length=64, unique=True)
    user_code = models.CharField(max_length=8, unique=True)
    address = models.GenericIPAddressField(null=True, help_text="Where the request came from; of an IPv6 one, its network.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    agent = models.ForeignKey(MCPAgent, null=True, on_delete=models.CASCADE, help_text="Who it was approved as.")
    interval_sec = models.PositiveIntegerField()
    polled_at = models.DateTimeField(null=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.client_id} ({self.status})"


class Conversation(models.Model):
    channel = models.CharField(max_length=20, default="telegram")
    chat_id = models.CharField(max_length=64, unique=True)
    # PROTECT: a conversation that lost its agent would read as the admin's own. An agent is turned off, not deleted.
    mcp_agent = models.OneToOneField(MCPAgent, null=True, blank=True, on_delete=models.PROTECT, related_name="conversation",
                                     help_text="The agent on the other side; empty for the admin's own conversation.")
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
    read_at = models.DateTimeField(null=True, blank=True, help_text="Between Golaiet and an MCP agent: when the one it was "
                                   "written to took it up. Empty on what still waits. Unused for Telegram, which delivers.")
    job_run = models.ForeignKey("scheduler.JobRun", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="messages", help_text="The run that produced (out) or handled (in) it.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.direction} {self.created_at:%Y-%m-%d %H:%M}: {self.text[:60]}"
