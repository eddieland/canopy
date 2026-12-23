# Model A: one work item

## The idea

Everything you hand canopy is a piece of **work**, with one list, one page and one form of address. What it used to be
called becomes a filter, and what it could do while you slept becomes four columns on its row. The list is also the home
page, because "needs you" is a state of work and not a second list.

It borrows from [Linear](https://linear.app/enablement/guide/coming-from-jira.md) (from search), where a story, a task
and a bug are all an issue, and from [Claude Code](https://code.claude.com/docs/en/agent-view.md), whose one list puts
what needs input on top.

## The sidebar

Four rows, two in the foot, nothing that unfolds. In this order:

| Label | Route | Answers | Badge | In the demo |
|---|---|---|---|---|
| **Work** | `/work`, the home page | What needs me, what is moving, what comes back, what ended? | pieces of work with something for you to do or read; red if any is broken, else amber | 12, red |
| **Memory** | `/memory` | What have the agents learned, and what will they be asked? | proposals and lessons waiting for your yes or no | 2 |
| **Loop** | `/loop` | Is canopy itself all right, and what did it just do? | troubles that belong to no piece of work | 1: `api` has no clone |
| **Reports** | `/reports` | What did it cost, and is it getting better? | none, ever | |
| Guide, Settings (foot) | `/guide`, `/settings` | What does this word mean? How do I change this? | none | |

An **ask** is what Attention calls an item. Badges count pieces of work, not asks: ABC-099 has three and counts once.
Hovering Work gives the split: 1 broken, 8 waiting on you, 3 to look at. An ask that names a piece of work counts on
Work, one about a lesson on Memory, the rest on Loop. The browser tab shows Work plus Loop, 13. `canopy_unavailable` and
`disk_low` stop everything, so they are also a band over the list. Unread reviews become a `new` mark, with no badge.

The rail keeps today's two blocks under the nav: **Running** (3 rows and `+N more`, now with epic runs, which today's
leaves out) and **Spent** (24h and 30d, opening `/reports/spend`). Loop has tabs in the page: Runs, Ticks, Worktrees,
Sessions, Sources, Machine. So has Memory: Lessons, Ticket notes, Checklists. Reports keeps its cards.

### The list

One panel, named Work, with a box on top and five headed groups. A piece of work is in exactly one: the first that fits.

| Group | What is in it, and its order | In the demo |
|---|---|---|
| **Needs you** | any open ask, whatever else it is doing; broken first, then longest waiting | 12: ABC-100, epic:2, ABC-107, api#14, ABC-099, ABC-105, task:4, ABC-102, ABC-101, chore:deps, exploration:1 (invented), task:5 |
| **Running** | a run of its own is going; newest start | 4: chore:build-health, ABC-104, task:6, epic:3 |
| **Waiting** | nothing for you and nothing running; newest activity | 12: task:7, web#95, epic:1, ABC-103, ABC-130 to 136, ABC-150 |
| **Comes back** | recurring work between two runs; next due | 1: exploration:2 (invented) |
| **Ended** | merged, reported, published, stopped or failed; newest 8, then `Show all 27` | 27 |

The box says `Say what you want, or paste a ticket's key or a PR's address`. Words start a task, a key alone starts that
ticket, a PR's address asks for a review, and an `as` menu turns words into an epic or an exploration. Before Start it
prints how it read you: "Your words, as a task in web. It can push a branch of its own."

The filter bar has six facets and starts empty: **Kind** (ticket 16, task 4, epic 3, chore 2, review 2, exploration 2:
the 29 not ended), **From** (tracker, you), **Repo**, **Comes back**, **Part of**, **Asks for** (answer, plan, drafts,
review, finding, fix). Filters live in the address: `/work?kind=epic`, `?from=you`, `?repo=web`, `?back=1`,
`?in=epic:1`, `?asks=drafts`, `?has=pr`, `?show=ended`, `?q=`.

### The row

Left to right: a state dot; the reference, whose prefix is the kind, so there is no kind chip; the title, then `web#88`
for its PR and `in epic:1` for its parent; the four walls; a state word (`running 28m`, `on a reviewer`, `on the loop`,
`on room: one task at a time`, `on its parts: 2 of 4 entries filed`, `merged`); repository, cost, age. The walls are
words in fixed columns, never icons, and a narrow window moves them under the title, never drops them.

| Kind, as the reference shows it | **From**: whose words instruct it | **Reads** strangers' text | **Writes** code | **Returns** |
|---|---|---|---|---|
| ticket, `ABC-102` | `tracker, public` or `tracker, private` | `strangers` | `can push` | |
| task, `task:4` | `you` | | `can push` | |
| epic, `epic:1` | `you` | `strangers` | `its parts` | |
| chore, `chore:deps` | `you` | `strangers` | `never` | `every 6h, next 14:00` |
| review, `api#14` | `you` | `strangers` | `never` | |
| exploration, `exploration:2` | `you` | `strangers` | `never` | `a round a day, next 14:00` |

In Needs you each ask is a line of its own under the row: a verb (`Answer`, `Approve plan`, `Send drafts`,
`Read review`, `Fix`, `Look`), what it says, and how long it has waited. The line links to where the ask is settled; a
failure's links to the failed run. ABC-099 has three: `Send drafts`, `Approve plan`, `Look`. No line has a button, since
approving a plan from a list you have not opened is a mistake the page should not offer.

### A definition that comes back, in a list of things that end

- The definition is the piece of work. Its runs are inside it, never rows: build-health runs every two hours, and a row
  a run would bury the list in a day. It has no end, so it never enters Ended.
- A finding is an ask, which lifts the chore into Needs you until you file or dismiss it. The ticket you file is a new
  piece of work, marked `from chore:deps`.
- It keeps its seat. While a chore is up in another group, Comes back prints a line of links: "Also comes back:
  `chore:deps`, needs you; `chore:build-health`, running". So the group answers "are my watchers healthy?" even in this
  demo, where neither chore is resting.
- Taken out of the config, its row goes. Its page, known only from `chore_runs`, still opens by address and says so.

### The page of one work

One template at `/work/REF`, where a section with nothing in it is absent. In order: **head** (reference, title, state,
the verbs this one takes, and the walls as a sentence); **Needs you**, each ask with its control; **Why it is where it
is** (the newest decision or hold); **What came out** (PRs, a report, an epic's entries, findings, a brief);
**Conversation**; **Runs**; **Facts**. The sentence on ABC-102: "The tracker's words. Can push `agent/ABC-102-export`.
Only you see this conversation. Ends when its PRs merge."

The reply box says what Send does, because it differs: a ticket's wakes the loop, a task's runs it again, a chore's is a
standing note read on every run. After an ask is settled the page offers `Next that needs you: ABC-107` (key `j`).

### What stops it growing back

1. A thing with a reference is work, a run or a review. It gets a Kind value, never a sidebar row.
2. A new kind must fill the four walls. One that cannot is not work: it is a tab of Loop, Memory or Reports.
3. No saved views, pins or sub-rows in the sidebar, or `Epics` is back in a week as somebody's saved filter. The palette
   holds the names instead: "epics", "chores", "drafts" and "reviews" each open a filtered list.
4. The rows are one literal list in `nav.tsx`, a unit test fails on a fifth, and `ui/DESIGN.md` states the rule. The
   pressure then moves to the filter bar, capped at six, and to the sections of the page.

## Where every noun goes

Numbers are `INVENTORY.md`'s. "Its page" is `/work/REF`.

| Nouns | Fate | Where |
|---|---|---|
| 1 Reference | kept, promoted | the address of everything, and the only place a row prints a kind |
| 2 Ticket, 7 Task, 8 Epic, 25 Exploration (planned), 110 Chore | folded into work | values of Kind |
| 51 PR of someone else's, 55 Review request, 56 Review queue (planned) | folded into work | kind `review`, one piece per PR however often it is read; the queue is `?kind=review`, ranked |
| 73 Attention item, 74 Attention reason, 75 Question, 76 Progress question, 90 Needs-human, 111 Chore finding | folded into work | an ask: a line and its verb in Needs you; the reason's own word on its page |
| 3 Public or private, 10 Epic member, 16 Follow-up, 24 Repository | facet | From, Part of, Repo; a follow-up is a row once canopy works it, before that a line on its parent |
| 6 Phase, 32 Run kind and reason, 33 Run state, 70 Seen mark, 88 Hidden ticket | chip or mark | the state word, with the journal's own word in Facts; `new`; `hidden until 11 Oct` on ABC-103, which stays in Waiting |
| 12 Plan, 13 Feedback plan, 14 Epic plan, 15 Split and pieces | ask, then a page | `/work/REF/plan`; pieces are in Part of |
| 58 Review's draft, 60 Draft reply | ask, one word: draft | a line and its page; all at `?asks=drafts` |
| 5 Unit, 50 canopy's own PR, 62 Review thread, 63 Coworker's review, 64 Feedback, 66 CI check, 67 Gate, 68 Flaky check | inside | its page, one PR block per repository, or the PR whole at `/work/web%2388`; "unit" is gone |
| 52 Review, 53 Review finding, 54 Verdict and impact, 59 Revision, 65 Held finding | inside | the PR's page, or the ticket's when the PR is canopy's; all reviews at `/loop/runs?kind=review` |
| 4 Tracker ticket, 9 Epic entry, 11 Tracker epic, 71 Epic close-out, 17 Attachment, 18 Artifact, 19 Desk, 20 Start and stop, 22 Attempt limit and grant, 23 Forget, 89 Dismissal | inside | its page: links and verbs in the head, entries and output in What came out; Start is the box, a grant "Allow one more", the close-out "Did it build the plan?" |
| 77 Conversation, 78 Reply, 79 Agent's message, 80 Tracker comment, 81 Artifact comment, 94 Question to canopy (planned) | inside | its page, Conversation |
| 112 Note to a chore, 113 Chore try, 114 Schedule, 115 Finding limit, 116 Example chore and drift, 117 Chore summary | inside | the chore's page: Conversation, `Run now`, Returns, Facts, What came out |
| 27 Worker run, 28 Task run, 29 Chore run, 30 Review run, 31 Epic run, 34 Progress, 35 Transcript, 37 What a run changed, 118 Chore step and gate (planned) | inside | a run's page: `/work/run:41`, `/work/review:6/run`; the other three at `/work/REF/runs/N` |
| 26 Run, 36 Session, 40 Tick, 46 Worktree, 47 Connector, 48 Host | tab | Loop: Runs (every kind, epic runs included), Sessions, Ticks, Worktrees, Sources, Machine; tick and host stay in the header |
| 41 Overseer, 42 Decision and refusal | inside | a tick's page; Why it is where it is |
| 43 Loop, daemon and pause, 91 Working list, 92 Counts, 93 Loop-down band | frame | header, rail, badges, and the band over every page |
| 86 Notice to workers | band, renamed | "Message to every run", over every page while in force; set in Settings |
| 95 Memory, 96 Ticket note, 97 Proposal, 98 Lesson, 99 Lesson history, 100 Checklist, 101 Checklist item | page | Memory, in its three tabs, proposals first; a ticket's notes also on its page |
| 72 Reviewer's scores, 106 Skill, 107 Tool, 119 Report to 129 Trial | page | Reports, its pages as cards; 127 Reviews report is renamed "Who reviews"; spend also in the rail, the budget in the header, skills in Settings |
| 21 Queue label, 38 Agent role, 39 Model, 44 Capacity, 45 Timeout, 49 Housekeeping, 61 Review replies, 69 Trusted people | settings | Settings; capacity also as "on room", the model in a run's Facts |
| 82 Notification, 83 Sink, 84 Event and digest, 87 Done comment, 102 Standing instructions to 105 Prompt override, 108 Code outline (planned), 132 Settings to 135 Doctor, 138 Sign-in to 140 Telemetry | settings | Settings, files or CLI, as today; a persona is also a choice when you ask for a review; notifications link to `/work/REF` |
| 57 Shadow review, 85 Slack reply, 109 The canopy skill, 130 CLI-only measurements, 131 Workspace | not in the UI | as today; the section Workspace becomes Loop, and the word is only your directory again |
| 136 Search, 137 Jump palette, 141 Guide and glossary | frame | one box, `/` or Ctrl+K, over every reference, page and old name; Guide in the foot, its glossary gaining Work and Loop |

## What changes in truth

**Only presentation: the merge itself.** The journal and CLI already treat these as one subject (`parse_ref` and `VERBS`
in `core/conversation.py`, D075), and every wall follows from the kind and `starts`. No table, key, event name, prompt
or guard changes, and no `work` table, `work:N` reference or `canopy work` command is added. The server gains a
`WorkRow` model in `serve/schema/`, joined from the lists the stream already sends.

**The journal or the harness, to make the list honest:**

- A public ticket's question is only `tickets.phase = needs_human`; `conversation.awaiting()` reads private tickets. The
  page can lift it to Needs you, but `canopy status` disagrees until the attention list raises it too.
- `seen` allows only `kind = 'review'`, so a `new` mark on a finished task needs a migration.
- I found nothing that links a ticket to the chore finding it came from, so `from chore:deps` needs a column or a small
  table (the other parents have theirs), and only Dismiss on a finding: **File a ticket** is the study's addition.

## Long-term explorations

An exploration is a Kind value. It rests in Comes back and, unlike a chore, reaches Ended when it is done, spent or
stopped. Its page leads with the brief, and a round is a line inside it, not a run row. `exploration_changed`,
`exploration_stuck` and `exploration_ended` are asks. The page planned at `/tasks/explorations` is not needed.

A second new noun costs one Kind value, its four walls, a section of the page, a verb per ask, and a line in the box's
menu: no sidebar row, list page or badge. The bill falls on the page of one work, which already serves six kinds.

## Journeys

From the home page: `/work` here, `/attention` today. "Today" is `0-today.html` through `verify.mjs`; A is counted by
hand. Concepts are the nouns the path asks you to know.

| | Steps in A | Steps | Today | Concepts in A | Today |
|---|---|---|---|---|---|
| J1 | ABC-102's `Answer` line; type "Blue"; Send | 3 | 3 | work, question: 2 | 3 |
| J2 | ABC-105's `Approve plan` line; Approve (the kit derives this ask; the mock's list lacks it) | 2 | 2 | work, plan: 2 | 3 |
| J3 | ABC-100's `Fix` line, "Run 40 (fix-ci) failed", opens run 40 and what it said | 1 | 2 | work, run: 2 | 3 |
| J4 | ABC-099's `Send drafts` line, for web#88; Send all | 2 | 2 | work, draft, pull request: 3 | 4 |
| J5 | api#14's `Read review` line, reviews 5 and 6; Publish | 2 | 2 | work, review, draft: 3 | 4 |
| J6 | type in the box on the home page; Start | 2 | 3 | work: 1 | 2 |
| J7 | task:5, "Find out why the Android build takes twelve minutes": its report is on its page | 1 | 2 | work: 1 | 2 |
| J8 | chore:deps's `Look` line, the lodash advisory; File a ticket | 2 | 2 | work, finding, ticket: 3 | 4 |
| J9 | epic:1 in Waiting, "2 of 4 entries filed" | 1 | 2 | work, epic: 2 | 2 |
| J10 | none: the rail's Running and Spent, $20.56 in 24h | 0 | 0 | running, spend: 2 | 3 |
| J11 | Memory; Promote on `web-tests` | 2 | 2 | memory, proposal, lesson: 3 | 3 |
| J12 | ABC-107: Why it is where it is, "epic:1's plan changed C1 since you approved plan 11" | 1 | 1 | work, epic, plan: 3 | 4 |
| **Total** | | **19** | **23** | **27** | **37** |

No journey takes more steps than today, but the four saved deserve less credit than the total suggests. J3 saves one
because the ask line links to the run, which any model could do. As for the rest:

- J6, J7 and J9 save one each because the box and the whole list are the home page, and the price is reading. Attention
  shows 15 rows; this page shows 37, and epic:1 probably sits below the fold at 1720px. J9 swaps a click for a scroll.
- J7 stays at one step while task:5 has an open ask or is among the eight newest in Ended. After that, a search.

## Renames and redirects

**Web.** 29 routes become redirects by the settled recipe, and 11 of the 12 older ones are re-pointed so none chains.
Slack messages already sent keep working; `src/canopy/notify/message.py` writes the new addresses from then on.

| Old | New |
|---|---|
| `/`, `/attention` | `/work`; `?item=` opens the piece the item is about while it is still listed |
| `/tickets`, `/tasks`, `/epics`, `/chores` | `/work?kind=ticket`, `task`, `epic`, `chore` |
| the same with `/KEY`, `/N`, `/NAME`, and `/plan` or `/runs/N` after it | `/work/KEY`, `/work/task:N`, `/work/epic:N`, `/work/chore:NAME`, the rest unchanged |
| `/pull-requests`, its `/pr?url=`, its `/drafts` | `/work?has=pr`, `/work/repo%23N`, `/work?asks=drafts` |
| `/pull-requests/reviews`, then `/N`, `/N/run` | `/loop/runs?kind=review`, `/work/review:N`, `/work/review:N/run` |
| `/workspace` and its `/runs`, `/ticks`, `/ticks/N`, `/worktrees`, `/sessions` | `/loop` and the same under it |
| `/workspace/runs/N`, `/workspace/checklists`, `/reports/connectors`, `/system` | `/work/run:N`, `/memory/checklists`, `/loop/sources`, `/loop/machine` |

**CLI, config, events, prompts, tables: nothing is renamed**, `canopy task submit` and `[chores.NAME]` included. So the
UI keeps `task`, `epic` and `chore` in references and in Kind, and prints no `goal` or `routine` beside `epic:1`: a
rename left half done is what Jira's users complained of. Keys `t` and `r` focus the box.

## The case against

1. **Things that must not be confused now look alike.** "Move billing to the v2 API everywhere it is called" (epic:1)
   and "Move billing to the v2 API" (ABC-103) sit in one group. One is a plan over four tickets, the other can push
   code, and only a prefix and a word in a column say so. The page is worse: one reply box wakes a loop, starts a run,
   or leaves a standing note. Columns that repeat on most rows stop being read, and these four carry the whole merge.
2. **The home page never goes quiet.** Attention can be empty, and that is its best state. Work has 25 rows under
   whatever needs you, so "nothing needs me" is a heading to look for. A list of asks and a catalog want different
   densities, and this gives both one layout. Three asks counted as one also make the badge gentler than the day is.
3. **The nouns moved; they did not go.** Kind, with six values, is the old sidebar on its side, one click further for
   whoever thinks in tickets, and a new operator learns "work" on top of the other six. Pull requests and reviews lose
   lists with columns of their own (verdict, impact, checks), and Reviews has won its sidebar row back once already.

## The critic

1. **One of the four walls is wrong, on the row where it matters most.** The table leaves **Reads** blank for a task.
   `.agents/prompts/task.md` says a task reads "tickets and PRs and their comments", and TRUST_MODEL T6 gives its worker
   the private worker's tools and so "the same residual". The operator sees `task:6` as `you`, `can push`, no
   `strangers`, and trusts its branch more than a ticket's, though a comment could have steered both. `INVENTORY.md`
   has the same error. Fix: `strangers` on tasks too. Then all six kinds say it, and the column tells nothing apart.
2. **It takes away the place the operator works.** Today's Attention is a list beside a detail: the operator approves a
   ticket's plan, answers its question, grants another try or dismisses a finding with the list still there, and is led
   to the next item (`ui/src/routes/attention.tsx`). Here every ask links to another page. The kit has no split view, so
   no step count shows the loss. With 40 open items it is 40 page changes, and at least 80 lines before Running begins.
   Fix: keep the detail pane, which also meets the worry about approving unread, and fold all groups but Needs you.
3. **One inbox becomes three.** Attention holds everything now. Here it is split over Work, Memory and Loop, and the
   tab's number leaves Memory out. `api` has no clone, yet on the home page `task:7`, which runs in `api`, says only
   `on room: one task at a time`. `model_list_failed`, a broken reason, and `connector_failed`, which means the list may
   be stale, are a digit beside Loop, since only two reasons get the band. Loop's six tabs hold no list of troubles, so
   that digit opens onto nothing named. Slack links for a repository's item go to `/attention` (`item_page` in
   `message.py`), which redirects to the one page that will not show it. Fix: Needs you lists every ask, with or without
   a piece of work.
