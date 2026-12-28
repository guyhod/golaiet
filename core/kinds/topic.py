"""`topic`: anything described by a query the agent researches on the web —
antisemitism by region, VRAM supply and pricing, a company's hiring. The
generic kind; three of the four requests in the brief need nothing else."""
from django.utils import timezone

from core.kinds import level_change_alert, validate

VIEW = "feed"
VIEW_PARAMS = ("observation",)

# Coolest first. The dashboard orders tiles by position in this tuple.
LEVELS = ("quiet", "watch", "elevated", "critical")

SUBJECT_SCHEMA = {
    "query": (str, True),        # what to search for, in the agent's words
    "regions": (list, False),    # optional country codes or region names to split by
    "reading": (str, False),     # a number read again on every run and kept as a series, in words: "USD to ILS rate"
    "unit": (str, False),        # the reading's unit; the two come together
}

PAYLOAD_SCHEMA = {
    "region": (str, False),
    "category": (str, False),    # e.g. incident, policy, price, supply
    "severity": (int, False),    # 1 (minor) … 5 (major), the agent's call
    "figure": (float, False),    # a number the fact carries (a price, a count)
    "unit": (str, False),
    "reading": (bool, False),    # true on the tracker's own reading: figure is then the next point of its series
}

STATE_SCHEMA = {
    "level": (str, True),        # one of LEVELS
    "score": (float, False),     # 0 (nothing going on) … 100 (as bad as this topic gets), the agent's call
}

# The collect job runs at the cadence of the request ("weekly"); the judge runs
# weekly an hour after the Monday collect, so the week's findings are filed first.
ASSESS_SCHEDULE = "0 8 * * mon"
JOBS = (
    {"kind": "collect", "target": "agent.flows.collect.run"},
    {"kind": "assess", "target": "agent.flows.assess.run", "schedule": ASSESS_SCHEDULE},
)


def jobs(subject: dict) -> tuple[dict, ...]:
    return JOBS

MAX_NEW_OBSERVATIONS_PER_RUN = 10


def measures(subject: dict) -> dict[str, dict]:
    """The numbers a component can draw. A figure that news happens to carry is not one: each is of something else."""
    score = {"score": {"from": "assessment", "field": "score", "unit": ""}}
    if not subject.get("reading"):
        return score
    return {"reading": {"from": "observation", "field": "figure", "only": {"reading": True}, "unit": subject["unit"]}, **score}


def validate_subject(subject: dict) -> dict:
    subject = validate(subject, SUBJECT_SCHEMA, "subject")
    if bool((subject.get("reading") or "").strip()) != bool((subject.get("unit") or "").strip()):
        raise ValueError("subject.reading and subject.unit come together: what the number is, and what it is counted in")
    return subject


def validate_payload(payload: dict) -> dict:
    payload = validate(payload, PAYLOAD_SCHEMA, "payload")
    if payload.get("reading") and payload.get("figure") is None:
        raise ValueError("payload.reading is for a reading, and a reading has its number in payload.figure")
    return payload


def validate_state(state: dict, previous=None) -> dict:
    validate(state, STATE_SCHEMA, "state")
    if state["level"] not in LEVELS:
        raise ValueError(f"state.level must be one of {', '.join(LEVELS)}, got {state['level']!r}")
    return state


alert_for = level_change_alert


def collect_prompt(tracker, recent_observations) -> str:
    recent = "\n".join(
        f"- {observation.observed_at:%Y-%m-%d} {observation.source_url or '(no url)'}: {observation.summary}"
        for observation in recent_observations) or "- (none yet)"
    regions = tracker.subject.get("regions")
    region_line = f"Split findings by region where it matters: {', '.join(regions)}.\n" if regions else ""
    reading, reading_line = tracker.subject.get("reading"), ""
    if reading:
        reading_line = (
            f"This tracker also keeps one number as a series: {reading}, in {tracker.subject['unit']}. First, on every run, "
            "open a page that shows its current value and call record_observation once for it: observed_at "
            f"{timezone.localtime():%Y-%m-%dT%H:%M}, the page as source_url (the same page as last time is right, prefer "
            "it), a one-sentence summary, and exactly this payload: {\"figure\": the number alone, in that unit, "
            "\"reading\": true}. File it also when it has not changed. If no page shows a current value, file no reading "
            "and say so; never estimate one. Then the news, whose payload never carries reading.\n\n")
    return (
        f"You are collecting observations for the tracker \"{tracker.title}\" (slug: {tracker.slug}).\n\n"
        f"Query: {tracker.subject['query']}\n{region_line}\n"
        f"Standing brief:\n{tracker.brief}\n\n"
        f"Already recorded (do not file these again):\n{recent}\n\n{reading_line}"
        "Search the web for what is new since the most recent observation above (or the last 7 days if none). "
        "Prefer primary sources and major press. For each distinct fact worth keeping, call "
        "record_observation once with the source URL, the date it was published, a one-or-two-sentence "
        f"summary in your own words with the figure if there is one, and a payload with only these fields: "
        f"{', '.join(field for field in PAYLOAD_SCHEMA if field != 'reading')}. File at most {MAX_NEW_OBSERVATIONS_PER_RUN} observations. "
        "If nothing new was found, record nothing and say so. "
        "Finish with one short paragraph: what you filed and what you skipped."
    )


def assess_prompt(tracker, observations, previous) -> str:
    listed = "\n".join(
        f"- id {observation.pk} · {observation.observed_at:%Y-%m-%d} · {observation.summary}"
        f" ({observation.source_url or 'no url'})"
        for observation in observations) or "- (none)"
    if previous:
        previous_line = (f"Previous judgment ({previous.at:%Y-%m-%d}): level {previous.level}"
                         f"{', score ' + str(previous.state['score']) if previous.state.get('score') is not None else ''}."
                         f" Reason then: {previous.reason}")
    else:
        previous_line = "No previous judgment: this is the first."
    return (
        f"You are judging the tracker \"{tracker.title}\" (slug: {tracker.slug}).\n\n"
        f"Query: {tracker.subject['query']}\n\n"
        f"Standing brief:\n{tracker.brief}\n\n"
        f"{previous_line}\n\n"
        f"Observations filed since then (newest first):\n{listed}\n\n"
        f"Decide the level now: one of {', '.join(LEVELS)}, where {LEVELS[0]} means nothing that needs Guy's "
        f"attention and {LEVELS[-1]} means he should act or decide today. Optionally a score from 0 to 100. "
        "Then call record_assessment exactly once with state, a reason of two to four sentences that cites dates "
        "and figures from the observations, and evidence_ids listing the ids you relied on. Judge only from the "
        "observations above and the brief; never invent. Finish with one line: the level and why in a few words."
    )
