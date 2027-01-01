# Decisions

Each row is a proposal with a recommendation. Status is `proposed` until
Guy decides; then it becomes `decided` with the date, and it is not
reopened. Codes (D1…) are for this table only; prose written for Guy
glosses them in plain words.

| # | Decision | Recommendation | Why | Alternatives | Status |
|---|---|---|---|---|---|
| D1 | How Telegram delivers Guy's messages to Golaiet: our process asks Telegram for new messages (long polling), or Telegram calls a public URL on our host (webhook). Telegram itself is settled. | **Long polling** | Runs on the Mac with no public URL, no ngrok, no secret. The Organism's webhook path needs all three. Latency is a second or two. | Webhook (needed only if the host gets a public address) | **decided 2026-10-09** |
| D2 | How the agent touches Golaiet | **MCP server over the ORM** (stdio, ~9 typed tools). Detail in §D2 below. | Typed arguments, validation at the boundary, no Bash in sessions, no HTTP auth to invent. The CLI supports `--mcp-config` headless. | HTTP API called with curl (Organism style); `manage.py` commands via Bash | **decided 2026-10-09** |
| D3 | Observation storage | **A fixed set of shared tables in PostgreSQL; every tracker's rows tagged by tracker, payload in JSONB validated per kind; relationships in one `link` table. Not Neo4j.** Detail in §D3 below. | Agents never alter schema. New tracker is rows, not DDL. The real queries are "by tracker, by time"; the graph parts are one or two hops. | A table per tracker; Neo4j | **decided 2026-10-09** |
| D4 | Order of migration | **War risk (globe) → stocks → life** | The two new asks fit the conflict-map research pattern and need the globe anyway. Life works today and has the most guardrails to port. | Life first; stocks first | **decided 2026-10-09** |
| D5 | New repo or grow an existing one | **New repo `golaiet`, copy modules in, freeze sources at parity** | Each source has a single-purpose data model baked in. Copying is cheaper than un-baking. | Extend `investment_engine` | **decided 2026-10-09** |
| D6 | Dashboard delivery | **One React app, built static, at a URL.** Served by Django at first; since 2026-10-10 by its own nginx container that proxies the API to Django (Guy's call: one container for Django, one for React). | Removes the `file://` + Obsidian Sync hop and the 2-minute polling it forced. SSE for focus becomes possible. | Keep `data.js` export for the kiosk | **decided 2026-10-09, amended 2026-10-10** |
| D7 | Agent memory | **None in Phase 0–4 beyond resumed sessions and tracker briefs** | Memory the agent writes is the hardest thing to review. Add a git-tracked file only when a repeated mistake is observed. | Organism-style `MEMORY.md` from day one | **decided 2026-10-09** |
| D8 | Agent count | **One agent, many trackers; behaviour in briefs** | Avoids the org chart. A brief is editable text Guy can read in admin. | Manager + collector agents (Organism) | **decided 2026-10-09** |
| D9 | LLM runtime | **Claude Code CLI headless, `--safe-mode`, plan auth** | All three sources use it; plan subscription pays. SDK would switch to API billing. | Anthropic SDK with API key | **decided 2026-10-09** |
| D10 | Who promotes `proposed` items and who may create a tracker | **Guy creates trackers through chat; the agent proposes and never promotes life stations on its own.** Since 2026-11-11 (Guy's call: conversations in Telegram will be many and wide, and the board grows from them) the agent also opens lanes and stations on its own from what comes up in a conversation, marked `proposed`. Progress, burning and focus are still recorded only on Guy's words, and a practice or a tracker that collects on a schedule is still opened only when he says | The Desktop runs overreached when the chat went quiet: what they did on their own was promote and prioritise. Adding a proposal changes no status and costs no session; a schedule does cost sessions, and only Guy can say what counts for a practice. | Let the agent create trackers from observed themes; let it also record progress on its own | **decided 2026-10-09, amended 2026-11-11** |
| D12 | Chart library for the dashboard | **Apache ECharts** (Apache-2.0), loaded piecewise through one hook | Guy's call on 2026-10-11: charts will be used across views, so the library must cover many chart types (line, bar, candlestick, heatmap, treemap, gauge, sankey…) and be free for any use. ECharts does both and needs no React wrapper. Recharts (MIT) was the alternative and has no candlestick. | Recharts; Chart.js; hand-drawn SVG | **decided 2026-10-11** |
| D11 | Hosting | **This Mac, everything under docker compose (db, web, scheduler), the CLI inside the scheduler image with a plan OAuth token as investment_engine does** | One `docker compose up` on the Mac; same pattern already proven in investment_engine. NUC/VM later per its `HOST_SPEC.md`. | Host processes under launchd; cloud | **decided 2026-10-09**. Amended 2026-11-24, on Guy's word: the running stack moves off the Mac to an always-on host, still one compose stack with the CLI inside the scheduler; the Mac stays where the code is developed. Moved on 2026-12-25, to a Raspberry Pi 5 on the home network. See D36 to D38 and `docs/ops/HOST.md` |
| D13 | Where life input comes from: a job that reads the vault's Inbox files, or the Telegram conversation | **The conversation. The Inbox is not read, and the Claude chat that updates the vault today stops updating the board.** | The reply flow already receives what Guy says, with its time and the message as provenance; a job reading files would be a second path for the same facts, and the files are written by the sessions that take his messages (evidence in the vault). One path means a life update said anywhere else is answered with "send it to Telegram". Changes VISION §5 and Phase 4's build line and exit test 1 ([LIFE_MIGRATION.md](LIFE_MIGRATION.md) §9). | An Inbox collect job in shadow mode (the first version of the migration plan) | **decided 2026-11-11** |
| D14 | How the vault system and this one overlap before the vault system stops | **No double run. Import, check that the two boards are equal, then one week with Telegram as the only input and the Desktop runs paused, not deleted.** | The vault system has no input of its own, so running both means saying everything twice, or building a bridge that lives for one week. What a parallel week would catch is caught earlier and by other means: a replay of real messages before cutover measures dating and filing, and a reply that names what was recorded makes a mistake visible on the message it happens on. Changes Phase 4's exit test 4. | A parallel week with a daily comparison | **decided 2026-11-11** |
| D15 | What stops at cutover | **All the Desktop runs, and with them everything they write into the vault and scan there. Status and check dates live on the board; a check date that goes by shows as burning until Guy moves it; the weekly summary waits for the Phase 5 digest.** | After cutover neither `progress.md` nor `Myself.md` is the state, so a run that keeps writing them writes what nothing reads. One source of truth per fact (LINEAGE §3). ARCHITECTURE §4.5 already names the digest as the weekly summary's replacement. The list of what each run does today is in the vault. | Keep the Sunday run for the weekly summary only | **decided 2026-11-11** |
| D16 | What Golaiet writes into the vault | **One thing: a note appended to a lane's own vault file when Guy asks for one. A task he dictates becomes a station on the board, not a line in `TODO.md`; what a tracker records is not copied into topic files.** | The same thing in two places drifts apart (LINEAGE §3): a fact filed on a tracker needs no second copy. The note stays because there are things he wants kept in his own files. | Four vault tools: read the Inbox, mark a line, append a quote, add a task | **decided 2026-11-11**. **Amended 2026-12-31** by D53: a task is an entry of a task list, not a station |
| D17 | The Friday brief | **In Telegram, Friday 07:30, three questions at most; switched off after three delivered briefs in a row with no question answered within 48 hours.** | LINEAGE §3 records that the written brief went unanswered while dictation went on. The same brief in the channel he does use is worth one cheap try, with a rule for stopping that can be checked: an answer is a message that takes up one of the questions, and a Friday on which the brief was not delivered does not count. | Keep the block in `Myself.md`; no brief until Phase 5 | **decided 2026-11-11** |
| D18 | How life copes with the host being off (hosting itself is decided: this Mac, D11) | **Stay on the Mac. Keep it rarely off (Docker Desktop at login, no sleep on power, the restart policy), know when it is (a watcher outside the stack), and one rule for the rest: a message that got no reply was not recorded, and forwarding it again files it with its original time. Move to an always-on host when the watcher's log shows the stack unreachable for more than 24 hours twice in a month.** | Telegram holds an undelivered message for 24 hours, and the stack was down for longer than that after the reboot of 2026-11-02. Life is the first tracker whose input is lost, not merely late, when the host is off. | Move to the always-on host that D11 defers before cutover | **decided 2026-11-11**. Amended 2026-11-24, on Guy's word: he moves to the always-on host without waiting for the watcher's log to show two long outages. The rule for a message that got no reply stands. The watcher outside the stack gives way to the heartbeat's call to an outside service (D38) |
| D36 | How the database gets from one machine to another | **The receiving side pulls it: `manage.py pull_db <file or address>`. A whole `pg_dump` archive, never a row-by-row sync. The result is a copy unless `--takeover` is said: marked by a comment on the database, so that no scheduler starts on it and nothing is sent to Telegram from it. The dump is restored into a new database beside the live one, checked there, and the two names are swapped; the database that was there is kept. One scheduler per database, by an advisory lock it holds for as long as it lives.** | A copy holds the live one's bot token and chat: unmarked, it is a second live system on the same bot. A standard archive restores with stock tools on a day the code does not run. A restore beside the live database that fails leaves the live one as it was. | A copy through Django's connection, table by table; switching a copy's jobs off (the poller starts with the scheduler all the same); a mark kept in a table (it would travel inside every dump) | **decided 2026-11-24** (Guy approved the design: a Django command, run on the receiving side) |
| D37 | Who can reach the admin on the host | **It stays without a login. The dashboard answers the host's own address alone and the private network's proxy hands it on, so the admin is open, to read and to write, to every device on that network and to nothing else. A machine or a person that is not Guy's is not let onto the network while this stands.** Amended 2026-12-25, on Guy's word: the admin is behind Django's own login, with a user he makes himself, since the stack moves to a machine on his home network and is to be reached from outside it. The dashboard and the read-only API still have no login. Amended 2026-12-31, at his request: they are behind the same login. The admin site's users who may view trackers read the dashboard; `/api/health` alone is open. | Guy is the one operator, and asked for it on 2026-11-02 for the Mac and again for the host. The dump's token guards the dump alone. | A second network for machines that are not his | **decided 2026-11-24** (Guy); **amended 2026-12-25 and 2026-12-31** |
| D38 | How the host is backed up and watched | **A nightly job of the stack dumps the database into a mounted folder, thirty days kept, and the heartbeat calls an outside service that alerts when the calls stop. Nothing runs outside the stack.** | The two launchd scripts were the Mac's; a host has no launchd and no desktop to notify. A failed dump is a failed run, and the failure notice already reaches Telegram. The outside call sees the scheduler and the database, and no longer the web process or the dashboard, which the old watcher read through nginx. | The same scripts under cron on the host; a watcher on the Mac that reads the host | **decided 2026-11-24**. Open, and Guy's: where the copy of the dumps that leaves the host goes |
| D39 | How other agents talk to Golaiet | **An MCP server over HTTP with two tools: send a message, which wakes the reply flow at once, and collect the replies that wait. A token for each agent says who it is, and each agent has a conversation of its own beside the admin's.** | The admin's design, 2026-12-27. A message crosses from the door to the scheduler as a row and a Postgres notification, so sessions still run in one process and a message sent while it is down waits. | Running the session inside the door's request (minutes long, and a second process that runs sessions) | **decided 2026-12-27** |
| D40 | What an agent's message may reach | **One switch. The agent that speaks for the admin reaches everything; every other one may ask about what is tracked, without the life trackers, and change nothing.** | Finer permissions for each agent were more than is needed. A private fact that was told cannot be taken back. | Two more switches for each agent, recording and seeing the life trackers | **decided 2026-12-27** |
| D41 | How the admin talks with Golaiet | **Through an agent of his, instead of Telegram: that agent's messages count as his, and what Golaiet has for him waits with it. Telegram stays as it is until its token is taken out of `.env`.** | His call, 2026-12-27. While both run, an alert the agent has not collected yet still reaches him. | Telegram off at once | **decided 2026-12-27**; that both run meanwhile is proposed |
| D42 | How an agent gets its token without anybody carrying it | **OAuth's device grant (RFC 8628): the agent shows a code, the admin types it in the admin site and approves. It gives questions and answers only. The tokens made by hand go on working.** | The admin's request, 2026-12-28. The approval sits behind the admin's own login, on the dashboard's address and not on the door's. A token of an hour with a renewal that is replaced each time limits what a copied one is worth. | A sign-in through the browser on the door's public name, which a ChatGPT plugin would need: a login page open to the world | **decided 2026-12-28**. Amended the same day, for an agent that connects in no other way (the Claude apps): it may sign in through the browser too, by OAuth's authorization code with PKCE. The login page is not on the door: it is the admin's own, at the dashboard's address, where the approval sits as before, and failed logins are now limited for each address. Only clients that are named in the code are answered (Claude's), known by the document that they publish. What such an agent gets is the same, questions and answers, and it is never the one that speaks for the admin |
| D43 | How an agent that was paired comes to speak for the admin | **The admin gives it full access in the list of agents. It is never something the agent asks for, and it is taken back by disconnecting.** | The admin's call, 2026-12-28, for the agent of his own. An agent that asks for full access itself would put that word on the page where a stranger's request looks the same. | A second scope in the pairing | **decided 2026-12-28** |
| D44 | What a reminder is, and where it arrives | **A row of the schedule with a text, sent as it is with no session. In Telegram, also when it was asked for through an agent; with that agent only when there is no Telegram.** | An agent collects when it looks, so a reminder left with it may come hours late. A session for each reminder would cost and could fail. | A sixth tracker kind; the same delivery as an alert, to both | **decided 2026-12-28** that reminders are built and go to Telegram (the admin); the rest is proposed |
| D45 | How something is added to the dashboard from a conversation | **A widget is a row: one of five forms (number, line, bars, levels, list) and the trackers it draws, on a board of its own. What changes is read from the trackers' rows; a figure may also be written into it, and then the day it was written is shown with it. A number to follow is a topic with a `reading`, read again on every run.** | The admin's request, 2026-12-28: Golaiet adds trackers and widgets itself. Rows need no deploy, and a figure kept in a widget would drift from its tracker (LINEAGE §3), which is why a written one says its day. Written values were refused at first and allowed the same day, at the admin's request. | Golaiet writes the widget's code (a deploy for each, and code nobody reviewed on a page with private data) | **decided 2026-12-28** (the request); how it is drawn and where was replaced the same day by D47 |
| D46 | What a focus can point at | **The most exact thing asked about: a tracker, one finding, a country's lens, a station, a component, a page, or a whole screen. The agent that speaks for the admin moves it as he does.** | The admin's request, 2026-12-28: he asks his agent, and sees on the screen what he asked about. | Trackers alone | **decided 2026-12-28**. **Amended 2026-12-30**: that agent, and no other, moves between screens and pages itself at the door (`show_screen`), without a session of Golaiet's, which took seconds to think about a thing that needs no thinking |
| D47 | What Golaiet may shape on the dashboard | **Pages and components, both rows it writes. A page is a tab. A component has a type, which is code and is written once, and a config that Golaiet sets freely; every type shares one frame, one name and one way to take a focus. Golaiet writes no code that runs in the browser, and picks sizes from a closed list.** | The admin's request, 2026-12-28: the dashboard is a space that Golaiet arranges for whatever is needed. Golaiet reads web pages, and one of them could talk it into putting a harmful script on the screen; with types that are code the worst it can write is an ugly page. | Golaiet writes the page's code; one board of fixed forms (D45 as first built) | **decided 2026-12-28**, the boundary included. Proposed: order and size and not exact coordinates. When it changes unasked is D49 |
| D48 | How a component is connected to what is recorded | **By a query that is data: a closed grammar over four tables, checked against the fields the kinds declare, and built with Django's query layer. The same query serves a component and a question (`run_query`).** | Golaiet can filter, group and choose columns for things nobody foresaw, and what it cannot do is refused with what there is. | SQL written by the agent, which reads anything and can be made to by a web page; a fixed set of options for each type (step 1) | **decided 2026-12-28** with the work plan. Proposed: life trackers may be drawn on any page |
| D49 | When the dashboard changes without being asked | **A scheduled run may add and change components, never remove a page or what was asked for, and tells the admin once: what, why, how to undo. Every change by anyone keeps what was there before.** | The admin's request, 2026-12-28: on its own only if there is a way back. | Changes from a conversation alone (D47's proposal) | **decided 2026-12-28**. Proposed: of the scheduled runs only the judge, which reads the rows and has no web; one with both could be talked by a page it reads into carrying the rows out |
| D50 | How the dashboard gets a component type that it lacks | **Golaiet describes the type, and one agent that the admin marked writes it and opens a pull request. The admin merges and deploys. The description is words in fixed fields: an address, code or the name of a life tracker is refused, and no other message of Golaiet's own reaches that agent, which can read nothing that is tracked.** | Golaiet reads web pages, and one of them could speak through it to an agent that writes code. The person who reads the pull request is what holds the boundary of D47. The repository is public. | Merging by itself when the checks pass; Golaiet writing the code; a free message to the agent | **decided 2026-12-28** (the admin asked for it, with Claude Duet as the agent). **Amended 2026-12-29**: the same agent is asked for any change to Golaiet's code (`request_change`: a fix, an ability, a feature, behaviour, looks), because the admin asked for one and there was no way to. The rules are the same: words alone, a pull request, the admin merges. Proposed: that the marked agent cannot ask about trackers either |
| D51 | How something is tracked that no kind foresaw | **One kind more, `journal`, whose fields each tracker names in its subject. Every entry is checked against them, and queries and components read them like any other field. Agents that do not speak for the admin know of no journal.** | The admin's request, 2026-12-28: "track X" for any X, with no code for each. The fields are data and the check is code, so Golaiet still never alters the schema. | A kind for each case; free JSON with no check, where a misspelled field is lost in silence | **decided 2026-12-28**. Proposed: the name; a field that entries hold keeps its type and unit; a later mark replaces the entry and does not edit it |
| D52 | What the kind of a plan with stations is called | **`roadmap`, everywhere: the kind, its view, the keys of `/api/life`, the component's config and column, the code and the prompts. The rows that hold the old name are changed by one migration that can go back (`core/0012`). It was `campaign`, after the vault's file, and the import still reads the vault's word.** | The admin's request, 2026-12-30. One name for one thing: the component that draws it was named `roadmap` first. It has nothing to do with `docs/ROADMAP.md`, this repo's own plan. | The new name in the code alone, over rows that keep the old one: two names for one thing | **decided 2026-12-30** |
| D53 | Where a task he dictates goes | **On a task list: an entry of a journal (task, done, due), drawn by the component type `tasks`. A step of a plan that has a lane stays a station. This replaces the part of D16 that made every task a station.** | His call, 2026-12-31: he asked for a task list and got a roadmap. | A plain table over a journal; tasks as stations, as before | **decided 2026-12-31**. Proposed: the field names; tasks that already are stations stay where they are |
| D54 | What the screen itself may change | **One thing: a task on a task list is ticked, or opened again, with a click. It files the same entry that the agent files when he says it is done. Everything else is still changed in a conversation.** | His request, 2026-12-31: to tick a task by telling it is clumsy. | Ticking in a conversation alone | **decided 2026-12-31**. Proposed: it takes the permission to add observations, beside the one to view |
| D55 | How a session does something at a time he names | **A scheduled task: a row of the schedule with his request, done by a fresh session that reads the web and everything tracked, and changes nothing. Its report goes to the agent he talks through. The prompt forbids exposing what is tracked, and a request that conflicts with that is put in the report for advice.** | His request, 2027-01-01. Without the web it is worth nothing to him, and the report needs his data. What is left is a page that talks the session into carrying data out in an address: the prompt stands against it, not the code, and he was told. | Two sessions, one with the web and one with the data, which he found excessive; no web | **decided 2027-01-01**. Proposed: the name, the one both OpenAI and Anthropic use (he found the first one, errand, to say one time only); once an hour at most; the line above each report that says it is no instruction; no second try for one that failed |