4. **The planned review queue has no place.** M77 ranks coworkers' PRs a watch found. Nobody handed them to canopy, so
   they fail "everything you hand canopy". `?kind=review` puts every match in Waiting, by newest activity and not by
   rank, with no slot for its reasons. It is the likeliest fifth row. Fix: give PRs to review an entry now.
5. **It repeats the hiding of Reviews.** They left the sidebar on 2026-10-24 and were back on 10-30. Here all reviews
   are a filter on a tab, `/loop/runs?kind=review`, without verdict and impact columns or the unread badge. `review:2`
   of api#12 is unread in the demo: it is a `new` mark in Ended, and gone from view once eight newer things end.
6. **The order is wrong as written.** "Broken first, then longest waiting" lets a PR parked on a reviewer for three days
   sit above a worker's question from this morning. `core/items.py` sorts parked reasons and chore findings last, and a
   PR with a `high` review first. The model's own demo list breaks its rule: chore:deps has waited since 08:00 and is
   tenth, behind epic:2 from 09:10. Fix: keep `grouped()`'s order and say so.
7. **The box can start work when you meant to look.** A field on top of a list reads as a filter. Type `ABC-130` to find
   it, press Start, and a public ticket is started privately, which nothing undoes (`START_KEEPS_PRIVATE`). The box also
   drops `Plan it first` and the tracker project, without which a task files no tickets. Fix: a key canopy knows opens
   its page; only an unknown key offers Start, saying "private from now on".
