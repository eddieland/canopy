# Model A: one work item

## The idea

Everything you hand canopy is a piece of **work**, with one list, one page and one form of address. What it used to be
called becomes a filter, and whether it can push while you sleep is said on every row but a public ticket's. The
list is also the home page, the inbox and the archive, because "needs you", "new to read" and "finished" are states of
work and not lists of their own.

It borrows from [Linear](https://linear.app/enablement/guide/coming-from-jira.md) (from search), where a story, a task
and a bug are all an issue, and from [Claude Code](https://code.claude.com/docs/en/agent-view.md), whose one list puts
what needs input on top.

## The sidebar

Four rows, two in the foot, nothing that unfolds. In this order:

| Label | Route | Answers | Badge | In the demo |
|---|---|---|---|---|
| **Work** | `/work`, the home page | What needs me, what is new to read, what has stalled, what ended? | pieces of work, split as today: broken, waiting on you, to read or look at | 2, 12, 6 |
| **Memory** | `/memory` | What have the agents learned, and what will they be asked? | proposals and lessons waiting for your yes or no | 2 |
| **Loop** | `/loop` | Is canopy itself all right, and what did it just do? | none | |
| **Reports** | `/reports` | What did it cost, and is it getting better? | none, ever | |
| Guide, Settings (foot) | `/guide`, `/settings` | What does this word mean? How do I change this? | none | |

An **ask** is what Attention calls an item. The badge counts pieces of work, not asks: ABC-099 has three and counts
once. Red is broken, amber waits on you, grey is only to read or look at, so a glance tells a failure from news. A
trouble that belongs to no piece of work, such as a repository with no clone, is a row of Needs you all the same.
`canopy_unavailable` and `disk_low` stop everything, so they are also a band over the list.

The rail keeps today's two blocks under the nav: **Working** (every run at work, epic runs too, six at most and then
`+N more`) and **Spent** (24h and 30d, opening `/reports/spend`). Loop has tabs in the page: Runs, Ticks, Worktrees,
Sessions, Machine, which holds the sources. So has Memory: Lessons, Ticket notes, Checklists. Reports keeps its cards.

### The page

Two lines stand over the list, and the first row starts 174px down. The first is the title and the box. The second cuts:
**Now** or **Finished**, the kinds with their counts, a repository, and in Finished a text filter. The list is beside
the page of the chosen piece.

The box says `Hand canopy something: say what you want done, or paste a ticket's key or a PR's address`. Words start a
task, also when they hold a PR's address; a key or an address is read as one only when it is all you typed. A choice
turns words into an epic or an exploration. A key of a project canopy has seen no ticket of, such as `utf-8`, starts
nothing until you say whether it is a ticket or your own words. In focus it says so in a line that floats over the list,
so nothing below moves; as you type it says how it read you: "Your words, as a task in web. It can push a branch of its
own." A key canopy knows offers `Open`, which keeps what you typed.

A piece of work is in exactly one group, the first that fits:

| Group | What is in it, and its order | Where | In the demo |
|---|---|---|---|
| **Needs you** | any open ask, on a piece that ended too; the order `grouped()` gives | the part that scrolls | 18: task:2, ABC-100, ABC-133 to 136 (derived), epic:2, ABC-107, api#14, ABC-099, ABC-105, task:4, ABC-102, ABC-101, `api` with no clone, exploration:1 (invented), task:5, chore:deps |
| **New to read** | what ended with no ask open and you have not opened, except what you stopped; its result on the row | pinned under it, three at most | 2: api#12, task:1 |
| **Stalled** | nothing has moved for a week; what waits on you first, then on canopy | a line of its own with an amber count and whose turn it is; unfolded, that line is its head in the list | 4: ABC-130 to 132, ABC-150 |
| **Working** | a run of its own is going | a count on the last line, with what is at work in Needs you beside it | 4, `+1 above`: ABC-101 |
| **Queued or waiting** | everything else that is open, what you just handed over on top | a count | 4: task:7, web#95, epic:1, ABC-103 |
| **Scheduled** | recurring work between two runs; next due | a count | 1: exploration:2 (invented) |
| **Finished** | all that ended | a count that opens the view below | 28 |

The pinned part never scrolls away, whatever is above it. A click on Stalled or on a count unfolds that group in the
list and brings it into view, and so does an address that names it. Needs you's head cuts by what is asked: `fix 2,
answer 3, plan 8, drafts 1, review 1, look 5`. Cuts live in the address: `/work?kind=epic`, `?repo=web`, `?asks=drafts`,
`?in=epic:1`, `?has=pr`, `?q=csv`, `?show=finished`, `?open=stalled`.

**The order is canopy's own,** `grouped()` in `core/items.py`, as `canopy status` has it: broken, waiting on you, the
rest, and chore findings last; among equals a PR with a `high` review, then the longest wait. Inside a piece, the ask
the others wait behind comes first, so ABC-099 says `Approve plan` before `Send drafts`. A chore's findings are a group
apart there and one row with its other asks here.

**A row holds its place.** The order is the one the list had when you came to it. Sending ABC-099's drafts leaves it
tenth, though what it still asks would sort lower. When its last ask is settled it leaves, and the piece that took its
place opens. A piece you came to read stays until you choose another. Coming back to the page sorts anew.

**Finished** has the whole width until you choose a row: the piece, what came of it, how it ended, cost and age, under
Today, The past week, The past month and Earlier. "R8 runs twice, once per flavor" is read there without opening task:5.
What you have not opened is bold. The text filter reads titles, words and results, and so does the palette: `flavor`
finds task:5. Choosing a row puts its page beside the list, as everywhere else.

### The row

Left to right: a state dot; the reference, whose prefix is the kind, so there is no kind chip; the title; the trust
words; the PR or repository and the parent. Under it, one line for each ask: a verb (`Answer`, `Approve plan`, `Send
drafts`, `Read review`, `Fix`, `Look`), what it says, and how long it has waited. No line has a button, since approving
a plan you have not opened is a mistake the page should not offer. Outside Needs you, a row is one line and says what it
waits on: `on a reviewer`, `on canopy: CI is red`, `on its parts: 2 of 4 filed`.

Most rows are public tickets, so a row says whether it can push only when it is not one, in every group and in Finished.
A line over the list says that rule at every width: `No word: a public ticket, can push`. A wide Needs you adds whose
words it follows; a narrow list, and every other group, says only the push:

| Kind | In a wide Needs you | Elsewhere | On its page, always, as a sentence |
|---|---|---|---|
| public ticket, `ABC-100` | nothing | nothing | the tracker's words, so a stranger may have written them; can push its branch |
| private ticket, `ABC-102` | `private, can push` | the same | the same, and only you see the conversation |
| task, `task:4` | `your words, can push` | `can push` | its worker may still read what strangers wrote |
| epic, `epic:1` | `your words, its tickets push` | `its tickets push` | pushes nothing itself |
| chore, `chore:deps` | `reads strangers' text, never pushes` | `never pushes` | what it finds, it asks you about |
| review, `api#14` | `a coworker's code, never pushes` | `never pushes` | a draft, published only by you |
| exploration (invented) | `your question, never pushes` | `never pushes` | a round a day until it concludes |

### A definition that comes back, in a list of things that end

- The definition is the piece of work. Its runs are inside it, never rows: build-health runs every two hours, and a row
  a run would bury the list in a day. It has no end, so it never enters Finished.
- A finding is an ask, which lifts the chore into Needs you until you file or dismiss it. The ticket you file is a new
  piece of work, marked `from chore:deps`.
- It keeps its seat. While a chore is up in another group, Scheduled's head, unfolded, says "also chore:deps, in Needs
  you; chore:build-health, working". So the group answers "are my watchers healthy?" though no chore is resting.
- Taken out of the config, its row goes. Its page, known only from `chore_runs`, still opens by address and says so.

### The page of one work

One template at `/work/REF`, and the same beside the list. A section with nothing in it is absent. In order: **head**
(reference, title, state, and the trust words as a sentence); **Needs you**, each ask with its control; **Why it is
where it is** (the newest decision or hold; for a stalled ticket, what holds it, the last tick, and one control);
**What came of it** (a report, an epic's entries, findings, a brief, reviews); **Conversation**; **Facts**.

A stalled ticket says one of three things, each from the journal: an attempt limit reached (`Allow one more resume`:
ABC-130), a reviewer's turn (a link to the PR; none in the demo), or that no tick recorded why (`Ask canopy to go on`, a
reply that wakes the loop: ABC-131, whose review by canopy has not run, ABC-132 and ABC-150). A feedback plan you have
not approved is an ask, so its ticket is in Needs you. It offers no Stop: `canopy stop` refuses a public ticket, which
stops when its queue label is removed.

The reply box says what Send does, because it differs: a ticket's wakes the loop, a task's runs it again, a chore's is a
standing note read on every run.

### What stops it growing back

1. A thing with a reference is work, a run or a review. It gets a Kind value, never a sidebar row.
2. A new kind must fill the trust table. One that cannot is not work: it is a tab of Loop, Memory or Reports.
3. No saved views, pins or sub-rows in the sidebar, or `Epics` is back in a week as somebody's saved filter. The palette
   holds the names instead: "epics", "chores", "drafts", "finished" and "stalled" each open a cut of the list.
4. The rows are one literal list in `nav.tsx`, a unit test fails on a fifth, and `ui/DESIGN.md` states the rule. The
   pressure then moves to the line of kinds and to the sections of the page.

## Where every noun goes

Numbers are `INVENTORY.md`'s. "Its page" is `/work/REF`.

| Nouns | Fate | Where |
|---|---|---|
| 1 Reference | kept, promoted | the address of everything, and the only place a row prints a kind |
| 2 Ticket, 7 Task, 8 Epic, 25 Exploration (planned), 110 Chore | folded into work | values of Kind |
| 51 PR of someone else's, 55 Review request, 56 Review queue (planned) | folded into work | kind `review`, one piece per PR however often it is read; the queue is `?kind=review`; the ranked queue of M77 has no place of its own |
| 73 Attention item, 74 Attention reason, 75 Question, 76 Progress question, 90 Needs-human, 111 Chore finding | folded into work | an ask: a line and its verb in Needs you; the reason's own word on its page |
| 3 Public or private, 10 Epic member, 16 Follow-up, 24 Repository | facet or word | a trust word on the row; the parent on the row and `?in=`; the repository cut; a follow-up is a row once canopy works it, before that a line on its parent |
| 6 Phase, 32 Run kind and reason, 33 Run state, 70 Seen mark, 88 Hidden ticket | chip or mark | the state word, with the journal's own word in Facts; bold, and New to read; `hidden until 11 Oct` on ABC-103, which stays in Queued or waiting |
| 12 Plan, 13 Feedback plan, 14 Epic plan, 15 Split and pieces | ask, then a page | `/work/REF/plan`; pieces are on its page |
| 58 Review's draft, 60 Draft reply | ask, one word: draft | a line and its page; all at `?asks=drafts` |
| 5 Unit, 50 canopy's own PR, 62 Review thread, 63 Coworker's review, 64 Feedback, 66 CI check, 67 Gate, 68 Flaky check | inside | its page, one PR block per repository, or the PR whole at `/work/web%2388`; "unit" is gone |
| 52 Review, 53 Review finding, 54 Verdict and impact, 59 Revision, 65 Held finding | inside | the PR's page, or the ticket's when the PR is canopy's; all reviews at `/loop/runs?kind=review` |
| 4 Tracker ticket, 9 Epic entry, 11 Tracker epic, 71 Epic close-out, 17 Attachment, 18 Artifact, 19 Desk, 20 Start and stop, 22 Attempt limit and grant, 23 Forget, 89 Dismissal | inside | its page: links and verbs in the head, entries and output in What came of it; Start is the box, a grant "Allow one more", the close-out "Did it build the plan?" |
| 77 Conversation, 78 Reply, 79 Agent's message, 80 Tracker comment, 81 Artifact comment, 94 Question to canopy (planned) | inside | its page, Conversation |
| 112 Note to a chore, 113 Chore try, 114 Schedule, 115 Finding limit, 116 Example chore and drift, 117 Chore summary | inside | the chore's page: Conversation, `Run now`, Facts, What came of it |
| 27 Worker run, 28 Task run, 29 Chore run, 30 Review run, 31 Epic run, 34 Progress, 35 Transcript, 37 What a run changed, 118 Chore step and gate (planned) | inside | a run's page: `/work/run:41`, `/work/review:6/run`; the other three at `/work/REF/runs/N` |
| 26 Run, 36 Session, 40 Tick, 46 Worktree, 47 Connector, 48 Host | tab | Loop: Runs (every kind, epic runs included), Sessions, Ticks, Worktrees, and Machine with its sources; tick and host stay in the header |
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

**Only presentation: the names, the one address, and Needs you.** The journal and CLI already treat these as one subject
(`parse_ref` and `VERBS` in `core/conversation.py`, D075), the attention list is sent whole, and every trust word
follows from the kind and `starts`. No table, key, event name, prompt or guard is renamed, and no `work` table, `work:N`
reference or `canopy work` command is added.

**Server queries of its own: Stalled, Finished, and a result on a row.** The lists sent today cannot make them. They
hold the 200 most recently active tickets (`TICKETS` in `serve/views.py`), 100 reviews, 100 PRs and 50 ended runs; tasks
and epics come whole. A stalled ticket is the least recently active, so past 200 it falls off first, and the counts
would be wrong without saying so. `TicketSummary` has no result, PR, epic or cost. So: every open ticket by age,
Finished in pages with each result and a text filter, and every count from SQL.

**The journal or the harness, to make the list honest:**

- A public ticket's question is only `tickets.phase = needs_human`; `conversation.awaiting()` reads private tickets. The
  page can lift it to Needs you, but `canopy status` disagrees until the attention list raises it too.
- `seen` allows only `kind = 'review'`, so New to read needs a migration for every other kind. The prototype treats what
  ended in the last 24 hours as unread until opened, and says so on the group's head.
- A failed task raises nothing on canopy's attention list. task:2's ask is this model's, marked as such. It needs a
  broken reason in `core/items.py`, cleared by a reply or a stop as `task_ticket_unrecorded` is, or the page and `canopy
  status` disagree. Dismiss is new too: `canopy dismiss` takes only a chore's or a review's findings.
- The harness raises `plan_review` each tick for a feedback plan you have not approved (`loop/harness_items.py`). The
  demo's list lacks it for ABC-133 to 136, so the page derives those four asks and marks them `derived`.
- I found nothing that links a ticket to the chore finding it came from, so `from chore:deps` needs a column or a small
  table (the other parents have theirs), and only Dismiss on a finding: **File a ticket** is the study's addition.

## Long-term explorations

An exploration is a Kind value. It rests in Scheduled and, unlike a chore, reaches Finished when it is done, spent or
stopped. Its page leads with the brief, and a round is a line inside it, not a run row. `exploration_changed`,
`exploration_stuck` and `exploration_ended` are asks. The page planned at `/tasks/explorations` is not needed.

A second new noun costs one Kind value, its trust words, a section of the page, a verb per ask, and a line in the box's
menu: no sidebar row, list page or badge. The bill falls on the page of one work, which already serves six kinds.

## Journeys

From the home page: `/work` here, `/attention` today. Both are counted by `verify.mjs`, under the Rulings in `NOTES.md`,
on the prototype `a-one-work.html` as it stands after the second round.

| | Steps in A | Steps | Today | Concepts in A | Today |
|---|---|---|---|---|---|
| J1 | ABC-102's `Answer` line; type "Blue"; Send | 3 | 3 | work, ticket, question: 3 | 3 |
| J2 | ABC-105's `Approve plan` line; Approve (the kit derives this ask; the mock's list lacks it) | 2 | 2 | work, ticket, plan: 3 | 3 |
| J3 | ABC-100's `Fix` line; Open run 40 | 2 | 2 | work, ticket, run: 3 | 3 |
| J4 | ABC-099's `Send drafts` line, for web#88; Send all | 2 | 2 | work, ticket, draft, pull request: 4 | 4 |
| J5 | api#14's `Read review` line, reviews 5 and 6; Publish | 2 | 2 | work, pull request, review, draft: 4 | 4 |
| J6 | type in the box on the home page; Start | 2 | 3 | work, task: 2 | 2 |
| J7 | Finished; task:5, whose result is already on its row | 2 | 2 | finished, task: 2 | 2 |
| J8 | chore:deps's `Look` line, the lodash advisory; File a ticket | 2 | 2 | work, chore, finding, ticket: 4 | 4 |
| J9 | the kind epics; epic:1, "on its parts: 2 of 4 filed" | 2 | 2 | work, epic: 2 | 2 |
| J10 | none: the rail's Working and Spent, $20.56 in 24h | 0 | 0 | working, run, spend: 3 | 3 |
| J11 | Memory; Promote on `web-tests` | 2 | 2 | memory, proposal, lesson: 3 | 3 |
| J12 | ABC-107's line: Why it is where it is, "epic:1's plan changed C1 since you approved plan 11" | 1 | 1 | work, ticket, epic, plan: 4 | 4 |
| **Total** | | **22** | **23** | **37** | **37** |

