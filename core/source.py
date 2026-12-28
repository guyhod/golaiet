"""Where a component's content comes from: values that Golaiet wrote, or a query on what is recorded.

Both read as one shape, the one core/query.py describes, so that a component type does not know which it
was given. Written values are a small table that stands still: the day they were written is kept with them
and shown, since nothing else says how old they are. A query is read again each time the page is."""
from django.utils import timezone

from core import query
from core.models import Tracker

MOST_WRITTEN_ROWS, LONGEST_CELL = 200, 500

SOURCE = {
    "query": "a query as describe_data explains it and run_query runs it, read again every time the page is",
    "values": '{"columns": [names], "rows": [[a cell for each column], ...]}: figures or words that you write yourself and '
              "that stand still; the screen shows when they were written",
}


def check(source, known) -> dict:
    """The source as stored, or a refusal. known: the trackers the one who asks may name."""
    if not isinstance(source, dict) or len(source) != 1 or not set(source) <= set(SOURCE):
        raise ValueError("source must be an object with one key: query, or values")
    if "query" in source:
        return {"query": query.check(source["query"], known)}
    return {"values": _check_values(source["values"]), "written_at": timezone.now().isoformat()}


def _check_values(values) -> dict:
    if not isinstance(values, dict) or set(values) != {"columns", "rows"}:
        raise ValueError("source.values must be an object with columns and rows")
    columns, rows = values["columns"], values["rows"]
    if (not isinstance(columns, list) or not 1 <= len(columns) <= query.MOST_COLUMNS
            or not all(isinstance(name, str) and name.strip() and len(name) <= 40 for name in columns) or len(set(columns)) < len(columns)):
        raise ValueError(f"source.values.columns must be 1 to {query.MOST_COLUMNS} different names")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MOST_WRITTEN_ROWS:
        raise ValueError(f"source.values.rows must be 1 to {MOST_WRITTEN_ROWS} rows")
    for place, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValueError(f"source.values.rows[{place}] must be a list of {len(columns)} cells, one for each column")
        for cell in row:
            if cell is not None and not isinstance(cell, (str, int, float)) or isinstance(cell, str) and len(cell) > LONGEST_CELL:
                raise ValueError(f"source.values.rows[{place}] holds {str(cell)[:40]!r}: a cell is a text of up to {LONGEST_CELL} characters, a number, true, false or null")
    return {"columns": columns, "rows": rows}


def columns_of(stored: dict) -> list[str]:
    return stored["values"]["columns"] if "values" in stored else [column["name"] for column in stored["query"]["columns"]]


def _type_of(cells: list) -> str:
    """What a written column holds, by its cells: a column of one sort is that sort, a mixed one is text."""
    present = [cell for cell in cells if cell is not None]
    for word, types in (("bool", (bool,)), ("number", (int, float))):
        if present and all(isinstance(cell, types) and (word == "bool" or not isinstance(cell, bool)) for cell in present):
            return word
    return "text"


def read(stored: dict, known=None) -> dict:
    """What the source holds now, in the one shape. known: every tracker, unless the reader may know of fewer."""
    if "query" in stored:
        return query.run(stored["query"], Tracker.objects.all() if known is None else known)
    values = stored["values"]
    return {"columns": [{"name": name, "type": _type_of([row[place] for row in values["rows"]])} for place, name in enumerate(values["columns"])],
            "rows": [{"tracker": None, "id": None, "cells": row} for row in values["rows"]], "missing": [], "more": False}


def written(stored: dict) -> dict:
    """The source as the agent writes one, with the time of written values beside it."""
    return {**stored, "query": query.written(stored["query"])} if "query" in stored else stored
