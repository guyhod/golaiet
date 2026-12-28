"""The dashboard's pages as the screen reads them, and the order of the things on them.

A page and a component each have a place among their neighbours: the pages in the bar, the components on
their page. `place` numbers them from 1 whenever one is added or moved."""
from django.db import transaction

from core import components
from core.models import Component, Focus, Page


@transaction.atomic
def place(row, position: int | None) -> None:
    """Put a page in the bar, or a component on its page, at a place, 1 first, and number the rest around
    it; no position is the end."""
    neighbours = Page.objects.all() if isinstance(row, Page) else Component.objects.filter(page=row.page)
    others = list(neighbours.exclude(pk=row.pk))
    others.insert(len(others) if position is None else max(0, position - 1), row)
    for number, each in enumerate(others, start=1):
        if each.position != number:
            each.position = number
            each.save(update_fields=["position"])


def check_position(position) -> None:
    if position is not None and (not isinstance(position, int) or isinstance(position, bool) or position < 1):
        raise ValueError("position must be a whole number, 1 for the first place")


def drawn(component: Component) -> dict:
    """A component with everything the screen needs for it."""
    return {"slug": component.slug, "title": component.title, "type": component.type, "width": component.width,
            "height": component.height, "config": component.config, **components.draw(component.type, component.config)}


def board() -> list[dict]:
    """Every page in the bar's order, each with its components in theirs, ready to draw."""
    return [{"slug": page.slug, "title": page.title, "components": [drawn(component) for component in page.components.all()]}
            for page in Page.objects.prefetch_related("components")]


def focused(focus: Focus) -> dict:
    """The focus as the screen and the agent read it. A component is named with the page it is on now, so a
    component that was moved since is still found."""
    page = focus.component.page if focus.component else focus.page
    return {"tracker": focus.tracker.slug if focus.tracker else None, "component": focus.component.slug if focus.component else None,
            "page": page.slug if page else None, "view": focus.view, "view_params": focus.view_params, "note": focus.note}
