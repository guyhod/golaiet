"""A filtered query over what is recorded, written as data: which rows, narrowed how, which columns.

The agent writes one to fill a component (core/source.py) and to look something up (run_query). It is a
description and not SQL: `check` refuses anything it does not know, in words that say what there is, and
`run` builds it with Django's query layer alone. Rows are read each time, so what is drawn from a query
cannot go stale beside the trackers. docs/ARCHITECTURE.md, section 3, has the grammar.

Every result has one shape: the columns with their types, the rows (each with the tracker it is about,
when it is about one), the names of trackers that no longer exist, and whether the limit cut it."""
import json
from datetime import timedelta

from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields.array import IndexTransform
from django.db.models import Avg, Case, Count, F, FloatField, Func, JSONField, Max, Min, OuterRef, Q, Subquery, Sum, TextField, Value, When
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.db.models.functions import Cast, Coalesce, NullIf, Trunc, TruncDate
from django.db.models.lookups import Exact
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core import kinds
from core.models import Alert, Assessment, Observation, Tracker

DEFAULT_ROWS, MOST_ROWS = 100, 5000
MOST_COLUMNS, MOST_FILTERS, MOST_DAYS = 12, 12, 3660
KEYS = ("from", "trackers", "where", "columns", "group", "order", "limit")
GROUP_KEYS = ("by", "bucket", "take")
BUCKETS = ("hour", "day", "week", "month")
TAKES = {"last": "the newest value", "first": "the oldest", "count": "how many", "sum": "added up", "avg": "the average",
         "min": "the smallest", "max": "the largest"}
OPS = {"eq": "equal", "ne": "not equal, or missing", "in": "one of a list", "gt": "greater", "gte": "greater or equal", "lt": "less",
       "lte": "less or equal", "contains": "the text holds these words", "exists": "there is a value (false: there is none)",
       "since_days": "a time in the last so many days"}
ORDERED = ("gt", "gte", "lt", "lte")

# Each table, the time its rows are ordered and bucketed by, and its own columns. Beside these a row has its
# tracker's columns, its tracker's subject fields and, by table, the kind's payload, state and numbers.
MODELS = {"observations": Observation, "assessments": Assessment, "alerts": Alert, "trackers": Tracker}
TIMES = {"observations": "observed_at", "assessments": "at", "alerts": "created_at", "trackers": "created_at"}
OWN = {
    "observations": {"observed_at": "time", "summary": "text", "source_url": "text", "created_at": "time"},
    "assessments": {"at": "time", "reason": "text"},
    "alerts": {"created_at": "time", "level": "text", "text": "text", "delivered_at": "time"},
    # The newest observation's time and the latest judgment's.
    "trackers": {"observed_at": "time", "judged_at": "time"},
}
TRACKER = {"tracker.slug": "text", "tracker.title": "text", "tracker.kind": "text", "tracker.status": "text", "tracker.created_at": "time"}
TYPE_WORDS = {str: "text", int: "number", float: "number", bool: "bool"}
# What a trackers row says of each number its kind offers.
OF_A_NUMBER = {"latest": "its latest value", "previous": "the last value of an earlier day than the latest one's", "change": "latest less previous"}


# ---------------- which fields there are ----------------

def numbers(kind_names) -> dict[str, list[tuple[str, dict]]]:
    """Each number that these kinds offer (their MEASURES), with the kinds that offer it and where each keeps it."""
    offered: dict[str, list[tuple[str, dict]]] = {}
    for kind in kind_names:
        for name, measure in getattr(kinds.get(kind), "MEASURES", {}).items():
            offered.setdefault(name, []).append((kind, measure))
    return offered


def declared(trackers) -> dict[str, dict[str, type]]:
    """The payload fields that trackers name for themselves (a journal's), by tracker."""
    own = [kind for kind in kinds.NAMES if hasattr(kinds.get(kind), "payload_fields")]
    return {slug: kinds.get(kind).payload_fields(subject)
            for slug, kind, subject in trackers.filter(kind__in=own).order_by("slug").values_list("slug", "kind", "subject")}


def _numbers_of(own: dict[str, dict[str, type]]) -> set[str]:
    """The names of the fields among these that hold a number."""
    return {name for shape in own.values() for name, expected in shape.items() if TYPE_WORDS[expected] == "number"}


