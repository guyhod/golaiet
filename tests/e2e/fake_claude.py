#!/usr/bin/env python3
"""The Claude CLI as the end-to-end stack sees it: same command line, same
JSON envelope on stdout, and the same tool server started from the per-run
MCP config and spoken to over stdio. What differs is the brain: the reply is
scripted from the prompt's first words, so a run costs nothing and does the
same thing every time.

    Track <TICKER>, good below <price>    create_tracker (stock kind)
    Track <title> [hourly|daily|weekly]   create_tracker (topic kind)
    Show me <title>                       set_focus on that tracker
    Show screen <name>                    set_focus on that fixed screen
    Show page <title>                     set_focus on that page
    Show component <title>                set_focus on that component
    Enlarge component <title>             set_focus on that component, opened large
    Show latest <title>                   record_observation, then set_focus on it inside the tracker's view
    Show everything                       set_focus with no tracker
    Follow <title> in <unit>: <number>    create_tracker (topic kind with a reading), then its first reading
    Page <title>                          add_page, then set_focus on it
    Remove page <title>                   remove_page (refused while it holds components)
    Component <title>: <type> of <tracker> on <page>
                                          add_component with a query on that tracker's reading, then set_focus on it
    Table <title>: every <kind> on <page> add_component, a table of that kind's trackers with their latest price
    Written <title>: <name> <number>, ... on <page>
                                          add_component, a table of values written by hand
    Move component <title> to <page>      update_component, to that page
    Widen component <title> to <columns>  update_component, to that width
    Remove component <title>              remove_component
    Undo the dashboard                    list_dashboard_versions, then restore_dashboard to before the last change
    Request <type>: <what it draws>       request_component_type
    Change <what is>: <what is wanted>    request_change
    Mark <title> <level>                  record_assessment at that level
    Practice <title>                      create_tracker (practice kind, a gap)
    Did <title>                           record_observation on the day the message was sent
    Journal <title>: <field> in <unit>    create_tracker (journal kind, that number and a yes or no named good)
    Tasks <title>: <task>, ... on <page>  create_tracker (journal kind) with an entry for each, then a tasks component of it
    Enter <title>: <field> <number>       record_observation, an entry of that journal
    Correct <title>: <field> <number>     search_observations for its newest entry, then the entry that replaces it
    Average <title>: <field> on <page>    add_component, a number with that field's average by day
    Remind <text>                         create_reminder, once, a few seconds from now
    Lane <title>: <station>               create_tracker (roadmap kind), the fact, then the lane's first state
    Voyage <title>                        the same for a lane of three tracks that meet in a decision, with a setup after it
    Point <component> at <station>        set_focus on that station inside the component
    Map <title>: <lane> on <page>         add_component, that lane's stations across the page, then set_focus on it

Any other prompt (a collect or assess session) does nothing and says so. A
script is a list of tool calls; a later call may use the id the one before
it returned."""
import argparse
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

CADENCES = ("hourly", "daily", "weekly")