The numbers jump from D18 to D36. D19 to D35 are held by work on a branch
that is not merged yet; D36 to D38 were written beside it and took the
numbers after its last.

## D2 in detail: the MCP server

MCP (Model Context Protocol) is the standard way to give a Claude session
tools. An MCP server is a small program the Claude CLI starts as a child
process and talks to over stdin/stdout. Each tool has a name, typed
parameters, and a description; the model sees them like built-in tools.

What Golaiet ships:

```
agent/mcp.json              tells the CLI which server to start
  { "mcpServers": { "golaiet": { "command": "python",
                                 "args": ["manage.py", "mcp_tools"] } } }

api/management/commands/mcp_tools.py
  a Django management command that runs the MCP server loop (official
  Python SDK). Each tool is a plain function using the ORM:

    @tool
    def create_tracker(slug, title, kind, subject, brief, cadence):
        kind_module = kinds.get(kind)          # validates subject
        tracker = Tracker.objects.create(...)
        kind_module.default_jobs(tracker, cadence)
        return {"slug": slug, "first_run_at": ...}
```

A reply session is launched as:

```
claude -p --safe-mode --output-format json --resume <session_id>
       --mcp-config agent/mcp.json
       --allowedTools "mcp__golaiet__*,WebSearch,WebFetch"
       "<prompt built from the Telegram message>"
```

