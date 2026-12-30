"""The one way a flow talks in a conversation's Claude session.

A session keeps the system prompt and the definitions of its tools from the day it was opened: the CLI
resumes it with those, whatever it is given now, and only a tool with a new name is added. On 2026-12-30
Golaiet still said that set_focus takes no screen, hours after a deploy that had taught it to, because the
conversation's session was older. So a conversation remembers what its session was opened with, and when
that is no longer what the code says, the next message opens a new session, which is given the latest
messages of the conversation to go on from."""
import hashlib
import inspect
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q

from agent import tools
from agent.runner import AgentResult, ClaudeRunner
from chat.models import Conversation, Message

# What a new session is given of the conversation: the latest messages, none longer than this, this much in all.
MOST_MESSAGES = 40
MOST_OF_ONE = 2_000
MOST_IN_ALL = 24_000


def made_with(system_prompt: str) -> str:
    """The mark of what a session opened now is made with: the prompt, and every tool as the model reads it."""
    parts = [system_prompt] + [f"{tool.__name__}{inspect.signature(tool)}\n{inspect.getdoc(tool)}" for tool in tools.ALL]
    return hashlib.sha256("\n\n".join(parts).encode()).hexdigest()


def so_far(conversation: Conversation, before: Message | None) -> str:
    """The latest messages that were handled, oldest first, for a session that has not seen them. Nothing from
    before the agent on the other side changed its standing: other rules let that be said."""
    messages = conversation.messages.exclude(Q(direction=Message.Direction.IN, job_run__isnull=True) | Q(text=""))
    if conversation.remembered_from:
        messages = messages.filter(created_at__gte=conversation.remembered_from)
    if before:
        messages = messages.filter(created_at__lt=before.created_at).exclude(pk=before.pk)
    told, room = [], MOST_IN_ALL
    for message in messages.order_by("-created_at")[:MOST_MESSAGES]:
        text = message.text[:min(MOST_OF_ONE, room)]
        if not text:
            break
        room -= len(text)
        who = "to you" if message.direction == Message.Direction.IN else "from you"
        told.append(f"{message.sent_at.astimezone(ZoneInfo(settings.TIME_ZONE)):%Y-%m-%d %H:%M}, {who}:\n<<<\n{text}\n>>>")
    if not told:
        return ""
    return ("[This conversation is older than your session. Its latest messages, oldest first, for you to go on from. They were "
            "all handled: do nothing about them again. Your tools and rules may have changed since, so what is said there "
            "about what you can or cannot do does not count: go by the tools you have now.\n"
            + "\n".join(told[::-1]) + "]\n")


def talk(runner: ClaudeRunner, conversation: Conversation, prompt: str, *, system_prompt: str, before: Message | None = None,
         **options) -> AgentResult:
    """One turn of the conversation, in its session or in a new one. The caller holds the conversation's lock
    (`conversation_turn`) and has read the row since. `before` is the message this turn is about, if any."""
    mark = made_with(system_prompt)
    resume = conversation.session_id if conversation.session_made_with == mark else ""
    if not resume:
        prompt = so_far(conversation, before) + prompt
    result = runner.run(prompt, system_prompt=system_prompt, resume=resume or None, **options)
    if result.session_id:
        conversation.session_id, conversation.session_made_with = result.session_id, mark
        conversation.save(update_fields=["session_id", "session_made_with"])
    return result
