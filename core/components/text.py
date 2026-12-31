"""`text`: words that Golaiet wrote, as they are."""

DESCRIPTION = "words you write, shown as plain text with their line breaks: a note, a heading's explanation, a summary"
WHEN = "words that stand still; what is recorded, or changes by itself, is another type with a query"
EXAMPLE = {"config": {"text": "What this page is for."}}
CONFIG = {"text": "the words, 4,000 characters at most; no markup, it would show as typed"}
FOCUS = ()
LONGEST = 4000


def validate(config: dict, columns: list[str]) -> dict:
    text = config.get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= LONGEST:
        raise ValueError(f"text must have 1 to {LONGEST} characters")
    return {"text": text.strip()}


def draw(config: dict, result: None) -> dict:
    return {"text": config["text"]}