The model then calls `create_tracker(...)` or `set_focus(...)` the way it
calls WebSearch. The server runs inside the same Python environment as
Django, so there is no HTTP, no token, no second service to secure, and
every argument is validated before it reaches the database.

Why not curl against an HTTP API: the model has to compose JSON by hand in
Bash, which means Bash is allowed in sessions, and the API needs its own
auth. The Organism took that route because its agents ran in a separate
container. Golaiet's agent runs on the same host.

### Why a server at all, and not a plain function call

The model runs inside the Claude CLI, which is a separate process from
Django. A separate process cannot call a Python function in ours. Something
has to cross that boundary, and the three ways are an MCP server (stdio),
an HTTP API, or letting the model run Bash. MCP is the typed one.

**Probed 2026-10-09 on this Mac (CLI 2.1.296):** with `--mcp-config` and
`--strict-mcp-config` the server connects and the model calls the tool
(`SUM=42 RUN=run-42`, env passthrough confirmed). With `--safe-mode` added,
the init report lists no MCP servers at all, so safe mode is out.

The one way to make the tools *literally* plain Python functions is to host
the model loop inside our own process with the Claude Agent SDK. Verified
against the SDK docs on 2026-10-09:

- The SDK has an in-process server: `@tool` on an async function plus
  `create_sdk_mcp_server(tools=[...])`, passed to `query()`. No child
  process, no stdio, no JSON config. The tool is a function in our code.
