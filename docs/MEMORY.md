# Memory: a design under discussion

**Status: a proposal. Nothing here is decided and nothing here is built.**
This document collects a conversation between the admin and Claude on
2027-01-02. It exists so that the admin can comment on it line by line.
What gets decided moves to `DECISIONS.md` as rows; the rest is deleted.

Every example in this document is invented. Nothing in it comes from the
admin's vault or from what Golaiet has recorded.

How to read it: sections 1 to 4 say what the idea is. Sections 5 to 8 say
how it meets the code that exists. Section 9 is the list of open
questions, numbered so that a comment can name one.

## 1. The gap

Golaiet keeps what was said (messages) and what was seen (observations).
It has no place for what it **learned**: that two subjects belong together,
that something was decided and why, what the admin prefers.

Three facts from the code show the gap:

- D7 in `DECISIONS.md` says: no agent memory beyond resumed sessions and
  tracker briefs. It was decided for the first phases, and `ROADMAP.md`
  leaves memory for Phase 5.
- A new session gets the latest 40 messages of its conversation and
  nothing else (`agent/session.py`). A session is opened again whenever the
  prompt or a tool changed, so this happens after most deploys.
- There is no relation between two trackers. The `link` table of D3 was
  decided and never built.

## 2. What memory is

The admin's definition:

> Memory is the interface between the agent and everything it has gathered.

It is an interface, not a store. It has two doors.

```
 raw input                                            the agent
 (a message, a page,      IN                  OUT     (its prompt,
  a price, a report)  ──▶ index ──▶ [ memory ] ──▶    its tools)
                                       │
                                       └──────────▶   the dashboard
```

### 2.1 The way in: indexing

A piece of raw input arrives. Three steps follow.

| Step | What happens | In Golaiet today |
|---|---|---|
| Extract | A model turns the input into one or more pieces of knowledge | Exists: every write goes through `record_observation` |
| Attach | The piece is tied to the things it is about | Only "which tracker" |
| Reconcile | Does it replace an older piece? Does a conclusion that rested on the older piece need another look? | Almost nothing: one page is not filed twice, and journal and practice entries can be replaced |

### 2.2 The way out: retrieval

| Part | What it does | In Golaiet today |
|---|---|---|
| The essentials | The main things Golaiet knows enter the prompt at the start of every conversation | Missing |
| What is relevant now | The latest subjects, and the subjects associated with them | Only the latest messages |
| Navigation | The agent sees something that looks meaningful and pulls more, through tools | Exists for observations only (`search_observations`, `run_query`) |

"Associated" is where relations pay off: the subjects associated with a
subject are its neighbours in the graph of section 4. Search by similarity
of meaning can be added later if neighbours turn out not to be enough.

## 3. Two layers behind the interface

```
 Layer 1: pieces of knowledge            Layer 2: what Golaiet knows
 ─────────────────────────────          ──────────────────────────────
 one dated fact with its source          things, relations between them,
 never edited                            conclusions, decisions
 a newer piece can replace an older      each one says what it rests on
          │                                         ▲
          └──────────── rests on ───────────────────┘
```

### 3.1 Layer 1: pieces of knowledge

The admin first called these "events" and then said that "piece of
knowledge" fits better: it is something the system holds, not always
something that happened.

This layer exists. It is the `Observation`: a dated fact, with a source,
attached to a tracker, never edited (`core/models.py`). A model already
extracts several of them from one news page; a price reading is one; a
report in a conversation is one.

The admin's sketch: a piece is never changed, and a field on it points to
the newer piece. An empty field means the piece is current, and the chain
can be walked back. The code does the same with the pointer turned around:
the newer piece names the older one it replaces (`payload.replaces`,
`payload.retracts`), and `Observations.counted()` leaves the replaced ones
out. The result is the same. The direction in the code never touches the
old row, which is what "never edited" asks for. What is missing: today
only entries of a journal and of a practice can be replaced.

### 3.2 Layer 2: what Golaiet knows

What Golaiet concludes from conversations, from pieces of knowledge and
from what was collected, and the relations between things, as a graph.

Today this layer is small and scattered:

| Where | What is there | Tied to layer 1? |
|---|---|---|
| `Assessment` | A judgment on one tracker: a state, a reason, the observations it rests on | Yes. The only place |
| `Tracker.brief` | How one tracker is collected and judged, in text | No |
| `Conversation.conventions` | The admin's standing rules, read in every reply. No tool writes it | No |
| `Page`, `Component`, `Focus` | What is worth showing. A page that exists says "this matters" | Through a query |
| Outside Golaiet | The admin's own notes, and the memories of the agents he talks through | No |

A note on dashboards. Most components are a window on layer 1 and not a
conclusion: a price chart is computed again on every read and stores
nothing. Two things on the dashboard are layer 2: the choice of what to
show, and what is computed above observations (a streak, a level).