def _of_json(shapes, holder: str) -> dict[str, str]:
    """The keys of a JSON column, over the shapes it has in several kinds and trackers, and what each holds. A key
    that is a number in one and something else in another is read as the number, and is empty where it is not one."""
    found: dict[str, str] = {}
    for shape in shapes:
        for key, expected in shape.items():
            word, name = TYPE_WORDS.get(expected, "json"), f"{holder}.{key}"
            found[name] = word if found.get(name, word) == word else "number" if "number" in (word, found[name]) else "json"
    return found


def fields(table: str, kind_names, own: dict[str, dict[str, type]]) -> dict[str, str]:
    """Every field that a query on this table can name for trackers of these kinds, with its type. own: the
    payload fields that those trackers name for themselves, as `declared` returns them."""
    shapes = [kinds.fields(kind) for kind in kind_names]
    found = {**OWN[table], **TRACKER, **_of_json([shape["subject"] for shape in shapes], "subject")}
    if table == "observations":
        found |= _of_json([*(shape["payload"] for shape in shapes), *own.values()], "payload")
    if table in ("assessments", "trackers"):
        found |= _of_json([shape["state"] for shape in shapes], "state")
    if table == "trackers":
        found |= {f"{word}.{name}": "number" for name in sorted(_numbers_of(own)) for word in OF_A_NUMBER}
    for name, offers in numbers(kind_names).items():
        if table == "trackers":
            found |= {f"{word}.{name}": "number" for word in OF_A_NUMBER}
        elif any(f"{measure['from']}s" == table for _, measure in offers):
            found[name] = "number"
    return found


# ---------------- the check ----------------

def _object(value, label: str, keys) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    unknown = set(value) - set(keys)
    if unknown:
        raise ValueError(f"{label} has unknown keys: {', '.join(sorted(map(str, unknown)))}; it takes {', '.join(keys)}")
    return value


def _which_trackers(wanted, known) -> tuple[object, tuple]:
    """The choice of trackers as stored, and the kinds it can bring."""
    if wanted in (None, "all"):
        return "all", kinds.NAMES
    if isinstance(wanted, dict):
        kind = _object(wanted, "query.trackers", ("kind",)).get("kind")
        kinds.get(kind)
        return {"kind": kind}, (kind,)
    if not isinstance(wanted, list) or not wanted or not all(isinstance(slug, str) for slug in wanted):
        raise ValueError('query.trackers must be "all", {"kind": a kind} or a list of slugs')
    found = dict(known.filter(slug__in=wanted).values_list("slug", "kind"))
    missing = [slug for slug in wanted if slug not in found]
    if missing:
        raise ValueError(f"no tracker is named {', '.join(missing)}; list_trackers has the names")
    return list(dict.fromkeys(wanted)), tuple(sorted(set(found.values())))


def _chosen(chosen, known):
    """The trackers that a checked choice means, the archived ones among them too."""
    if isinstance(chosen, list):
        return known.filter(slug__in=chosen)
    return known.filter(**chosen) if isinstance(chosen, dict) else known


def _known_field(name, there: dict[str, str], table: str, label: str) -> str:
    if not isinstance(name, str) or name not in there:
        raise ValueError(f"{label} names {name!r}, which {table} of these trackers do not have; there is: {', '.join(sorted(there))}")
    return name


def _filter(condition, there: dict[str, str], table: str, label: str) -> dict:
    condition = _object(condition, label, ("field", "op", "value"))
    field, op, value = _known_field(condition.get("field"), there, table, f"{label}.field"), condition.get("op", "eq"), condition.get("value")
    kind = there[field]
    if op not in OPS:
        raise ValueError(f"{label}.op must be one of {', '.join(OPS)}")
    if op == "exists":
        value = True if value is None else value
        if not isinstance(value, bool):
            raise ValueError(f"{label}: exists takes true or false")
    elif op == "since_days":
        if kind != "time":
            raise ValueError(f"{label}: since_days is for a time, and {field} is {kind}")
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MOST_DAYS:
            raise ValueError(f"{label}: since_days takes a whole number of days from 1 to {MOST_DAYS}")
    elif op == "contains":
        if not isinstance(value, str) or not value.strip() or kind in ("time", "number"):
            raise ValueError(f"{label}: contains looks for words in a text")
    else:
        if op in ORDERED and kind in ("bool", "json"):
            raise ValueError(f"{label}: {op} needs a number, a text or a time, and {field} is {kind}")
        values = value if op == "in" else [value]
        if op == "in" and (not isinstance(value, list) or not value):
            raise ValueError(f"{label}: in takes a list of values")
        for each in values:
            _fits(each, kind, f"{label}: {field}")
    return {"field": field, "op": op, "value": value}