No journey is longer than today's, and only J6 is shorter: the box is on the home page. J7 takes the way that still
works next month. On the day itself the answer is also on task:5's row in Needs you, there only because a ticket went
unrecorded, so the count does not use it.

- No concept is saved. An earlier count gave A 31, by not charging `ticket` or `chore` for choosing an ask's row.
  Today's Attention shows the same row and was charged for it, so both are charged here.
- J9 goes through a kind, which is today's sidebar entry under another name. It saves nothing.
- Every ask in J1, J2, J4, J5 and J8 is settled beside the list, as on today's Attention. J3 leaves it for the run.

## Renames and redirects

**Web.** 29 routes become redirects by the settled recipe, and 11 of the 12 older ones are re-pointed so none chains.
Slack messages already sent keep working; `src/canopy/notify/message.py` writes the new addresses from then on.

| Old | New |
|---|---|
| `/`, `/attention` | `/work`; `?item=` opens the piece the item is about while it is still listed |
| `/tickets`, `/tasks`, `/epics`, `/chores` | `/work?kind=ticket`, `task`, `epic`, `chore`; of `/tickets`, `?q=` is kept, `?show=done` is Finished, and the other cuts and `?view=board` are dropped |
| the same with `/KEY`, `/N`, `/NAME`, and `/plan` or `/runs/N` after it | `/work/KEY`, `/work/task:N`, `/work/epic:N`, `/work/chore:NAME`, the rest unchanged |
| `/pull-requests`, its `/pr?url=`, its `/drafts` | `/work?has=pr`, `/work/repo%23N`, `/work?asks=drafts` |
| `/pull-requests/reviews`, then `/N`, `/N/run` | `/loop/runs?kind=review`, `/work/review:N`, `/work/review:N/run` |
| `/workspace` and its `/runs`, `/ticks`, `/ticks/N`, `/worktrees`, `/sessions` | `/loop` and the same under it |
| `/workspace/runs/N`, `/workspace/checklists`, `/reports/connectors`, `/system` | `/work/run:N`, `/memory/checklists`, `/loop/sources`, `/loop/machine` |

