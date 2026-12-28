"""The component types: one module per type, found by name.

A component on a page is a row; what it can draw is its type, and a type is code. A type's module owns
one sentence that says what it draws (DESCRIPTION), the configuration it takes (CONFIG: each key with a
sentence), what a focus can point at inside it (FOCUS), the check of a configuration (validate) and what
the screen draws for one (draw). The dashboard has a file of the same name for each,
dashboard/src/components/<type>.tsx, which only draws; a test fails when the two lists differ.
Adding a type is a code change; adding a component of an existing type is a row."""
from importlib import import_module

NAMES = ("number", "line", "bars", "levels", "list")

# A page is four columns wide; a narrow screen gives every component the whole width.
WIDEST = 4
HEIGHTS = ("auto", "small", "medium", "large", "full")


def get(name: str):
    if name not in NAMES:
        raise ValueError(f"unknown component type {name!r}; known: {', '.join(NAMES)}")
    return import_module(f"core.components.{name}")


def describe() -> list[dict]:
    """Every type as the agent reads it before it configures one."""
    return [{"type": name, "draws": get(name).DESCRIPTION, "config": get(name).CONFIG, "focus": get(name).FOCUS}
            for name in NAMES]


def validate(type_name: str, config, known) -> dict:
    """The configuration as stored, defaults filled in, or a refusal that says what to change.
    known: the trackers the one who asks may name."""
    type_module = get(type_name)
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    given = {name: value for name, value in config.items() if value is not None}
    unknown = set(given) - set(type_module.CONFIG)
    if unknown:
        raise ValueError(f"a {type_name} component does not take {', '.join(sorted(unknown))}; it takes {', '.join(type_module.CONFIG)}")
    return type_module.validate(given, known)


def validate_focus(type_name: str, config: dict, params: dict) -> dict:
    """What a focus points at inside a component, checked: a name the type does not know would show nothing."""
    type_module = get(type_name)
    unknown = set(params) - set(type_module.FOCUS)
    if unknown:
        raise ValueError(f"inside a {type_name} component a focus takes {', '.join(type_module.FOCUS) or 'nothing'}, not {', '.join(sorted(unknown))}")
    return type_module.validate_focus(config, params) if params else params


def validate_size(width, height) -> None:
    if not isinstance(width, int) or isinstance(width, bool) or not 1 <= width <= WIDEST:
        raise ValueError(f"width must be a whole number of columns from 1 to {WIDEST}")
    if height not in HEIGHTS:
        raise ValueError(f"height must be one of {', '.join(HEIGHTS)}")


def draw(type_name: str, config: dict) -> dict:
    """What the screen draws for a component: `data` in the type's own shape, and `empty` when nothing is
    recorded yet for it to show. A row that cannot be drawn (a type this code does not have, a configuration
    written around the check) comes back with `error`, so that one such row does not take the page with it."""
    try:
        data = get(type_name).draw(config)
    except (ValueError, KeyError) as problem:
        return {"data": None, "empty": False, "error": str(problem)}
    return {"data": data, "empty": get(type_name).empty(data), "error": None}
