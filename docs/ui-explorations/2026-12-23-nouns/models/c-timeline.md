# Model C: one timeline with saved views

## The idea

Everything canopy or a person does is one **event** on one stream, and an event may stay **open** until something ends
it. State is read from the open events: a question is open until you answer it, a run until it ends, so "what waits"
and "what runs" are the top of the stream rather than pages. The sidebar holds saved views, each a filter and a shape
over the same events, and you can edit all but the first.

It borrows the one stored noun, with queries over it, from
[Honeycomb](https://docs.honeycomb.io/reference/honeycomb-ui) (from search), and ready-made views from
[Superhuman](https://help.superhuman.com/hc/en-us/articles/38449611367187-Split-Inbox-Basics) (from search).

**An event** is one sentence with a time: who did what to which subject, and what they said. The subject is a reference
the CLI already prints (`ABC-102`, `task:5`, `epic:1`, `chore:deps`, `web#88`). Each event has one of three weights, set
in code from its name and result, never by a model:

| Weight | What gets it | How it shows |
|---|---|---|
| **ask** | what Attention lists today, and a public ticket's question | open, above the now line, until you act or its cause clears |
| **news** | a run or review that ended with something to say, a merge, a red check, a person's comment | a row |
| **quiet** | ticks, decisions, what you did yourself, a chore run that found nothing | folded |

Three rules keep a hundred quiet events from burying one question:

1. **Open events sit above the now line**, whatever their age. Asks come first: broken, then waiting on you, then the
   rest, oldest first in each. No ask is ever folded, capped, or filtered off Now.
2. **A run is one row**, open and then closed. While its failure or its question is an ask, it is not also news.
3. **Quiet events never take a row of their own.** Those between two news rows fold into one line that opens in place. A
   hundred more ticks change its number and add no row.

The demo's last 24 hours hold 114 events. They become 14 asks (the journal's 13, and ABC-105's plan) and 5 running rows
above the line, and 20 news rows below it. 37 quiet events fold between those. The rest are inside their run's row.

```text
[ Tell canopy: a job in your own words, a ticket's key, or a PR's address           one-off v   web v   Hand over ]
NEEDS YOU 14 (3 drawn)
 1h40  x ABC-100   fix-ci failed: the worker exited 1 without a result line                      public - pushes
 1h25  ? ABC-107   approve again: epic:1's plan changed C1 since you approved plan 11, so its implement waits
  34m  ? ABC-102   asks: Should the export button be red or blue?                                private - pushes
RUNNING 5 (1 drawn)
  40m  > chore:build-health  run 4                                                               every 2h - reads only
---- now 12:30 - last tick 11:01, nothing to start - next: build-health 13:50 ------------------------------------
11:15  * task:5    reports: R8 runs twice, once per flavor; the release flavor alone needs it.   yours - pushes
11:04  * web#88    review 4: Stale requests are aborted now. Two smaller things remain           reads strangers
         5 quiet: 4 decisions, 1 tick
```

## The sidebar

Eight views in this order, then yours: 8 rows against today's 26, and nothing unfolds under any of them.

| # | Label | Route | Filter and shape | The question it answers | Count |
|---|---|---|---|---|---|
| 1 | **Now** | `/now`, and `/` | everything: open events, the now line, then news | "What needs me, what runs, what happened?" | asks: 14 |
| 2 | **Open work** | `/v/open-work` | `is:unfinished`, one row per subject | "Where is ABC-102? What is not finished?" | none |
| 3 | **Pull requests** | `/v/pull-requests` | `on:pr`, one row per PR | "Whose move is each PR?" | none |
| 4 | **Coming up** | `/v/coming-up` | events with a time ahead, soonest first | "What looks next, and what waits for room?" | none |
| 5 | **Loop** | `/v/loop` | `by:canopy,overseer`, nothing folded | "Why did it do that, or not?" | none |
| 6 | **Memory** | `/v/memory` | `kind:note,proposal,lesson`, open first | "What have the workers learned?" | proposals: 2 |
| 7 | **Reports** | `/v/reports` | the same events added up: ten charts on one page | "Is it paying off, and what does it cost?" | none |
| 8 | **Everything** | `/v/everything` | no filter, nothing folded | "Where did I see that?" | none |

Below them, in order: **Your views** (the ones you saved, and **New view**); the **Running** dock, which is the view
`kind:run is:open` in three rows; **Spent**, 24h and 30d; and at the foot **All views**, **Guide** and **Settings**. The
search box on top filters Everything.

**Counts.** Two numbers, which never count the same thing. Now's is its Needs you rows, in the failure color when one is
broken, and it is also the tab's number. Memory's is the proposals not yet decided, which canopy keeps off Attention on
purpose until their ticket merges. A saved view has no number unless you turn one on.

**Editing.** Change the filter on any view, then **Save as a view** or **Update**. Views can be renamed, dragged,
unpinned, and reset to the shipped set; Now cannot. The filter has seven keys (`is:`, `kind:`, `on:`, `by:`, `about:`,
`repo:`, `since:`), plain words, and `-` to exclude. They are picked from chips and kept in the address as `?f=`.
**All views** (`/views`) lists the shipped views that are not pinned: Tickets, Tasks, Epics, Chores, Reviews, Drafts,
Runs, Ticks, Worktrees, Sessions, Failed. One click pins one, so whoever misses the old sidebar can rebuild it.

**Every row**, left to right: time (its age while open, the clock once closed); mark (failed, asks, running, done,
stopped); subject; sentence (what happened, then the first line of what was said); facts; cost, for a run. The facts are
what a merged row must not hide, in words: `yours` or `theirs` (whose words it follows), `pushes` or `reads only`,
`reads strangers`, `every 6h`, and `public` where coworkers read the conversation.

**A click opens the row in place**: all that was said, its acts (Answer, Approve, Send all, Publish, File as a ticket,
Allow one more, Dismiss, Hide until), and links to its subject, run and log. A run's row opens as the run. Acts appear
only on an opened row, so nothing is approved or sent from one line of text.

| View | What its rows add |
|---|---|
| Open work | title, phase, newest event, repositories, PRs, cost; an epic's `2 of 4 entries filed`. Groups: needs you, moving, waiting on others, silent for a week |
| Pull requests | title, whose it is, checks, newest verdict and worst finding, drafts waiting. Groups: your move, theirs, merged |
| Coming up | when (`13:50`, `in 3 days`), what will happen, why it waits |
| Loop | the tick, then `dispatch`, `wait` or `refused` and the reason. Its head shows free worktrees and each connector |
| Memory | proposals already opened, with Promote and Reject; lessons in force; notes, folded by ticket |

A subject has one page, `/about/REF`: the stream filtered to it, under its title, phase, facts and PRs. A document it
owns (a plan, an epic's board, a brief, a chore's prompt) stands above its events in its newest version.

## Where every noun goes

Numbers are `INVENTORY.md`'s. "Subject" means it has an `/about/REF` page; "event" means a row on the stream.

| Nouns | Fate |
|---|---|
| 1 Reference | kept, and promoted: every subject's name and address, and what `about:` takes |
| 2 Ticket, 7 Task, 8 Epic, 25 Exploration; 110 Chore, 114 Schedule | subjects; the first four are rows in Open work, a chore's next run is a row in Coming up. The words stay in the reference and the filter |
| 50, 51 Pull request, canopy's own and someone else's; 56 Review queue (planned) | subjects; rows in Pull requests. The queue is its "your move" group, ranked |
| 3 Public or private, 24 Repository | facts on a row; `repo:` filters |
| 6 Phase, 32 Run kind and reason, 33 Run state, 38 Agent role, 54 Verdict and impact, 74 Attention reason | words in a row's mark or sentence |
| 4 Tracker ticket, 9 Epic entry, 10 Epic member, 11 Tracker epic, 15 Split and pieces, 17 Attachment, 18 Artifact, 19 Desk, 115 Finding limit, 116 Example chore and drift | inside their subject's page |
| 5 Unit, 77 Conversation | words dropped: "its PR in web"; the subject's page |
| 12 Plan, 13 Feedback plan, 14 Epic plan | each version is an event, and an ask until approved; the text stands on the subject's page |
| 16 Follow-up ticket, 71 Epic close-out | events on the parent and on the epic; a follow-up is a subject once filed |
| 20 Start and stop, 55 Review request, 113 Chore try, 22 Attempt limit and grant, 23 Forget, 89 Dismissal, 94 Question to canopy (planned) | the box on Now, or acts on an opened row; a quiet event of yours after. A review not yet started is a row in Coming up. The word "grant" goes |
| 26 Run, 27 Worker run, 28 Task run, 29 Chore run, 30 Review run, 31 Epic run, 117 Chore summary | one event, `run`, open while it works; what it said is its sentence. Epic runs show at last |
| 34 Progress, 35 Transcript, 37 What a run changed, 118 Chore step and gate | inside an opened run |
| 40 Tick, 41 Overseer, 42 Decision and refusal, 49 Housekeeping, 43 Loop, daemon and pause | quiet events, spelled out in Loop. A pause is an open event; its control stays in the header |
| 47 Connector, 48 Host, 36 Session, 46 Worktree | connectors and free worktrees in Loop's head, the host in the header (`/system` stays); news when one fails or recovers. Sessions and Worktrees are shipped views, not pinned |
| 52 Review, 53 Review finding, 59 Revision, 62 Review thread, 64 Feedback | a review is an event with a page of its own, for the diff; the rest sit inside it or the PR, and a new comment is news |
| 58 Review's draft, 60 Draft reply | both "a draft": asks on Now |
| 63 Coworker's review, 80 Tracker comment, 81 Artifact comment | news, by a named person; an ask where a stranger's words need your say |
| 65 Held finding, 68 Flaky check, 75 Question, 76 Progress question, 90 Needs-human, 111 Chore finding | asks |
| 66 CI check, 67 Gate | state on the PR; a check that ends red is news |
| 73 Attention item, 91 Working list, 92 Counts, 70 Seen mark | the open asks on Now; the Running dock; the two numbers; one `you left off here` line across the news |
| 78 Reply, 79 Agent's message, 112 Note to a chore, 82 Notification, 84 Event and digest | events; a note to a chore reads "you told it". "Event" becomes the one noun, and a notification is one sent out |
| 86 Notice to workers, 93 Loop-down band, 88 Hidden ticket | bands on every page, a notice reading "message to every run"; Hide until is an act, and Coming up says when it returns |
| 95 Memory, 96 Ticket note, 97 Proposal, 98 Lesson, 99 Lesson history | the view Memory: a note is quiet, a proposal open until decided, a lesson open until retired; its history is its events |
| 119 Report, 72 Reviewer's scores, 120 Monthly report, 121 Spend, 122 Budget, 123 Router page, 124 Checklist report, 125 Health report, 126 CI report, 127 Reviews report, 128 Plans report, 129 Trial | the view Reports and its charts; 127 is renamed "Who reviews". Spent and the header show the budget, Coming up its month's end |
| 136 Search, 137 Jump palette, 141 Guide and glossary | Everything with words typed; the palette, widened from tickets to every subject and view; the foot |
| 21 Queue label, 39 Model, 44 Capacity, 45 Timeout, 61 Review replies, 69 Trusted people, 83 Sink, 87 Done comment, 100 Checklist, 101 Checklist item, 102 Standing instructions, 103 Persona, 104 Workspace map, 105 Prompt override, 106 Skill, 107 Tool, 108 Code outline (planned), 132 Settings, 133 Loop settings, 134 Config, 135 Doctor, 138 Sign-in, 139 Sandbox, 140 Telemetry | Settings. An opened run also names its model and its checklist answers |
| 57 Shadow review, 85 Slack reply, 109 The canopy skill, 130 CLI-only measurements; 131 Workspace | not in the UI, as today; Workspace goes as a label, and the CLI keeps it for the directory |

## What changes in truth

**Only presentation:** Now, the views, the folding, the weights and `/about/REF`. `GET /events` would be a union read
over `runs`, `task_runs`, `chore_runs`, `review_runs`, `epic_runs`, `tasks`, `epics`, `ticks`, `decisions`, `messages`,
`plans`, `feedback_plans`, `epic_plans`, `drafts`, `review_drafts`, `memories`, `starts`, `review_requests` and
`observed_check_runs`. Asks stay computed (D020), with public tickets' questions added. No CLI verb, config key, prompt
or trust rule changes. Views can start in the browser's storage, and then differ between browsers. That is a lot to
build for three steps saved.

**Needs the journal to change:**

- **State that leaves no event.** `tickets.phase` keeps the newest phase only, and nothing records when an ask cleared,
  so past states cannot be read back. That takes a kept `events` table. `notify_events` is its seed: 19 kinds, pruned
  after seven days (`KEEP_EVENTS`).
- **`you left off here`:** `seen.kind` allows only `review`. **Views shared by every browser** need a small table.
- **Names** in `core/event_names.py` for ticks, decisions, comments and drafts, so a view can later feed a Slack sink.
- **Old events thin out.** `[retention]` drops harness attention rows after 90 days and run logs after 30.

## Long-term explorations

An exploration is a subject: its brief stands at the top of `/about/exploration:1`, with its rounds and your advice as
the events below. A round that changed nothing is quiet. One that moved its view is an ask on Now, its next round is a
row in Coming up, and it is a row in Open work while it lasts. The box on Now opens one ("a question to keep open"). It
adds no sidebar row. The demo journal has none, so any exploration shown is invented and must be flagged.

A second new noun costs a reference prefix, a name, a weight and a sentence for each of its events, and a layout if it
owns a document. It costs no page and no row. The risk is the weight: a noun that calls everything news spoils Now.

## Journeys

Each starts on Now. Scrolling is not a step. Today's counts are from `journeys/0-today.json` and C's from
`journeys/c-timeline.json`: `verify.mjs` walked both.

| | The path, with the demo's rows | Steps, today | Steps, C | Concepts, today | Concepts, C |
|---|---|---|---|---|---|
| J1 | Open `ABC-102 asks: Should the export button be red or blue?`; type the answer; Send | 3 | 3 | 3 | 3: Now, ticket, question |
| J2 | Open `ABC-105 plan waits: A schedule menu, a job that emails a link to the CSV...`; Approve | 2 | 2 | 3 | 3: Now, ticket, plan |
| J3 | Open `ABC-100 fix-ci failed: the worker exited 1 without a result line`; it opens as run 40, with its log | 2 | 1 | 3 | 3: Now, ticket, run |
| J4 | Open `ABC-099 drafts wait: 3 replies for web#88`; Send all, under their texts | 2 | 2 | 4 | 4: Now, ticket, draft, pull request |
| J5 | Open `api#14 review ready: 2 reviews you asked for`; read canopy's (3 findings) and skeptic's (1); Publish on one | 2 | 2 | 4 | 4: Now, pull request, review, draft |
| J6 | Type the job in the box on Now, which starts as a one-off; Hand over | 3 | 2 | 2 | 2: Now, one-off |
| J7 | Open `task:5 Find out why the Android build... report: R8 runs twice, once per flavor`, 11:15, below the now line | 2 | 1 | 2 | 2: Now, one-off |
| J8 | Open `chore:deps found: lodash 4.17.20 has a prototype pollution advisory`; File as a ticket | 2 | 2 | 4 | 4: Now, chore, finding, ticket |
| J9 | Open work; `epic:1 Move billing to the v2 API everywhere`, approved, 2 of 4 entries filed | 2 | 2 | 2 | 2: Open work, epic |
| J10 | Nothing: Running lists ABC-101, ABC-104, task:6, epic:3's planner and build-health; Spent says $20.56 | 0 | 0 | 3 | 3: Running, run, spend |
| J11 | Memory; Promote on `Run web's tests with npm test -- --run`, from run 39 | 2 | 2 | 3 | 3: Memory, proposal, lesson |
| J12 | Open `ABC-107 approve again: epic:1's plan changed C1 since you approved plan 11, so its implement waits` | 1 | 1 | 4 | 4: Now, ticket, epic, plan |
| | **Total** | **23** | **20** | **37** | **37** |

None of the twelve got longer, and none needs fewer concepts. What the total hides:

- **J3, J6 and J7 are the whole gain**, and J7's lasts only while the event is recent. Next week it is two steps: type
  `android` in the search box, open the row. Even today it is below the first screen, under 15 asks and 5 runs.
- **J12 is easy because ABC-107 has an ask.** A ticket that waits without one takes two: Loop, then its key as a filter.
- **Lists by kind got longer.** Every task or every chore is one click today, and two here (All views, then the view)
  until that view is pinned.

For the builder: an opened row must carry the kit's `data-k="view"` of its subject, or of the run in J3. J12 needs the
kit's decision row inside ABC-107's opened row; that hold comes from its attention entry, since no tick decided it.

## Renames and redirects

Every old address gets a redirect that keeps its search and hash. No CLI command, config key, event name or table moves.

| Old | New |
|---|---|
| `/attention?item=` | `/now?item=`, that row opened |
| `/tickets`, `/tasks`, `/epics`, `/chores`, `/pull-requests/reviews`, `/pull-requests/drafts` | `/v/tickets` and so on; `?q=` and `?repo=` become the filter |
| `/pull-requests`, `/memory`, `/search?q=` | `/v/pull-requests`, `/v/memory`, `/v/everything?f=` |
| `/workspace` and its `runs`, `ticks`, `worktrees`, `sessions`, `checklists` | `/v/loop`; `/v/runs`, `/v/ticks`, `/v/worktrees`, `/v/sessions`; `/settings/checklists` |
| `/tickets/KEY`, `/tasks/N`, `/epics/N`, `/chores/NAME`, `/pull-requests/pr?url=`, with their `/plan` and `/runs/N` | `/about/KEY`, `/about/task:N`, `/about/epic:N`, `/about/chore:NAME`, `/about/pr?url=`, with the same endings |
| `/workspace/runs/N`, `/pull-requests/reviews/N`, `/workspace/ticks/N` | `/about/run:N`, `/about/review:N`, `/about/tick:N` |
| `/reports` and its pages; the 12 older redirects, such as `/runs/N`, which notifications still write | `/v/reports`, with an anchor for each; each older one points straight at the final address |

The guide and glossary gain event, ask, quiet and view. The UI and the CLI then differ: `canopy status` prints an
attention list, and the page says Needs you. The model also breaks the rule in `ui/DESIGN.md` that a list is named for
its noun, "never for how it is cut": Now, Open work and Coming up are cuts, named for their question.

## The case against

1. **A stream says what happened, and most of what the operator asks is what is true.** The answers here come from open
   events, documents pinned above the stream, and Open work, which is a list of records. Take those away and the
   timeline is a log. Silence shows it best: ABC-150 has sat at `pushed_no_pr` since 19 May and has no event to say so.
   Only Open work's "silent for a week" group holds it, and nothing tells the operator to look there.
2. **Everything rests on the weights.** A wrong "quiet" hides a thing, and a wrong "news" brings the noise back. The
   demo has a case: review 3, of web#91, failed at 10:51 and raised no ask. It is one news row among twenty, and gone
   from the first screen tomorrow. Every new kind of event needs this judgment again.
3. **If the views are never edited, what is left is hiding.** There is one operator, writing filters is work, and
   nothing shows they want to. Then this is eight fixed rows that took Tickets, Tasks, Epics and Chores out of the
   sidebar, and hiding a page has failed here five times. "Where are my chores?" needs the thought "coming up".

## The critic

Checked against the code, the demo data and `0-today.html`'s own paths. Most serious first.

1. **Stalled work makes no event, and it is half the open tickets, not one.** The case against names ABC-150. Eight of
   the 16 open tickets have been silent over a week: ABC-130 to 136 and ABC-150. Five of them wait on no reviewer (three
   `changes_requested`, one `ci_red`, one `pushed_no_pr`), and none has a row on Now. The operator who lives on Now
   believes five stuck tickets are fine. Open work has them, but its groups overlap: ABC-131 is both "waiting on
   others" and "silent for a week", with no rule for which wins. Fix: one line on Now, "8 silent for a week", and an
   order for the groups.
2. **The facts on a row mislead by what they leave out.** They exist so a merge hides no wall, and in the model's own
   drawing no row has the whole set. `web#88` says `reads strangers`; ABC-100 and ABC-102 do not, though every ticket's
   run reads tracker text. A reader learns that a missing chip means "no strangers", which is false on the rows that can
   push. Fix: the same facts, in the same order, on every row of work, and never one left out.
3. **One ticket is scattered, where today it is together.** `grouped()` in `core/items.py` keeps a ticket's items
   together, first the one to act on, in `canopy status` and on Attention. Here asks sort by age, so ABC-099's three
   stand apart, with other subjects between them, and by the weights its four ended runs and two reviews with findings
   may each be news too: up to nine rows for one PR. Two of those runs are plans of one round, 47 replaced by 46, and
   nothing says which still counts. Fix: group asks by subject, and fold a subject's news into its newest.
4. **The number never rests.** Now counts 14. Today's tab counts only what blocks: 11 of the 13, leaving out
   `needs_reviewer` and the lodash finding. A team with ten PRs in review would see ten asks nobody can act on, in the
   one place that promises "needs you". On a day with 40, nothing may fold, so Running and the now line start some 40
   rows down and the dock shows three. Fix: keep `blocking()` for the number, and put parked items under the line.
5. **The gain is mostly in the counting.** Recounted by the study's rule:
   - J4 is 4 concepts, not 3: the row says ABC-099, as today's does, and today is charged for the ticket.
   - J6 is 2, not 1: "one-off" must be known to trust the picker. Concepts are then 37 against 37.
   - J2 is 3 steps, not 2, if the plan is read: the noun table puts its text on the subject's page, not in the row.
   - J7 is 2, not 1: the row says "R8 runs twice", never "Android", so the honest path is the search.
   - J1, J3, J10 and J12 hold. Steps are 22 against 23.
   - "8 rows against 26" sets this top level against every folded page. Counted as the kit counts, the home page shows
     11 entries today, and 12 here with New view, All views, Guide and Settings.
6. **It repeats the hiding that failed.** Reviews, Ticks and Worktrees left the sidebar on 2026-10-24 and were back six
   days later (#1746): nothing in the rail said where they were. All three lose their row again, and Tickets, Tasks,
   Epics, Chores and Drafts go with them. Fix: none inside this model; pinning them back is today's sidebar.
7. **It would regrow faster than today's.** From 8 rows to 26 took two months of pull requests. Here a row costs one
   click, there is no cap, and eleven ready views wait in All views. An operator who misses five of them has 13 views by
   the end of the first week, and explorations and the review queue (M77) will each want one.
8. **One box, three authorities.** The same field starts a task (your words are the instruction), starts a ticket
   privately by its key (others' words, read as data), or asks for a review. Type `ABC-109` with the picker on
   `one-off`: the paper does not say whether that starts the ticket or a task whose whole text is a key. It never says
   where an epic is submitted. Fix: show what will happen, and whether it can push, before Hand over.
9. **A dead loop looks like a calm day.** A stream with no new rows is what both look like, and the drawing prints
   "next: build-health 13:50" beside a last tick 89 minutes old. Today's Attention withdraws its all-clear when the loop
   stops answering; here only the band does. Fix: when the loop is down, the now line says so and promises no next.
10. **The words are taken.** M73 plans `canopy ask` for questions put to canopy, the reverse of this "ask". "Event" is
    the notification noun: `canopy notify events`, a sink's `events`. A review already has a `news` flag. "Loop" would
    stand beside Loop settings and `canopy loop`. And `notify_events` is a poor seed for a kept table: `_taken()` in
    `core/outbox.py` records no event that no sink takes, so an install without sinks has none.
11. **`run:N` cannot name every run.** It reads a worker's run only. The demo has a run 4 of build-health, of task:4 and
    of epic:3 on the same day, so "one event, `run`" has five numberings. The redirects also leave out
    `/pull-requests/reviews/N/run`, and a kept hash such as `#feedback-plan` needs its panel to exist on `/about`.

**What it gets right, and no page does today.** The now line puts what is ahead, what runs and what ended on one page,
which is the morning question after a night's work. Folding quiet ticks into one line is right for an audit page. Coming
up answers "when does it look next?" for chores, reviews and hidden tickets together. A new noun costs no row. Days with
one repository, or with nothing waiting, hold up. Its author's case against is fair, and point 1 there is the main one.
Worth taking: the news with its quiet folds and "you left off here", under Attention's grouped list; Coming up, as a
panel; the row facts, made complete; and Loop, as the one page for ticks and decisions.

Verdict: borrowed from in parts (news with folds, Coming up, complete row facts, Loop page), not built as the sidebar.

## Changed after the critic

`c-timeline.html` is the paper with these changes; where the two differ, the page is right. By the critic's numbers:

- **1, taken.** Now has a line "8 silent for a week", naming the five that wait on no reviewer. Open work puts a subject
  in the first group that fits: needs you, finished, moving, on a schedule, silent, waiting.
- **2, taken.** Whose words, whether it pushes, who reads its thread and whether it comes back are four columns on every
  row of work. That every run reads strangers' words is true of all, so the column head says it once.
- **3, taken.** A subject's asks stand together, and its news folds into the newest ("+3 earlier"). A replaced plan is
  quiet and names the run that replaced it.
- **4, taken in half.** The number counts only what blocks, 12. The other 3 have their own group, "For you, when you
  like", but above the now line: asks stay above the stream. Forty asks would still push the news far down.
- **5, mostly.** J4 is 4 concepts and J6 is 2, so concepts are 37 on both sides; the sidebar shows 12 entries to 11.
  J2 stays 2 steps by the Rulings, and the plan's summary is in the opened row. J7 stays 1: each row now carries its
  subject's title, "Find out why the Android build...". After a day it is 2, by search.
- **6, not taken.** The kinds are still off the sidebar. All views lists them, one click puts each back, and doing that
  for all of them is today's sidebar. This is the model's price, and the study should judge it as such.
- **7, taken.** The sidebar holds the shipped eight and at most five more of your choice.
- **8, taken.** Under the box, one line says what Hand over starts and whether it can push, as you type. A key or a
  PR's address wins over the picker, and one canopy already has is opened, not started twice.
- **9, taken.** With the loop paused or not answering, the now line says so and promises no next, and Now gives no
  all-clear. Pause is in the header; "Demo: stop the loop" is on Loop.
- **10, in part.** The page says "needs you" and "entry", never "ask" or "event" as nouns. Loop keeps its name. The kept
  table would need a source other than `notify_events`; a prototype cannot show that.
- **11, in part.** A run is named with its subject ("build-health run 4") and its address says whose it is. The missing
  redirects are not all written: the page covers today's main lists and items, not every kept hash.

Also changed: rows of entries open in place, while a row that is a subject (Open work, Pull requests, Coming up) goes to
its page. Views move with Up and Down, not by dragging.

Checked again after it was built: the last thing you hand over stays named under the box until it starts, since its
entry is quiet; news from yesterday has its own head; a failed run can be dismissed where it is read; and a pull
request's words are `theirs`.

Not built, though the paper names them: Allow one more, Hide until, and the bands for a notice to workers.

Not in the demo data: free worktrees and connectors, which Loop says. "You left off here" is invented, and flagged.
Seven of the eleven reports are stubs.