- But the SDK is API-key billed. The overview states that Anthropic does
  not allow claude.ai login for products built on the Agent SDK and points
  to API-key auth. The headless CLI, by contrast, runs on the plan login.

So the question is coupled to D9 (plan auth vs API key):

| If D9 is… | Then the agent runs as… | And the tools are… |
|---|---|---|
| plan login (recommended) | `claude -p` child process | the same functions, wrapped in a ~20-line stdio MCP server |
| API key | Agent SDK `query()` in-process | the same functions, registered with `create_sdk_mcp_server` |

The tool functions themselves (name, schema, handler) have the same shape
in both. Golaiet writes them once in `agent/tools.py`; the wrapper is the
only part that changes if D9 ever flips. Recommendation stands: plan login,
therefore CLI, therefore a thin stdio server around the same functions.

## D3 in detail: shared tables, JSONB, and why not Neo4j

**Not one table.** A small fixed set, shared by every tracker:

| Table | One row is |
|---|---|
| `tracker` | a thing being tracked |
| `observation` | a dated fact about one tracker (price tick, news item, incident report, Inbox line) |
| `assessment` | a dated judgment about one tracker (score, level, reason) |
| `alert` | an assessment that was pushed to Guy |
| `link` | a typed edge between two rows: tracker→tracker (`counterpart`, `neighbour`, `interchange`, `supports_thesis`), assessment→observation (`evidence`) |

