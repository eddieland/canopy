# Model F: a small sidebar

## The idea

Tickets, tasks and epics become one list called **Work**, with the kind and what it may do in words on every row, and
chores open under it, so nine sidebar rows become six. Everything else keeps its page, its address and its place, and a
section's pages still open under its row while you are in it. It is built from the parts of A to E that their critics
kept, in small PRs, the first of which touches no page. It borrows one record with kinds from
[Linear](https://linear.app/enablement/guide/coming-from-jira.md) (from search), and one quiet entry for what recurs
from [Claude Code](https://code.claude.com/docs/en/routines.md).

## The sidebar

Exact labels, in order. An indented row shows only while its section is open, as today.

| Label | Route | The question it answers | Its number | In the demo |
|---|---|---|---|---|
| **Attention** (home) | `/attention` | What needs me, worst first? | open items: broken, waiting on you, other | 1, 8, 4 |
| **Work** | `/work` | Where is the thing I handed over, and what came of it? | none | |
| — Chores | `/chores` | Are my watchers healthy, and when does each look next? | none | |
| **Pull requests** | `/pull-requests` | Whose move is each PR? | canopy's reviews with a result you have not opened | 1 (`review:2`) |
| — Reviews | `/pull-requests/reviews` | What did canopy find? Once M77 ships: which do I read first? | none, its section has it | |
| — Drafts | `/pull-requests/drafts` | What is about to be said in my name? | drafts waiting | 4 |
| **Loop** (today's Workspace) | `/workspace` | Is canopy itself all right, and what did it just do? | none | |
| — Runs, Ticks, Worktrees, Checklists, Sessions | `/workspace/…` | as today | none | |
| **Reports** | `/reports` | Is it paying off? | none | |
| — its ten pages, in today's order | `/reports/…` | as today | none | |
| **Memory** | `/memory` | What have workers learned, and what do they propose? | proposals waiting | 2 |

The search box, Working, Spent, Guide, Settings and the header stay. Attention is today's page unchanged: its name, its
order (`items.grouped`), and the list beside the item, so an ask is settled there. Its 13 are the journal's own items;
the kit adds ABC-105's plan and an invented exploration's, and counts only the 3 drafts that hold words.

**The size, F against today:** 6 rows at rest against 9; 16 at most, with Reports open, against 19; 24 in all, folded
ones counted, against 26. As the kit counts, with Guide and Settings: 8 showing against 11, and 26 in all against 28.

**What a number means.** Attention's is what needs you. Another row has one only for something waiting that Attention
leaves out on purpose: a review not yet read, and a proposal, which Attention holds back until its ticket is done
(`memory/attention.py`). Drafts repeats Attention, but counts a hidden ticket's too. Work has none: a count of open work
asks for nothing, and what waits in it belongs on Attention.

### The hard calls

- **Rows under a section stay; the hypothesis of page tabs is refused.** Tabs would hide nothing visible now: from any
  other section a sub-page is two clicks today and two with tabs. But that is what was tried. From 24 to 30 October,
  Ticks, Worktrees, Reviews and Spend were reached by a link on their parent's page, and #1746 brought the rows back
  because "nothing in the rail says where you are or that Ticks exists", from a preview the operator approved. A tab
  strip answers the second half and not the first. Tabs for Reports alone are the last, optional step.
- **Epics go into Work.** An epic is what several tickets are for, so it belongs in their list. No epic had run real
  work by 2026-12-18, and M76 may remove them. This undoes a settled choice (#2125, "a section of its own after Tasks
  rather than a tab under one of them"), so it needs the operator's word; the ask of 22 December reopens it.
- **Chores leave the top but not the list of rows, and stay out of the Work list.** Everything in the list ends; a chore
  never does, has no row in the journal, and may not write. Its findings and failures reach Attention, so nothing that
  waits is hidden. Work holds it, not Loop, because you asked for it. The row says Chores, not Repeating: `ui/DESIGN.md`
  names a list for its noun, and an exploration repeats too.
- **Pull requests keeps its name.** "Reviews (coworkers' PRs, drafts)" is untrue: the demo's four drafts are answers on
  canopy's own `web#88`, and 28 of its 31 PRs are canopy's. "Review" is also the word with the most meanings.
- **Workspace is called Loop.** The CLI's workspace is your directory of repositories, and the glossary says so. The
  page shows what `canopy loop` does, and Loop settings change how it does it, so all three uses mean one thing. The
  label changes and the address does not, as when Limits and trust became Loop settings (#2094).
- **Checklists, personas and instructions do not move.** Checklists would sit better beside Memory, since both are what
  a worker is told, but memory is off by default, and a page should not live under a feature that is off. Personas and
  standing instructions stay in Settings, and a persona is still picked where a run or a review is asked for.

### Work

One panel, named Work, under one form. Newest activity first, all kinds together, 48 rows in the demo, 22 of them open.

- **Filters**, in the address: `?kind=` (ticket 37, task 7, epic 4), today's `?show=` (open, working, waiting on you,
  blocked, done), `?repo=`, `?q=`, and `?view=board`, for tickets alone. A task waiting on a reply and an epic's
  proposed plan are `waiting on you`; whatever ended, in any way, is `done`.
- **The form** is today's three behind a choice: `a task` (chosen at first), `a ticket`, `an epic`. It never guesses a
  kind from what you type. Under it stands what the choice may do: "Your words, run once in web. It can push a branch."
- **The head** says once what is true of every row: "Every agent here reads other people's text, as data." It links
  Chores, since the strip of icons in a narrow window shows no pages under a section.

A row, left to right. The last two columns are never empty and never dropped: a narrow list moves them under the title.

| State | Reference | Kind | Title, and under it the last thing said | Out | Whose words | What it can do |
|---|---|---|---|---|---|---|
| CI red, running | `ABC-104` | ticket | (untitled) · `epic:1` | | the tracker's · private | pushes |
| review pending | `ABC-099` | ticket | Debounce search input | `web#88`, 4 drafts | the tracker's · public | pushes |
| awaiting reply | `task:4` | task | Rename the `billing_v1` feature flag to… | | yours | pushes |
| done | `task:5` | task | Find out why the Android build takes… / its report's first line | | yours | pushes |
| approved | `epic:1` | epic | Move billing to the v2 API everywhere it… | 2 of 4 filed | yours | its tickets push |
| open (invented) | `exploration:2` | exploration | Why do mobile cold starts vary so much… | brief v2 | yours | reads only · daily |

Repository and age close the row. An epic made from a tracker epic says `yours · a tracker epic's`. A failed task keeps
its red `failed`, whatever filter finds it. No other list's rows change.

### What stops it growing back

The sidebar was cut on 24 October and gained 18 rows since, 17 of them under a section, because nothing said no. This
goes in `ui/DESIGN.md`, and `nav.test.tsx` holds its numbers:

> **What gets a nav row.** The nav has six sections. A PR that adds a page takes the first line that is true:
>
> 1. It is opened by a reference (`task:4`): it is a row in the list of its like, with its kind, whose words it follows
>    and what it can do in words. A new kind of work is a value of Work's `?kind=`. No row.
> 2. It shows rows another page lists, cut or laid out another way: it is a filter or a view there. No row.
> 3. It is set and left: it is in Settings. No row.
> 4. It counts or charts what other pages list: it is a report. Reports holds ten; an eleventh joins or replaces one.
> 5. Otherwise it may open under a section, which holds five, and the PR states the question it answers that no page
>    there does.
>
> A seventh section needs the operator's word in the PR, and the PR names the row it replaces or says why none. A page
> never ships with a link in another page's text as its only way in. A section counts only what Attention leaves out.

## Where every noun goes

Numbers are `INVENTORY.md`'s. "Unchanged" means the page, the address and the place are today's.

| Nouns | Fate | Where |
|---|---|---|
| 2 Ticket, 7 Task, 8 Epic, 25 Exploration (planned) | folded into Work | a kind in one list; each keeps its own page and address |
| 110 Chore | page, a row under Work | `/chores`, and `/chores/NAME` |
| 1 Reference, 3 Public or private, 6 Phase, 10 Epic member, 24 Repository, 33 Run state, 70 Seen mark, 92 Counts | chip, column or number | a Work row, and the lists that show them today; repository is also a filter; the numbers are in the table above |
| 50 and 51 Pull request, canopy's own and someone else's | page, unchanged | Pull requests; canopy's own is also on its ticket's Work row |
| 52 Review, 55 Review request, 56 Review queue (planned), 60 Draft reply | page, unchanged | Pull requests › Reviews, with its form and key `r`, where M77 plans the queue; Drafts |
| 73 Attention item, 74 Attention reason, 75 Question, 76 Progress question, 88 Hidden ticket, 89 Dismissal, 65 Held finding, 68 Flaky check, 111 Chore finding | page, unchanged | Attention, and the page of what each is about |
| 90 Needs-human | chip | a public ticket's phase on its Work row; its question is still not on Attention (below) |
| 4 Tracker ticket, 5 Unit, 9 Epic entry, 11 Tracker epic, 12 Plan, 13 Feedback plan, 14 Epic plan, 15 Split and pieces, 16 Follow-up ticket, 17 Attachment, 18 Artifact, 19 Desk, 20 Start and stop, 22 Attempt limit and grant, 23 Forget, 71 Epic close-out | inside its parent, unchanged | start on Work's form and key `t`; the rest on the ticket's, task's, epic's or PR's page; a follow-up is a Work row once canopy works it |
| 77 Conversation, 78 Reply, 79 Agent's message, 80 Tracker comment, 81 Artifact comment, 94 Question to canopy (planned) | inside its parent, unchanged | the page of what it is about; Attention where it waits |
| 53 Review finding, 54 Verdict and impact, 58 Review's draft, 59 Revision, 62 Review thread, 63 Coworker's review, 64 Feedback, 66 CI check, 67 Gate | inside its parent, unchanged | the review's or the PR's page, and the columns of their lists |
| 27 Worker run, 28 Task run, 29 Chore run, 30 Review run, 31 Epic run, 32 Run kind and reason, 34 Progress, 35 Transcript, 37 What a run changed, 41 Overseer, 42 Decision and refusal | inside its parent, unchanged | a run's page at its five addresses; an epic's run is still a panel on its epic; decisions on a tick's page and a ticket's |
| 26 Run, 36 Session, 40 Tick, 46 Worktree, 100 Checklist, 101 Checklist item | page, unchanged | Loop › Runs, Sessions, Ticks, Worktrees, Checklists; the latest tick also in the header |
| 131 Workspace | word dropped from the sidebar | Loop; the CLI and glossary keep it for your directory |
| 43 Loop, daemon and pause, 48 Host, 93 Loop-down band, 86 Notice to workers, 91 Working list, 136 Search, 137 Jump palette, 141 Guide and glossary | frame, unchanged | the header, its bands and the rail, on every page; the host at `/system`; Working's `+N more` opens `/work?kind=task` where it opened `/tasks` |
| 112 Note to a chore, 113 Chore try, 114 Schedule, 115 Finding limit, 116 Example chore and drift, 117 Chore summary, 118 Chore step and gate (planned) | inside its parent, unchanged | the chore's page |
| 95 Memory, 96 Ticket note, 97 Proposal, 98 Lesson, 99 Lesson history | page, unchanged | Memory |
| 119 Report, 120 Monthly report, 121 Spend, 125 Health report, 126 CI report, 128 Plans report, 129 Trial, 107 Tool, 47 Connector | page, unchanged | Reports and its pages; spend also in the rail |
| 124 Checklist report, 127 Reviews report, 106 Skill | page, new label | Reports › Checklist answers, Reviewers, Skills used; the skills themselves in Settings |
| 72 Reviewer's scores, 123 Router page, 122 Budget | inside its parent, unchanged | Reviewers; Spend; the header and Spend |
| 38 Agent role, 39 Model, 44 Capacity, 45 Timeout, 49 Housekeeping, 61 Review replies, 69 Trusted people, 21 Queue label, 102 Standing instructions, 103 Persona, 132 Settings, 133 Loop settings, 134 Config, 138 Sign-in | settings, unchanged | Settings; capacity also in a line on Loop |
| 57 Shadow review, 82 Notification, 83 Sink, 84 Event and digest, 85 Slack reply, 87 Done comment, 104 Workspace map, 105 Prompt override, 108 Code outline (planned), 109 The canopy skill, 130 CLI-only measurements, 135 Doctor, 139 Sandbox, 140 Telemetry | not in the navigation, as today | files, the CLI or the guide |

## What changes in truth

**All of it is presentation.** No table, migration, command, config key, prompt, event or reference changes, and no
guard: the form posts to today's three endpoints, and which kind may push is decided where it is now. The API gains
fields it can already compute: `active_at` on a task's and an epic's summary, so one list has one order, and later a
ticket's `epic` and `repos`. No wall is lost, since a merged row says more than any row says now. Not fixed here, nor
made worse: a public ticket's question is not on Attention (`conversation.awaiting()`), and an epic's run is in neither
Working nor Runs. Each is a small PR of its own.

## Long-term explorations

An exploration is a kind in Work, and `reads only · daily` on its row tells it from a task. What it has to say comes
through its three Attention reasons, and a `new` chip beside `brief v2` marks a version not yet read. That session's
planned pages under `/tasks/explorations` can stay there, and their list redirects to `/work?kind=exploration`. A second
new noun costs a value of `?kind=`, two phrases for its walls, a line in the form and a page of its own, and no sidebar
row. If it never ends, like a chore, it costs a row under Work, of which there is one now and may be five.

## Journeys

From Attention, counted by the rulings; `verify.mjs` replaces these. Today is `journeys/0-today.json`.

| | Path in F | Steps, F / today | Concepts, F / today |
|---|---|---|---|
| J1 | ABC-102's item; type "Blue"; Send | 3 / 3 | Attention, ticket, question: 3 / 3 |
| J2 | ABC-105's item; Approve | 2 / 2 | Attention, ticket, plan: 3 / 3 |
| J3 | ABC-100's item; open `run:40` | 2 / 2 | Attention, ticket, run: 3 / 3 |
| J4 | ABC-099's drafts item; Send all | 2 / 2 | Attention, ticket, draft, pull request: 4 / 4 |
| J5 | api#14's item; Publish | 2 / 2 | Attention, pull request, review, draft: 4 / 4 |
| J6 | Work; type the job, with `a task` already chosen; Submit | 3 / 3 | Work, task: 2 / 2 |
| J7 | Work; `task:5`, twelfth in the list | 2 / 2 | Work, task: 2 / 2 |
| J8 | chore:deps's item; File a ticket | 2 / 2 | Attention, chore, finding, ticket: 4 / 4 |
| J9 | Work; `epic:1`, fifteenth: approved, 2 of 4 entries filed | 2 / 2 | Work, epic: 2 / 2 |
| J10 | none: Working and Spent | 0 / 0 | running, run, spend: 3 / 3 |
| J11 | Memory; Promote | 2 / 2 | Memory, proposal, lesson: 3 / 3 |
| J12 | ABC-107's item says epic:1's plan changed | 1 / 1 | Attention, ticket, epic, plan: 4 / 4 |
| **Total** | | **23 / 23** | **37 / 37** |

**F saves no step and no concept.** Nine of the twelve never touch what it changes. The other three keep their count,
but J7 and J9 now mean finding a row among 48 mixed ones, where today it is one of 7 or of 4. Next week `task:5` has
sunk, and choosing `task` first makes J7 three steps.

What it does save: three of nine names at rest, and the guess. Whoever forgets whether the Android job was a task or a
ticket opens Tickets, then Tasks, then the row today (3), and Work, then the row here (2). What got longer: **Chores is
two clicks from another section, and was one.** So is a list of tasks or epics alone.

## Renames and redirects

| Old | New | What keeps it working |
|---|---|---|
| `/tickets`, `/tasks`, `/epics` | `/work?kind=ticket`, `task`, `epic` | three redirect routes that keep `show`, `q`, `repo`, `view` and the hash |
| `/tickets/KEY`, `/tasks/N`, `/epics/N`, `/chores…`, their plans and runs, `/pull-requests…`, `/workspace…`, `/reports…`, `/memory` | unchanged | nothing to do; the 12 older redirects and every notification still land in one hop |
| the labels Workspace; Reports › Checklist, Reviews, Skills; the Work panel on a ticket's page | Loop; Checklist answers, Reviewers, Skills used; Branches and PRs | labels only, so no two rows share a name and Work means one thing |
| CLI commands, config keys, tables, events, references | unchanged | the UI prints `task`, `epic` and `chore` too, so the two agree |

The guide links `/tickets`, `/tasks` and `/epics` as sections, and `guideTarget` leaves any other path as plain text, so
those links move in the PR that retires the lists. The trail over `/tasks/5` then reads Work, against `ui/DESIGN.md`.

## The case against

1. **It repeats the cut that failed.** On 24 October rows were folded to shorten the nav, and they were back in six
   days. F folds Chores and takes Tasks and Epics out, for no step saved. Unlike then, Work opens its row in the rail
   and lists the rest on its first screen; but from Attention, where the operator sits, the word "chores" is gone.
2. **The confusion moves into the list.** ABC-103, "Move billing to the v2 API", and epic:1, "Move billing to the v2 API
   everywhere it is called", are four rows apart, and only a word in a column says that one is a ticket and one a plan
   for four. The form still asks which of three you mean, which is the question the operator found confusing.
3. **"Work" says little, and most of the sidebar is untouched.** It stands above a block called Working and means part
   of the same thing. Loop still opens five rows and Reports ten. If "etc." in the operator's words meant those, F has
   answered the smaller half, and it took the one page nobody complained about, Tickets, to do it.

## The first step

**One PR, `feat(ui): one Work row over tickets, tasks, epics and chores`.** The nav lists six sections. Work opens
`/tickets`, and while any of the four is shown, Tickets, Tasks, Epics and Chores open under it by the mechanism that
opens Runs under Workspace. Work wears Tickets' color. The strip of icons in a narrow window keeps today's nine, since
it opens no pages under a section and would strand three lists. No page, route or trail changes.

| File | Change |
|---|---|
| `ui/src/components/shell/nav.tsx` | `ITEMS` gains Work with four pages; an item may cover several sections, which the active row and the highlight read; the strip keeps the nine |
| `nav.test.tsx` beside it, `ui/e2e/rail.spec.ts`, `navigation.spec.ts` | six sections in order, Work's four pages, and which is current on a ticket's and a chore's page |
| `ui/DESIGN.md`, `ui/src/guide/overview.md` | the nav's sentences, "What gets a nav row", and the guide's list of pages |
| `ui/e2e/*-snapshots/` | most baselines, since the rail is on every page: many files, no decisions |

**It helps at once**: the four names are out of the sidebar unless you are in one of them. **It costs three steps**
until the next two PRs: J6, J7 and J9 each need Work first, so 26 against 23. **It is undone** by reverting one commit:
no address moved and nothing was stored, so no link outlives it.

**After a week the operator answers three questions**, since canopy counts no visits:

1. Did you once look for chores, tasks or epics and not find them? One yes is enough to revert, as #445 was for Spend.
2. Is the sidebar still confusing, and which rows? If Loop's or Reports', the optional step matters more than the list.
3. Did you open one of the four and find the thing was in another? If so, build the one list. If never, stop.

## The path

| # | PR | Redirects or renames | A place to stay? |
|---|---|---|---|
| 1 | The first step | none | **Yes**, if a shorter sidebar was all that was wanted |
| 2 | `/work`: the merged list, with kind, walls, filters and `active_at`. Work opens it; the four rows stay under it. J7 and J9 are 2 again | none | no: tickets are listed twice |
| 3 | One form on `/work`, the three behind a choice. J6 is 3 again | none | no, for the same reason |
| 4 | The three lists retire, with their rows, their colors in the aurora, and the board moved to Work | three redirects; the guide's links; a ticket's Work panel becomes Branches and PRs | **Yes: this is F** |
| 5, 6 | Workspace reads Loop; then the three reports with a twin's name | labels, in the UI and the guide together | yes; each can go first or alone |
| 7 | An epic's tickets under it in Work, set in as Attention sets a ticket's second item; needs `epic` on a ticket's summary | none | yes; wait until an epic has run for real (M76) |
| 8 | Explorations as a kind | their list redirects | when that session's pages exist, any time after 4 |
| 9 | Optional, on the operator's word: Reports' ten rows become one strip of tabs on every report | none | try it a week before Loop follows, since it reverses part of #1746 |

Each step is one PR and leaves the app whole. After step 4, going back means a PR rather than a revert, since links to
`/work` will exist.

## What it borrows and what it refuses

| Model | Borrowed | Refused, and why |
|---|---|---|
| A | one list for tickets and tasks; the walls as words; a new noun costs a kind; CLI and tables untouched | Work as the home page and the inbox: it took away the list beside the detail and split one inbox in three. One page template and `/work/REF`: 29 redirects for no step |
| B | the last thing said on a Work row; one place to hand work over | homes that move with state: nothing has a fixed place, and "zero" was untrue. Reviews and Drafts folded into search |
| C | Loop as the one page for what the machine did; facts in the same columns on every row | the stream as the front door: eight of 16 open tickets have been silent for a week and make no event. Saved views, which regrow by a click |
| D | nothing that waits on you may live only behind search; no address moves without need | hiding the nouns: the next one ships unseen. Pins and recents, which shift rows under the hand |
| E | an epic's tickets listed under it; an address never names a place | the tree, longer than today's sidebar; the word "goal", which an epic already has |

**Good whichever model wins, and in none of F's steps**, so F is judged on the sidebar alone: search and the palette
over every page and kind (D), the best guard against the first weakness above; a link from a failed item to its run,
which makes J3 one step (B); open work nobody is moving, such as ABC-150 since May (B); what looks next, for chores and
reviews together (C); a page for each repository (E).
