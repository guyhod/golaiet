"""`table`: whatever columns its source has, under headings."""

DESCRIPTION = "rows and columns, any that its source has, in the source's order"
WHEN = "several facts about each row: a journal with its fields as columns, or one row for each tracker with its latest numbers"
EXAMPLE = {"config": {"headings": {"day": "Day", "amount": "Amount"}}, "source": {"query": {
    "from": "observations", "trackers": ["<journal>"], "columns": {"day": "observed_at", "amount": "payload.<number>", "what": "payload.<text>"},
    "order": ["-day"], "limit": 50}}}
NEEDS, TAKES = None, {}
CONFIG = {"headings": 'the words above the columns: {"column": "words"}; a column left out is headed by its own name',
          "link": "the column that holds an https address: shown as a link with the site's name"}
FOCUS = ("tracker", "observation")


def validate(config: dict, columns: list[str]) -> dict:
    headings, link = config.get("headings", {}), config.get("link")
    if not isinstance(headings, dict) or not all(isinstance(words, str) and len(words) <= 60 for words in headings.values()):
        raise ValueError("headings must be an object of words, 60 characters at most, by column")
    unknown = [name for name in [*headings, *([link] if link is not None else [])] if name not in columns]
    if unknown:
        raise ValueError(f"the source has no column {', '.join(map(str, unknown))}; it has {', '.join(columns)}")
    return {"headings": headings, **({"link": link} if link else {})}


def draw(config: dict, result: dict) -> dict:
    names = [column["name"] for column in result["columns"]]
    return {"columns": [{"heading": config["headings"].get(column["name"], column["name"]),
                         "type": "link" if column["name"] == config.get("link") else column["type"]} for column in result["columns"]],
            "rows": [{"id": row["id"], "slug": row["tracker"].slug if row["tracker"] else None,
                      "cells": [row["cells"][name] for name in names]} for row in result["rows"]]}