Every observation row carries `tracker_id`, `observed_at`, `source_url`,
`summary` and a `payload` JSONB column. The payload's shape is fixed per
tracker **kind** and validated on write:

```
stock:         {"price": 168.4, "currency": "USD"}
country_risk:  {"heat": "hot", "kind": "interstate", "parties": [...], "since": "2023-10"}
topic:         {"region": "FR", "severity": 3, "category": "attack"}
practice:      {"event": "workout", "outcome": "done"}
```

Querying is ordinary SQL through the Django ORM, scoped by tracker and
time, with JSONB operators for payload fields and a GIN index on `payload`:

```sql
-- price history for one stock
SELECT observed_at, payload->>'price' FROM observation
 WHERE tracker_id = :ceg ORDER BY observed_at;

-- antisemitism incidents in France this week
SELECT * FROM observation
 WHERE tracker_id = :antisemitism AND payload->>'region' = 'FR'
   AND observed_at > now() - interval '7 days';
```

No per-tracker SQL. The `kind` module owns the schema and the handful of
queries its view needs; a new tracker of an existing kind adds nothing.

**Why not a table per tracker:** every "track X" would run a migration,
the dashboard would need a query per table, and the agent would need
schema rights. The investment engine already had this shape in miniature
(`Evidence` + `EvidenceNode` + `PriceTick` all keyed by company) and it was
fine.

