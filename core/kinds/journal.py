"""Anything a person reports and wants kept in a form that can be counted: hours of sleep, what was spent, what
was on somebody's mind and whether it came true.

The one kind whose entries have no shape of their own here. The subject names the fields, each with its type,
and an observation of the journal is one entry, checked against them. So "track X" needs no code for any X that
is told and not looked up; what is looked up on the web is a topic.

An entry is never edited. One that was wrong, or that something is added to later, is replaced by another that
names it (`{"replaces": id, ...only what changes}`): the entry is stored whole, with the fields it did not name
carried over, and the older one no longer counts. `{"retracts": id}` takes one back and puts nothing in its place.

A journal is not judged, has no schedule and raises no alert."""
import re

from core.kinds import iso_day, validate

VIEW = "journal"
VIEW_PARAMS = ("observation",)
LEVELS = ()

SUBJECT_SCHEMA = {"fields": (list, True)}
FIELD_SCHEMA = {
    "name": (str, True),       # what an entry, a query and a component call it
    "type": (str, True),       # one of TYPES
    "label": (str, False),     # the word above it on the screen, in the admin's language; left out, the name
    "unit": (str, False),      # number only: what it is counted in
    "min": (float, False),     # number only
    "max": (float, False),     # number only
    "options": (list, False),  # text only: the words it may be, when it is one of a few
    "required": (bool, False), # no entry without it
}
# A date is kept as the text YYYY-MM-DD, which sorts and compares as the day does.
TYPES = {"number": float, "text": str, "bool": bool, "date": str}
ONLY_FOR = {"unit": "number", "min": "number", "max": "number", "options": "text"}
MOST_FIELDS = 12
NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,29}")
LONGEST_LABEL, LONGEST_UNIT = 40, 20

# What an entry says of an older one. No field may take these names.
RETRACTS, REPLACES = "retracts", "replaces"


def jobs(subject: dict) -> tuple[dict, ...]:
    return ()


def _field(given, place: int) -> dict:
    label = f"subject.fields[{place}]"
    field = {key: value for key, value in validate(given, FIELD_SCHEMA, label).items() if value is not None}
    if not NAME_RE.fullmatch(field["name"]) or field["name"] in (RETRACTS, REPLACES):
        raise ValueError(f"{label}.name must be lowercase latin letters, digits and _, 30 at most, and not {RETRACTS} or {REPLACES}; "
                         "the word for the screen, in any language, is its label")
    if field["type"] not in TYPES:
        raise ValueError(f"{label}.type must be one of {', '.join(TYPES)}")
    for key, wanted in ONLY_FOR.items():
        if key in field and field["type"] != wanted:
            raise ValueError(f"{label}.{key} is for a {wanted} field, and {field['name']} is {field['type']}")
    for key, longest in (("label", LONGEST_LABEL), ("unit", LONGEST_UNIT)):
        if key in field and not 1 <= len(field[key].strip()) <= longest:
            raise ValueError(f"{label}.{key} must have 1 to {longest} characters")
    if "min" in field and "max" in field and field["min"] > field["max"]:
        raise ValueError(f"{label}: min is larger than max")
    options = field.get("options")
    if options is not None and (not options or not all(isinstance(word, str) and word.strip() for word in options) or len(set(options)) < len(options)):
        raise ValueError(f"{label}.options must be a list of different words")
    return field


def validate_subject(subject: dict) -> dict:
    given = validate(subject, SUBJECT_SCHEMA, "subject")["fields"]
    if not 1 <= len(given) <= MOST_FIELDS:
        raise ValueError(f"subject.fields must be a list of 1 to {MOST_FIELDS} fields")
    fields = [_field(each, place) for place, each in enumerate(given)]
    names = [field["name"] for field in fields]
    if len(set(names)) < len(names):
        raise ValueError("subject.fields names a field twice")
    return {"fields": fields}


def check_change(tracker, subject: dict) -> None:
    """Refuses new fields that would change what the entries already say: a field that entries hold keeps its name,
    its type and its unit. All the rest of it may change, and fields may be added."""
    after = {field["name"]: field for field in subject["fields"]}
    for field in tracker.subject["fields"]:
        name, now = field["name"], after.get(field["name"])
        if now and all(now.get(key) == field.get(key) for key in ("type", "unit")):
            continue
        if tracker.observations.counted().filter(payload__has_key=name).exists():
            raise ValueError(f"entries of {tracker.slug} already hold {name!r}, so it keeps its name, its type and its unit; "
                             "add a field beside it, or open another journal")


def payload_fields(subject: dict) -> dict[str, type]:
    """What an entry of this journal holds, as kinds.fields says it of a kind."""
    return {field["name"]: TYPES[field["type"]] for field in subject["fields"]}


def _check_value(field: dict, value) -> None:
    label = f"payload.{field['name']}"
    if field["type"] == "date":
        iso_day(value, label)
    for key, wrong in (("min", lambda least: value < least), ("max", lambda most: value > most)):
        if key in field and wrong(field[key]):
            raise ValueError(f"{label} must be {'at least' if key == 'min' else 'at most'} {field[key]:g}, got {value!r}")
    if "options" in field and value not in field["options"]:
        raise ValueError(f"{label} must be one of {', '.join(field['options'])}, got {value!r}; a new word is added to the field with update_tracker")


def entry(tracker, payload: dict) -> dict:
    """The payload of one entry as stored: checked against the journal's own fields and, when it replaces an
    older entry, with what it does not name taken from that one."""
    older = {key: payload[key] for key in (RETRACTS, REPLACES) if isinstance(payload, dict) and key in payload}
    for key, pk in older.items():
        if not isinstance(pk, int) or isinstance(pk, bool) or not tracker.observations.counted().filter(pk=pk).exists():
            raise ValueError(f"payload.{key} must be the id of an entry of {tracker.slug} that still counts, got {pk!r}")
    if RETRACTS in older:
        if len(payload) > 1:
            raise ValueError(f"payload.{RETRACTS} stands alone; to put another entry in its place use {REPLACES}")
        return older
    fields = {field["name"]: field for field in tracker.subject["fields"]}
    given = {key: value for key, value in payload.items() if key != REPLACES} if older else payload
    validate(given, {name: (TYPES[field["type"]], False) for name, field in fields.items()}, "payload")
    if older:
        before = tracker.observations.get(pk=older[REPLACES]).payload
        given = {**{key: value for key, value in before.items() if key != REPLACES}, **given}
    values = {name: value for name, value in given.items() if value is not None}   # null: he did not say, or it is taken off
    missing = [name for name, field in fields.items() if field.get("required") and name not in values]
    if missing or not values:
        raise ValueError(f"an entry of {tracker.slug} needs {', '.join(missing) or 'at least one of ' + ', '.join(fields)}; when he did not say it, ask")
    for name, value in values.items():
        _check_value(fields[name], value)
    return {**values, **older}


def validate_state(state: dict, previous=None) -> dict:
    raise ValueError("a journal is not judged: file each entry with record_observation")


def alert_for(tracker, previous, new) -> None:
    return None