def _fits(value, kind: str, label: str) -> None:
    if kind == "time":
        _moment(value, label)
    elif kind == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        raise ValueError(f"{label} is a number, got {value!r}")
    elif kind == "text" and not isinstance(value, str):
        raise ValueError(f"{label} is a text, got {value!r}")
    elif kind == "bool" and not isinstance(value, bool):
        raise ValueError(f"{label} is true or false, got {value!r}")
    elif not isinstance(value, (str, int, float, bool)):
        raise ValueError(f"{label} is compared with one text, number, true or false, got {value!r}")


def _moment(value, label: str):
    """A time a person wrote: an ISO date (its midnight) or datetime, in the stack's time zone unless it says."""
    try:
        parsed = parse_datetime(value if "T" in value or " " in value.strip() else f"{value}T00:00")
    except (TypeError, ValueError, AttributeError):
        parsed = None
    if parsed is None:
        raise ValueError(f"{label} is a time: an ISO date or datetime, got {value!r}")
    return parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed)


def _group(group, there: dict[str, str], table: str) -> dict:
    group = _object(group, "query.group", GROUP_KEYS)
    by, bucket, take = group.get("by") or [], group.get("bucket"), group.get("take", "last")
    if not isinstance(by, list) or not (by or bucket):
        raise ValueError("query.group needs by (a list of fields), bucket, or both")
    if bucket is not None and bucket not in BUCKETS:
        raise ValueError(f"query.group.bucket must be one of {', '.join(BUCKETS)}")
    if take not in TAKES:
        raise ValueError(f"query.group.take must be one of {', '.join(TAKES)}")
    checked = {"by": [_known_field(field, there, table, "query.group.by") for field in by], "take": take}
    return {**checked, "bucket": bucket} if bucket else checked


def _column(name: str, wanted, there: dict[str, str], table: str, group: dict | None) -> dict:
    """One column as stored: its field and, in a grouped query, what is taken of the group's values."""
    label = f"query.columns.{name}"
    wanted = _object({"field": wanted} if isinstance(wanted, str) else wanted, label, ("field", "take"))
    if group and group.get("bucket"):
        there = {**there, "bucket": "time"}
    field = _known_field(wanted.get("field"), there, table, label)
    if group is None:
        if "take" in wanted:
            raise ValueError(f"{label}: take is for a query with group")
        return {"field": field}
    if field == "bucket" or field in group["by"]:
        return {"field": field}
    take = wanted.get("take", group["take"])
    if take not in TAKES:
        raise ValueError(f"{label}.take must be one of {', '.join(TAKES)}")
    if take in ("sum", "avg") and there[field] != "number" or take in ("min", "max") and there[field] not in ("number", "time"):
        raise ValueError(f"{label}: {take} needs a number{'' if take in ('sum', 'avg') else ' or a time'}, and {field} is {there[field]}")
    return {"field": field, "take": take}


def check(query, known) -> dict:
    """The query as stored, defaults filled in, or a refusal that says what there is instead.
    known: the trackers the one who asks may name."""
    query = _object(query, "query", KEYS)
    table = query.get("from")
    if table not in MODELS:
        raise ValueError(f"query.from must be one of {', '.join(MODELS)}")
    chosen, kind_names = _which_trackers(query.get("trackers"), known)
    there = fields(table, kind_names, declared(_chosen(chosen, known)))
    where = query.get("where") or []
    if not isinstance(where, list) or len(where) > MOST_FILTERS:
        raise ValueError(f"query.where must be a list of conditions, {MOST_FILTERS} at most")
    checked = {"from": table, "trackers": chosen,
               "where": [_filter(condition, there, table, f"query.where[{place}]") for place, condition in enumerate(where)]}
    group = _group(query["group"], there, table) if query.get("group") else None
    columns = query.get("columns")
    if not isinstance(columns, dict) or not 1 <= len(columns) <= MOST_COLUMNS or not all(name.strip() and len(name) <= 40 for name in columns):
        raise ValueError(f"query.columns must be an object of 1 to {MOST_COLUMNS} columns: a name, and the field it shows")
    # A list and not an object: a JSON column of the database keeps no order of keys, and a table's columns have one.
    checked["columns"] = [{"name": name, **_column(name, wanted, there, table, group)} for name, wanted in columns.items()]
    if group:
        checked["group"] = group
    order = query.get("order") or []
    if not isinstance(order, list) or not all(isinstance(name, str) and name.removeprefix("-") in columns for name in order):
        raise ValueError(f"query.order must be a list of columns, with - before one for largest first; the columns are {', '.join(columns)}")
    limit = query.get("limit", DEFAULT_ROWS)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MOST_ROWS:
        raise ValueError(f"query.limit must be a whole number from 1 to {MOST_ROWS}")
    return {**checked, "order": order, "limit": limit}


