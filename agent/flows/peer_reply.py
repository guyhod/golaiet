"""One message from another agent in, one reply out. Executed off-schedule by
the listener in chat/peers.py through the `peer_reply` job, as the poller does
for Guy's messages. It differs from his in three things: the session is told
who is speaking, its tools are the ones that agent was permitted, and the reply
is not sent anywhere: it waits on its row until the agent collects it.

The agent Guy talks through is the exception to the first two: what it brings
is his, so its session has the tools, the rules and the conventions of his own
conversation."""
from zoneinfo import ZoneInfo

from django.conf import settings

from agent.flows import conversation_turn, outcome, reply
from agent.prompts import GUYS_AGENT_SYSTEM_PROMPT, PEER_REPLY_SYSTEM_PROMPT
from agent.runner import ClaudeRunner
from chat import alerts, peers
from chat.models import Conversation, Message, Peer

READ_TOOLS = ["list_trackers", "get_tracker", "search_observations"]
# Not here: set_focus (the screen is Guy's), add_note (so is the vault) and message_agent.
RECORD_TOOLS = ["create_tracker", "update_tracker", "record_observation", "record_assessment", "raise_alert"]

FAILURE_REPLY = "Golaiet could not answer this message, and what it asked for may not have been recorded: {reason}"


def allowed_tools(peer: Peer) -> list[str]:
    if peer.speaks_for_guy:
        return reply.ALLOWED_TOOLS
    return [f"mcp__golaiet__{name}" for name in READ_TOOLS + (RECORD_TOOLS if peer.may_record else [])]


def guys_conventions() -> str:
    """His standing rules for every report, from his own conversation's row: one place, whichever way he talks."""
    own = Conversation.objects.filter(peer__isnull=True).exclude(conventions="").order_by("pk").first()
    return f"[Guy's standing conventions for every report:\n{own.conventions.strip()}]\n" if own else ""


def prompt(message: Message) -> str:
    peer = message.conversation.peer
    sent = message.sent_at.astimezone(ZoneInfo(settings.TIME_ZONE))
    about = f": {' '.join(peer.about.split())}" if peer.about.strip() else ""
    standing = guys_conventions() if peer.speaks_for_guy else ""
    written = [f"<<<\n{earlier.text}\n>>>" for earlier in peers.written_unasked(message)]
    unasked = "[Since its previous message you wrote to it on your own:\n" + "\n".join(written) + "]\n" if written else ""
    return f"[Sent {sent:%A %Y-%m-%d %H:%M}, {settings.TIME_ZONE} time, by the agent {peer.name}{about}]\n{standing}{unasked}{message.text}"


def run(job, run, *, message_id: int) -> dict:
    message = Message.objects.select_related("conversation__peer").get(pk=message_id)
    conversation = message.conversation
    message.job_run = run
    message.save(update_fields=["job_run"])

    guys = conversation.peer.speaks_for_guy
    with conversation_turn(conversation):
        result = ClaudeRunner(model=settings.CLAUDE_REPLY_MODEL).run(
            prompt(message), system_prompt=GUYS_AGENT_SYSTEM_PROMPT if guys else PEER_REPLY_SYSTEM_PROMPT,
            # No built-in tools for the others: an agent that wants the web has its own.
            allowed_tools=allowed_tools(conversation.peer), tools=reply.TOOLS if guys else [],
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