8. **Words that collide.** **Waiting** is the group that does not wait on you, while `canopy waiting` prints what does
   and today's label is "Waiting on you". **Running** is a rail block and a group with different members: ABC-101 is at
   work but listed in Needs you, so the group says 4 where 5 are at work. **Ask** meets the planned `canopy ask` (M73).
   **Returns** and **Comes back** are one idea. **Work** is already a panel on a ticket's page. Fix: rename Waiting to
   `On something else`, and use `Comes back` in both places.
9. **The sidebar would hold; the page would not.** The last cut held the top level too, and 17 sub-pages grew under it.
   The filter bar is full on its first day, six facets of six, and Loop opens with six tabs. `PAGE_GUIDES` gives a
   route one guide anchor, so the book on `/work/$ref` would open the same text for a ticket and a chore.

**Quiet days.** With nothing to do, 25 rows still follow an empty Needs you. With one repository it works best.
**Counts.** I walked J1, J3, J6, J7, J9, J10 and J12 by hand, and ran J7 on `0-today.html`.

| | Paper | Corrected | Why |
|---|---|---|---|
| J7 today | 2 | 1 | task:5 is already on Attention, and its row opens the report |
| J10, both | 0 | 1 | the rail shows 3 rows, and 5 runs are at work, so `+N more` is a step |
| J6 and J10 concepts in A | 1 and 2 | 2 and 3 | the box answers "as a task"; the rail is today's, charged 3 there |
| Totals, A against today | 19 to 23 steps, 27 to 37 concepts | 20 to 23, 29 to 37 | J3, J6 and J9 save a step each |

J3's saving is a link target any model can have. J1, J9 and J12 stand, and so does the count of 29 redirects.

**What it gets right, and no other approach would.** One address and one page for anything with a reference, as D075 did
for the CLI. The walls as words on every row. A chore that is one piece with its runs inside, and keeps its seat while
it is up. A new noun that costs a Kind and its walls rather than a row. And it leaves the CLI, config and tables alone.

Verdict: borrow in parts (the one page, the walls, the ticket and task list, the new-noun rule); not as the sidebar.