### 3.3 Three rules proposed for layer 2

1. **Every conclusion keeps links to the pieces it rests on.** This is the
   gain from separating the layers: when a piece is replaced, Golaiet knows
   which conclusions to look at again. `Assessment.evidence` already works
   this way.
2. **Every item says whose it is: said by the admin, or concluded by
   Golaiet.** Without this a guess becomes a fact over time. It continues
   the rule that a life tracker changes only on the admin's words.
3. **Nothing is edited.** A conclusion that changed is a new row that
   replaces the old one, as in layer 1.

## 4. The map: things and relations

This is the part taken from Palantir's Ontology (section 8): first say
which things exist and how they are tied, and let the screens and the
agent read that one map.

### 4.1 Kinds of things

| Kind | What it is | Invented example | In Golaiet today |
|---|---|---|---|
| Compass | The one criterion that everything else is measured against | "Does this bring me closer to X?" | Missing |
| Domain | A group of subjects | Health | Missing. A roadmap has a text field that says where it sits |
| Subject | Something that lives over time, with a state and a next step | "Learn the piano" | Exists: trackers of kind roadmap and topic |
| Practice | Something repeated, counted in days | Morning run | Exists |
| Task | One thing with a start and an end | Send a form | Exists: an entry of the tasks journal |
| Person | Somebody that subjects are about | A colleague | Missing |
| Decision | A dated closure: what was decided and why | "Not buying a car this year, because..." | Missing as a thing of its own |

A decision is the most useful memory. It is what stops Golaiet from
offering again something that was already ruled out.

### 4.2 Kinds of relations

A closed, short list. A relation is a row, so Golaiet can write one
through a checked tool and the schema does not change.

| Relation | Between | What it gives |
|---|---|---|
| part of | subject → domain, domain → domain | A domain's page shows everything under it |
| about | subject, practice, decision → person | One page per person |
| affects | subject → subject, across domains | When one moves, Golaiet knows what else to look at |
| feeds | a tracker of the outside world → domain | A stock shows up where money is discussed |
| closed by | subject → decision | Golaiet remembers what was ruled out and why |
| rests on | conclusion → piece of knowledge | Section 3.3, rule 1 |

"affects" matters more than "part of". Heavy subjects point at each other
across domains. A map that has only "part of" shows them as separate
things on separate screens, and that picture is wrong.

### 4.3 Dashboards are a reflection of the map

The admin's idea that started this: a tab can hold widgets of other tabs,
so that the Life tab shows a Finance widget and a Health widget, and the
Finance tab shows Stocks widgets.

Read through the map, this is not a relation between tabs. It is "part
of" and "feeds" between domains, and a tab is one way to draw a domain.
Built on tabs it gives a graph of screens. Built on the data it gives a
graph of knowledge that tabs, memory and the agent's answers all read.

The chain of the admin's example, as relations:

```
 Stocks ── feeds ──▶ Finance ── part of ──▶ Life
```

How the dashboard would show it, in both directions:

- **From the map to the screen.** The page of a domain shows one
  component for each thing directly under it or feeding it. The Life page
  shows a Finance component; the Finance page shows a Stocks component. A
  component that stands for a whole page opens that page when it is
  pressed, so the screen can be walked along the relations.
- **From the screen to the map.** When the admin asks to put a Stocks
  widget on the Finance page, that is also a statement about the world:
  stocks feed finance. Golaiet would record the relation and not only
  place the widget, so the agent and the memory know it too.

Not worked out: which component stands for a page inside its parent (one
number, a short list, a small chart), and who picks it.

Two facts from the code stand in the way:

- A `Component` belongs to exactly one `Page`.
- Life and Stocks are fixed screens written in code (`Focus.SCREENS`).
  They cannot hold or lend a component. To join the map they would have
  to become pages that Golaiet arranges.

## 5. Prompts: the agent's interface

**The admin's thought, not worked out yet:** the prompts should be the
agent's real interface, and also its ability to understand the memory
space and move inside it.

What the code already fixes, for when this is designed:

- A prompt never repeats a value that lives in the data (`CLAUDE.md`). So
  the essentials cannot be written into the system prompt. They would be
  put above the message by the flow, the way the admin's conventions are
  today (`agent/flows/reply.py`).
- A session keeps the system prompt it was opened with. A change to it
  opens a new session (`agent/session.py`).
- The whole graph in a prompt would be long and costly. The proposal is a
  short summary (the domains, the compass, the latest decisions) and tools
  for the rest.

## 6. The decision-making mechanism

**The admin's thought, not described yet:** one of the project's main
differentiators will be the mechanism by which decisions are made.

This section is a placeholder for it.

## 7. Where layer 2 is kept: database or files

Open. The admin leans to files, since observations are already in the
database, and asked for time to think.

