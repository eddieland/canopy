# B · By intent: whose move is it?

## The idea

The sidebar says whose move is next: yours, canopy's, somebody else's, the clock's, or nobody's. A ticket, a task, an
epic, a chore and a coworker's PR stand in the same lists, and their noun is a chip on the row. Each thing has one home,
computed from the journal, and it moves when the move passes to someone else.

It borrows from [Things](https://culturedcode.com/things/support/articles/4001304/) (from search), whose lists come from
dates and state, never from a kind, and takes "waiting for", which Things lacks, from
[GTD](https://gettingthingsdone.com/2017/02/getting-started-with-context-lists/) (from search).

The brief's words changed. "In motion" is untrue of ABC-132, idle for eight days, so it is split by who holds it: **With
canopy** and **With others**. "Learn" would be a drawer for every page left over, so it is split by why you go there:
**Improve** and **Troubleshoot**.

## The sidebar

Top to bottom. The prototype uses the same routes after `#`.

| Label | Route | The question it answers | Count beside it |
|---|---|---|---|
| **Hand over** (a button, key `n`) | a dialog, `?new=1`: in your own words (the default), a ticket, a PR to read, something big, a question to keep working on; then a repository | "How do I give canopy something?" | none |
| **Needs you** (home) | `/needs-you` | "What stands still until I act?" | red: things broken; amber: things waiting on your word |
| **With canopy** | `/with-canopy` | "What is it doing, and what will it do next?" | muted: runs going now |
| **With others** | `/with-others` | "Whom could I nudge?" | none |
| **Scheduled** | `/scheduled` | "What comes back by itself, and when?" | none |
| **Finished** | `/finished` | "What came out of it?" | muted: things that ended since you last opened this page |
| **Find** (shows `Ctrl K`) | `/find` | "Where is that thing? I do not know its state." | none |
| *(gap)* **Improve** | `/reports` | "Is this paying off, and what do I change?" | none |
| **Troubleshoot** | `/workspace` | "What happened in the machine?" | none |

- **Improve** unfolds while open: Lessons, Checklists, Spend, CI, Who reviews, Plans, Trials, Skills and tools. Its own
  page is the monthly report. **Troubleshoot** unfolds to Runs, Ticks, Health, Connectors, Worktrees, Sessions, Host.
- Under the nav: **Running now** (up to five live runs, then `+N more`, to With canopy), **Spent** (24h and 30d), Guide
  and Settings. The header is as today. Find replaces the search box.
- That is 23 rows against 26 today, at most 16 showing against 19. The gain is that the first six name no noun.
- Needs you counts things, not asks: ABC-099 has two asks and counts once. Its third group is never counted, so zero
  means nothing is held up. The browser tab shows red plus amber. No other count asks for anything.

### Where a thing shows when it fits two places

One home, the first line that is true:

1. **Needs you**: something broke, or it waits on your word (today's Broken and Waiting on you groups, a plan or
   feedback plan that waits, a question on any ticket, an approved and green PR, since canopy never merges).
2. **Scheduled**: it comes back by the clock (a chore, an open exploration), whether or not a run is going.
3. **With canopy**: a run is going or queued, or the next step is the loop's (`ready`, `ci_red`, `changes_requested`).
   An approved epic stays here until its tickets end; its tickets' asks are theirs, not its own.
4. **With others**: it waits on a reviewer, CI, a gate, or a blocked tracker ticket.
5. **Finished**: merged, closed, answered, published, stopped, or failed with nothing asked of you.

One exception: the Running panel lists every live run, whatever its thing's home, or it would lie. Such a row carries
its home as a chip: ABC-101 is running and says `needs you`. A small ask (a finding, a proposed lesson, a ticket not
recorded) is a row in Needs you but does not move its thing: `chore:deps` stays in Scheduled. A thing's page keeps its
noun's address, since an address must not change with state. The entry you came from stays lit while you act.

### Finding a thing whose state you do not know

- The box over every list filters it, then shows matches from the other lists under it, named by home: `flags` in With
  canopy gives epic:3, then `Finished: ABC-088`. A filter never shows an empty page while a match exists.
- `Ctrl K` or `/` opens a palette over everything; each hit says its home. **Find** lists all things, newest first, by
  **Kind**, **List** and **Repo**: `Kind: epic` is the old Epics page. It also searches messages, runs, decisions, ticks
  and sessions. canopy's own PR `web#78` opens under ABC-088.

### The list pages, with the demo's rows

- **Needs you**, three groups. *Broken* (1): ABC-100. *Waiting on your word* (12): epic:2, ABC-107, api#14, ABC-105,
  task:4, ABC-099, ABC-102, ABC-101, and ABC-133 to ABC-136, whose feedback plans wait. *When you have time* (5, not
  counted): the lodash finding, task:5's unrecorded ticket, `api` with no clone, proposals 5 and 6; also the invented
  exploration:1. Foot: `1 hidden` (ABC-103, until 11 Oct).
- **With canopy**, four panels. *Running* (5): ABC-101, ABC-104, task:6, epic:3's planner, build-health. *Spread out*
  (1): epic:1, whose tickets are in several lists. *Next* (2): task:7, web#95, under one line saying what they wait
  for. *Standing still* (2): ABC-132 (8 days) and ABC-150 (4 months), canopy's to move and untouched for a day.
- **With others**, a panel per holder, empty ones not drawn: *Reviewer* (3): ABC-103, ABC-130, ABC-131. *CI*. *Gate*.
- **Scheduled**, soonest first: deps, build-health; invented: exploration:2, exploration:1.
- **Finished**, by day, filter **How it ended**: 6 in the last 24 hours, which is the prototype's count (epic:4, task:5,
  api#12, task:3, task:2, task:1), then 21 tickets.

Homes: 13 + 8 + 3 + 2 + 27 = 53 things, and three invented explorations. The kit raises ABC-105's plan as an ask but not
the four feedback plans; the prototype must add them, marked derived.

### Row anatomy

Two lines, the same columns in every list: the state dot; the **kind chip** (`ticket`, `task`, `epic`, `chore`,
`PR to read`, `exploration`, `lesson`); the reference and title, with a parent as a chip that links (`epic:1`); under
the title **the sentence for this list**, never only a phase word; four **marks**, dim when no; `public` or `private` on
a ticket; repository; age; and on Needs you one verb.

The marks say what a thing could have done while you slept: *your words started it* (all but a ticket), *it can push*
(ticket, task, an epic through its tickets), *strangers' text reaches it* (all but a task), *it comes back* (chore,
exploration). Hover says each in a sentence.

| List | The sentence | At the right |
|---|---|---|
| Needs you | ABC-102: `Should the export button be red or blue?` | waiting 34m, the verb |
| With canopy | ABC-104: `reading the CI workflow`; epic:1: `2 of 4 entries have tickets; 1 running, 1 in review, 2 need you` | started 25m ago |
| With others | ABC-103: `web#91 waits on a reviewer` | waiting 1h |
| Scheduled | deps: `last: One advisory touches web's lockfile.` | in 1h 30m, Run now |
| Finished | task:5: `R8 runs twice, once per flavor; the release flavor alone needs it.` | cost, ended 1h ago |

A click opens the thing's page, its asks as cards on top. A verb acts from the row only when the row shows all the
decision needs: **File a ticket** (with the finding's detail), **Promote** (from a public ticket), **Open run 40**.
**Answer**, **Approve plan**, **Send replies** and **Read review** open the thing first: there is something to read.

## Where every noun goes

| Nouns | Fate |
|---|---|
| 2 ticket, 7 task, 8 epic, 25 exploration, 51 someone else's PR, 110 chore | a row in its home under a kind chip; own page kept; the list of one kind is a filter in Find |
| 1 reference, 3 public or private, 24 repository, 32 run kind, 33 run state, 38 agent role, 54 verdict and impact, 70 seen mark | a chip, a filter or part of the row; the seen mark is a bold row and Finished's count |
| 6 phase, 66 CI check, 67 gate | decide the home and word the sentence; the phase's own word is in the hover card |
| 12 plan, 13 feedback plan, 22 attempt limit and grant, 58 review's draft, 60 draft reply, 65 held finding, 68 flaky check, 75 question, 76 progress question, 81 artifact comment, 90 needs-human, 97 proposal, 111 chore finding | an ask in Needs you with a verb (Approve plan, Allow one more, Read review, Send replies, Answer, Rerun, Promote, File a ticket), read on the thing's page; the last two are small asks |
| 73 attention item, 74 attention reason, 88 hidden ticket, 89 dismissal | a row and its verb, the reason's own word in the hover card; hidden ones are counted at the foot of Needs you; dismiss is a button on the finding |
| 20 start and stop, 55 review request | start and request become Hand over; stop is on the page |
| 4 tracker ticket, 5 unit, 15 split and pieces, 16 follow-up, 17 attachment, 18 artifact, 19 desk, 23 forget, 77 conversation, 78 reply, 79 agent's message, 80 tracker comment, 94 question to canopy (planned), 96 ticket note | inside the thing's page; ticket notes also under Lessons |
| 9 epic entry, 10 epic member, 11 tracker epic, 14 epic plan, 71 epic close-out | inside the epic's page; membership is also the parent chip |
| 50 canopy's own PR | folded into its ticket's row and page; its own page stays, from the ticket and Find |
| 52 review, 53 review finding, 59 revision, 62 review thread, 63 coworker's review, 64 feedback | inside the PR's or ticket's page; reviews are also a kind in Find; 63 is worded "approval" |
| 56 review queue (planned) | a fourth group of Needs you, "PRs to read", not counted |
| 26 run, 91 working list | Running now, the Running panel, and Troubleshoot > Runs |
| 27 worker run, 28 task run, 29 chore run, 30 review run, 31 epic run, 34 progress, 35 transcript, 37 what a run changed | inside the thing's page and the run's own; all five kinds in Runs (epic runs are missing there today) |
| 36 session, 40 tick, 46 worktree, 47 connector, 48 host, 125 health report | Troubleshoot, a sub-row each; tick and host stay in the header |
| 41 overseer, 42 decision and refusal | inside a tick's page and the thing's page; a refusal is also the sentence in With canopy |
| 43 loop and pause, 86 notice to workers, 93 loop-down band, 122 budget | the header and its bands, as today; 86 is called "message to every run" |
| 112 note to a chore, 113 chore try, 114 schedule, 115 finding limit, 116 example and drift, 117 chore summary, 118 step and gate (planned) | inside the chore's page; schedule, summary and Run now are also its row in Scheduled |
| 95 memory, 98 lesson, 99 lesson history, 100 checklist, 101 checklist item, 124 checklist report, 72 reviewer's scores, 127 reviews report, 106 skill, 107 tool, 121 spend, 123 router page, 126 CI report, 128 plans report, 129 trial | Improve: Lessons (95, 98, 99); Checklists, tabs Questions and Answers (100, 101, 124); Who reviews (72, 127); Skills and tools; Spend, with the router page; CI; Plans; Trials |
| 119 report, 120 monthly report, 131 workspace | the words leave the sidebar: Improve, its own page, and Troubleshoot |
| 21 queue label, 39 model, 44 capacity, 45 timeout, 49 housekeeping, 61 review replies, 69 trusted people, 82 notification, 83 sink, 84 event and digest, 87 done comment, 102 standing instructions, 103 persona, 132 settings, 133 loop settings, 134 config, 138 sign-in | Settings or config, as today; model is a chip on a run, capacity the line over Next, persona a choice in Hand over |
| 57 shadow review, 85 Slack reply, 104 workspace map, 105 prompt override, 108 code outline (planned), 109 the canopy skill, 130 CLI-only measurements, 135 doctor, 139 sandbox, 140 telemetry | not in the navigation, as today: files, the CLI or the guide |
| 92 counts, 136 search, 137 jump palette, 141 guide and glossary | the four counts above; Find and its key; the foot |

## What changes in truth

**Only presentation:** rows, chips, the split of the reports, and Hand over, which posts to today's forms. No run table,
reference, capacity counter or `VERBS` entry merges. **Needs code below the UI:**

- **The home rule is a function in the core**, sent as a `home` field and used by `canopy status` too; in TypeScript
  alone it would drift from the CLI. It reads phases, run tables, plans, feedback plans and the attention list.
- **A public ticket's question must reach Needs you.** `conversation.awaiting()` reads started, private tickets only.
  Either it widens, and notifications grow with it, or the page and `canopy status` disagree.
- **The table `seen` takes only `kind = 'review'`** (a CHECK), so Finished's count needs a migration.
- `needs_reviewer` leaves Needs you for With others, and `ready_to_merge` moves up into Waiting on your word. Standing
  still is a constant, one day. No config key, prompt or trust rule changes.

**The naming rule in `ui/DESIGN.md`** says a page's main list is "named for its page's noun, and a panel for its noun,
never for how it is cut, and counts what it lists". It exists so one list has one name everywhere. This model breaks the
first half and keeps the reason. The replacement:

> The five home lists are named for whose move is next, and a panel in one for the step it is at (Running, Next,
> Standing still). Every row there says its noun, in the glossary's word, as its first chip. A cut has one name: its
> nav entry, its page's title, the home chip and Find's filter read it from one table, `ui/src/lib/homes.ts`. Everywhere
> else a list of one noun is named for the noun, so a ticket's runs are Runs. A panel counts what it lists; a nav
> count follows its own line in that table.

## Long-term explorations

An open exploration's home is Scheduled: `Could checkout move to server components?`, round 10 of 20, next in 20h
(invented, as are all explorations here). `exploration_changed` is a small ask, so the row stays put;
`exploration_stuck` moves it to Needs you; done or spent, it is Finished and its conclusion is the sentence. Hand over
opens one. Its rounds show only in Running, and in Runs.

A second new noun costs a kind chip, a line in the home rule, a choice in Hand over, a page, and verbs for its asks, but
no sidebar row. A noun that is never anyone's move, such as another report, does add a row, under Improve.

## Journeys

Counted by `node verify.mjs b-by-intent.html` from the home page, each path walked to its end; today's figures are the
baseline's, by the same Rulings, under which Needs you is a concept as Attention is. "States" is what the metric misses:
a home the operator must guess first.

| | Path in B | Steps, B / today | Concepts, B / today | States |
|---|---|---|---|---|
| J1 | Needs you: ABC-102 `red or blue?` · type an answer · Send | 3 / 3 | 3 / 3 | 0 |
| J2 | Needs you: ABC-105 · Approve | 2 / 2 | 3 / 3 | 0 |
| J3 | Needs you, Broken: **Open run 40** on ABC-100's row; it exited 1 without a result line | 1 / 2 | 3 / 3 | 0 |
| J4 | Needs you: ABC-099 `3 drafted replies wait on you, for web#88` · Send all | 2 / 2 | 4 / 4 | 0 |
| J5 | Needs you: api#14, both reviews summed up on its page · Publish | 2 / 2 | 4 / 4 | 0 |
| J6 | Hand over · type · Hand over | 3 / 3 | 2 / 2 | 0 |
| J7 | Finished, where the sentence is already the answer · task:5 | 2 / 2 | 2 / 2 | 1 |
| J8 | Needs you, To look at: lodash 4.17.20, fixed in 4.17.21 · **File a ticket** on the row | 1 / 2 | 4 / 4 | 0 |
| J9 | With canopy, Spread out · epic:1 | 2 / 2 | 2 / 2 | 1 |
| J10 | Already on screen: Running now, 5 runs; spent, $20.56 in 24h | 0 / 0 | 3 / 3 | 0 |
| J11 | Needs you, To look at: proposal 5, `npm test -- --run` · **Promote** on the row | 1 / 2 | 3 / 3 | 0 |
| J12 | Needs you: ABC-107, whose sentence is the reason; its page shows the hold | 1 / 1 | 4 / 4 | 0 |
| **All** | | **20 / 23** | **37 / 37** | **2** |

- None of the twelve got longer. The three steps saved (J3, J8, J11) come from verbs on rows, which today's Attention
  could take without this model. **The new sidebar itself saves no step and no concept.** What it saves is rows: 12, all
  showing, against 11 showing and 28 in all.
- J1, J2, J4 and J5 leave the list for the thing's page, and Back or the lit entry returns. Today they are settled
  beside the list. J8 and J11 are settled on the row; J3 and J12 are reading.
- A wrong guess costs a step: With canopy, then Finished, makes J7 3, as does `Ctrl K`, `android`, Enter. J9 is the
  harder guess, since epic:1's four tickets stand in two lists and a third panel.
- Longer, but not in the twelve: "show me all my epics" is Find, `Kind: epic`, 2 steps against 1 today.

## Renames and redirects

| Old | New | What keeps the old one working |
|---|---|---|
| `/`, `/attention` | `/needs-you` | a redirect that keeps `?item=` |
| `/tickets`, `/tasks`, `/epics`, `/search` | `/find`, with `?kind=ticket`, `task` or `epic` | redirects that keep `?q=` and `?repo=`; the tickets board (`?view=board`) goes |
| `/pull-requests`, `/pull-requests/reviews` | `/find?kind=pr`, `/find?kind=review` | redirects; the older `/reviews` is pointed at the new address, so none chains |
| `/pull-requests/drafts`, `/chores` | `/needs-you?ask=replies`, `/scheduled` | redirects |
| keys `t` and `r` | Hand over, with that choice made | both keys stay |

- The page of one thing keeps its address, and so do `/reports/*`, `/workspace/*`, `/memory`, `/system` and `/settings`:
  only their labels and places in the sidebar change. Notifications link to `/attention`, which redirects.
- CLI commands, config keys, tables, events and references: none renamed. `canopy status` gains the homes as headings.
- The guide, glossary and `PRODUCT.md` take the home names in the same PR, and say where "attention" survives.

## The case against

1. **Things move, so nothing has an address in your head.** ABC-102 is With canopy at 11:30, in Needs you at 11:56, and
   With canopy again after your answer. You must know a thing's state to find it, and its state is often what you came
   to ask. Today Tickets is wrong for no ticket. Find repairs this by being the lists by noun again, one level down.
2. **It is Attention with a new frame.** Eight journeys go through Needs you, and the sidebar saves no step. If the
   operator lives there, With others and Scheduled are two more rows to ignore. The price is a home function, a
   migration, a rewritten design rule, and words the CLI does not use.
3. **A wrong home is worse than a crowded sidebar.** The rule turns 18 phases, run states and 53 reasons into five words
   that read as fact. `task:2` failed and nothing asks about it, so it sits in Finished. A stale read of GitHub leaves a
   ticket With others when the move is yours, and a calm page is what the operator trusts while asleep. Mixing kinds
   also puts work that can push beside work that cannot, with only small marks to tell them apart.

## The critic

Checked against the code at 7ae2f3f and `demo-data.js`. The homes do add up to 53 things. Most serious first.

1. **"Zero means nothing is held up" is false, and the demo proves it.** `task:7` runs in `api`, which has no clone.
   `task_starts._start` skips such a task with only a log line, and `repo_missing` is the one item that says why. B puts
   the item in *When you have time*, uncounted, and `task:7` in With canopy, *Next*, as if a place would free up. It
   never starts. The UI's own `blocking()` counts `repo_missing` as holding work up, and today's badge shows it, as
   "other". That group has 27 reasons, and the home rule places only a few. `needs_author`, `multi_repo` and
   `unobserved_pr` hold a ticket still; `connector_failed` means every row in With others may be stale. *Fix:* what
   `blocking()` says is true is counted, and a thing it blocks is in Needs you, not Next.
2. **With others tells you to nudge people who owe you nothing.** Its three demo rows are all `review_pending`, which
   `LOOP.md` §7 and `meanings.ts` define as canopy's move: checks pass and canopy has not reviewed the head. By rule 3
   they belong to With canopy. The real case, `green_unreviewed`, raises `needs_reviewer`, "review it": perhaps nobody
   has been asked yet, or the reviewer is you. B moves that from a counted list to a page with no count, so a green PR
   can sit for days. *Fix:* map each phase to a home from §7's table, and keep `needs_reviewer` in Needs you until the
   journal shows a reviewer was asked.
3. **It repeats the hiding that failed.** Reviews, Ticks and Worktrees left the sidebar on 24 October and were back on
   the 30th. B removes Reviews and Drafts again, for a filter in Find, and puts Memory a level down, seen only while
   Improve is open. Three counts go with them: new reviews, unsent drafts, waiting proposals. A new review of a loop PR
   that is With canopy shows in no count. Proposals 5 and 6 expire on 22 October, in a group nobody counts.
   `/pull-requests/drafts` lists every unsent reply; its redirect leads to a list that leaves out hidden tickets. The
   tickets board is dropped in half a table cell. *Fix:* keep a Reviews row, and count proposals.
4. **Failures are filed as results.** `task:2` failed because this machine's CocoaPods is too old, which only the
   operator can mend. B's own first rule says "something broke", yet it sits in Finished among the merges. The case
   against admits this and leaves it. Today raises no alarm either, but Tasks does not call it finished. *Fix:* a failed
   run nobody has opened is in Needs you, under Broken.
5. **The savings are mostly a changed ruler.** By the rule in `NOTES.md` and `KIT.md`, the page you go to is a concept.
   Counted so, B needs 37, the same as the baseline's 37, not 7 against 18. The paper counts "Attention" as a noun and
   "Needs you" as none, which alone makes 7 of the 11 saved (J1 to J5, J8, J12). J7 and J9 trade a noun for a state to
   guess. That leaves J6 and J11. The kit's checked baseline is 23 steps, not 24: J5 is 2. The three steps B saves are
   real, and the paper says itself that they come from row verbs. *Fix:* restate the table by the shared rule.
6. **The marks blur the walls they are meant to show.** They are set by kind, so "your words started it (all but a
   ticket)" is wrong for a proposed lesson, which a worker wrote after reading a ticket, beside a one-click **Promote**
   into later workers' prompts. It is wrong for a PR that `review.query` picked, and half wrong for an epic made from a
   tracker epic. *Fix:* set marks per row, the one that matters in words: `from a public ticket`, `can push`.
7. **A day with 40 open items is one long page with no order.** The paper gives no sort within *Waiting on your word*,
   and its example puts the four plans that have waited eight days last. At two lines a row, the uncounted group is far
   below the fold, and M77's queue of PRs is to go under it, uncounted too. *Fix:* today's order (`items.grouped`), and
   the queue on a page of its own.
8. **When the loop is down, With canopy is untrue.** *Next* promises work that a paused or dead loop will not start; the
   paper only says the header's bands stay as they are. An empty day is mostly blank pages; one repository does no harm.
   *Fix:* the page's first line says since when nothing has started, and Next is headed Held.
9. **An exploration's one signal is muted.** The operator asked for it to "let me know what's up", and it speaks only
   when its view changed. B makes `exploration_changed` a small ask, uncounted, on a row that stays in Scheduled. *Fix:*
   count it until it is read.
10. **It would regrow, but not where the operator complained.** A new kind of work needs no row, which is a real gain.
    Reports and machine pages do, and they are most of what was added since October; B still has 15 such rows. No rule
    stops the sixteenth. *Fix:* reports as tabs on one page.
11. **More words, not fewer.** Needs you, `waiting on you`, `canopy waiting`, the event group `attention` and the phase
    `needs_human` would all be in use, and on the demo the page says 12 where `canopy status` has 8 waiting. The
    glossary already defines a chore as a scheduled task. Find, the box over each list and `Ctrl K` are three searches.
    Links are handled well: no detail page moves.

**What it gets right, and the others mostly do not.** It asks whose move it is, so ABC-132 (eight days) and ABC-150
(since May) get a panel, *Standing still*, which no page says today. It found that a public ticket's question never
reaches Attention, and that the demo leaves out four waiting plans. Its rows carry the answer, not the state: `task:5`'s
finding can be read without a click. One **Hand over** button is worth taking too.

Verdict: borrow parts, not the sidebar: row verbs, answer sentences, *Standing still*, the missing asks, the home chip.

## Changed after the critic

The prototype is `../b-by-intent.html`. Where it differs from the paper above, this section holds.

- **1, zero is honest.** Every row of Needs you is counted, in three numbers: 2 broken, 13 waiting on you, 5 to look at.
  `api` with no clone is now the reason `task:7` cannot start, so `task:7` is in Needs you, not Next.
- **2, With others follows `LOOP.md` §7.** `review_pending` is canopy's move, so ABC-130 and ABC-131 stand still With
  canopy. `needs_reviewer` stays in Needs you until you say **I asked someone**. With others is then empty on the
  demo's day but for *Nobody asked yet* (ABC-099): the critic's point about its worth stands.
- ABC-103 also stands still: its start record says you stopped it, which neither the paper nor the critic noticed.
- **3, Reviews has a row**, under Finished, always showing, with its count of new ones. Proposals are counted.
- **4, a failed task is Broken** until you reply to it or say **Leave it failed**. It does not leave because a page was
  opened: canopy's rule is that an item leaves when its cause does.
- **5, one ruler.** The table above is what `verify.mjs` printed.
- **6, walls in words, per row**, in place of four marks: `public text, can push`, `from a public ticket`.
- **7, today's order**, severity and then the longest wait, with a filter by what is asked. PRs to read wait on Reviews.
- **8, a paused loop** gives With canopy a first line saying since when nothing started, and heads Next *Held*. A demo
  button shows it.
- **9, an exploration's change is counted** until it is read. Its row stays in Scheduled.
- **10, reports are tabs** on Improve and on Troubleshoot, so a new one adds no row and nothing in the sidebar unfolds.
- **11, one search less.** The box over each list is gone: Find is the page, `Ctrl K` the jump, and a hit names its
  list. "Waiting on you" is today's word for its group.

Not accepted, and why:

- **The verdict**, to borrow parts and leave the sidebar. The study needs this model whole; the lead weighs it.
- **3 in full.** Drafts is a filter in Needs you, and Lessons, Ticks and Worktrees are tabs. That is hiding of the kind
  that failed; rows for them would undo 10. Proposals, the spend and the tick chip each still link to theirs.
- **The tickets board** stays dropped: the panels of With canopy are its columns, by whose move it is.
- **A home for every one of the 53 reasons** is not written: the rule places those the demo raises and the ones named.

In the prototype, asks the kit does not raise say `derived`: the plans of ABC-133 to ABC-136, `task:2`'s failure, and
the tie from `api`'s clone to `task:7`. Explorations say `invented`.
