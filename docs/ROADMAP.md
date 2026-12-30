# Roadmap

Phases are gated. Each has an exit test Guy can run from Telegram and a
list of what it deliberately does not include. Nothing starts before the
decisions in [DECISIONS.md](DECISIONS.md) are made.

| Phase | Name | Proves |
|---|---|---|
| 0 | The loop | Telegram ↔ agent ↔ database, scheduled collection, survives restart |
| 1 | The screen | Dashboard with a generic view; focus pushed from a conversation |
| 2 | War risk | First real tracker kind: `country_risk` with the globe; `topic` kind for antisemitism and VRAM |
| 3 | Stocks | `stock` kind with price monitor, thresholds, alerts |
| 4 | Life | `roadmap` (a lane of stations; named `campaign` until 2026-12-30) and `practice` kinds; the conversation becomes the collector; the Desktop runs retire |
| 5 | Digest and memory | Weekly digest, cost view, agent memory if still wanted |

## Phase 0: the loop

Build: Django project, PostgreSQL, `tracker` / `observation` / `job` /
`job_run` / `conversation` / `message` tables, Telegram long poller,
scheduler, agent runner, MCP tools (`list_trackers`, `get_tracker`,
`create_tracker`, `update_tracker`, `record_observation`,
`search_observations`), one tracker kind: `topic`.

Exit test, from Telegram:
1. "Track VRAM pricing and supply weekly" creates a tracker and two jobs, and the reply names them.
2. The first collect run writes at least one observation with a source URL and a cost.
3. "What's new on VRAM?" is answered from the database, not from a fresh search.
4. Restart Django mid-conversation; the next message resumes the same session.
5. A billing or quota wording in the CLI output marks the run FAILED with a `billing:` summary and sends one Telegram notice; later failures of the same job within the hour stay in admin.

Not in Phase 0: dashboard, assessments, alerts, focus, any kind but
`topic`, memory files, more than one chat.

## Phase 1: the screen

Build: `assessment`, `alert`, `focus` tables; `record_assessment`,
`raise_alert`, `set_focus` tools; `assess` job for `topic`; dashboard shell
with the overview and the `feed` view; SSE focus stream; alert delivery to
Telegram.

Exit test:
1. The kiosk browser opens the dashboard URL and shows every active tracker as a tile.
2. "Show me VRAM" moves the screen to the VRAM feed within 5 s. "Show everything" returns to the overview.
3. A weekly assess run writes an assessment with a reason; a level change produces exactly one Telegram alert.
4. Stop the scheduler for longer than the stale threshold; the dashboard shows the stale banner.

Not in Phase 1: globe, metro map, price panel, filters, drill-down beyond
the tracker's own observations.

Built 2026-10-10. Exit tests 1–3 passed live on the Mac (the judge filed an
assessment at `elevated` on two observations and one alert reached
Telegram; "Show me VRAM on the screen" and "Show everything" moved the focus
row through the agent in about 5 s each); test 4 relies on the health
endpoint's 65-minute threshold, unit-tested. Deliberately left out until an
incident asks for it: retrying failed alert deliveries (an alert that did not
land keeps `delivered_at` empty and says why in admin).

## Phase 2: war risk and topics

Build: `kinds/country_risk` ported from the conflict map (research prompt,
validator, heat taxonomy, peace-score rubric), the `globe` view with the
drawer as the sidebar, trend computed from consecutive assessments. Seed
`ISR` and its neighbours. Create the antisemitism tracker as a `topic` with
a region list in its subject.

Exit test:
1. "What's the risk of war in Israel?" opens the globe on Israel with the drawer, and the reply quotes the latest peace score, its reason, and its change since the previous assessment.
2. A scheduled research run for a neighbour changes heat; the globe recolours on the next load and an alert arrives if the level crossed.
3. "What happened on antisemitism this week?" is answered from observations grouped by region.

Not in Phase 2: structured feeds (ACLED, GDELT), counterpart arcs, filters
by kind or scope, researching all 249 countries.