def slug_of(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


PREVIOUS_ID = "<the id the previous call returned>"


def decide(prompt: str) -> tuple[str | None, dict, str] | tuple[list, str]:
    """(tool, arguments, reply) for the prompt; tool None means answer only.
    A script of several calls is ([(tool, arguments), ...], reply)."""
    sent_day = ""
    if prompt.startswith("[Sent "):
        # The reply flow's first line says when the message was sent; the script is the rest.
        sent_day = prompt.split()[2]
        prompt = prompt.partition("\n")[2]
    words = prompt.strip().split()
    head = " ".join(words[:2]).lower()
    if words and words[0].lower() == "practice":
        title = " ".join(words[1:])
        return "create_tracker", {"slug": slug_of(title), "title": title, "kind": "practice",
                                  "subject": {"color": "red", "started": sent_day},
                                  "brief": "Any time it happens counts."}, f"{title} is a practice."
    if words and words[0].lower() == "journal":
        title, _, rest = " ".join(words[1:]).partition(": ")
        field, _, unit = rest.partition(" in ")
        return "create_tracker", {"slug": slug_of(title), "title": title, "kind": "journal", "brief": f"{title}, as told.",
                                  "subject": {"fields": [{"name": field, "type": "number", "unit": unit, "min": 0}, {"name": "good", "type": "bool"}]}}, \
            f"{title} is a journal."
    if words and words[0].lower() == "tasks":
        title, _, rest = " ".join(words[1:]).partition(": ")
        named, _, page = rest.partition(" on ")
        slug = slug_of(title)
        return [("create_tracker", {"slug": slug, "title": title, "kind": "journal", "brief": "One entry for each task.", "subject": {"fields": [
                    {"name": "task", "type": "text", "required": True}, {"name": "done", "type": "bool", "required": True}]}}),
                *(("record_observation", {"slug": slug, "observed_at": sent_day, "source_url": "", "summary": task, "payload": {"task": task, "done": False}})
                  for task in named.split(", ")),
                ("add_component", {"slug": f"{slug}-list", "page": slug_of(page), "type": "tasks", "title": title, "source": {"query": {
                    "from": "observations", "trackers": [slug], "columns": {"task": "payload.task", "done": "payload.done"}, "order": ["done"]}}})], \
            f"{title} is on {page}."
    if words and words[0].lower() == "enter":
        title, _, rest = " ".join(words[1:]).partition(": ")
        field, _, number = rest.partition(" ")
        return "record_observation", {"slug": slug_of(title), "observed_at": sent_day, "source_url": "", "summary": prompt.strip(),
                                      "payload": {field: float(number)}}, f"Recorded {title}."
    if words and words[0].lower() == "correct":
        title, _, rest = " ".join(words[1:]).partition(": ")
        field, _, number = rest.partition(" ")
        return [("search_observations", {"query": title, "slug": slug_of(title), "limit": 1}),
                ("record_observation", {"slug": slug_of(title), "observed_at": sent_day, "source_url": "", "summary": prompt.strip(),
                                        "payload": {"replaces": PREVIOUS_ID, field: float(number)}})], f"Corrected {title}."
    if words and words[0].lower() == "average":
        title, _, rest = " ".join(words[1:]).partition(": ")
        field, _, page = rest.partition(" on ")
        return "add_component", {"slug": f"{slug_of(title)}-average", "page": slug_of(page), "type": "number", "title": f"{title} average",
                                 "config": {"unit": "h"},
                                 "source": {"query": {"from": "observations", "trackers": [slug_of(title)], "group": {"by": ["tracker.slug"]},
                                                      "columns": {"value": {"field": f"payload.{field}", "take": "avg"}}}}}, f"{title} average is on {page}."
    if words and words[0].lower() == "remind":
        text = " ".join(words[1:])
        due = datetime.now(timezone.utc) + timedelta(seconds=5)
        return "create_reminder", {"slug": slug_of(text), "text": text, "at": due.isoformat()}, f"I will remind you: {text}."
    if words and words[0].lower() == "did":
        title = " ".join(words[1:])
        return "record_observation", {"slug": slug_of(title), "observed_at": sent_day, "source_url": "",
                                      "summary": prompt.strip()}, f"Recorded {title}."
    if words and words[0].lower() == "lane":
        title, _, station = " ".join(words[1:]).partition(": ")
        slug = slug_of(title)
        return [("create_tracker", {"slug": slug, "title": title, "kind": "roadmap", "subject": {}, "brief": f"The {title} lane."}),
                ("record_observation", {"slug": slug, "observed_at": sent_day, "source_url": "", "summary": prompt.strip()}),
                ("record_assessment", {"slug": slug, "reason": "Guy named the first station.", "evidence_ids": [PREVIOUS_ID],
                                       "state": {"stations": [{"id": slug_of(station), "label": station, "track": "", "state": "current"}]}})], \
            f"{title} is a lane."
    if words and words[0].lower() == "voyage":
        title = " ".join(words[1:])
        slug = slug_of(title)
        tracks = [{"caption": "Hull", "stations": [{"id": "sand", "label": "Sand it", "state": "passed", "date": sent_day}, {"id": "paint", "label": "Paint it", "state": "current"}]},
                  {"caption": "Sails", "stations": [{"id": "sew", "label": "Sew them", "state": "current"},
                                                    {"id": "route", "label": "Pick a route", "state": "decision", "rank": 2, "requires": ["paint", "pack"]},
                                                    {"id": "setup", "label": "Set up", "state": "ahead", "rank": 3}]},
                  {"caption": "Crew", "stations": [{"id": "pack", "label": "Pack food", "state": "ahead"}]}]
        return [("create_tracker", {"slug": slug, "title": title, "kind": "roadmap", "subject": {}, "brief": f"The {title} lane."}),
                ("record_observation", {"slug": slug, "observed_at": sent_day, "source_url": "", "summary": prompt.strip()}),
                ("record_assessment", {"slug": slug, "reason": "Guy named the stations.", "evidence_ids": [PREVIOUS_ID], "state": {"tracks": tracks}})], \
            f"{title} is a lane."
    if words and words[0].lower() == "point":
        title, _, station = " ".join(words[1:]).rpartition(" at ")
        return "set_focus", {"component": slug_of(title), "view_params": {"station": station}}, f"{station} is on screen."
    if words and words[0].lower() == "map":
        title, _, rest = " ".join(words[1:]).partition(": ")
        lane, _, page = rest.partition(" on ")
        return [("add_component", {"slug": slug_of(title), "page": slug_of(page), "type": "roadmap", "title": title, "width": 4,
                                   "config": {"roadmap": slug_of(lane)},
                                   "source": {"query": {"from": "trackers", "trackers": [slug_of(lane)], "columns": {"roadmap": "state.tracks"}}}}),
                ("set_focus", {"component": slug_of(title)})], f"{title} is on {page}."
    if words and words[0].lower() == "track" and "good below" in prompt.lower():
        ticker, line = words[1].strip(",").upper(), float(words[-1])
        return "create_tracker", {"slug": ticker.lower(), "title": ticker, "kind": "stock",
                                  "subject": {"ticker": ticker, "good_below": line},
                                  "brief": "Buy only at a discount to the line.", "cadence": "daily"}, \
            f"Tracking {ticker}, good below {line:g}."
    if words and words[0].lower() == "track":
        cadence = words[-1].lower() if words[-1].lower() in CADENCES else "weekly"
        title = " ".join(words[1:-1] if cadence == words[-1].lower() else words[1:])
        return "create_tracker", {"slug": slug_of(title), "title": title, "kind": "topic",
                                  "subject": {"query": title}, "brief": f"Watch news about {title}.",
                                  "cadence": cadence}, f"Tracking {title} {cadence}."
    if head == "show everything":
        return "set_focus", {}, "Showing everything."
    if head in ("show component", "enlarge component"):
        title = " ".join(words[2:])
        return "set_focus", {"component": slug_of(title), "enlarge": head.startswith("enlarge")}, f"{title} is on screen."
    if head == "show page":
        title = " ".join(words[2:])
        return "set_focus", {"page": slug_of(title)}, f"The page {title} is on screen."
    if head == "show screen":
        return "set_focus", {"screen": words[2]}, f"The {words[2]} is on screen."
    if head == "show latest":
        title = " ".join(words[2:])
        return [("record_observation", {"slug": slug_of(title), "observed_at": sent_day, "source_url": "", "summary": f"The latest on {title}."}),
                ("set_focus", {"slug": slug_of(title), "view_params": {"observation": PREVIOUS_ID}})], f"The latest on {title} is on screen."
    if head == "show me":
        title = " ".join(words[2:])
        return "set_focus", {"slug": slug_of(title)}, f"{title} is on screen."
    if words and words[0].lower() == "follow":
        named, _, number = " ".join(words[1:]).partition(": ")
        title, _, unit = named.rpartition(" in ")
        slug = slug_of(title)
        return [("create_tracker", {"slug": slug, "title": title, "kind": "topic", "brief": f"Follow {title}.", "cadence": "daily",
                                    "subject": {"query": title, "reading": title, "unit": unit}}),
                ("record_observation", {"slug": slug, "observed_at": sent_day, "source_url": "https://rates.example/today",
                                        "summary": f"{title} is {number}.", "payload": {"figure": float(number), "reading": True}})], \
            f"Following {title}."
    if words and words[0].lower() == "page":
        title = " ".join(words[1:])
        return [("add_page", {"slug": slug_of(title), "title": title}), ("set_focus", {"page": slug_of(title)})], f"{title} is a page."
    if head == "remove page":
        title = " ".join(words[2:])
        return "remove_page", {"slug": slug_of(title)}, f"The page {title} is gone."
    if words and words[0].lower() == "component":
        title, _, rest = " ".join(words[1:]).partition(": ")
        drawn, _, page = rest.rpartition(" on ")
        type_name, _, tracker = drawn.partition(" of ")
        return [("add_component", {"slug": slug_of(title), "page": slug_of(page), "type": type_name, "title": title,
                                   "source": {"query": {"from": "observations", "trackers": [slug_of(tracker)],
                                                        "where": [{"field": "reading", "op": "exists"}], "order": ["-at"],
                                                        "columns": {"at": "observed_at", "name": "tracker.title", "value": "reading",
                                                                    "unit": "subject.unit"}}}}),
                ("set_focus", {"component": slug_of(title)})], f"{title} is on {page}."
    if words and words[0].lower() == "table":
        title, _, rest = " ".join(words[1:]).partition(": every ")
        kind, _, page = rest.partition(" on ")
        return "add_component", {"slug": slug_of(title), "page": slug_of(page), "type": "table", "title": title,
                                 "source": {"query": {"from": "trackers", "trackers": {"kind": kind}, "order": ["name"],
                                                      "columns": {"name": "tracker.title", "price": "latest.price"}}}}, f"{title} is on {page}."
    if words and words[0].lower() == "written":
        title, _, rest = " ".join(words[1:]).partition(": ")
        listed, _, page = rest.rpartition(" on ")
        rows = [[name, float(number)] for name, _, number in (pair.rpartition(" ") for pair in listed.split(", "))]
        return "add_component", {"slug": slug_of(title), "page": slug_of(page), "type": "table", "title": title,
                                 "source": {"values": {"columns": ["name", "value"], "rows": rows}}}, f"{title} is on {page}."
    if head == "move component":
        title, _, page = " ".join(words[2:]).rpartition(" to ")
        return "update_component", {"slug": slug_of(title), "page": slug_of(page)}, f"{title} is on {page}."
    if head == "widen component":
        title, _, columns = " ".join(words[2:]).rpartition(" to ")
        return "update_component", {"slug": slug_of(title), "width": int(columns)}, f"{title} is {columns} columns wide."
    if head == "remove component":
        title = " ".join(words[2:])
        return "remove_component", {"slug": slug_of(title)}, f"{title} is off its page."
    if head == "undo the":
        return [("list_dashboard_versions", {}), ("restore_dashboard", {"version": PREVIOUS_ID})], "The dashboard is as it was."
    if words and words[0].lower() == "request":
        name, _, draws = " ".join(words[1:]).partition(": ")
        return "request_component_type", {"name": name, "draws": draws, "needs": {"at": "the day"}}, f"The type {name} was asked for."
    if words and words[0].lower() == "change":
        now, _, wanted = " ".join(words[1:]).partition(": ")
        return "request_change", {"now": now, "wanted": wanted}, "The change was asked for."
    if words and words[0].lower() == "mark":
        title, level = " ".join(words[1:-1]), words[-1].lower()
        return "record_assessment", {"slug": slug_of(title), "state": {"level": level},
                                     "reason": "Marked by the end-to-end test."}, f"{title} is now {level}."
    return None, {}, "Nothing to do."


def call_tool(mcp_config_path: str, name: str, arguments: dict) -> tuple[str, str]:
    """(refusal, result): the refusal is empty when the tool answered."""
    server_spec = json.load(open(mcp_config_path))["mcpServers"]["golaiet"]
    env = dict(os.environ, **server_spec.get("env", {}))
    server = subprocess.Popen([server_spec["command"], *server_spec["args"]], cwd=server_spec.get("cwd"), env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr, text=True, bufsize=1)

    def send(message: dict):
        server.stdin.write(json.dumps(message) + "\n")
        server.stdin.flush()

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "fake-claude", "version": "0"}}})
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    outcome, answered = "the tool server closed the pipe without answering", ""
    for line in server.stdout:
        message = json.loads(line)
        if message.get("id") == 2:
            result = message.get("result") or {"isError": True, "content": [{"type": "text", "text": str(message.get("error"))}]}
            text = "".join(part.get("text", "") for part in result.get("content", []))
            outcome, answered = (f"The tool refused: {text}", "") if result.get("isError") else ("", text)
            break
    server.stdin.close()
    server.wait(timeout=10)
    return outcome, answered


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--print", action="store_true")
    parser.add_argument("--output-format")
    parser.add_argument("--model")
    parser.add_argument("--system-prompt")
    parser.add_argument("--resume")
    parser.add_argument("--mcp-config")
    parser.add_argument("--strict-mcp-config", action="store_true")
    parser.add_argument("--allowedTools")
    parser.add_argument("--tools")
    parser.add_argument("prompt")
    args = parser.parse_args()

    decided = decide(args.prompt)
    calls, reply = decided if len(decided) == 2 else ([decided[:2]] if decided[0] else [], decided[2])
    previous_id = None
    for tool, arguments in calls if args.mcp_config else []:
        arguments = json.loads(json.dumps(arguments).replace(json.dumps(PREVIOUS_ID), json.dumps(previous_id)))
        refusal, answered = call_tool(args.mcp_config, tool, arguments)
        if refusal:
            reply = refusal
            break
        try:
            # A list comes back as one text for each of its items: the first is the one that is meant.
            previous_id = json.JSONDecoder().raw_decode(answered)[0].get("id")
        except (ValueError, AttributeError):
            previous_id = None
    print(json.dumps({"result": reply, "session_id": args.resume or str(uuid.uuid4()),
                      "total_cost_usd": 0, "is_error": False}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