def written(checked: dict) -> dict:
    """A stored query as the agent writes one, so that it can read it back, change it and send it."""
    columns = {column["name"]: {"field": column["field"], "take": column["take"]} if "take" in column else column["field"]
               for column in checked["columns"]}
    return {**checked, "columns": columns}


# ---------------- the run ----------------

def _type_of(expression) -> Func:
    return Func(expression, function="jsonb_typeof", output_field=TextField())


def _inside(path: str, holder: str, form: str):
    """What a JSON column holds under a path: as JSON, as text, or as a number (null when it is not one)."""
    *above, last = path.split(".")
    reached = holder
    for key in above:
        reached = KeyTransform(key, reached)
    value = KeyTransform(last, reached)
    if form == "json":   # a JSON null is a value that is not there
        return NullIf(value, Cast(Value("null"), JSONField()), output_field=JSONField())
    if form == "text":
        return KeyTextTransform(last, reached)
    return Case(When(Exact(_type_of(value), Value("number")), then=Cast(KeyTextTransform(last, reached), FloatField())), output_field=FloatField())


def _number_rows(name: str, table: str, tracker_kind: str, own=frozenset()):
    """A number of the kinds as a field of the rows it is kept in: null on a row that does not carry it. own: the
    numbers that trackers name for themselves, when those are meant too."""
    whens = [When(Q(**{tracker_kind: kind}, **{f"payload__{key}": value for key, value in measure.get("only", {}).items()}),
                  then=_inside(measure["field"], "payload" if table == "observations" else "state", "number"))
             for kind, measure in numbers(kinds.NAMES).get(name, ()) if f"{measure['from']}s" == table]
    if name in own and table == "observations":
        whens += [When(**{tracker_kind: kind}, then=_inside(name, "payload", "number")) for kind in kinds.NAMES if hasattr(kinds.get(kind), "payload_fields")]
    return Case(*whens, output_field=FloatField())


def _newest(name: str, wanted: str, own, before: str | None = None):
    """Of a tracker's rows that carry this number: the newest one's value or time, before a day when one is given."""
    found = []
    kept_in = {f"{measure['from']}s" for _, measure in numbers(kinds.NAMES).get(name, ())} | ({"observations"} if name in own else set())
    for table in sorted(kept_in):
        time = TIMES[table]
        rows = Observation.objects.counted() if name in own and table == "observations" else MODELS[table].objects.all()
        rows = rows.filter(tracker=OuterRef("pk")).annotate(_n=_number_rows(name, table, "tracker__kind", own)).filter(_n__isnull=False)
        if before:
            rows = rows.annotate(_d=TruncDate(time, tzinfo=timezone.get_current_timezone())).filter(_d__lt=OuterRef(before))
        found.append(Subquery(rows.order_by(f"-{time}", "-pk").values("_n" if wanted == "value" else time)[:1]))
    return Coalesce(*found) if len(found) > 1 else found[0]


def _expression(field: str, table: str, form: str = "json", own=frozenset()):
    """A field as Django reads it off a row of the table. form is for the fields inside JSON; own holds the
    numbers that the query's trackers name for themselves."""
    head, _, rest = field.partition(".")
    if head == "tracker":
        return F(rest if table == "trackers" else f"tracker__{rest}")
    if head == "subject":
        return _inside(rest, "subject" if table == "trackers" else "tracker__subject", form)
    if head == "payload" or head == "state" and table == "assessments":
        return _inside(rest, head, form)
    if table == "trackers":
        if head == "state":
            return Subquery(Assessment.objects.filter(tracker=OuterRef("pk")).order_by("-at", "-pk").annotate(_s=_inside(rest, "state", form)).values("_s")[:1])
        if head == "latest":
            return _newest(rest, "value", own)
        if head == "previous":
            return _newest(rest, "value", own, before=f"_day_{rest}")
        if head == "change":
            return _newest(rest, "value", own) - _newest(rest, "value", own, before=f"_day_{rest}")
        rows, time = (Observation.objects.counted(), "observed_at") if field == "observed_at" else (Assessment.objects, "at")
        return Subquery(rows.filter(tracker=OuterRef("pk")).order_by(f"-{time}", "-pk").values(time)[:1])
    if field in numbers(kinds.NAMES):
        return _number_rows(field, table, "tracker__kind")
    return F(field)


