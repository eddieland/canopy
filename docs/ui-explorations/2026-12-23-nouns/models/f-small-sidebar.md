# Model F: a small sidebar

## The idea

Tickets, tasks and epics become one list called **Work**, with what waits on you first, the kind on every row, and each
kind counted at its head; the chores are one line there, and keep their page under it. Nine sidebar rows become six, and
every other page keeps its name, its place and its address. It borrows one record with kinds from
[Linear](https://linear.app/enablement/guide/coming-from-jira.md) (from search), and one quiet entry for what recurs
from [Claude Code](https://code.claude.com/docs/en/routines.md).

The prototype is `f-small-sidebar.html`. The switch in its header, `First step | The model`, shows both.

## The sidebar

Exact labels, in order. An indented row shows only while its section is open, as today.

| Label | Route | The question it answers | Its number | In the demo |
|---|---|---|---|---|
| **Attention** (home) | `/attention` | What needs me, worst first? | open items: broken, waiting on you, other | 1, 8, 4 |
| **Work** | `/work` | Where is the thing I handed over, and what came of it? | failed and not opened yet; standing still for a week | 1, 4 |
| — Chores | `/chores` | Are my watchers healthy, and when does each look next? | none | |
| **Pull requests** | `/pull-requests` | Whose move is each PR? | canopy's reviews with a result you have not opened | 1 (`review:2`) |
| — Reviews | `/pull-requests/reviews` | What did canopy find? Once M77 ships: which do I read first? | none, its section has it | |
| — Drafts | `/pull-requests/drafts` | What is about to be said in my name? | drafts waiting | 4 |
| **Workspace** | `/workspace` | Is canopy itself all right, and what did it just do? | none | |
| — Runs, Ticks, Worktrees, Checklists, Sessions | `/workspace/…` | as today | none | |
| **Reports** | `/reports` | Is it paying off? | none | |
| — its ten pages, in today's order | `/reports/…` | as today | none | |
| **Memory** | `/memory` | What have workers learned, and what do they propose? | proposals waiting | 2 |

The search box, Working, Spent, Guide, Settings and the header stay. Attention is today's page unchanged: its name, its
order, and the list beside the item, so an ask is settled there. The numbers are the journal's; the kit adds ABC-105's
plan and an invented exploration's change, and counts only the 3 drafts that hold words.

**The size, against today:** 6 rows at rest against 9; 16 at most, with Reports open, against 19; 24 in all, folded ones
counted, against 26. As the kit counts, with Guide and Settings: 8 showing against 11, and 26 in all against 28.

**What a number means.** Attention's is what needs you. Another row has one only for something that Attention leaves
out: a review not yet read, a proposal, a failed task nobody opened, and work standing still, which leaves out anything
with an entry on Attention, whatever its severity. Work's red 1 goes when you open the task; its gray 4 goes only when
the work moves. Drafts repeats Attention, but counts a hidden ticket's too. What waits on you in Work is on Attention,
so it is not counted again. The demo breaks that for four feedback plans, which the harness raises and the mock's
Attention lacks: Work lists them, marked `derived`.

### The hard calls

- **Tasks and Epics lose their rows last, and only to something you can see.** On 24 October #1482 and #1484 did not
  fold rows: they removed them and left a link in the parent page's text. What brought the pages back (#1746, from a
  preview the operator approved) was folding: rows that open under their section. So all four rows first open under
  Work. The three lists retire only once Work's head shows every kind with its count, always, with nothing to open:
  `all 48 · tickets 37 · tasks 7 · epics 4`, and the chores' line over it.
- **Epics needs the operator's word, and a date.** #2125 settled "a section of its own after Tasks rather than a tab
  under one of them". M76 keeps epics only if the operator starts a second "unprompted", and a row taken away in the
  same month would make a "no" unreadable. So its row stays, under Work, until that trial ends.
- **Chores stay out of the list, but not out of sight.** Everything in the list ends; a chore never does, has no row in
  the journal, and may not write. So Work has one line for them all: the chores with a failure or a finding by name, at
  most three, the rest as a count, and `All chores`. Their page gives each its last result and its next look.
- **Workspace keeps its name.** An earlier draft called it Loop. The operator asked for "a Workspace page in the
  sidebar" (#1820, 30 October), and Sessions lists theirs too, not only the loop's. If the two meanings of "workspace"
  still bother them, that is a question of its own.
- **No page tabs.** From another section a sub-page is two clicks today and two with tabs, and tabs do not say in the
  rail where you are. Tabs for Reports alone are an alternative first step, below.
- **Pull requests keeps its name.** The demo's four drafts are answers on canopy's own `web#88`, and 28 of its 31 PRs
  are canopy's, so "Reviews" would be untrue. Checklists, personas and instructions do not move either.

### Work

One page: the form, a line; the chores, a line; the list. Its first row starts 297px down at 1720x1000 and at 1280x800.
In the first round it was some 530px.

- **The list opens as five groups**, each shown only when it holds something:
  1. *Failed, and not opened yet* (1): a task's failure raises nothing on Attention, so it stands first until you open
     it. Failed is what today's Tasks page colors so (`TASK_LOOK`): `failed`, `unknown`, `unpushed`, `crashed`,
     `timeout`. Opening its page clears the number and moves the row under its *Ended* date.
  2. *Waiting on you* (12), in Attention's order: what an Attention entry asks, or a plan the ticket's own summary says
     waits (`plan_waits`, `feedback_plan`). Attention has 15, and the head says what differs: "Attention has 6 more:
     1 review, 1 chore finding, 4 notes. It lacks 4 of the plans here".
  3. *Standing still* (4), the longest first; past eight, a link to them all.
  4. *Also open* (8, two of them invented), newest activity first. An epic's activity is the newest of its own and its
     tickets'. A PR that waits for a person to approve or merge it is here, with what Attention says of it.
  5. *Ended today*, *Ended last week*, *Ended in August*: the newest five under their date heads, then `All 27 ended`.
     With words or `tickets` chosen it is the newest twenty, and with another kind all of them.
- **Standing still, in one sentence:** open, not waiting on you, not on Attention at all, with no run at work, and
  `active_at` more than seven days ago. The tickets list and the attention list have all of it today, for the 200
  tickets most recently active (`TICKETS` in `serve/views.py`). Past 200 the longest still falls off first, so a
  workspace that large needs the server to pick this group. Each row says what its phase last waited for.
  `review_pending` is canopy's own review, not run yet (`docs/design/LOOP.md`), so ABC-130 says "Waited for canopy to
  review mobile#61". All four in the demo are the loop's move, and none a coworker's: a PR that waits for a person has
  the phase `green_unreviewed` or `approved`, and Attention has it.
- **Filters**, in the address: `?kind=`, today's `?show=` with `still` and `failed` added, `?repo=`, `?q=`, and
  `?view=board` for tickets alone. The kinds are buttons, always with their counts; the state and the repository are
  pickers with counts, so the filters stay on one line. `none known yet` is a repository choice, so it hides nothing
  unseen. Typing finds what a row shows, its state too: `crashed`, `CI red`. It finds a chore as well.
- **The form** is one line until it has the focus. Then it opens over the list, so no row moves under the mouse. It is
  today's three behind a choice, `a task` chosen at first; on `?kind=ticket` it is `a ticket`. Under it stands what the
  choice may do. It never picks a kind for you, and text of nothing but keys, addresses and PR numbers does not pass as
  a job. `ABC-109`, or a tracker address with the key in it, offers `Start ABC-109 as a ticket`; a key canopy already
  works offers `Open ABC-105`; a PR's address, with `https://` or without, or `web#412`, offers `Ask for a review`, or
  `Open web#88` where canopy knows it. `#88`, two keys, and any other address are refused. One other word is enough to
  let it through: "fix web#88" is a job. `Plan it first` and the tracker project stay.

**The walls, in words.** An open row says its kind and what its agent may do as one gray word: `ticket · pushes`,
`task · pushes`, `epic · plans`, `exploration · reads`. Where it differs, the row says how: 6 of the 24 open rows do. An
ended row says its kind alone. The item's own page says it as a sentence under the title: "Its worker may push to its
own branch, `agent/ABC-104-retry-queue`, and writes nothing on the ticket. Other people's words, in the tracker and on
PRs, reach it as data, never as orders."

What waits on you leads with what to do, and everything else with where it stands:

| Lead | Reference | Kind | Title, and beside it the last thing said | Out | Where it differs |
|---|---|---|---|---|---|
| Read why | `task:2` | task | Bump the iOS deployment target to 16 · CocoaPods 1.11 on this machine cannot… | | |
| Fix | `ABC-100` | ticket · pushes | Fix the flaky checkout test · Run 40 (fix-ci) failed… | in `epic:1` | |
| Approve plan | `ABC-105` | ticket | Schedule report exports · A plan waits on your approval… | | pushes after you approve |
| Send drafts +1 | `ABC-099` | ticket · pushes | Debounce search input · 3 drafted replies wait on you… | `web#88` | |
| Answer | `task:4` | task · pushes | Rename the `billing_v1` feature flag to… · its question | | files tickets in ABC |
| Approve plan | `ABC-134` | ticket · pushes | Cache product images… · Its feedback plan: no review item, and… | `mobile#65`, `derived` | |
| review pending | `ABC-130` | ticket · pushes | Retry failed push… · Waited for canopy to review mobile#61 | `mobile#61` | |
| CI red, running | `ABC-104` | ticket · pushes | (untitled) · reading the CI workflow | in `epic:1` | writes nothing on the ticket |
| open (invented) | `exploration:1` | exploration · reads | Could checkout move to server components? | brief v6 · daily, `new` | |
| merged | `ABC-085` | ticket | Drop the legacy cart · Removed the v1 cart and its feature flag… | `web#73` | |

Repository and age close the row: on one that waits on you, how long its ask has waited, as on Attention; on any other,
the time since it last moved. A long title is cut to leave the last thing said its place; at 1280 the repository goes
too, and the walls are shorter: `after approval`, `ticket: no writes`, `files in ABC`. An ended ticket's result is what
the run that did the work said, not the last one that answered a review.

### What stops it growing back

The sidebar was cut on 24 October and gained 18 rows since, 17 of them under a section, because nothing said no. This
goes in `ui/DESIGN.md` with step 1, and `nav.test.tsx` holds its numbers:

> **What gets a nav row.** The nav has six sections. A PR that adds a page takes the first line that is true:
>
> 1. It is work you hand canopy, and it ends (a task, an epic, an exploration): it is a kind in Work's list, with what
>    it can do in words where that differs. No row.
> 2. It shows rows another page lists, cut or ordered another way: it is a filter or a panel there. No row, unless it
>    counts something of its own that waits on you, as Drafts does. M77's queue is PRs in the order to read them, so it
>    heads Reviews.
> 3. It is set and left: it is in Settings. No row.
> 4. It is opened from a figure or a row to show what is behind it: it is a drill-down, such as a run, or the run
>    explorer behind a report's figure. No row, and the link is its way in.
> 5. It counts or charts what other pages list: it is a report. Reports holds ten; an eleventh joins or replaces one.
> 6. Otherwise it may open under a section, which holds five. The PR states the question it answers that no page there
>    does. Workspace is full: its next page joins or replaces one, or the operator says otherwise.
>
> A seventh section needs the operator's word. A page that lists a noun never has a link in another page's text as its
> only way in.

**Run against the last six rows added:** it refuses Epics (line 1), allows Drafts (2), Skills, Tools and Trials (5) and
Sessions (6), and keeps Chores, which never end. So it would have stopped one row in six. What it adds is the two caps,
both reached now, and an answer for the next kind of work.

## Where every noun goes

Numbers are `INVENTORY.md`'s. "Unchanged" means the page, the address and the place are today's.

| Nouns | Fate | Where |
|---|---|---|
| 2 Ticket, 7 Task, 8 Epic, 25 Exploration (planned) | folded into Work | a kind in one list; each keeps its own page and address |
| 110 Chore | page, a row under Work, and part of a line on Work | `/chores`, `/chores/NAME`, and the Chores line over the list |
| 1 Reference, 3 Public or private, 6 Phase, 10 Epic member, 24 Repository, 33 Run state, 70 Seen mark, 92 Counts | chip, column or number | a Work row, and the lists that show them today; repository is also a filter; the numbers are in the table above |
| 50 and 51 Pull request, canopy's own and someone else's | page, unchanged | Pull requests; canopy's own is also on its ticket's Work row |
| 52 Review, 55 Review request, 56 Review queue (planned), 60 Draft reply | page, unchanged | Pull requests › Reviews, with its form and key `r`, where M77 plans the queue; Drafts |
| 73 Attention item, 74 Attention reason, 75 Question, 76 Progress question, 88 Hidden ticket, 89 Dismissal, 65 Held finding, 68 Flaky check, 111 Chore finding | page, unchanged | Attention, and the page of what each is about |
| 90 Needs-human | chip | a public ticket's phase on its Work row; its question is still not on Attention (below) |
| 4 Tracker ticket, 5 Unit, 9 Epic entry, 11 Tracker epic, 12 Plan, 13 Feedback plan, 14 Epic plan, 15 Split and pieces, 16 Follow-up ticket, 17 Attachment, 18 Artifact, 19 Desk, 20 Start and stop, 22 Attempt limit and grant, 23 Forget, 71 Epic close-out | inside its parent, unchanged | start on Work's form, or key `t`; the rest on the ticket's, task's, epic's or PR's page; a follow-up is a Work row once canopy works it |
| 77 Conversation, 78 Reply, 79 Agent's message, 80 Tracker comment, 81 Artifact comment, 94 Question to canopy (planned) | inside its parent, unchanged | the page of what it is about; Attention where it waits |
| 53 Review finding, 54 Verdict and impact, 58 Review's draft, 59 Revision, 62 Review thread, 63 Coworker's review, 64 Feedback, 66 CI check, 67 Gate | inside its parent, unchanged | the review's or the PR's page, and the columns of their lists |
| 27 Worker run, 28 Task run, 29 Chore run, 30 Review run, 31 Epic run, 32 Run kind and reason, 34 Progress, 35 Transcript, 37 What a run changed, 41 Overseer, 42 Decision and refusal | inside its parent, unchanged | a run's page at its five addresses; an epic's run is still a panel on its epic; decisions on a tick's page and a ticket's |
| 26 Run, 36 Session, 40 Tick, 46 Worktree, 100 Checklist, 101 Checklist item | page, unchanged | Workspace › Runs, Sessions, Ticks, Worktrees, Checklists; the latest tick also in the header |
| 131 Workspace | page, unchanged | Workspace, though the CLI and the glossary use the word for your directory |
| 43 Loop, daemon and pause, 48 Host, 93 Loop-down band, 86 Notice to workers, 91 Working list, 136 Search, 137 Jump palette, 141 Guide and glossary | frame, unchanged | the header, its bands and the rail, on every page; the host at `/system`; Working's `+N more` opens `/work?kind=task` where it opened `/tasks` |
| 112 Note to a chore, 113 Chore try, 114 Schedule, 115 Finding limit, 116 Example chore and drift, 117 Chore summary, 118 Chore step and gate (planned) | inside its parent | the chore's page; the last summary is also its row on Chores |
| 95 Memory, 96 Ticket note, 97 Proposal, 98 Lesson, 99 Lesson history | page, unchanged | Memory |
| 119 Report, 120 Monthly report, 121 Spend, 125 Health report, 126 CI report, 128 Plans report, 129 Trial, 107 Tool, 47 Connector | page, unchanged | Reports and its pages; spend also in the rail |
| 124 Checklist report, 127 Reviews report, 106 Skill | page, new label | Reports › Checklist answers, Reviewers, Skills used; the skills themselves in Settings |
| 72 Reviewer's scores, 123 Router page, 122 Budget | inside its parent, unchanged | Reviewers; Spend; the header and Spend |
| 38 Agent role, 39 Model, 44 Capacity, 45 Timeout, 49 Housekeeping, 61 Review replies, 69 Trusted people, 21 Queue label, 102 Standing instructions, 103 Persona, 132 Settings, 133 Loop settings, 134 Config, 138 Sign-in | settings, unchanged | Settings; capacity also in a line on Workspace |
| 57 Shadow review, 82 Notification, 83 Sink, 84 Event and digest, 85 Slack reply, 87 Done comment, 104 Workspace map, 105 Prompt override, 108 Code outline (planned), 109 The canopy skill, 130 CLI-only measurements, 135 Doctor, 139 Sandbox, 140 Telemetry | not in the navigation, as today | files, the CLI or the guide |

## What changes in truth

**All but one mark is presentation.** No table, migration, command, config key, prompt, event or reference changes, and
no guard: the form posts to today's three endpoints. The API gains fields it can already compute: `active_at` on a
task's and an epic's summary (step 1), and `repos`, `prs`, `epic` and the last thing said on a ticket's (step 3), which
has none of them today. The mark is that you opened a failed task: the journal keeps one for reviews alone. The browser
can hold it at first, and a second browser would then ask again; a column on the task's run is the lasting place, and a
migration. Not fixed here, nor made worse: a public ticket's question is not on Attention, and an epic's run is in
neither Working nor Runs. Each is a small PR of its own.

## Long-term explorations

An exploration is work you hand over that ends, so it is a kind in Work: `exploration · reads` tells it from a task, and
a `new` chip beside `brief v6 · daily` marks a version not yet read. What it has to say comes through Attention. No
sidebar row.

**Settle this with that session now**: #2815 puts its page "under Tasks" and lists the place as open. The nav has two
levels, so once Tasks is a row under Work, nothing can open under Tasks. Until step 1 ships, the list is a tab on the
Tasks page; after it, a kind at `/work?kind=exploration`, where a guessed `/explorations` leads too. Its pages can keep
`/tasks/explorations/N` either way.

A second new noun costs a value of `?kind=`, its walls, a line in the form and a page of its own. One that never ends
costs a row under Work, which has one and may have five. M80's derisking briefs, if they get a page, are work that ends
too, and by then `brief` is a word two things use: an exploration's should be named again before it ships.

## Journeys

From Attention, as `verify.mjs` counted them on the prototype. Today is `journeys/0-today.json`.

| | Path in F | Steps, F / today | Concepts, F / today |
|---|---|---|---|
| J1 | ABC-102's item; type "Blue"; Send | 3 / 3 | Attention, ticket, question: 3 / 3 |
| J2 | ABC-105's item; Approve | 2 / 2 | Attention, ticket, plan: 3 / 3 |
| J3 | ABC-100's item; open `run:40` | 2 / 2 | Attention, ticket, run: 3 / 3 |
| J4 | ABC-099's drafts item; Send all | 2 / 2 | Attention, ticket, draft, pull request: 4 / 4 |
| J5 | api#14's item; Publish | 2 / 2 | Attention, pull request, review, draft: 4 / 4 |
| J6 | Work; type the job, with `a task` already chosen; Submit | 3 / 3 | Work, task: 2 / 2 |
| J7 | Work; `task:5`, second under Ended today, a scroll down | 2 / 2 | Work, task: 2 / 2 |
| J8 | chore:deps's item; File a ticket | 2 / 2 | Attention, chore, finding, ticket: 4 / 4 |
| J9 | Work; `epic:1`, second under Also open, a scroll down | 2 / 2 | Work, epic: 2 / 2 |
| J10 | none: Working and Spent | 0 / 0 | running, run, spend: 3 / 3 |
| J11 | Memory; Promote | 2 / 2 | Memory, proposal, lesson: 3 / 3 |
| J12 | ABC-107's item says epic:1's plan changed | 1 / 1 | Attention, ticket, epic, plan: 4 / 4 |
| **Total** | | **23 / 23** | **37 / 37** |

**F saves no step and no concept.** Nine of the twelve never touch what it changes, and an ask is settled beside the
list as today. The first step costs one of each: J6 goes through Tasks under Work, so 24 and 38.

**A week later it is 24 against 23.** The groups above put `epic:1` and `task:5` lower than the first round did, 1048
and 1369px down at 1720x1000, so J7 and J9 keep their two steps and gain a scroll. Once five newer things of any kind
have ended, `task:5` is Work, `tasks`, the row: 3, where today's Tasks page takes 2. Newer tasks add no step, since a
kind other than `tickets` shows all that ended. J9 stays at 2 while the epic's tickets move. So retiring the Tasks list
is not free: last week's one-off costs a click more, every time. Forgetting the kind is not a saving either: once the
row has sunk it is 3 steps here, and 3 today by search, which already reads a task's text.

**Off the list of twelve.** "How did build-health do over the weekend?" is Work, `All chores`, and its row says it: 2
steps, as today, where the first round's panel took 1. Had it failed or found something, Work's line would name it: 1.
The Chores page itself is 2 clicks from another section, and was 1; so is a list of tasks or epics alone. To start a
ticket: Work, its key, `Start ABC-109 as a ticket`, 3 as today, or `t` from anywhere, unchanged. "What has gone quiet?"
is the 4 beside Work, and one click; today no page counts it.

## Renames and redirects

| Old | New | What keeps it working |
|---|---|---|
| `/tickets`, `/tasks`, `/epics` | `/work?kind=ticket`, `task`, `epic`, at step 4 | three redirects that keep `show`, `q`, `repo`, `view` and the hash |
| `/tickets/KEY`, `/tasks/N`, `/epics/N`, `/chores…`, their plans and runs, `/pull-requests…`, `/workspace…`, `/reports…`, `/memory` | unchanged | nothing to do; the 12 older redirects and every notification still land in one hop |
| the labels Reports › Checklist, Reviews, Skills; the Work panel on a ticket's page | Checklist answers, Reviewers, Skills used; Branches and PRs | labels only, so no two rows share a name and Work means one thing |
| CLI commands, config keys, tables, events, references | unchanged | the UI prints `task`, `epic` and `chore` too, so the two agree |

## The case against

1. **It may answer the glance and not the confusion.** Three names leave the rail; the question they asked moves into a
   column and a form. ABC-103, "Move billing to the v2 API", and epic:1, the same words and more, are still two rows of
   one list, and handing work over still asks which of three you mean.
2. **It takes away the page nobody complained about.** 37 of the 48 rows are tickets, so Work is mostly Tickets with a
   few strangers in it, and whoever wants one kind clicks once more, every time.
3. **Most of the sidebar is untouched.** Reports is 10 of the 26 rows. If "etc." in the operator's words meant those,
   F has answered the smaller half. And "Work" stands over a block called Working and means part of the same thing.

On a day with forty open items F changes nothing on Attention, which is where such a day is spent.

## The first step

**One PR, `feat(ui): one Work list, over tickets, tasks, epics and chores`.** The nav lists six sections. Work opens
`/work`, a page of its own: the merged list, its five groups, the kinds with their counts, `?kind=`, `?show=` and `?q=`,
and the chores' line. A row has its lead, reference, kind with what it may do, title and age; the last thing said only
where today's summaries hold it: an ask, what a still one waited for, and a task's result. Tickets, Tasks, Epics and
Chores open under it, each still today's page with today's form. No address moves and nothing redirects.

**It lists the 200 tickets most recently active**, as today's Tickets page does, and the counts at its head are of
those. With more than 200, *Standing still* would miss the oldest, so then the server picks that group, or the head says
`of the latest 200`.

**Two rules it must get right.** A ticket waits on you when Attention says so or its summary has `plan_waits` or
`feedback_plan`, and both fields are there today. A task has failed when `TASK_LOOK` colors it so, which is five
standings and not only `failed`; the page reads that table and keeps no list of its own.

**It has no repository filter, on purpose.** A ticket's summary has no repository. Joining the PR list to it in the
browser names one for 9 of the demo's 16 open tickets, so a filter would drop 7 without a word. A `repos` field read
from the ticket's units, limits and running worktrees names 12, and costs one query and one schema field; the other 4
have none until a run starts. That is step 3, with `none known yet` as a choice. If the operator filters by repository
every day, bring that field into this PR; nothing else in it changes.

A route of its own is what makes the fold work at all: a Work row pointing at `/tickets` would light up together with
the Tickets row under it. And folding alone would show the same four names one click later, so nothing would be learned
about the list, which is the idea.

| File | Change |
|---|---|
| `ui/src/lib/sections.ts`, `ui/src/hooks/use-section.ts` | Work is a section and the four are not; a map from path to section, so a ticket's page is still in one: its highlight, its color and its trail read it. Work wears Tickets' color, and the aurora loses three steps |
| `ui/src/components/shell/nav.tsx`, `nav.test.tsx` | six items, Work's four pages. The strip of icons in a narrow window shows the same six |
| `ui/src/routes/work.index.tsx`, `ui/src/lib/work.ts`, their tests | the page; the merge, the order, the groups, the one sentence that is Standing still; the failed standings, from `TASK_LOOK` in `ui/src/lib/tasks.ts`; which failures you opened, kept in the browser |
| `src/canopy/serve/schema/task.py`, `epic.py`, and their readers | `active_at`; an epic's is the newest of its own and its members' |
| `ui/src/lib/guide.ts`, `ui/src/guide/overview.md`, `ui/DESIGN.md` | `guideTarget` takes a page under a section, or the guide's links to the four go dead; "What gets a nav row" |
| `ui/e2e/`: `rail`, `navigation`, `motion`, `buddy` | six rows; `motion` clicks Tickets where it is folded, and `buddy`'s window was tuned to nine |

**It helps at once:** the four names are out of the rail unless you are in one of them, one page holds all you handed
over, and work that stopped moving, or failed with nobody looking, has a number. **It costs** a step to hand over a
task, until step 2. **It is undone** by reverting one commit.

**Before it, step 0: the palette finds every noun.** ⌘K lists tickets alone today, and the search leaves epics out. It
moves no row and does not answer the ask, but it is the guard against "I could not find it", so it ships first. It
should take what people paste too: a PR's address finds the PR, and a key or a PR canopy does not know offers what the
form does, to start the ticket or ask for a review. The prototype does not show that: the kit's palette finds `web#88`,
and nothing for its address, `ABC-109` or `web#412`.

**After a week the operator answers three questions**, since canopy counts no visits:

1. When you wanted something of yours, did you use Work, or one of the four under it? If the four: stop here, or revert.
2. Did you look for a kind and not find it? Then its row stays under Work for good, and the rest goes on.
3. Is the sidebar still confusing, and which rows? If Reports' ten, do this instead: one strip of tabs on every report,
   which touches none of these addresses. It is as good a first step if that is what "etc." meant, so the PR asks.

The PR says that it undoes #2125, and asks.

## The path

| # | PR | Redirects or renames | A place to stay? |
|---|---|---|---|
| 0 | The palette finds tasks, epics, chores, PRs and pages, and takes a pasted key or address; the search reads epics | none | yes, whatever is decided |
| 1 | The first step | none | **Yes**, for good, if the four rows are still used |
| 2 | One form on `/work`, a line until focused, the three behind a choice, with the checks for a key and an address. J6 is 3 again | none | yes |
| 3 | Rows say more: `repos`, `prs` and `epic` on a ticket's summary, so `?repo=` misses nothing; the last thing said, and an ended ticket's result; the walls as a sentence on each item's page | none | yes |
| 4 | The three lists retire, once question 1 says Work, and Epics' row once M76's trial has ended | three redirects; the guide's links; `MORE_AT`, the palette's "+N more on the tickets page", and links in `all-clear`, `ticket-board` and `workspace.runs.index`; the stored `tickets` order; the board; the ticket's Work panel | **Yes: this is F** |
| 5 | Explorations as a kind | their list redirects | with that session's pages, any time after 1 |
| — | The three reports with a twin's name | labels, in the UI and the guide | alone, at any time |
| — | Later, if an epic has run for real: its tickets set in under it | none | optional |

Each is one PR and leaves the app whole. After step 4, going back is a PR and not a revert, since links to `/work`
exist.

## What it borrows and what it refuses

| Model | Borrowed | Refused, and why |
|---|---|---|
| A | one list for tickets and tasks; the walls as words; a new noun costs a kind | Work as the home page and the inbox; one page template and `/work/REF`: 29 redirects for no step |
| B | the last thing said on a row; Standing still; ended work under date heads, with its result; one place to hand work over; what repeats, seen where the rest is | homes that move with state: nothing has a fixed place |
| C | facts in the same columns on every row; a week as what counts as silent | the stream as the front door: eight of 16 open tickets have been silent for a week and make no event |
| D | search over every noun, as step 0; nothing that waits on you lives only behind it | hiding the nouns: the next one ships unseen |
| E | an epic's tickets named with it; an address never names a place | the tree, longer than today's sidebar |

**Good whichever model wins, and in none of F's steps:**

- Attention: filters with counts (D), two lines a row, and an item's several asks as one (A).
- Pull requests grouped by whose move it is, with a repository filter (C), and a number there that counts what waits.
- A link from a failed item to its run, which makes J3 one step (B); a page for each repository (E).
- One count of what is running, in the rail and on Runs: they say 6 and 5.

## The critic

Two critics read the first draft of this paper, by reading alone. Both reports, condensed; "F" is that draft.

**The operator's critic**, most serious first.

1. **The rows most at risk are Tasks and Epics; the case against pointed at Chores.** F says rows "were folded" on 24
   October. They were removed, with a link left in the parent's text; folding was the cure (#1746). After step 4 Tasks
   and Epics have only a `?kind=` filter, which is what failed. *Fix:* chips with counts always at the list's head.
2. **Loop is the wrong hard call.** The operator asked for "a Workspace page in the sidebar" (#1820), and F never says
   it undoes that. The label is untrue too: Sessions lists yours, and Checklists are your words. *Fix:* drop it, or ask.
3. **The one saving F claims lasts a day.** `task:5` is 12th of 48 now and near 31st after one more such day; then it is
   3 steps, and today's search is also 3. *Fix:* claim no saving, and bring epics into the search first.
4. **J9 decays as J7 does, and only J7 is admitted.** An epic sinks while its tickets work: 25 against 23 in a week.
   *Fix:* an epic's `active_at` is the newest of its own and its members'.
5. **The row shows two of the walls and hides a write.** `task:4` may file tickets in ABC, and `task:1` did. A private
   ticket's worker writes nothing on it, a public one's does; both say `pushes`. `yours` reads as safe though strangers'
   text reaches a task. 44 of 48 rows say `pushes`, 25 of them ended. *Fix:* print only what differs.
6. **Chores are half in, and Monday shows it.** "How did build-health do over the weekend?" goes from 2 steps to 3, and
   typing `build health` in Work finds nothing. *Fix:* a panel on Work, one line per chore: last result, next look.
7. **With forty open items F changes nothing, and its list is worse than Tasks.** Ended rows mix with open ones, 26 of
   48, and what waits is no longer first: `task:4` is 9th. *Fix:* open by default, waiting first, ended behind `done`.
8. **The form can start the wrong thing.** `a task` is preselected where 37 of 48 rows are tickets. Type `ABC-109`,
   Submit, and a worker that may push gets a key as its whole instruction. Starting a ticket goes from 3 steps to 4,
   uncounted. *Fix:* a bare key offers "Start ABC-109 as a ticket"; `?kind=ticket` preselects `a ticket`.
9. **The first step is a delay, not an answer.** Inside Work the rail is 10 rows against 9, with the same four names,
   for three more steps. *Fix:* say it tests only whether hiding the names calms the eye.
10. **Step 2 cannot ship as drawn.** `TicketSummary` has no repository or PR, so `?repo=` misses 37 of 48 rows. *Fix:*
    bring those fields forward.
11. **The growth rule leaves the largest part alone.** Reports is 10 of 26 rows. *Fix:* offer its tabs as an alternative
    first step.

It recounted J7 and J9 at 2/2 now and 3/2 in a week, the rest as stated. Its guess: the operator would not want Tickets
or Epics back in a week; Chores perhaps, on the first Monday; Tasks yes, once a one-off has sunk. "For the glance from
Attention, a partial answer: three fewer names. For telling the kinds apart, a delay." Both credit F with admitting that
it saves no step, with leaving detail pages, the CLI and the config alone, and with refusing tabs for the right reason.

> Verdict: recommend it with changes, not as written. Keep Work, the growth rule and the small first step; drop the
> Loop rename; before the three lists retire, require kind chips with counts, open and waiting first, chores visible on
> Work, and walls that name what differs.

**The maintainer's critic**, reading F as pull requests.

1. **Step 1's mechanism does not fit.** Work and its first page would both be `/tickets`, so both rows light up; the
   strip needs a workaround that step 2 throws away. *Fix:* Work has a route of its own from the first PR.
2. **Step 1 is the wrong first step, and its test invites rejection for the wrong reason.** It merges nothing, total
   rows go from 26 to 27, J6, J7, J9 and Chores each cost a step, and one "could not find it" reverts it before the
   merged list has been seen. *Fix:* first the palette over every noun, which does not answer the ask, and say so; then
   `/work` and the fold in one PR.
3. **"What gets a nav row" contradicts F's own sidebar.** It refuses Drafts, which F keeps, and Chores, Runs, Ticks and
   Reviews too. The caps are today's sizes, so they stopped nothing so far. *Fix:* line 1 for work that ends, line 2 but
   for a list with its own count, and what happens when a section's five are full.
4. **It clashes with two open PRs.** #2823's `/reports/runs` is reached only from a figure, which F forbids; #2767's
   queue heads Reviews, where F's rule would not send it. *Fix:* except drill-downs; name the queue as an example.
5. **Explorations meet the path in the wrong order.** #2815 puts them under Tasks, and the nav has two levels. *Fix:*
   settle it with that session now.
6. **Step 4 is under-counted.** Take the three paths out of `SECTIONS` and every ticket's, task's and epic's page is in
   no section: no highlight, color or trail. Also missed: the stored order, the form's repository from `?repo=`, waiting
   first, `MORE_AT` and three links whose words go stale, and `t` opening another form than Work's.
7. **Step 1's file list is wrong both ways.** It misses `motion.spec.ts` and likely `buddy.spec.ts`; "most baselines" is
   about 12 of some 148. Moving Chores breaks the aurora's order.
8. **Folding Epics now spoils M76's trial**, which needs a second epic "unprompted". *Fix:* name it, or keep the row.
9. **`active_at` for an epic is undefined.** *Fix:* say whether a member's activity counts, then recount.
10. **Smaller.** M80's derisking briefs are not placed, and "brief v2" will collide with that word.

> Verdict: approve the direction, not the first step. Ship the palette over every noun first, then `/work` and the fold
> in one PR, and fix the nav rule before it goes into `ui/DESIGN.md`, since as written it refuses F's own Chores and
> Drafts.

## Changed after the critic

The sections above the critic's are the revised paper, and `f-small-sidebar.html` was built to them. `verify.mjs` passes
all twelve journeys: 23 steps and 37 concepts, 8 entries showing and 26 in all. The first step was walked by the same
rules: 24 and 38. The claims about the code were checked in it before anything moved.

**Changed.**

- **The first step is another one** (maintainer 1, 2; operator 9). `/work` with the merged list and the fold in one PR,
  after the palette. The question that decides is now which page they used, not whether they once missed a row.
- **Kinds with counts at the head, always; waiting first, then open, ended last** (operator 1, 7). The history of 24
  October is put right.
- **Chores have a line each on Work** (operator 6). Monday's question is 1 step, and the filter finds a chore.
- **The rows say only what differs** (operator 5), and the "whose words" column is gone: the kind says it, and `yours`
  read as safe. `files tickets in ABC`, `writes nothing on the ticket` and `pushes after you approve` are new.
- **Workspace keeps its name** (operator 2).
- **An epic moves when its tickets do** (operator 4, maintainer 9), so `epic:1` is second of the open rows.
- **The form refuses a bare key as a job** (operator 8), and `?kind=ticket` and `t` choose `a ticket`.
- **The nav rule is rewritten and run against the last six rows** (maintainer 3, 4). It stops one of them, and says so.
- **Epics' row waits for M76; explorations are to be settled now; step 4 lists what it breaks; `repos` and `prs` come
  before `?repo=`** (maintainer 5, 6, 8; operator 10). Reports' tabs are offered as another first step (operator 11).
- **No saving is claimed**, and the week after is counted: 24 against 23 (operator 3).

**Not accepted, or not wholly.**

- **Ended rows only behind `done`** (operator 7). The newest five stay under the open ones. A one-off that ends well
  raises nothing anywhere, so with none shown J7 would be 3 steps from its first minute.
- **`writes on the ticket` on each public ticket** (operator 5). 13 of the 22 open rows would say it, the near-constant
  column the same finding objects to. The head says it, and the private ones say the opposite.
- **Epics alone keeping a section of its own until M76 ends** (maintainer 8). It keeps a row, under Work. That still
  makes it harder to meet than today, so a "no" from the trial is a little weaker, and the PR must say so.
- **The caps would have stopped nothing** (maintainer 3). True, and they stay: both are reached, so they bind from here.

**Weak still.** The kinds are no easier to tell apart when you hand work over. `task:5` is a scroll down on its first
day and a filter away in a week. In the prototype the kit's own pages stay as they are: `task:5`'s own page says `needs
you` where Work says `done`, and run 37 links a PR the demo journal lacks, as in the baseline.

## The second round

Three judges used all seven prototypes. The one with a busy day put F first (8 of 10), the newcomer third (7), and the
one a year on first (7.5). They praised Attention left alone, one list for finished work, and the form's plain words.
They asked for eight things of the list and the form, and the lead ruled on nine; the sections above the critic's are
true again.

**Changed.**

- **The page starts with the work.** The form is a line that opens over the list, the chores are a line, the
  head's paragraph is gone. The first row is at 297px at 1720x1000, from some 530.
- **Standing still**, second after what waits, on one rule from `active_at`; and Work has numbers in the sidebar, so it
  is seen from Attention. ABC-150, still since May, is the first. The critic below halved it.
- **A failed task stands first, in red, until its page is opened.** `task:2` lay under Ended.
- **Waiting rows lead with the verb**, `+1` when there is a second ask, and the head says in a few words what
  Attention's 15 has besides.
- **A waiting row's age is its ask's**, the one it leads with: `ABC-101` is 6m on Work and on Attention, where Work said
  20m, the time since the ticket last moved.
- **`loop running` stays in the header at 1280.** The study's own switch pushed it out, and is smaller now.
- **Ended rows show the result, under date heads.** A ticket's is what its implementing run said.
- **Trust is a word on each open row and a sentence on each page**, and no paragraph on Work. 17 of the 24 open rows say
  `pushes`, once each; the `plans only` and `reads only` notes became that word.
- **A bare PR address is never a task**, nor is any bare address; in the first step's forms too. A lone key is refused
  as a task by Work's form only, from step 2.
- **The first step has no repository filter**, and says what one costs. The chip for chores is gone, the Chores page
  puts findings first, and `/explorations` redirects.

**Refused, and why.**

- *A line on Attention for what stands still.* The number on Work's row is in sight there already, and Attention keeps
  to what needs you.
- *Leaving out what waits for a reviewer.* Refused first, on a misreading of `review_pending`, and now done: what waits
  for a person is on Attention, and so not in Standing still. The journal knows when a review of a PR was first asked
  for (`review_requested_at`), not of whom, and a ticket's summary has neither.
- *No repository chosen in the form.* It would make handing over a task 4 steps. The choice stands beside Submit.
- *Attention's filters, Pull requests by whose move, the running count.* Good for any model; listed above, not built.

**Checked.** `verify.mjs`: 12 of 12, 23 steps, 37 concepts, 8 entries showing and 26 in all, no console errors. The
first step, walked the same way: 24 and 38. With every ticket, task, epic, chore and ask doubled, the first row stays at
297px and no row overflows at 1720 or 1280, but 24 waiting rows fill the first screen, and Standing still starts under
it.

**Weak still.** Monday's question went from 1 step to 2 when the chore is quiet. J7 and J9 are a scroll lower. `Waited
for` is read from the phase, not from a record of a wait. And the kinds are no easier to choose between when you hand
work over.

### The second round's critic

It found nine things, all checked and all true. The worst was that the main new claim was wrong.

- **Fixed: Standing still.** Four of its eight rows waited on the operator, with a feedback plan to approve; they are in
  Waiting on you now, and the ticket's page asks. What Attention lists, at any severity, is left out of the number.
  `review_pending` is named as canopy's own move, and the board no longer puts it in others' hands.
- **Fixed: failed tasks.** All five failed standings count, `crashed` among them; `failed` is a filter, and typing it
  finds the row after it has been opened.
- **Fixed: last week's one-off** is 3 steps and not 4. The form takes an address without its scheme and a tracker's
  address, and refuses `#88` and a list of keys. At 1280 the filters are one line and the asks have more room.
- **Not built:** a pasted key or address in the palette, since the kit owns it. Step 0 lists it.
- **Stands: J7 costs a click more than today** once the task has sunk, 3 against 2.
- **Stands: at 1280x800 the twelve waiting rows fill the first screen**, and Standing still starts just under it. The 4
  in the sidebar has to carry it there.
- **Stands: a failed task opened by accident** loses its red number for good. No control marks it unread.
