# Architecture

Proposed. Every choice here that is not forced by the three source projects
is listed in [DECISIONS.md](DECISIONS.md) and waits for Guy.

## 1. Shape

One Django project, one PostgreSQL database, one scheduler process, one
React dashboard, one agent runtime. Same stack as both existing repos, so
code moves across without translation.

```
                 long-poll getUpdates
  Telegram ◀──────────────────────────▶ ┌──────────────── golaiet (Django) ────────────────┐
   (Guy)        sendMessage              │                                                  │
                                         │  channels/   scheduler/   api/   agent/  kinds/  │
                                         │                                                  │
  Dashboard ◀── GET /api/* , SSE focus ──│                   PostgreSQL                     │
  (React, served by Django)              └───────────────────────▲──────────────────────────┘
                                                                 │ MCP tools (stdio)
                                                 claude -p --output-format json --mcp-config …
                                                 (one session per conversation; one per job run)
```

The scheduler decides **what runs and when**. The agent decides **how**. The
dashboard decides nothing: it draws what the database says.

## 2. Components

| Component | Responsibility | Taken from |
|---|---|---|
| `chat/` | Long-poll `getUpdates`; one `Conversation` per chat; each inbound `Message` runs the `reply` job off-schedule through the same dispatcher as scheduled jobs; outbound `sendMessage` with Markdown → plain-text fallback | Organism `bridges/telegram.py`, investment_engine `core/notifications.py` |
| `chat/door.py`, `chat/mcp_agents.py` | Other agents' way in: an MCP server over HTTP with two tools, a conversation for each agent, and the listener in the scheduler that answers (§4.6) | new |
| `scheduler/` | `Job` rows define the schedule; a single process re-syncs APScheduler from the table every 30 s; `JobRun` is the run log, cost ledger and heartbeat | investment_engine `scheduler/` (models, jobs, dispatcher, market_hours) |
| `agent/` | Builds the prompt, runs the Claude CLI headless with the MCP config, parses JSON, retries unparseable replies, aborts the whole loop on billing markers, tallies cost | investment_engine `scheduler/runner.py` + `agent_flow.py`; conflict map `research/runner.py` |
| `agent/tools` (MCP server) | The agent's only way to touch Golaiet: typed tools over the Django ORM (§5) | new |
| `kinds/` | One module per tracker kind: subject, payload and state schemas, ordered levels, prompts, the alert rule, default jobs, view name. `topic` (collect + judge as two jobs), `country_risk` (one research session that files sources and the record), `stock` (ticks and the threshold rule from one shared script, news from a daily session), and the two life kinds, which have no jobs and are filled from the conversation: `practice` (events in, the counter computed at read) and `roadmap` (a small change in, the whole lane stored; `core/life.py` builds the board from both). `journal` has no jobs either: its subject names the fields of an entry, so one kind holds anything that is told | conflict map `research/country.py`, investment_engine `core/monitor.py` |
| `api/` | django-ninja: trackers, observations, assessments, the life board (`/api/life`), focus (GET + SSE), health | both repos' `api/api.py` |
| `dashboard/` | Vite + React in its own container: nginx serves the build and proxies `/api`, `/admin` and `/static` to Django. Shell (header, alert banner, main view) + a view registry keyed by tracker kind | `Life/Golaiet/Claude/dashboard-react`, conflict map `frontend/src/map` |

## 3. Data model

Nine tables. Agents never change the schema. Everything agent-specific is a
row or a JSON payload validated by the tracker kind.

### tracker
| Column | Notes |
|---|---|
| slug, title | `country-risk/isr`, `stock/ceg`, `topic/vram-supply` |
| kind | `topic` / `country_risk` / `stock` / `roadmap` / `practice` / `journal`: selects payload schema and default view |
| subject | JSON: `{iso3:"ISR"}` / `{ticker:"CEG", good_below:170}` / `{query:"..."}` / `{fields:[{name:"hours", type:"number", unit:"h"}]}` |
| brief | TEXT. Standing instructions for collecting and judging this tracker. Editable text, rendered into prompts. The thesis lives in text, never in code (investment_engine decision, 2026-07) |
| view, view_params | Default view and parameters for focus |
| status | active / paused / archived |
| created_by_message | FK → message. Which Telegram request asked for this |
| created_at, updated_at | |

### observation  (facts, never edited)
tracker FK · observed_at · source_url (unique per tracker, so a re-run
cannot duplicate) · kind · payload JSON (validated by tracker kind) ·
summary · job_run FK

A **journal**'s payload is checked against the fields that its own subject
names (`core/kinds/journal.py`): a name, a type (number, text, bool), and, where
it helps, a label for the screen, a unit, a range, the words it may be, and
whether an entry needs it. A value that was not told is left out. Fields may be
added at any time; one that entries hold keeps its name, type and unit, so that
an average never mixes hours with minutes. An entry is corrected, or marked
later ("it came true"), by one that `replaces` it: only what changes is sent,
the whole entry is stored, and the older one stops counting. `retracts` takes
one back. What counts is `Observation.objects.counted()`, which every query
goes through.

