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
    writes_component_types = models.BooleanField(default=False, help_text="Golaiet asks this agent for a component type that the "
                                                 "dashboard lacks, and it answers with a pull request. One agent at most. It then "
                                                 "reaches nothing that is tracked, not even by asking.")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "MCP agent"
        constraints = [models.UniqueConstraint(fields=["speaks_for_admin"], condition=models.Q(speaks_for_admin=True, enabled=True),
                                               name="one_agent_speaks_for_admin",
                                               violation_error_message="Another agent already speaks for the admin: turn that off first."),
                       models.UniqueConstraint(fields=["writes_component_types"], condition=models.Q(writes_component_types=True, enabled=True),
                                               name="one_agent_writes_component_types",
                                               violation_error_message="Another agent already writes component types: turn that off first."),
                       models.CheckConstraint(condition=~models.Q(speaks_for_admin=True, writes_component_types=True),
                                              name="who_writes_component_types_does_not_speak_for_admin",
                                              violation_error_message="The agent that speaks for the admin cannot be the one that writes component types.")]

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


class SignIn(models.Model):
    """A sign-in through the browser that the admin approved, until the agent trades its code for a token
    (chat/signin.py). Minutes long, and gone at the first use."""
    code_hash = models.CharField(max_length=64, unique=True)
    client_id = models.CharField(max_length=200)
    redirect_uri = models.CharField(max_length=500)
    code_challenge = models.CharField(max_length=43, help_text="The hash of a secret that only the client that asked can show (PKCE).")
    agent = models.ForeignKey(MCPAgent, on_delete=models.CASCADE, help_text="Who it was approved as.")
    expires_at = models.DateTimeField()

    def __str__(self):
        return f"{self.client_id} as {self.agent}"


class FailedLogin(models.Model):
    """A try at the admin's login that did not succeed (chat/login.py). Kept for as long as it counts."""
    address = models.GenericIPAddressField(help_text="Where it came from; of an IPv6 one, its network.")
    at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.address} {self.at:%Y-%m-%d %H:%M}"


class Conversation(models.Model):
    channel = models.CharField(max_length=20, default="telegram")
    chat_id = models.CharField(max_length=64, unique=True)
    # PROTECT: a conversation that lost its agent would read as the admin's own. An agent is turned off, not deleted.
    mcp_agent = models.OneToOneField(MCPAgent, null=True, blank=True, on_delete=models.PROTECT, related_name="conversation",
                                     help_text="The agent on the other side; empty for the admin's own conversation.")
    session_id = models.CharField(max_length=64, blank=True, help_text="Claude CLI session for --resume.")
    session_made_with = models.CharField(max_length=64, blank=True, default="", editable=False, help_text="The mark of the prompt and the "
                                         "tools the session was opened with. When the code's is another, a new one is opened.")
    remembered_from = models.DateTimeField(null=True, blank=True, editable=False, help_text="A new session is told of no message "
                                           "from before this: the agent's standing changed then.")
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


class ComponentTypeRequest(models.Model):
    """A component type that Golaiet asked the coding agent for (chat/coding_agent.py). It is a description
    and holds no data: it ends up in a public repository. Answered once a type of that name exists."""
    name = models.SlugField(max_length=30)
    draws = models.TextField(help_text="What the component shows, in words.")
    config = models.JSONField(default=dict, help_text="Each setting it takes, with a sentence.")
    needs = models.JSONField(default=dict, help_text="Each column its source must have, with a sentence.")
    takes = models.JSONField(default=dict, help_text="Each column its source may have, with a sentence.")
    message = models.OneToOneField(Message, on_delete=models.CASCADE, related_name="+", help_text="The message that carries it to the agent.")
    asked_by_message = models.ForeignKey(Message, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                         help_text="The message that asked for it.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name