def _in_json(field: str) -> bool:
    return field.partition(".")[0] in ("payload", "state", "subject")


def _condition(rows, place: int, condition: dict, table: str, kind: str, own):
    """The rows narrowed by one condition."""
    name, op, value = f"_w{place}", condition["op"], condition["value"]
    form = "json"
    if _in_json(condition["field"]):
        form = "number" if kind == "number" and op not in ("exists",) else "text" if kind == "text" or op == "contains" else "json"
    rows = rows.annotate(**{name: _expression(condition["field"], table, form, own)})
    if op == "exists":
        missing = Q(**{f"{name}__isnull": True})
        if kind == "text" and not _in_json(condition["field"]):   # a text column holds an empty text for none
            missing |= Q(**{name: ""})
        return rows.exclude(missing) if value else rows.filter(missing)
    if op == "since_days":
        return rows.filter(**{f"{name}__gte": timezone.now() - timedelta(days=value)})
    if op == "contains":
        return rows.filter(**{f"{name}__icontains": value})
    if kind == "time":
        value = [_moment(each, "") for each in value] if op == "in" else _moment(value, "")
    if op == "in" and form == "json" and _in_json(condition["field"]):
        any_of = Q()
        for each in value:
            any_of |= Q(**{name: each})
        return rows.filter(any_of)
    if op == "ne":
        return rows.filter(Q(**{f"{name}__isnull": True}) | ~Q(**{name: value}))
    return rows.filter(**{f"{name}__{'exact' if op == 'eq' else op}": value})


def _taken(rows, name: str, column: dict, table: str, kind: str, own):
    """The rows with one column of a grouped query as an aggregate of the group."""
    take, source = column["take"], f"_v{name}"
    form = "number" if kind == "number" else "json"
    rows = rows.annotate(**{source: _expression(column["field"], table, form, own)})
    there = Q(**{f"{source}__isnull": False})
    if take in ("last", "first"):
        newest = "-" if take == "last" else ""
        listed = ArrayAgg(source, order_by=(f"{newest}{TIMES[table]}", f"{newest}pk"), filter=there)
        output = rows.query.annotations[source].output_field
        return rows, IndexTransform(1, output, listed)
    return rows, {"count": Count, "sum": Sum, "avg": Avg, "min": Min, "max": Max}[take](source, filter=there)


def _base(checked: dict, known):
    """The rows of the query's table that belong to its trackers."""
    table, chosen = checked["from"], checked["trackers"]
    trackers = _chosen(chosen, known)
    if not isinstance(chosen, list):   # a tracker that was put away is drawn only where it is named
        trackers = trackers.exclude(status=Tracker.Status.ARCHIVED)
    if table == "trackers":
        return trackers
    rows = Observation.objects.counted() if table == "observations" else MODELS[table].objects.all()
    return rows.filter(tracker__in=trackers)


def _cell(value):
    """A value as a cell holds it: a text, a number, a time, true or false, or nothing."""
    if isinstance(value, float):
        return float(f"{value:.10g}")   # 3.7 - 3.6 is 0.10000000000000009 to the machine
    if isinstance(value, list) and all(isinstance(each, (str, int, float)) for each in value):
        return ", ".join(map(str, value))
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value


