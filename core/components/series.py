"""What the types that draw numbers share: reading a number, a time and a unit off a row, and the rows of
one name as a series. Not a type of its own: it is not in NAMES."""
from datetime import datetime

from django.utils import timezone
from django.utils.dateparse import parse_datetime

AT = "the time of the value (an ISO date or datetime, in written values)"
VALUE = "the number"
NAME = "whose value it is; a series for each"
UNIT = "what the number is counted in; one component has one unit"
UNIT_CONFIG = "what the numbers are counted in, when the source has no unit column"


def unit_config(config: dict) -> dict:
    unit = config.get("unit")
    if unit is not None and (not isinstance(unit, str) or len(unit) > 20):
        raise ValueError("unit must be a word of up to 20 characters")
    return {"unit": unit} if unit else {}


def number(cell) -> float | None:
    if cell is None:
        return None
    if isinstance(cell, bool) or not isinstance(cell, (int, float)):
        raise ValueError(f"the column value must hold numbers, and it holds {str(cell)[:40]!r}")
    return cell


def moment(cell) -> datetime | None:
    if cell is None or isinstance(cell, datetime):
        return cell
    try:
        read = parse_datetime(cell if "T" in cell or " " in cell.strip() else f"{cell}T00:00")
    except (TypeError, ValueError, AttributeError):
        read = None
    if read is None:
        raise ValueError(f"the column at must hold ISO dates or datetimes, and it holds {str(cell)[:40]!r}")
    return read if timezone.is_aware(read) else timezone.make_aware(read)


def unit_of(config: dict, rows: list[dict]) -> str:
    units = sorted({row["cells"]["unit"] for row in rows if row["cells"].get("unit")})
    if len(units) > 1:
        raise ValueError(f"one component has one scale, and these are in {', '.join(map(str, units))}: make a component for each unit")
    return str(units[0]) if units else config.get("unit", "")


def points(rows: list[dict]) -> list[dict]:
    """The rows that hold a value, oldest first; without times, in the order given."""
    found = [{"at": moment(row["cells"].get("at")), "value": number(row["cells"]["value"])} for row in rows]
    found = [point for point in found if point["value"] is not None]
    return sorted(found, key=lambda point: point["at"]) if all(point["at"] for point in found) else found


def series(config: dict, rows: list[dict]) -> list[dict]:
    """A series for each name, in the order in which the names first come up by name."""
    unit = unit_of(config, rows)
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        slug = row["tracker"].slug if row["tracker"] else None
        name = row["cells"].get("name")
        groups.setdefault((str(name) if name is not None else slug or "", slug), []).append(row)
    drawn = []
    for (title, slug), own in sorted(groups.items(), key=lambda group: group[0][0]):
        found = points(own)
        drawn.append({"slug": slug, "title": title, "unit": unit, "latest": found[-1] if found else None, "points": found})
    return drawn
