"""The component types: one module per type, found by name.

A component on a page is a row; what it can draw is its type, and a type is code. A type's module owns
one sentence that says what it draws (DESCRIPTION), when it is the one to pick over the others (WHEN), a
configuration and a source that work once the names in <> are filled in (EXAMPLE), the configuration it takes (CONFIG: each key with a
sentence), the columns it reads off its source (NEEDS and TAKES: the ones it must have and the ones it may;
NEEDS is None for a type that takes any columns, and both are missing on a type that has no source), what a
focus can point at inside it (FOCUS), the check of a configuration (validate) and what the screen draws
for what the source holds (draw). A type whose focus points at more than its source's rows says what is there
(inside: each name of FOCUS with the values it can have now). The dashboard has a file of the same name for each,
dashboard/src/components/<type>.tsx, which only draws; a test fails when the two lists differ.
Adding a type is a code change; adding a component of an existing type is a row."""
from importlib import import_module

from core import source as sources
from core.models import Tracker

NAMES = ("number", "line", "bars", "levels", "list", "table", "text", "roadmap", "tasks")

# A page is four columns wide; a narrow screen gives every component the whole width.
WIDEST = 4
HEIGHTS = ("auto", "small", "medium", "large", "full")


def get(name: str):
    if name not in NAMES:
        raise ValueError(f"unknown component type {name!r}; known: {', '.join(NAMES)}")
    return import_module(f"core.components.{name}")


def has_source(type_module) -> bool:
    return hasattr(type_module, "NEEDS")


def _described(name: str) -> dict:
    type_module = get(name)
    described = {"type": name, "draws": type_module.DESCRIPTION, "when": type_module.WHEN, "example": type_module.EXAMPLE,
                 "config": type_module.CONFIG, "focus": type_module.FOCUS}
    if not has_source(type_module):
        return {**described, "source": "none"}
    columns = "any" if type_module.NEEDS is None else {"needed": type_module.NEEDS, "optional": type_module.TAKES}
    return {**described, "source_columns": columns}


def describe() -> dict:
    """Every type as the agent reads it before it configures one, and the two sources that fill one."""
    return {"types": [_described(name) for name in NAMES], "source": sources.SOURCE}


def _check_columns(type_name: str, type_module, names: list[str]) -> None:
    if type_module.NEEDS is None:
        return
    lacking, unknown = set(type_module.NEEDS) - set(names), set(names) - set(type_module.NEEDS) - set(type_module.TAKES)
    if lacking or unknown:
        wrong = f"lacks {', '.join(sorted(lacking))}" if lacking else f"has {', '.join(sorted(unknown))}, which it does not read"
        raise ValueError(f"the source of a {type_name} component names its columns {', '.join(type_module.NEEDS)}"
                         f" and may add {', '.join(type_module.TAKES)}; this one {wrong}")


def validate(type_name: str, config, source, known) -> tuple[dict, dict]:
    """The configuration and the source as stored, or a refusal that says what to change. known: the trackers
    the one who asks may name. A source that was stored before and is given as it is (`written_at` and all)
    is taken as it is; the component is drawn once, so what could not be drawn is refused here."""
    type_module = get(type_name)
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    given = {name: value for name, value in config.items() if value is not None}
    unknown = set(given) - set(type_module.CONFIG)
    if unknown:
        raise ValueError(f"a {type_name} component does not take {', '.join(sorted(unknown))}; it takes {', '.join(type_module.CONFIG) or 'no config'}")
    if not has_source(type_module):
        if source:
            raise ValueError(f"a {type_name} component has no source: what it shows is in its config")
        return type_module.validate(given, []), {}
    if not source:
        raise ValueError(f"a {type_name} component needs a source: query, or values")
    names = sources.columns_of(source)
    _check_columns(type_name, type_module, names)
    stored = type_module.validate(given, names)
    type_module.draw(stored, _read(source, known))
    return stored, source


def validate_focus(component, params: dict) -> dict:
    """What a focus points at inside a component, checked: a name the type does not know, or a row or a part
    that the component does not show now, would mark nothing."""
    type_module = get(component.type)
    unknown = set(params) - set(type_module.FOCUS)
    if unknown:
        raise ValueError(f"inside a {component.type} component a focus takes {', '.join(type_module.FOCUS) or 'nothing'}, not {', '.join(sorted(unknown))}")
    if params and hasattr(type_module, "inside"):
        there = type_module.inside(component.config, _read(component.source))
        for name, value in params.items():
            if value not in there[name]:
                raise ValueError(f"{value!r} is not a {name} that this component shows now; there is: {', '.join(there[name]) or 'none'}")
    elif params:
        rows = sources.read(component.source)["rows"]
        for name, value in params.items():
            if value not in [row["id" if name == "observation" else "tracker"] for row in rows]:
                raise ValueError(f"{value} is not among the rows this component shows now; focus on its tracker instead")
    return params


def validate_size(width, height) -> None:
    if not isinstance(width, int) or isinstance(width, bool) or not 1 <= width <= WIDEST:
        raise ValueError(f"width must be a whole number of columns from 1 to {WIDEST}")
    if height not in HEIGHTS:
        raise ValueError(f"height must be one of {', '.join(HEIGHTS)}")


def _read(source: dict, known=None) -> dict:
    """What the source holds, each row's cells by the names of their columns and its tracker with what the
    screen needs to open it."""
    result = sources.read(source, known)
    names = [column["name"] for column in result["columns"]]
    slugs = {row["tracker"] for row in result["rows"] if row["tracker"]}
    trackers = {tracker.slug: tracker for tracker in Tracker.objects.filter(slug__in=slugs)}
    rows = [{"id": row["id"], "tracker": trackers.get(row["tracker"]), "cells": dict(zip(names, row["cells"]))} for row in result["rows"]]
    return {**result, "rows": rows, "opened": [{"slug": slug, "view": tracker.view} for slug, tracker in trackers.items()]}


def draw(component) -> dict:
    """What the screen draws for a component. `data` is in the type's own shape, `trackers` are the ones a click
    in it can open, and `empty` says that the source holds no rows yet. What its reader has to know of the source
    comes beside it: when written values were written, which trackers it names that are gone, and whether the
    limit cut it. A row that cannot be drawn (a type this code does not have, a configuration written around the
    check) comes back with `error`, so that one such row does not take the page with it."""
    drawn = {"data": None, "trackers": [], "empty": False, "error": None, "written_at": None, "missing": [], "more": False}
    try:
        type_module = get(component.type)
        if not has_source(type_module):
            return {**drawn, "data": type_module.draw(component.config, None)}
        result = _read(component.source)
        return {**drawn, "data": type_module.draw(component.config, result), "trackers": result["opened"], "empty": not result["rows"],
                "written_at": component.source.get("written_at"), "missing": result["missing"], "more": result["more"]}
    except (ValueError, KeyError) as problem:
        return {**drawn, "error": str(problem)}
