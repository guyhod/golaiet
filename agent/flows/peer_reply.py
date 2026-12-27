"""One message from another agent in, one reply out. Executed off-schedule by
the listener in chat/peers.py through the `peer_reply` job, as the poller does
for Guy's messages. It differs from his in three things: the session is told
who is speaking, its tools are the ones that agent was permitted, and the reply
is not sent anywhere: it waits on its row until the agent collects it."""
from zoneinfo import ZoneInfo

from django.conf import settings

from agent.flows import conversation_turn, outcome
from agent.prompts import PEER_REPLY_SYSTEM_PROMPT as SYSTEM_PROMPT
from agent.runner import ClaudeRunner
from chat import alerts
from chat.models import Message, Peer

READ_TOOLS = ["list_trackers", "get_tracker", "search_observations"]
# Not here, for any agent: set_focus (the screen is Guy's) and add_note (so is the vault).
RECORD_TOOLS = ["create_tracker", "update_tracker", "record_observation", "record_assessment", "raise_alert"]

FAILURE_REPLY = "Golaiet could not answer this message, and what it asked for may not have been recorded: {reason}"


def allowed_tools(peer: Peer) -> list[str]:
    return [f"mcp__golaiet__{name}" for name in READ_TOOLS + (RECORD_TOOLS if peer.may_record else [])]


def prompt(message: Message) -> str:
    peer = message.conversation.peer
    sent = message.sent_at.astimezone(ZoneInfo(settings.TIME_ZONE))
    about = f": {' '.join(peer.about.split())}" if peer.about.strip() else ""
    return f"[Sent {sent:%A %Y-%m-%d %H:%M}, {settings.TIME_ZONE} time, by the agent {peer.name}{about}]\n{message.text}"


def run(job, run, *, message_id: int) -> dict:
    message = Message.objects.select_related("conversation__peer").get(pk=message_id)
    conversation = message.conversation
    message.job_run = run
    message.save(update_fields=["job_run"])

    with conversation_turn(conversation):
        # No built-in tools: an agent that wants the web has its own.
        result = ClaudeRunner(model=settings.CLAUDE_REPLY_MODEL).run(
            prompt(message), system_prompt=SYSTEM_PROMPT, allowed_tools=allowed_tools(conversation.peer), tools=[],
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