Built 2026-10-10. Seven country trackers (ISR, PSE, LBN, SYR, JOR, EGY, IRN)
researched once each, 33 to 108 s and 15 to 24 cents a run; every first
judgment alerted once, Israel's second run (score 25, unchanged) alerted
nothing. Exit test 1 passed through the agent: the reply quotes level, score,
reason and the change since the previous judgment, and the screen opens the
globe on Israel. Test 2 is the weekly schedule, unit-tested through the level
rule. Test 3 waits for Guy to create the antisemitism tracker in Telegram.
Left out, as agreed: place markers on the globe (conflicts carry their place
in the record), the conflict map's old records (not imported), and the ask
box (Telegram is the ask box).

Israel's news desk, 2026-11-02: a country whose subject names desk lenses gets
a daily 06:30 session that files the day's items tagged by lens, the Monday
brief reads them as leads, and the News screen shows them as War (security)
and Politics (political and internal stability). Israel only for now, on
Guy's call; the desk is a subject field so a second country is rows. The
same evening, on Guy's feedback: the desk writes in Hebrew, reads his four
papers first (ynet, Maariv, Israel Hayom, Haaretz, in the subject), and files
one digest per lens, the state of play with a small bar figure where a number
tells it, which the screen shows above the items.

## Phase 3: stocks

Build: `kinds/stock` with a deterministic collect script (Yahoo batch
quote, 15 min in market hours), threshold assess rule, `price` view
(price line, thresholds, evidence list), a daily news collect session that
files observations against the ticker.

Exit test:
1. "Track CEG, good below 170" creates the tracker; the first tick lands within 15 minutes of market open.
2. Price at or below the line produces one alert and one open opportunity state; climbing back closes it without a second alert.
3. "Did anything change about my CEG thesis?" is answered from the news observations, with sources.

Not in Phase 3: the committee, the sanity gate, discovery, thesis
probability maths. The investment engine keeps running those until a tracker
asks for a judgment the thresholds cannot give.

