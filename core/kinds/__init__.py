"""The tracker kinds: one module per kind, found by name.

A kind owns the shape of a tracker's subject, of its observations' payload and
of its assessments' state; its ordered LEVELS (coolest first); the prompts that
collect and judge for it; the rule that turns a new assessment into an alert
(alert_for); the jobs a tracker of that kind gets, from its subject (jobs); and
the numbers it offers, if it has any (MEASURES: where each is kept). VIEW_PARAMS
names what a focus can point at inside the kind's view.
One kind, `journal`, leaves the shape of its payload to each tracker, whose subject names the fields
(payload_fields, entry, check_change).
Adding a kind is a code change; adding a tracker of an existing kind is rows."""
import datetime
import re
from importlib import import_module

from scheduler import crontab

NAMES = ("topic", "country_risk", "stock", "practice", "campaign", "journal")
# The two kinds of Guy's own life; they share a screen and have no schedule.
LIFE = ("practice", "campaign")
# What only the admin's own sessions may know of (agent.tools._trackers).
PRIVATE = (*LIFE, "journal")
# The kinds where an observation can take an older one back (core.models.Observations.counted).
TAKEN_BACK = ("practice", "journal")

# Cadence words the agent may use, as crontab in settings.TIME_ZONE.
CADENCES = {
    "hourly": "0 * * * *",
    "daily": "0 7 * * *",
    "weekly": "0 7 * * mon",
}


def schedule_of(cadence: str) -> str:
    """The crontab of a cadence: one of the words, or a crontab of its own, hourly at most
    since every run is a session."""
    if cadence in CADENCES:
        return CADENCES[cadence]
    try:
        schedule = crontab.check(cadence)
        if not schedule.split()[0].isdigit():
            raise ValueError("a tracker runs once an hour at most, so the minute is one number")
    except ValueError as problem:
        raise ValueError(f"cadence must be one of {', '.join(CADENCES)}, or a crontab: {problem}")
    return schedule


def choices() -> list[tuple[str, str]]:
    return [(name, name) for name in NAMES]


def get(name: str):
    if name not in NAMES:
        raise ValueError(f"unknown tracker kind {name!r}; known: {', '.join(NAMES)}")
    return import_module(f"core.kinds.{name}")


def fields(name: str) -> dict[str, dict[str, type]]:
    """What the JSON of a kind's rows holds, by its own schemas: subject, payload and state, each a field and its
    type. A kind whose state is nested, or has no schema of this form, names the fields itself (STATE_FIELDS).
    A journal's payload is each tracker's own (its payload_fields) and is not here."""
    module = get(name)
    plain = {holder: {field: expected for field, (expected, _) in getattr(module, f"{holder.upper()}_SCHEMA", {}).items()}
             for holder in ("subject", "payload", "state")}
    return {**plain, "state": getattr(module, "STATE_FIELDS", plain["state"])}


def iso_day(value, label: str) -> datetime.date:
    """A calendar day written YYYY-MM-DD, and nothing looser: a date the model
    wrote as '10/11' must be refused, not guessed."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"{label} must be a YYYY-MM-DD date, got {value!r}")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{label} is not a real date: {value!r}")


def short_day(day: datetime.date) -> str:
    """'Nov 9': how the life board writes a day."""
    return f"{day:%b} {day.day}"


def validate(values: dict, schema: dict[str, tuple[type, bool]], label: str) -> dict:
    """Check a JSON dict against {field: (type, required)}. Unknown keys are an
    error, not ignored: a silently dropped key is how a $16 run happened in the
    investment engine (a misspelled param nobody noticed)."""
    if not isinstance(values, dict):
        raise ValueError(f"{label} must be an object")
    unknown = set(values) - set(schema)
    if unknown:
        raise ValueError(f"{label} has unknown fields: {', '.join(sorted(unknown))}")
    for field, (expected_type, required) in schema.items():
        if field not in values:
            if required:
                raise ValueError(f"{label} is missing required field {field!r}")
            continue
        value = values[field]
        if value is None and not required:
            continue
        if expected_type in (int, float):
            # bool is an int to Python; a severity of True is not a severity.
            fits = isinstance(value, (int, float) if expected_type is float else int) and not isinstance(value, bool)
        else:
            fits = isinstance(value, expected_type)
        if not fits:
            raise ValueError(f"{label}.{field} must be {expected_type.__name__}, got {type(value).__name__}")
    return values


def level_change_alert(tracker, previous, new) -> str | None:
    """The alert rule every kind shares: a level change is told to Guy, the same
    level again is not. A tracker with no judgment yet counts as the coolest level."""
    before = previous.level if previous else get(tracker.kind).LEVELS[0]
    if before == new.level:
        return None
    return f"{tracker.title}: {before} → {new.level}. {new.reason}"
