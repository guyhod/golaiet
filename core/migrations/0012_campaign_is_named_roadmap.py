"""The kind `campaign` and the view `campaign_map` are both named `roadmap` (D52), in every row that holds the
name as a value the code reads: trackers, the focus, the components and the dashboard's versions. What a person
or the agent wrote (briefs, facts, reasons, messages, a component's title and written values) keeps its words.

Rows are changed in place with `update`, so no id, time or history moves, and going back puts the old names back."""
from django.db import migrations, models

KINDS = [(name, name) for name in ("topic", "country_risk", "stock", "practice", "roadmap", "journal")]


def _swapped(value, old: str, new: str):
    return new if value == old else value


def _query(query: dict, old: str, new: str, drawn_as_map: bool) -> dict:
    """The kind where a query narrows by it, and, for the component that draws the map, the column named after it."""
    query = {**query}
    if isinstance(query.get("trackers"), dict):
        query["trackers"] = {**query["trackers"], "kind": _swapped(query["trackers"].get("kind"), old, new)}
    query["where"] = [
        {**condition, "value": [_swapped(each, old, new) for each in condition["value"]] if isinstance(condition["value"], list)
         else _swapped(condition["value"], old, new)} if condition["field"] == "tracker.kind" else condition
        for condition in query.get("where", [])]
    if drawn_as_map:
        query["columns"] = [{**column, "name": _swapped(column["name"], old, new)} for column in query["columns"]]
        query["order"] = [_swapped(_swapped(name, old, new), f"-{old}", f"-{new}") for name in query.get("order", [])]
    return query


def _component(row: dict, old: str, new: str) -> dict:
    """The config and the source of a component, a row or a version's copy of one. The component that draws the map
    was of type `roadmap` before this migration and stays so."""
    config, source, drawn_as_map = row["config"], row["source"], row["type"] == "roadmap"
    if drawn_as_map:
        config = {_swapped(name, old, new): value for name, value in config.items()}
    if "query" in source:
        source = {**source, "query": _query(source["query"], old, new, drawn_as_map)}
    return {"config": config, "source": source}


def _rename(apps, kind: tuple[str, str], view: tuple[str, str]) -> None:
    Tracker, Focus, Component, DashboardVersion = (apps.get_model("core", name) for name in ("Tracker", "Focus", "Component", "DashboardVersion"))
    Tracker.objects.filter(kind=kind[0]).update(kind=kind[1])
    Tracker.objects.filter(view=view[0]).update(view=view[1])
    Focus.objects.filter(view=view[0]).update(view=view[1])
    for row in Component.objects.values("pk", "type", "config", "source"):
        changed = _component(row, *kind)
        if changed != {"config": row["config"], "source": row["source"]}:
            Component.objects.filter(pk=row["pk"]).update(**changed)
    for pk, before in DashboardVersion.objects.values_list("pk", "before"):
        changed = [{**page, "components": [{**component, **_component(component, *kind)} for component in page["components"]]} for page in before]
        if changed != before:
            DashboardVersion.objects.filter(pk=pk).update(before=changed)


def forward(apps, schema_editor):
    _rename(apps, ("campaign", "roadmap"), ("campaign_map", "roadmap"))


def back(apps, schema_editor):
    _rename(apps, ("roadmap", "campaign"), ("roadmap", "campaign_map"))


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_tracker_kind_journal"),
    ]

    operations = [
        # The choices are the code's and not the database's: no table changes.
        migrations.AlterField(
            model_name="tracker",
            name="kind",
            field=models.CharField(choices=KINDS, help_text="Selects the payload schema, the collect prompt and the default view.", max_length=30),
        ),
        migrations.RunPython(forward, back),
    ]