### assessment  (judgments, append-only)
tracker FK · at · state JSON (`level`, `score` as the kind defines; the
kind's `LEVELS` tuple orders them coolest first) · reason TEXT · evidence
(M2M to observation) · job_run FK. Model and cost are on the job run, not
repeated here.

Store the judgment with its date and reason; derive everything that can go
stale (conflict map decision D5 and `Life/Golaiet`'s "the counter is never
stored" rule).

### alert
tracker FK (null: about the dashboard itself, one for each run that changed it on its own, `announce` in `core/versions.py`) · assessment FK (nullable) · level · text · job_run FK ·
created_at · delivered_at · delivery_error. Raised by the kind's rule inside
`record_assessment` (level change) or by `raise_alert`; delivered by the flow
after the CLI has exited (`chat/alerts.py`), never by the tool server. The
tracker's latest alert is the open one: `raise_alert` at the same level
returns it instead of a second row. A failed send is recorded, not retried,
until a failed send is actually observed.

### job
tracker FK (nullable) · kind (`reply` / `collect` / `assess` / `digest` /
`heartbeat`) · trigger (`cron` / `interval` / `once` / `manual`) · schedule ·
target (dotted path for scripts, `agent` for a session) · params JSON ·
market_hours_only · enabled · next_run_at · conversation FK (reply jobs)

Unknown `params` keys raise. A $16 incident in investment_engine came from
a silently ignored key.

### job_run
job FK · started_at · finished_at · status · summary · log · cost_usd ·
session_id. Doubles as the heartbeat: no run in N minutes is itself an
alert. An outage must never look like a quiet day.

### conversation / message
conversation: channel · chat_id · mcp_agent FK (the agent on the other
side; empty for the admin's own) · session_id (for `--resume`) · session_made_with
(the mark of the prompt and the tools it was opened with) · remembered_from ·
last_message_at.
message: conversation FK · direction · text · telegram_message_id ·
sent_at (Telegram's own time for the message; for a forward, the
original's) · read_at (between Golaiet and an MCP agent: when the other side
took it up) ·
created_at · job_run FK.

### mcp_agent
An agent that may talk to Golaiet over MCP. name · about (one sentence, read
with every message) · token_hash (the token itself is kept nowhere; empty:
not connected) · token_expires_at, refresh_family, refresh_hash, replaced_refresh_hash,
refresh_expires_at (of an agent that was paired) ·
enabled · speaks_for_admin (one enabled agent at most; given by the
admin, never taken back from a connected agent) · writes_component_types (one
enabled agent at most, never the one that speaks for the admin) · last_seen_at. Never deleted,
only turned off.

### pairing
An agent that asked to be let in and waits for the admin's answer, for ten
minutes. client_id (what it calls itself) · device_hash · user_code ·
address · status (pending, approved, denied) · agent FK (who it was approved
as) · interval_sec, polled_at (how often it may ask) · expires_at. Gone once
the agent has its token.

### sign_in
A sign-in through the browser that the admin approved, for five minutes.
code_hash · client_id · redirect_uri · code_challenge · agent FK ·
expires_at. Gone at the first use of its code, a wrong one included.

### failed_login
address · at. A failed try at the admin's login. Five in 15 minutes from one
address close it to that address; a good login clears them.

### component_type_request
name · draws · config, needs, takes (JSON: each name with a sentence) ·
message FK (what the coding agent collects) · asked_by_message FK ·
created_at. Answered once a type of that name exists.

### page
One tab of the dashboard, after the fixed screens. slug · title · position ·
created_by_message FK. What it shows is its components.

### component
One thing on a page. slug (one name across the whole dashboard, so that a
focus can point at any of them) · page FK · type · title · config JSON ·
source JSON (where its content comes from) · width (1 to 4 columns) · height (auto, small, medium, large, full) ·
position · created_by_message FK · created_at · updated_at.

A **type** is code and a component is a row. A type is two files of one name:
`core/components/<type>.py` says what it draws, which config it takes and what
a focus can point at inside it, checks a config and prepares what the screen
draws; `dashboard/src/components/<type>.tsx` only draws, inside the one frame
that all share (`Frame.tsx`: title, size, the empty and the failed state, the
mark and the scroll of a focus). Tests fail when the two lists differ. The
types now are number, line, bars, levels, list, table, text, tasks (the
entries of a journal with a task, whether it is done and when it is due) and roadmap
(one roadmap's stations; the map is `dashboard/src/stations/`, which the Life
screen draws too, and a focus can point at one station). A type names
the columns it needs and those it can take; a table takes any, and a text has
its words in its config and no source.

**Source** (`core/source.py`) is one of two, and a type does not know which it
was given:
- `{"query": …}`: read again every time the page is, so it cannot go stale
  beside the trackers. A tracker added later that fits it is in it by itself.
- `{"values": {"columns": […], "rows": [[…], …]}, "written_at": …}`: figures
  or words that Golaiet wrote, 200 rows at most. They stand still, so the
  frame says the day they were written.

**A query** (`core/query.py`) is a description and never SQL. An unknown key
or field is refused with a list of what there is.

| Key | What it takes |
|---|---|
| `from` | `observations`, `assessments`, `alerts` or `trackers` (one row for each tracker) |
| `trackers` | `"all"` (the default), `{"kind": …}` or a list of slugs. An archived tracker is read only when it is named |
| `where` | a list of `{"field", "op", "value"}`, all of which hold. The ops: `eq`, `ne` (or missing), `in`, `gt`, `gte`, `lt`, `lte`, `contains`, `exists`, `since_days` |
| `columns` | an object: a name, and the field it shows, or `{"field", "take"}` in a grouped query. Needed; 12 at most |
| `group` | `{"by": [fields], "bucket": hour, day, week or month, "take"}`: `by`, `bucket` or both. The takes: `last` (the default), `first`, `count`, `sum`, `avg`, `min`, `max` |
| `order` | a list of columns, `-` before one for largest first |
| `limit` | 100 unless said, 5,000 at most; the result says when it cut |

A field is a column of the table, `tracker.<column>`, `subject.<key>`,
`payload.<key>` (observations), `state.<key>` (assessments, and on trackers
the latest judgment's; a roadmap's `state.tracks` is all its stations, by
track, as one JSON value), or a number that the kind offers in its `MEASURES`: a
stock's price, a country's peace score, a topic's score, and a topic's
**reading**, one number named in its subject that every collect run reads
again, usually off the same page. On `trackers` each number is `latest.<n>`,
`previous.<n>` (the last one of an earlier day) and `change.<n>`.
A journal's fields come from its row and not from the code: `payload.<field>`
on observations, and `latest.`, `previous.` and `change.<field>` on trackers
for a number. `describe_data` gives the agent this list as it stands.
A component whose journal lost the field, or was deleted, says so in its place.

Life trackers and journals may be drawn on any page. A query runs over the
trackers its asker may know of (`_trackers()`), so for an agent that does not
speak for the admin they do not exist in it.

A component has `own_initiative` when a scheduled run put it there and nobody
asked; a change by the admin clears it.

### dashboard_version
at · before JSON (every page with its components as they were) · changes JSON
(a sentence for each) · reasons JSON · own_initiative · message FK · job_run
FK. One conversation turn or one run is one row, written with the change in one
transaction (`change` in `core/versions.py`, which every tool that changes a
page or a component goes through). A row holds what stood until its moment, so
what the dashboard was at some time is the first version after it. Going back
is a change too, and leaves its own row. The last 100 are kept. An edit in the
admin site leaves no version.

### focus  (singleton)
tracker FK, component FK, page FK (one of them at most) · view · view_params
JSON · set_at · set_by_message FK · note. With a tracker, view_params points
inside its view, at what the kind's `VIEW_PARAMS` allows; with a component,
at what its type's `FOCUS` allows, and `{"enlarge": true}` opens it large.
With none of the three, the overview or a fixed screen (view is its name).
The page of a component is read when the focus is, so one that was moved is
still found.

## 4. Flows

### 4.1 Telegram message → reply
1. Poller receives an update, stores `Message(in)`, and calls `execute_job(reply, message_id=…)`: the one `reply` row (trigger `manual`, never scheduled) gets a `JobRun` per message, so an off-schedule run is not a different kind of run.
2. The dispatcher runs `claude -p --resume C.session_id` with the Golaiet system prompt and the MCP tools.
3. Agent reads trackers through tools, may call `set_focus`, answers.
4. Runner stores `session_id` on C, stores `Message(out)`, sends it. One job, one reply.

### 4.2 "Track X" → tracker
Inside 4.1 the agent calls `create_tracker(kind, subject, brief, cadence)`.
The kind module creates the default jobs (for `topic`: daily collect,
weekly assess). The reply states what will be watched, how often, and when
the first run is. Nothing runs until the scheduler picks the job up, so a
bad brief costs nothing.

### 4.3 Scheduled collect → assess → alert
```
collect job  : fresh session, prompt = kind template + tracker.brief + last N observations
               tools: WebSearch, WebFetch, record_observation          → observations
assess job   : fresh session, no built-in tools (--tools ""), or a script (kind decides)
               reads observations filed since the last assessment; skips if none → assessment
alert rule   : kind.alert_for(previous, new), applied by record_assessment     → alert → Telegram
```
Deterministic kinds (`stock` price monitor) skip the session entirely: a
script writes the observation and the threshold rule writes the alert. That
is how the investment engine spends $0 on an hour with nothing to judge.

### 4.4 Focus push
`set_focus` writes the singleton row. `GET /api/focus/stream` is a
server-sent-events endpoint; the dashboard holds it open and re-renders on
each event. Fallback: poll `GET /api/focus` every 5 s, which is what the
wall screen does today at 2 min.

### 4.5 Digest
`digest` job (Sunday, or on request): reads assessments and alerts of the
last 7 days across all trackers, writes one message. Replaces the Sunday
weekly summary of `Life/Golaiet` once that tracker kind exists.
Its seed is the Friday brief (`agent/flows/brief.py`, job `brief`, Friday
07:30): a prompt built in code from the life board and the week's rows, run
on the conversation's own session with read-only tools, sent as an ordinary
message, and switched off by itself after three briefs in a row that nobody
answered.

### 4.6 Another agent's message → reply
```
agent ──POST /mcp, its token──▶ door: send_message ─▶ Message(in) + NOTIFY
                                                                   │ wakes at once
                                    scheduler: the listener ◀──────┘
                                      job `mcp_agent_reply` ─▶ claude, that agent's own session
                                      Message(out), read_at empty
agent ──POST /mcp, its token──▶ door: read_messages ─▶ every message not read yet, now marked read
```
1. The token names the agent. Without a known one `/mcp` serves nothing. A token is made by hand (`add_mcp_agent`) or got in one of two ways, both of which end with a token of an hour and a refresh token. By pairing (`chat/pairing.py`, OAuth's device grant): the agent asks the door for a code, and the admin types it in the admin site and approves. By a sign-in through the browser (`chat/signin.py`, OAuth's authorization code with PKCE), once `DOOR_URL` is set: the door leads the client to a page of the admin site, behind the admin's login, where he sees who asks and approves, and the browser goes back with a code that the client trades at the door. A new agent only asks; the admin may then give it full access in the admin site.
2. `send_message` stores the message and returns; it does not wait for the answer. The listener (`chat/mcp_agents.py`) is told by Postgres and also looks at the rows every 30 s. A message nobody has taken up waits, so nothing is lost while the scheduler is down.
3. Each agent has one conversation and one Claude session. Messages of one agent are answered in order; up to three agents are answered side by side, and none of them waits for the admin's conversation.
4. The session of the agent that speaks for the admin reaches everything (point 7). The one that writes component types can list the types and reach nothing that is tracked (point 8). Any other agent's session has the three read tools and nothing else, and the life trackers and the journals do not exist for it, which the tools enforce from the message's own row.
5. A run that failed, or that a stopped scheduler left half done, leaves a reply that says so, and is not run again.
6. Golaiet writes first with `message_agent`, when the admin asks for it. The message waits like a reply, and the session that hears the answer is shown what was asked, since another session asked it.
7. The agent with `speaks_for_admin` is the one the admin talks through instead of Telegram. Its session has the tools, the rules and the conventions of his own conversation, and it gets the alerts, the failure notices and the Friday brief. While Telegram's credentials are set, alerts and notices go there too, and an alert counts as delivered only once Telegram took it. Nothing wakes the agent: what waits reaches him when the agent next looks.
8. The agent with `writes_component_types` is the coding agent. `request_component_type` (`chat/coding_agent.py`) checks a description, stores it as a row and leaves it as a message; the agent collects it on its own schedule, writes the type and opens a pull request (`docs/ops/AGENTS.md`, section 6). `request_change` asks for any other change to the code (a fix, an ability, a feature, behaviour, looks): a message left in the same way, with what there is now and what is wanted, checked by the same rules. `message_agent` does not reach it, and its refusal says which tools do.
9. `show_screen` is the one tool of the door that acts without a session: it moves the dashboard to a screen or a page, or closes what is open. Only the agent with `speaks_for_admin` has it. The door reads that from the agent's row on every call, because the functions of `agent/tools.py` take a caller without a session's environment for the admin.

## 5. The agent's tools (MCP, stdio)

| Tool | Does |
|---|---|
| `list_trackers(kind?)` | one short row per tracker: slug, title, kind, status, latest assessment level |
| `get_tracker(slug, observations=20)` | full brief, latest assessment, recent observations |
| `create_tracker(slug, title, kind, subject, brief, cadence)` | creates tracker + default jobs |
| `update_tracker(slug, brief?, cadence?, status?, subject?, title?)` | prefer this over a second tracker on the same subject |
| `record_observation(slug, observed_at, source_url, summary, payload)` | validated by kind; duplicate URL is a no-op |
| `record_assessment(slug, state, reason, evidence_ids)` | append-only; applies the kind's alert rule and, where the kind has one, its evidence rule (a roadmap change cites an observation of what Guy said) |
| `raise_alert(slug, level, text)` | for judgment-based alerts outside the level rule; returns the open alert at the same level |
| `set_focus(slug?, view_params?, note?, component?, page?, screen?, enlarge?)` | a tracker (and one observation, lens or station in it), a component on its page (and what is inside it, or enlarged), a page, or a fixed screen; nothing closes what is open and returns to the main screen, Life. What does not exist is refused |
| `list_pages()`, `add_page(…)`, `update_page(slug, …)`, `remove_page(slug, with_components?)` | the tabs that were added; a page that holds components is removed only when that is said |
| `list_component_types()` | for each type: what it draws, when to pick it, an example that works, the columns it needs and takes, its config, what a focus points at inside it |
| `describe_data(kind?)`, `run_query(query)` | what a query can name, by kind; and its rows, 50 at most, to look something up or to try a query before a component gets it |
| `list_components(page?)`, `add_component(…)`, `update_component(slug, …)`, `remove_component(slug)` | the components; an update changes only what is sent, and removing one leaves its trackers as they are |
| `list_dashboard_versions()`, `restore_dashboard(version)` | what was changed on the pages, by whom and why; and every page and component as it was before one change |
| `search_observations(query, slug?, since?)` | full-text over summaries |
| `create_reminder(slug, text, at?, repeat?)` | a text sent to the admin at one time, or repeating by a crontab; `list_reminders()`, `update_reminder(…)` and `delete_reminder(slug)` beside it |
| `create_scheduled_task(slug, text, at?, repeat?)` | something a session does at a time, and reports; `list_scheduled_tasks()`, `update_scheduled_task(…)` and `delete_scheduled_task(slug)` beside it |
| `request_component_type(name, draws, config?, needs?, takes?)` | asks the coding agent for a type that no component has; an address, code or a life tracker's name is refused |
| `request_change(now, wanted)` | asks the coding agent for any change to Golaiet's code (a fix, an ability, a feature, behaviour, looks), when the admin asks; refused what a component type is, and in a scheduled run |
| `message_agent(name, text)` | leaves a message with another agent, for it to collect; only in the admin's own conversations, and never to the coding agent |
| `add_note(slug, text)` | appends one dated line to the lane's own file in the vault, when Guy asks for a note; the only write outside the database |

A cadence is `hourly`, `daily`, `weekly` or a crontab in the admin's time
zone, once an hour at most. It moves a tracker's collect jobs; a kind's fixed
schedules stay (a topic is judged on Mondays).

A reminder is a `job` row of kind `reminder` and no tracker: its text in
`params`, trigger `cron` or `once`. `scheduler/scripts/reminder.py` sends it
to Telegram with no session, and to the agent the admin talks through only
when there is no Telegram, since that agent does not ring. One that did not
land is sent again by the heartbeat. A one-time reminder runs however late
the scheduler is and is switched off after it. Reminders and the sync have
threads of their own, so that sessions that fill the others do not hold them.

A scheduled task is a `job` row of kind `scheduled_task`, with its request in
`params`. It is not an entry of the admin's task list: Golaiet does it, not he.
`agent/flows/scheduled_task.py` opens a fresh session for it, with the web
tools and five that read (`list_trackers`, `get_tracker`, `search_observations`,
`describe_data`, `run_query`); nothing it has changes a row. The flow, and not
the session, leaves the report with the agent the admin talks through, under a
line that says it is no instruction; with no such agent it goes to Telegram.
It is the one scheduled session that has both the web and the rows (D55): that
it carries no data out rests on its system prompt, which also sends a request
to do so back in the report, for advice. A failed one is announced and waits
for its next time. A one-time scheduled task is switched off before its session opens.

Reply sessions get all tools plus WebSearch/WebFetch. The Friday brief runs
on the same session with the three read tools only (`list_trackers`,
`get_tracker`, `search_observations`) and no built-in tool: it asks, and
records nothing. Collect sessions get
only `record_observation` plus the web tools. Assess sessions get
`record_assessment`, `raise_alert` and the tools that arrange the dashboard
and query the rows (`DASHBOARD_TOOLS` in `agent/flows/assess.py`), and no
built-in tool at all (`--tools ""`, probed 2026-10-10: the MCP tools stay).
They are the only scheduled sessions that may arrange it: a session that reads
the web and the rows could be talked by a page into carrying the rows out (a
scheduled task has both, by the admin's decision, and arranges nothing).
There the tools ask for a reason (`why`) and refuse to remove a page, or a
component that no scheduled run added. No session has Bash or the
file tools at all (`--tools` narrows the built-ins; MCP tools are unaffected).

## 6. Agent runtime

- **Runtime:** Claude Code CLI, headless: `claude --print --output-format json --mcp-config <per-run file> --strict-mcp-config`. **`--safe-mode` is never used**: probed 2026-10-09, it disables every MCP server including the one on the command line (init reported none). `--bare` is never used either: it strips the web tools. Host customisations are kept out by pointing `CLAUDE_CONFIG_DIR` at a directory of our own (the same tool probe: 27 s and 67k input tokens with the host config, 4 s and 50k with a clean one) and `--tools WebSearch,WebFetch` leaves Bash and the file tools out of the session entirely.
- **Identity:** one agent, "Golaiet". System prompt in `agent/CLAUDE.md`, versioned in this repo. A prompt says what to do; it never repeats a value that lives in the data (practice lists and thresholds went stale in `Life/Golaiet` prompts).
- **Continuity:** per-conversation `--resume`, through `agent/session.py`. A resumed session keeps the system prompt and the tool definitions it was opened with, whatever the command line says (found 2026-12-30: a tool that had changed never reached the live conversations). So once the prompt or a tool changed, the next message opens a new session, which is given the latest messages of the conversation. A stale session id degrades to a fresh session and the new id is stored (Organism rule).
- **Thinking cap** on reply sessions (the conflict map's ask box went from 80 s to 14 s with a 1,500-token cap). No cap on collect sessions.
- **Cost:** every `JobRun` records `cost_usd`. Billing or quota markers in the CLI output stop the whole loop, not just the job. The marker list is a maintained file, because an unknown quota message once burned a queue.
- **Memory:** Phase 0 has none beyond resumed sessions and tracker briefs. Whether to add a git-tracked `MEMORY.md` the agent edits is an open decision.

### 6.1 One agent run, step by step

Five long-lived processes and two short-lived ones. All database access
goes through the Django ORM, in whichever process it happens.

| Process | Lifetime | What it is |
|---|---|---|
| PostgreSQL | always | `docker compose`, port 5435 |
| `web` | always | Django under gunicorn (threaded workers, so an open focus stream does not park one): `/api/*`, SSE focus stream, admin. Reached only through `dashboard` |
| `dashboard` | always | nginx: the React build at `/`, everything else proxied to `web`. Owns host port 8003 |
| `door` | always | `manage.py agent_door`: the MCP server other agents reach at `/mcp`. Owns host port 8004. Stores and hands over rows; runs no session |
| `scheduler` | always | `manage.py run_scheduler`: APScheduler loop, the Telegram long-poll thread, the listener for agents' messages, the agent runner |
| `claude` | per run | Anthropic's CLI, started by the scheduler, logged in with Guy's plan |
| `mcp_tools` | per run | `manage.py mcp_tools`: a Django process started **by the CLI**, speaks MCP over stdin/stdout |
| browser | kiosk | the React app; talks only to its own origin |

The MCP server is not a wrapper around Django. It **is** a Django process,
the same code and settings as `web` and `scheduler`, whose only job is to
expose the agent's functions (six in Phase 0, nine by Phase 1, ten since Phase 4, eleven with `message_agent`, fifteen with the reminders, twenty-four with the pages and components, twenty-six with the queries, twenty-eight with the versions, twenty-nine with `request_component_type`, thirty with `request_change`, thirty-four with the scheduled tasks) to the CLI over a pipe.

```
Guy ──Telegram──▶ scheduler.poller ─▶ Message(in) + Job(reply)   [ORM → Postgres]
                                           │
                  scheduler.runner  ◀──────┘ claims the job
                        │ builds prompt (system prompt + tracker summary + message)
                        │ spawns:
                        ▼
                  claude --print --output-format json --resume <session> --mcp-config agent/runs/mcp-<uuid>.json
                         --strict-mcp-config --allowedTools "mcp__golaiet__*,WebSearch,WebFetch" --tools WebSearch,WebFetch
                        │
                        │ reads mcp.json → spawns its own child:
                        ├──────────────▶ python manage.py mcp_tools   (Django + ORM, stdio)
                        │                      ▲      │
                        │  model says:         │      │ runs the function:
                        │  create_tracker(...) ─┘      │ Tracker.objects.create(...)
                        │  ◀── result JSON ───────────┘ default jobs created      [ORM → Postgres]
                        │
                        │ model says: set_focus("country-risk/isr") ─▶ same path ─▶ Focus row updated
                        │ model writes final text, CLI exits with
                        │ { result, session_id, total_cost_usd }
                        ▼
                  scheduler.runner  ─▶ Message(out), Conversation.session_id, JobRun(cost)   [ORM → Postgres]
                        │
                        └──Telegram sendMessage──▶ Guy

                  web (SSE)  ──▶ dashboard sees the Focus row change, re-renders   [ORM → Postgres]
```

Who calls whom:
- The scheduler calls the CLI. The CLI calls the MCP server. Never the
  other way round: the MCP server cannot start an agent, send a Telegram
  message, or schedule anything. It can only run those functions.
- The CLI calls Anthropic's API itself, under the plan login. Golaiet never
  holds an API key.
- Nothing in an agent run talks to Telegram. The runner sends the reply
  after the CLI has exited, so a crashed session produces a failed JobRun
  and an error message, never a half-reply.
- A scheduled `collect` run is the same picture without the Telegram ends:
  the scheduler fires on cron, the runner spawns the CLI with a fresh
  session and only `record_observation` allowed, the CLI exits, the runner
  records cost. Deterministic kinds (price ticks) skip the CLI entirely and
  run a Python function in the scheduler process.

### 6.2 Inside step 4: the CLI and the tool server

**What the CLI is told.** The runner writes a small JSON file per run and
passes it with `--mcp-config`:

```json
{ "mcpServers": {
    "golaiet": {
      "command": "/Users/guyhod/Kruv/dev/golaiet/.venv/bin/python",
      "args":    ["manage.py", "mcp_tools"],
      "cwd":     "/Users/guyhod/Kruv/dev/golaiet",
      "env":     { "DATABASE_URL": "...", "GOLAIET_JOB_ID": "…", "GOLAIET_MESSAGE_ID": "…" }
} } }
```

The file is per run because `env` is how the tool server learns *which*
job and message it is serving. That is what lets `create_tracker` fill
`created_by_message` without the model having to pass ids around.

**What the CLI does with it.** On startup it runs that command as a child
process and keeps the child's stdin and stdout as a pipe. Everything on the
pipe is JSON-RPC 2.0, one JSON object per line. The sequence for a run:

```
CLI → server   {"method":"initialize", "params":{protocolVersion, clientInfo}}
server → CLI   {"result":{serverInfo:{name:"golaiet"}, capabilities:{tools:{}}}}
CLI → server   {"method":"notifications/initialized"}
CLI → server   {"method":"tools/list"}
server → CLI   {"result":{"tools":[ {name:"create_tracker", description:"…",
                                      inputSchema:{type:"object", properties:{…}, required:[…]}}, … ]}}
      … the CLI now shows the model a tool named mcp__golaiet__create_tracker …
      … model decides to call it …
CLI → server   {"method":"tools/call", "params":{"name":"create_tracker",
                 "arguments":{"slug":"topic/vram-supply","kind":"topic", …}}}
server → CLI   {"result":{"content":[{"type":"text","text":"{\"slug\":…,\"first_run_at\":…}"}]}}
      … CLI hands that text to the model as the tool result …
      (repeat tools/call as needed)
CLI exits  →   child gets EOF on stdin, exits too
```

The server never sends anything the CLI did not ask for. It answers
`tools/list` once and `tools/call` as many times as the model calls a tool.

**What the server is.** `manage.py mcp_tools` is an ordinary Django
management command. `manage.py` loads settings and the ORM before the
command body runs, so by the time the server starts, `Tracker.objects` and
the rest work exactly as in a view. The body uses the official `mcp` Python
package:

```python
from mcp.server.fastmcp import FastMCP
from golaiet.agent import tools          # the plain functions

server = FastMCP("golaiet")
for function in tools.ALL:               # create_tracker, record_observation, set_focus, …
    server.tool()(function)              # name, docstring and type hints become the schema
server.run(transport="stdio")            # blocks: read a line, dispatch, write a line
```

Each function reads `GOLAIET_JOB_ID` / `GOLAIET_MESSAGE_ID` from the
environment for provenance, validates its arguments against the tracker
kind, does its ORM work, and returns a dict. The `mcp` package turns the
dict into the JSON-RPC reply. An exception becomes an error result the
model can read, not a crash of the pipe.

**Database.** The server process opens its own PostgreSQL connection
through the ORM, as any Django process does. It writes in short
transactions, one per tool call. Two agent runs in parallel are two CLI
processes with two tool servers and two connections; PostgreSQL handles
that, and the scheduler bounds parallelism anyway.

**Constraints that come with the pipe.**
- stdout is the protocol channel. The server must never `print()`; all
  logging goes to stderr, which the CLI collects and the runner stores in
  `JobRun.log`.
- One server per CLI run. It lives exactly as long as the session and is
  killed with it on timeout, so there is nothing to clean up.
- The model only ever sees tool names, descriptions and schemas. It never
  sees Python, settings, or the database. Permission is the `--allowedTools`
  list on the CLI side: a collect session that is allowed only
  `mcp__golaiet__record_observation` cannot call `set_focus` even though
  the server offers it.

## 7. Dashboard

- One Vite + React app (`dashboard/`, no other dependencies), built in its own image (`dashboard/Dockerfile`, node stage then nginx) and served at `/` on port 8003; nginx proxies `/api`, `/admin` and `/static` to the Django container, with buffering off on the event stream. No `file://`, no Obsidian Sync hop, so the kiosk opens a URL. On the host, `make dashboard-dev` runs Vite on 5174 against `make run` on 8003.
- Shell: header (heartbeat time, stale banner when the health endpoint says so, the latest alert of the last 24 h), main view. The drawer arrives with the globe.
- **View registry:** `{ feed, globe, price, roadmap }`. A tracker kind names its view and whether it wants the wide module. `feed` is generic: assessment tile, observation list, provenance to sources. `globe` (country_risk) paints every country tracker by level and shows the opened country's record beside it; clicking another painted country switches the record locally.
- Overview (no focus): tiles of all active trackers by latest level, hottest first (`level_rank` from the API, so the app knows no kind's levels). Click a tile: local drill-down into its view. Life trackers (`practice`, `roadmap`) are left out of it: they have their own screen.
- Life: `roadmap` is a screen, not a module. It draws `GET /api/life` in one read (pulse row, burning, focus, the week ahead, the map, next actions, what passed); a click opens a drawer whose History is the tracker's observations from `GET /api/trackers/{slug}`. It is the main screen: the app opens on it, at `/` and at `/life` alike, with the bar to every other screen (the admin's call, 2026-12-29; until then `/life` was a wall that showed it alone).
- Focus event (`/api/focus/stream`, one event per change, reconnects by itself): switch to the tracker's view with the pushed parameters, to a screen or a page, or, with nothing named, close what is open and return to the main screen, Life. Every open window acts on it once; one that a connect repeats changes nothing. The same stream carries a `data` event when something was recorded or changed, and every screen then reads again what it shows; once a minute it reads anyway, which is all there is when the stream is down.
- Pages (`GET /api/pages`): the bar has the fixed screens and after them the pages, each with its components ready to draw, read every 15 s and at once after a focus. A component's title opens it large; a tracker's name in it opens the tracker. A focus goes to the component's page, scrolls to it and marks it. The screen lays components out by itself from their order and size: four columns, two under 80rem, one under 45rem. A component that cannot be drawn says so in its own frame and leaves the page standing.
- Geometry ships with the app; no network at render time (conflict map rule, keeps a static export possible).

## 8. Deployment

One compose stack, on one machine. From 2026-10-10 that machine was the
Mac; since 2026-12-25 it is an always-on host, a Raspberry Pi 5 (arm64,
Debian) on the home network (`docs/ops/HOST.md`). The Mac is where the
code is developed, and its database is a marked copy. From outside, a
Cloudflare tunnel, a service of the host and not of the stack, carries the
dashboard and SSH; nothing listens on the internet.

Ports chosen not to collide on the Mac: PostgreSQL 5435, dashboard 8003
(Django behind it), Vite dev 5174 (Organism uses 5432; investment_engine
5433, 8000, 8001; conflict map 5434, 8002, 5173). Everything runs under
`docker compose` (`make stack`): `db`, `migrate`, `web`, `scheduler` (the
Claude CLI inside, on the plan OAuth token, session store on the
`claude_state` volume), `door` and `dashboard`. The dashboard is published on the
machine's own address alone; on a host, the private network's proxy hands
it on to Guy's devices. The admin is behind Django's own login, and
so are the dashboard and its API (`api/access.py`): an admin-site
user who may view trackers reads them. `/api/health` alone is open. The API's one
write is `POST /api/components/<slug>/tasks/<id>`, a task ticked on the screen or opened again: it takes a user who may add
observations, and files a new entry of the journal in the place of the old one, as the agent does.

The vault is mounted into `scheduler` alone, at `/vault` (`VAULT_HOST_DIR`
in `.env`; unset, an empty folder), for `add_note` and nothing else. The
end-to-end stack always mounts the empty folder. The vault does not move
to a host.

**One live system.** Two facts about a database are kept by Postgres itself
and in no table (`core/standing.py`). The scheduler holds an advisory lock
for as long as it lives, so a second scheduler on the same database
refuses, and anything can read whether one is alive. And a copy of the
live database carries a comment on the database, the mark: on a marked
database the scheduler refuses to start, stops if it finds the mark on a
later tick, and Telegram counts as not configured. A copy holds the live
one's bot token and chat, and without the mark it would be a second live
system on the same bot.

**Dumps and copies.** `core/backup.py` writes the whole database as one
`pg_dump` archive with its row counts beside it, counted in the dump's own
snapshot: the nightly `backup` job (thirty days kept in a mounted folder
outside the working copy), `backup_db` by hand, and `GET /api/dump` for
another machine that holds the token. `pull_db <file or address>` replaces
a machine's database with a dump: restored into a new database beside the
live one, checked and migrated there, marked as a copy unless `--takeover`
is said, and only then swapped in by name; the database that was there is
kept. Every statement on a whole database is in `core/restore.py`.

**Knowing that it is down.** Nothing inside the stack can report that the
stack is down, so the heartbeat calls an outside address when one is set
(`HEARTBEAT_PING_URL`), and a service there alerts when the calls stop.

**Deploying** to a host is `deploy.sh`, run on the Mac: it brings the host
to `origin/main` after a dump, and checks it from the Mac.

Telegram long polling needs no public URL, no ngrok and no webhook secret.
Alerts are enabled by the presence of the bot token and chat id, never by a
separate flag.