**Neo4j, honestly assessed.** The data does have graph shape in places:
thesis → nodes N0–N6 → companies → evidence; country ↔ counterpart country;
roadmap station → interchange to another roadmap's station. A graph
database would express those naturally.

Against it:
- The queries Golaiet actually runs are time-series filters by tracker
  ("last 7 days", "since the previous assessment", "price history"). That
  is what relational tables with a time index do best and what graph
  databases do worst.
- The graph parts are one or two hops deep. A `link` table with a type
  column answers "which countries neighbour Israel" or "which observations
  back this assessment" in one join.
- It is a second datastore to run, back up, secure and learn, with no
  Django ORM. All three source projects are Postgres, so every module we
  copy would need rewriting at the data layer.
- The thesis chain (N0–N6) was already modelled as `Node` rows in Postgres
  in the investment engine and worked; the part that was never built (the
  probability maths, milestone M3) was not blocked by the database.

Recommendation: PostgreSQL with JSONB and a `link` table. Revisit if a
real question needs three-plus hops or path queries ("every tracker that
shares evidence with anything that touched Iran"). The `link` table ports
to a graph store cleanly if that day comes.

## D8 follow-up: adding more agents later

Easy, and nothing is built for it now. An agent is three things: a system
prompt, an allowed-tools list, and a working directory. Today those are
constants in `agent/runner.py`. When a second agent is wanted, they become
rows in an `agent` table (slug, system_prompt, allowed_tools) and `job`
gets an `agent` foreign key defaulting to `golaiet`. One migration, no
change to the tool server or the scheduler. The Organism repo has this
exact table if it is ever needed (`claude_interface/api/models.py`).

## Already settled by the brief (not reopened)

- Chat interface is Telegram.
- One database holds all collected data.
- A scheduler activates the agent flows.
- The dashboard shows what is tracked, and conversation can move it (focus).
- Planning only now; no code until decisions land.