**Built 2026-10-11.** `core/kinds/stock.py` (subject ticker + good_below,
levels watch/opportunity, alert only on the move into opportunity, a daily
news collect prompt) and `scheduler/scripts/prices.py` (one shared `prices`
job seeded like the heartbeat: a Yahoo batch quote every 15 minutes while
New York trades, one tick observation per quote, the threshold rule written
through the same `judge` function the agent's tool uses). `update_tracker`
accepts a new subject, so a line can be moved in chat. API: `/prices` per
tracker and `?sourced=true` on the detail to separate news from ticks.
Dashboard: the `price` view with Apache ECharts (the line against the
good-below line, level, last price, thesis, news). Exit test 2 (one alert on
the crossing, a quiet close) is proved by `tests/test_stock.py` with stubbed
quotes; exit test 1's first live tick lands on the first trading day, Monday
2026-10-12. Exit test 3 waits for the first news session. Deliberately left
out: a stretched-above line, holidays in the market clock (an idle pass),
and any e2e of the tick itself (it would need a third fake; the unit test
covers the rule).

Exit test 3 passed 2026-11-01, after the investment engine's 23 names were
imported on 10-28: "Did anything change about my CEG thesis?" was answered
in 29 cents from two filed news observations (search_observations twice,
get_tracker, no web search) and the screen moved to the CEG price view. The
import also found the one live failure of the tick: Yahoo takes 20 symbols a
request, so the list is now sent in batches.

## Phase 4: life

The plan, step by step, is [LIFE_MIGRATION.md](LIFE_MIGRATION.md); its six
calls were decided on 2026-11-11 (DECISIONS D13 to D18).

Build: `kinds/practice` (events as observations) and `kinds/roadmap` (the
lane as the latest assessment), `/api/life` and the Life screen
(view `roadmap`) with the drawer's History, the life rules of the reply
flow, one vault tool, the Friday brief. Import the current `progress.md` as
the first state.

Exit test:
1. A Telegram message about a workout resets the red counter within a minute, and the reply names the date it recorded.
2. The wall screen shows the same map the React shell shows today, served from Golaiet instead of `data.js`.
3. A Friday question list arrives in Telegram instead of at the top of `Myself.md`, and an answer in Telegram updates the station.
4. For one week Telegram is the only input and the Desktop runs are paused; every life message gets a reply naming what was recorded. Then the runs are deleted.

Not in Phase 4: reading the Inbox, moving `Myself.md` or `TODO.md`, voice
notes, Siri shortcut input.

## Phase 5: digest and memory

Build: Sunday digest job across all trackers; cost per tracker on the
dashboard; agent memory file, if Phase 0–4 show the agent repeating
mistakes that a resumed session does not catch.

Exit test: "What should I know from this week?" returns one message that
covers every tracker with a change, nothing that did not change, and the
week's total cost.

## Beside the phases: other agents (2026-12-27)

Build: the door (`/mcp`: `send_message`, `read_messages`), a token for
each agent, one agent that speaks for the admin, a conversation for each, the listener.

Exit test:
1. An agent with a token sends a question and collects the answer; the run starts within a second of the message.
2. Two agents and Telegram are answered at the same time, and none sees another's messages.
3. An agent that does not speak for the admin asks about a practice and learns nothing.

4. The admin tells his agent about a practice; it is recorded as his, and an alert raised meanwhile comes back through the agent.

Not in it: a message pushed to the agent (it collects).

## Beside the phases: the dashboard that Golaiet arranges (2026-12-28)

Built in steps, each of which leaves a working system.

**Step 1, pages and components.** Exit test:
1. "Open a page named market" adds a tab to an open dashboard, with no reload.
2. "Put the dollar rate on it" creates a topic with a reading and a component; the first run fills it, and each later run adds a point.
3. A component moves to another page, changes its width and is removed, and the screen follows by itself.
4. The admin asks his agent to show one of them: the open dashboard goes to its page, scrolls to it and marks it.
5. The widgets that were on the board are components on a page named Board, and draw the same.

**Step 2, where a component's content comes from.** Exit test:
1. A table of every stock with its last price: a stock that is added later is in it by itself.
2. Values that Golaiet writes show as written, with the day they were written.
3. A field or a key that does not exist is refused, and the refusal lists what does.
4. A query in the session of an agent that does not speak for the admin returns nothing of the life trackers.
5. A page of ten components on half a year of data is read in well under a second.

**Step 7, a component type that is missing** (beside step 8). Exit test:
1. An agent that can only sign in through a browser is given the door's address; the admin logs in and approves, and it reads a message that waits.
2. What no type can draw is asked for in a conversation: a request is recorded, and a message waits for the coding agent.
3. A request with an address or with code is refused, with the reason.
4. The coding agent's session returns no tracker and no recorded row.
5. Once, for real: Golaiet asks, the coding agent opens a pull request, and it is not merged by itself.
6. Any change to the code that the admin asks for goes the same way, and a message to the coding agent by name is refused with the way to ask.

**Step 8, versions, and changes that nobody asked for.** Built before steps 3 to 7. Exit test:
1. "I don't like it, put it back" returns the screen to exactly what it was, with no reload.
2. Going back restores every field of every page and component, and can itself be undone.
3. A judge's run that changes the dashboard leaves one version marked as its own and one alert: what, why, and how to undo it.
4. A scheduled run that tries to remove a page, or a component that was asked for, is refused with the reason.

Next: a policy that keeps foreign code out of the browser, a chart whose every option Golaiet sets, and the fixed screens as components.

## Beside the phases: the journal (2026-12-28)

Build: the kind `journal`, whose fields each tracker names itself. Exit test:
1. "Track my sleep" opens a journal with fields that Golaiet chose, and the reply names them.
2. "I slept 6 hours" is stored as a number, a value out of its range is refused in words, and what was not said stays empty.
3. An average, a sum by category and a line over time are drawn from it with no code.
4. An entry gets its mark later ("it came true"), and is counted once.
5. An agent that does not speak for the admin learns nothing of it.

Not in it: the loop that writes to a journal by itself.

## After Phase 5: the direction (not yet a phase)

Guy's direction, stated 2026-11-11: conversations in Telegram will be many
and wide, on any subject, consultations included; the board grows from them
on its own; and later Golaiet takes on independent tasks.

The first part is already a rule: what the agent adds on its own is a
proposal (the amended rule on who adds what, D10), and Phase 4 builds it
into the reply flow. The rest is not designed. What it will need, in the
order it will bite: a session that does not grow without end (the board is
the memory, so a new session can open with the recent exchanges and
nothing else), and decisions on what an independent task may do, with which
tools and at what cost. Each gets its rows in DECISIONS.md and an exit test
here before anything is built.