**CLI, config, events, prompts, tables: nothing is renamed**, `canopy task submit` and `[chores.NAME]` included. So the
UI keeps `task`, `epic` and `chore` in references and among the kinds, and prints no `goal` or `routine` beside
`epic:1`: a rename left half done is what Jira's users complained of. Keys `t` and `r` focus the box.

## After a month with F

F folds Tickets, Tasks, Epics and Chores into Work and leaves Attention, Pull requests and Workspace alone. Going on:

- **Gained:** one place to look in place of three: an ask, its piece and its result are one row that never changes
  lists. The box is on the home page (J6: two steps, three in F's first round), and five kinds of page become one, at
  one form of address.
- **Not gained:** steps or concepts elsewhere, or anything on stalled and finished work that F could not show on Work.
- **Ask first:** in that month, how often did you go from Attention to Work, or back, for the same piece? If seldom,
  stop at F. If daily, Attention and Work are one page already, and this is it.
- **To build,** five PRs, each leaving the app whole: Needs you with its pane on `/work`; the server's queries for
  Stalled, Finished and results; `/work` as home, Attention redirecting; `/work/REF` for every kind, with the redirects
  above and `message.py`; then chores, reviews and Workspace.
- **To undo:** the first three are reverts. From the fourth on, Slack holds links to `/work/REF`, so going back is a PR
  of its own, and those redirects stay for good.

## The case against

1. **Things that must not be confused now look alike.** "Move billing to the v2 API everywhere it is called" (epic:1)
   and "Move billing to the v2 API" (ABC-103) sit in one group. One is a plan over four tickets, the other can push
   code, and a prefix and two words say so. A public ticket's row has no word, so an operator who has not read the line
   over the list takes silence for "nothing to know". One reply box wakes a loop, starts a run, or leaves a standing
   note.
2. **The home page does four jobs.** Attention can be empty, and that is its best state. Here an empty Needs you still
   has news, a stalled count and a line of counts under it. With two pieces of news the pinned part takes about a
   quarter of the list's height, from the asks.
3. **The nouns moved; they did not go.** The kinds over the list are the old sidebar on its side, one click further for
   whoever thinks in tickets, and a new operator learns "work" on top of the other six. Pull requests and reviews lose
   lists with columns of their own (verdict, impact, checks), and Reviews has won its sidebar row back once already.
   Tickets lose their board, a column a stage, and the `blocked` cut; nothing here replaces either.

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

## Changed after the critic

The prototype is `a-one-work.html`. Where it and the sections above differ, this section and the prototype win.

**Accepted.**

- **The list beside its detail is back (2).** Choosing a row or an ask opens the piece in a pane, with the ask you chose
  first. When its last ask is settled, the next piece that needs you takes its place. The piece's own address stays.
- **Only Needs you is open (2, quiet days).** The other groups fold to one line each, pinned under the list so none is
  hidden, naming what is inside. A quiet day is `Nothing needs you`, what is running, and three lines.
- **Reads is off the row (1).** With tasks corrected, all six kinds read strangers' words, so the page says it once and
  each piece's page says how. Three walls stay, as words: `tracker's words, private`, `can push`, `comes back daily`.
- **Needs you holds every ask, with or without a piece of work (3).** "api has no clone" is a row there, the badge is
  13, and Loop has none. task:7 says `on api, which has no clone`. Loop's Machine tab lists the troubles.
- **Attention's order (6).** Broken, then longest waiting, then what only asks for a look.
- **The box (7).** A key or PR canopy knows says `Open`, and nothing starts; an unknown key says it starts privately and
  stays so. `Plan it first` is back. It has a label of its own, so it does not read as a filter.
- **Words (8).** Waiting is `On something else`, Returns is `Comes back`, and Running is `Working` in the rail and in
  the group, which names what sits elsewhere: `also ABC-101, in Needs you`.
- **Fewer controls (9).** Three facets, not six: From and Comes back only repeated Kind, and Part of is a link on the
  epic. Loop has five tabs, not six: Sources is on Machine.
- **Reviews (5), in part.** A review's row says its verdict, and unread ones lead Ended, whose folded line says
  `1 new to read`. Loop's Runs lists all six reviews with verdict and draft.

**Not accepted.**

- **An entry for PRs to review (3, 4, 5).** A kind with its own row is what this model exists to refuse. PRs a watch
  finds would be a sixth group, `Found for you`, ranked. It is not drawn, since the demo has none. The risk stands.
- **Proposed lessons in Needs you (3).** They are not asks in canopy today, and Memory keeps its own badge.
- **`Work` as a name (8).** The panel on a ticket's page would be renamed instead.

**Still true.** A row takes three lines, so six pieces show at 1720px where Attention shows seven asks. `Working` still
has two counts: 7 in the rail, which counts the two runs that ended with a question, and 4 in the group. Not drawn: the
key `j`, a tracker project in the box, a review of a PR the demo lacks, `Run now`, `Allow one more`, Start and
Stop, `hidden until`, the bands over the page, and a plan's own page: `/work/REF/plan` opens the piece.

## The second round

Three judges used all seven prototypes: a busy day (A second, 7), a newcomer or a return after ten days (A first, 7.8),
and a year on, with many times the rows (A third, 6). Where this section and the two before it differ, this one wins.

**What they said.** Best: four rows, asks grouped under their piece and settled in place, the box that reads what you
paste, a new noun for one kind. Worst: one page is inbox, backlog, schedule and archive; running, stalled and finished
work were grey strips at its foot; `Ended` said `reported`, not what was found; `On something else` and `Comes back`
need decoding; one red 13; `your words` on a coworker's PR; seven asks on a screen at a year's volume.

**What changed.**

- **Finished work:** New to read is pinned on the home page with each result; Finished is a full-width view with results
  and date heads, one click from anywhere on Work. It is B's page, inside the one list.
- **Stalled work** has a line of its own, always in sight, with an amber count and whose turn it is, as C's has.
- **A failed task**, task:2, is red in Needs you and in the badge.
- **Names:** Queued or waiting, Scheduled, Finished. The badge is 2, 12 and 6, not 13. The rail counts the 5 runs at
  work, no longer 7.
- **Trust words** show only where they differ from a public ticket, and are right for `api#14` and `chore:deps`.
- **The head** is two lines, not four: the first row starts at 174px, from about 250. What is asked for is cut on the
  group it belongs to, and the repository is a picker. A row is two lines, not three.
- **A row holds its place** while you work down the list. ABC-099 stays tenth after its drafts are sent.

**Checked,** after the critic below. Twelve journeys, 22 steps and 37 concepts, as before. 301 addresses, old ones among
them, open at 1720 and at 1280 without an error or a sideways scroll. Of 18 pieces in Needs you, 10 show whole at 1720
by 1000, with 12 asks, and 7 at 1280 by 800, with 7. These are the demo's rows, not a year's.

**Refused.**

- **A shortcut for drafts and reviews in the sidebar.** Four rows is the model. Needs you's head counts both, one click.
- **Every filter behind one control.** It would add a step to J9. The kinds stay, as plain words; the rest moved.
- **A `Next` head for what you just handed over.** It is on top of Queued or waiting, chosen and open, saying `on the
  next tick`. A sixth name for one row is not worth it.
- **A line of help always under the empty box.** It shows in focus. A quieter head was worth more.

**Still weak.** The pinned part costs asks on a short window, where news shows its result but not its title. Results are
cut at one line there. Sixty stalled rows are a count, not a plan: nothing dismisses one. Needs you has no cut by age.

**A third critic, on the second round.** Eight findings, all checked against the code and the page, all right.

- **Fixed on the page:** the push word on every row but a public ticket's, with its rule at 1280; the box, which read
  any text with a PR's address as that PR and dropped the words; task:5's ask, hidden in New to read; a failed task that
  left when looked at, now an ask with Run again and Dismiss; a stalled ticket's reason with one control;
  `?open=stalled`, which now brings the group into view; the text filter; `grouped()`'s order.
- **Fixed here:** "only presentation" was false for Stalled, Finished and results. They need queries of their own, so
  there are five PRs, not four. The board and the `blocked` cut are listed as losses.
- **Found on the way,** and called the model's worst fault by both final judges: four tickets in Stalled waited on you,
  each with a feedback plan. They are in Needs you now, as `Approve plan`, marked `derived`, since canopy raises an item
  for each and the demo's list lacks them. Needs you went from 14 pieces to 18, and Stalled from 8 to the 4 that wait on
  canopy.
- **Fixed after the judges:** the chosen row's tint covers all of it under the pointer; Stalled, unfolded, has one head;
  the last line says `Working 4 +1 above`, since the rail's 5 counts ABC-101, which is in Needs you.
- **Stands:** this costs a server change before the page is whole. For two of the four stalled tickets the journal
  holds no reason, so the page can only say so. The board has no successor.
