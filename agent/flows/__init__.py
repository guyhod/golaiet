"""The flows: what a job's target does with one agent session. Each flow
builds a prompt from its kind, runs the CLI once, and returns the outcome
below to the dispatcher."""
import threading

from agent.runner import AgentResult
from core.models import Tracker

_turns: dict[int, threading.Lock] = {}


def conversation_turn(conversation) -> threading.Lock:
    """The conversation's own lock. A conversation has one Claude session, and
    more than one flow resumes it (the reply and the Friday brief, on the admin's).
    Two CLI runs resuming one session at once would fork it, and the later id
    would silently replace the earlier, so each flow holds this around its run.
    Conversations do not wait for one another. In-process is enough: every
    flow runs in the scheduler."""
    return _turns.setdefault(conversation.pk, threading.Lock())


def tracker_of(job) -> Tracker:
    if job.tracker is None:
        raise ValueError(f"job {job.name} has no tracker")
    return job.tracker


def outcome(result: AgentResult, done: str, failed: bool = False) -> dict:
    """The run as the dispatcher records it: the summary (what was filed, then the
    agent's closing words), the cost, the session, and whether the run failed.
    A billing wall or a CLI error fails the run whatever the text says; `failed`
    is a flow's own verdict on top (a research session that judged nothing)."""
    failed = failed or result.is_error or result.is_billing_abort
    prefix = "billing: " if result.is_billing_abort else "error: " if failed else done
    return {"summary": prefix + result.text[:500], "cost_usd": result.cost_usd,
            "session_id": result.session_id, "failed": failed}