def run(checked: dict, known) -> dict:
    """The rows of a query that `check` returned, among the trackers that the one who asks may know of."""
    table, group, columns = checked["from"], checked.get("group"), checked["columns"]
    chosen = checked["trackers"]
    kind_names = tuple(set(known.filter(slug__in=chosen).values_list("kind", flat=True))) if isinstance(chosen, list) \
        else (chosen["kind"],) if isinstance(chosen, dict) else kinds.NAMES
    declared_by_chosen = declared(_chosen(chosen, known))
    own = _numbers_of(declared_by_chosen)
    there = {**fields(table, kinds.NAMES, {}), **fields(table, kind_names, declared_by_chosen), "bucket": "time"}
    rows = _base(checked, known)
    named = [condition["field"] for condition in checked["where"]] + [column["field"] for column in columns] + (group["by"] if group else [])
    gone = sorted({field for field in named if field not in there})
    if gone:   # a journal named it, and no longer does or was deleted
        raise ValueError(f"no tracker of this query has {', '.join(gone)} any more")
    if table == "trackers":
        zone = timezone.get_current_timezone()
        for name in sorted({field.partition(".")[2] for field in named if field.startswith(("previous.", "change."))}):
            rows = rows.annotate(**{f"_day_{name}": TruncDate(_newest(name, "time", own), tzinfo=zone)})
    for place, condition in enumerate(checked["where"]):
        rows = _condition(rows, place, condition, table, there[condition["field"]], own)

    slug = "slug" if table == "trackers" else "tracker__slug"
    places = {column["name"]: f"_c{place}" for place, column in enumerate(columns)}
    kinds_of = {column["name"]: "number" if column.get("take") == "count" else there[column["field"]] for column in columns}
    if group:
        keys = {f"_g{place}": _expression(field, table, "number" if there[field] == "number" else "json", own) for place, field in enumerate(group["by"])}
        if group.get("bucket"):
            keys["_bucket"] = Trunc(TIMES[table], group["bucket"], tzinfo=timezone.get_current_timezone())
        rows = rows.annotate(**keys)
        aggregates = {}
        for column in columns:
            place = places[column["name"]]
            if "take" in column:
                rows, aggregates[place] = _taken(rows, place, column, table, there[column["field"]], own)
        rows = rows.order_by().values(*keys).annotate(**aggregates)
        for column in columns:   # a column that shows what the rows are grouped by reads the group's own key
            if "take" not in column:
                places[column["name"]] = "_bucket" if column["field"] == "bucket" else f"_g{group['by'].index(column['field'])}"
        about = f"_g{group['by'].index('tracker.slug')}" if "tracker.slug" in group["by"] else None
        order = ["-_bucket"] if group.get("bucket") else []
        order += [key for key in keys if key != "_bucket"]
    else:
        rows = rows.annotate(**{places[column["name"]]: _expression(column["field"], table, "number" if there[column["field"]] == "number" else "json", own)
                                for column in columns})
        about = slug
        order = ["title", "pk"] if table == "trackers" else [f"-{TIMES[table]}", "-pk"]
    asked = [F(places[name.removeprefix("-")]).desc(nulls_last=True) if name.startswith("-") else F(places[name]).asc(nulls_last=True)
             for name in checked["order"]]
    read = list(dict.fromkeys([*places.values(), *([about] if about else []), *([] if group else ["pk"])]))
    limit = checked["limit"]
    found = list(rows.order_by(*asked, *order).values(*read)[:limit + 1])
    missing = []
    if isinstance(chosen, list):
        still = set(known.filter(slug__in=chosen).values_list("slug", flat=True))
        missing = [each for each in chosen if each not in still]
    return {"columns": [{"name": column["name"], "type": kinds_of[column["name"]]} for column in columns],
            "rows": [{"tracker": row[about] if about else None, "id": row["pk"] if table == "observations" and not group else None,
                      "cells": [_cell(row[places[column["name"]]]) for column in columns]} for row in found[:limit]],
            "missing": missing, "more": len(found) > limit}


def describe(kind_names, known) -> dict:
    """What a query can name, for the agent: the tables with their fields by kind, and the words of the grammar.
    known: the trackers the one who asks may know of."""
    everything = {table: set(OWN[table]) | set(TRACKER) for table in MODELS}
    by_kind = {}
    for kind in kind_names:
        own = declared(known.filter(kind=kind))
        by_kind[kind] = {table: {name: word for name, word in fields(table, (kind,), own).items() if name not in everything[table]}
                         for table in MODELS if table != "alerts"}
        by_kind[kind]["levels"] = list(kinds.get(kind).LEVELS)
        if own:
            by_kind[kind]["payload_of_each"] = {slug: list(shape) for slug, shape in own.items()}
    return {"fields_of_every_kind": {table: {**OWN[table], **TRACKER} for table in MODELS}, "fields_by_kind": by_kind,
            "a_trackers_row_has": OF_A_NUMBER, "ops": OPS, "takes": TAKES, "buckets": BUCKETS,
            "limits": {"rows": MOST_ROWS, "rows_unless_said": DEFAULT_ROWS, "columns": MOST_COLUMNS}}