| | Database rows | Files (text) |
|---|---|---|
| Relations ("everything under Health") | One query | Text has to be scanned and parsed |
| The dashboard | Reads rows already | Needs a translation layer |
| A link from a conclusion to an observation | A foreign key | An id inside text, easy to break |
| Free text (a conclusion is often a paragraph) | Awkward | Natural |
| The admin reads and fixes by hand | Through the admin site | In his own editor |
| A model reads and writes it | Through tools | Directly, and models do this well |

Claude's recommendation: split by kind of content, not by layer.

- **Rows:** the things, the relations, whose word it is, what it rests on.
  Short and checked.
- **Files:** the long text of a thing. Its row points at its file.

The database is then a router: a short row says what a thing is and how
it is tied, and the content lives in the thing's file.

At this size (hundreds of things, not millions) no special search engine
is needed.

One practical point is open: files would have to be reachable both from
the host that runs the stack and from the admin's own editor.

## 8. What is taken from Palantir, and what is not

Palantir's Foundry Ontology holds everything as objects of defined types,
links between them, and actions: the only way to change anything, checked,
logged, and open to a person's review. An agent there gets two tools, a
query over the objects and the actions. It has no free notebook. Its
memory is the objects.
Sources: [core concepts](https://palantir.com/docs/foundry/ontology/core-concepts/),
[why an ontology](https://www.palantir.com/docs/foundry/ontology/why-ontology),
[an agent's tools](https://palantir.com/docs/foundry/agent-studio/tools).

Golaiet already works this way in small:

| Palantir | Golaiet |
|---|---|
| Object type | A kind (`core/kinds/`) |
| Object | A tracker |
| Action | A tool of `agent/tools.py`: checked, with the message it came from |
| Object query | `core/query.py`, one closed grammar |
| Permissions | `_trackers()` |
| A person reviews what an agent proposes | A station in state `proposed` |
| Links | **Missing** |

Taken: one map of things and relations that everything reads; every
change through a checked action; a conclusion tied to its evidence.

Not taken: an engine. Palantir is built for thousands of people and
somebody there defines every type ahead of time. Here the map grows from
use: a new kind of thing is added when it keeps coming up.

## 9. Open questions

Numbered so that a comment can name one. The admin asked to hold them
until the thoughts are in order.

1. Which domains are the base: the admin's own sections, a general list
   of life domains, or the first as the base and the second as a label?
2. Are people things in the map? This includes family, so it is also a
   question of privacy.
3. Does work enter the map with its content, or as one subject without
   detail?
4. May layer 1 stay as it is built, with replacing widened to every kind
   of observation? And where does the pointer live? Three ways to ask
   "which pieces are current":
   - Today: `Observation.objects.counted()`, a subquery over a number
     kept inside the JSON payload. Nothing in the database guards that
     number, and it gets slow at hundreds of thousands of rows.
   - The admin's sketch: the old row points at the new one, so
     `filter(point_to__isnull=True)`. The simplest and fastest query. It
     writes one field of the old row, once.
   - A real foreign key `replaces` on the new row, with the reverse name
     `replaced_by`: `filter(replaced_by__isnull=True)`. The same one-line
     query, and the old row is never touched.

   The second and the third are both good. Either is a change to the
   schema.
5. Where is the home of layer 2: Golaiet's database with a one-time
   import of what the admin keeps elsewhere, or the admin's notes as the
   source that Golaiet reads?
6. Database or files for layer 2 (section 7).
7. When are conclusions updated: in one scheduled pass (nightly), or
   during the conversation? Attaching a piece to its things can happen at
   write time in the same model call at almost no cost. Updating
   conclusions on every new piece means a model pass over everything
   Golaiet knows.
8. Not every raw input should become pieces of knowledge: news alone
   would be many model runs and much noise. Where is the line?
9. The agent the admin talks through may keep a memory of its own. Two
   memories drift apart. Which one is the source?
10. What are the prompts as an interface (section 5)?
11. What is the decision-making mechanism (section 6)?

## 10. Rules of this repo that any build must keep

- Agents never alter the schema. A thing and a relation are rows.
- A tool that reads trackers goes through `_trackers()`, so an agent that
  does not speak for the admin sees nothing of his life. The map would
  need the same gate.
- What is recorded reaches a component or `run_query` only through
  `core/query.py`. Following a relation would be added to that grammar.
- A session that has the web gets no tools that arrange or query. Memory
  that enters such a session's prompt is exposed to what a web page says.
- D7 is a decided row. Building memory needs a new decided row that
  amends it.
- Nothing from the admin's vault enters this repo.

## 11. A possible order, when building is decided

Not a commitment. Each step is useful by itself and easy to undo.

1. Domain, and "part of". This gives tabs that contain each other.
2. Decision, and "closed by". The most useful memory and the easiest to
   check.
3. Person, and "about".
4. "affects" and "feeds".
5. The way out: the essentials above every conversation, and neighbours
   as associations.
6. The scheduled pass that updates conclusions.
