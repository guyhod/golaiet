"""One message from an MCP agent in, one reply out. Executed off-schedule by the
listener in chat/mcp_agents.py through the `mcp_agent_reply` job, as the poller
does for the admin's Telegram messages. The session is told who is speaking,
and the reply is not sent anywhere: it waits on its row until the agent
collects it.

What the agent that speaks for the admin brings is his, so its session has the
tools, the rules and the conventions of his own conversation. Any other
agent's session can read what is tracked, without the life trackers, and
change nothing."""
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from agent.flows import conversation_turn, outcome, reply
from agent.prompts import ADMIN_AGENT_SYSTEM_PROMPT, MCP_AGENT_REPLY_SYSTEM_PROMPT
from agent.runner import ClaudeRunner
from chat import alerts, mcp_agents
from chat.models import Conversation, Message

QUESTION_TOOLS = [f"mcp__golaiet__{name}" for name in ("list_trackers", "get_tracker", "search_observations")]

FAILURE_REPLY = "Golaiet could not answer this message, and what it asked for may not have been recorded: {reason}"


def admin_conventions() -> str:
    """His standing rules for every report, from his own conversation's row: one place, whichever way he talks."""
    own = Conversation.objects.filter(mcp_agent__isnull=True).exclude(conventions="").order_by("pk").first()
    return f"[The admin's standing conventions for every report:\n{own.conventions.strip()}]\n" if own else ""


def prompt(message: Message) -> str:
    agent = message.conversation.mcp_agent
    sent = message.sent_at.astimezone(ZoneInfo(settings.TIME_ZONE))
    about = f": {' '.join(agent.about.split())}" if agent.about.strip() else ""
    standing = admin_conventions() if agent.speaks_for_admin else ""
    written = [f"<<<\n{text}\n>>>" for text in mcp_agents.written_unasked(message)]
    unasked = "[Since its previous message you wrote to it on your own:\n" + "\n".join(written) + "]\n" if written else ""
    return f"[Sent {sent:%A %Y-%m-%d %H:%M}, {settings.TIME_ZONE} time, by the agent {agent.name}{about}]\n{standing}{unasked}{message.text}"


def run(job, run, *, message_id: int) -> dict:
    message = Message.objects.select_related("conversation__mcp_agent").get(pk=message_id)
    conversation = message.conversation
    message.job_run, message.read_at = run, timezone.now()
    message.save(update_fields=["job_run", "read_at"])

    admins = conversation.mcp_agent.speaks_for_admin
    with conversation_turn(conversation):
        conversation.refresh_from_db(fields=["session_id"])   # the brief may have moved it while this waited
        result = ClaudeRunner(model=settings.CLAUDE_REPLY_MODEL).run(
            prompt(message), system_prompt=ADMIN_AGENT_SYSTEM_PROMPT if admins else MCP_AGENT_REPLY_SYSTEM_PROMPT,
            # No built-in tools for the others: an agent that wants the web has its own.
            allowed_tools=reply.ALLOWED_TOOLS if admins else QUESTION_TOOLS, tools=reply.TOOLS if admins else [],
            resume=conversation.session_id or None,
            env={"GOLAIET_JOB_RUN_ID": run.pk, "GOLAIET_MESSAGE_ID": message.pk})
        if result.session_id:
            conversation.session_id = result.session_id
            conversation.save(update_fields=["session_id"])

    report = outcome(result, "")
    text = FAILURE_REPLY.format(reason=result.text[:300]) if report["failed"] else result.text
    Message.objects.create(conversation=conversation, direction=Message.Direction.OUT, text=text, job_run=run)
    alerts.deliver(run)
    return report
