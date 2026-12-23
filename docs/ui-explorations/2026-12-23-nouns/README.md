# Fewer nouns, a smaller sidebar: a study, 2026-12-23

The operator, 2026-12-22: "I also wonder if in canopy we need to squash some nouns together or rethink presentation. It
gets confusing to have chores, tasks, epics, tickets, etc. all in the sidebar. This is probably more of a
research/exploration task than anything else."

This is a record of ideas, not normative, and it changes nothing in the product. `ui/DESIGN.md` still governs the UI.
Open `index.html` in a browser from a checkout: it shows today's sidebar and six others side by side, each a working
prototype on the same demo data. Fonts come from Google Fonts, which the real UI may not use.

## The recommendation

**Squash the sidebar, not the nouns: build model F, a small sidebar, and decide after a month whether to go on to A.**
F goes from nine sections to six: Attention, Work, Pull requests, Workspace, Reports, Memory. Tickets, tasks and epics
become one list called Work, with the kind on every row. Chores keep a page of their own under it. Everything else keeps
its place and its address.

- **The nouns are really different, so they stay in the journal and the CLI.** A ticket's words are the tracker's and a
  task's are yours. A worker on either may push; a chore never pushes, and never ends. The CLI already has one name for
  all of them, a reference (`KEY`, `task:4`, `epic:2`), and `show`, `reply` and `stop` take any of the three.
- **The question behind all of them is the same**: where is the thing I handed over, and what came of it? Today you must
  remember its kind before you can look.
- **It does not save clicks.** Every model takes 20 to 23 steps over twelve journeys. Today and F both take 23. F's
  first step takes 24, and so does F a week on, when a finished one-off has sunk in the list. The gain is fewer names to
  choose between. If that is not worth a change to you, today's sidebar is a sound answer, and step 0 below is still
  worth having.
- **It adds one thing you do not have: work that went quiet.** Work starts with what failed and nobody opened, then what
  waits on you, then what has stood still for a week.
- **Nothing is hidden to get there.** Five pages without a row here later got one: Spend, Memory, Ticks, Worktrees and
  Reviews. So the old rows stay, folded under Work, until you no longer use them.

**A is the rival, and it may be the better end.** It makes one page of Attention and Work, with four sections in all.
Five agents judged the prototypes without reading the papers. The first three used all seven: F came first, third and
first, A second, first and third, and today third, last and fourth. Then F and A were reworked, and two new judges
compared them with today: both put A first, F second and today last.

F still goes first, because it costs less to be wrong. Its first step is one pull request and one revert. A moves the
home page and every address, needs new queries on the server, and past its third step cannot simply be reverted, since
Slack messages will link to its pages. F's list is a good part of what A needs. So live with F, and ask: how often do
you go from Attention to Work, or back, for the same thing? If daily, go on to A. If seldom, stay.

## The first step

Two small PRs, each undone by one revert:

0. **⌘K finds tasks, epics, chores, pull requests and pages.** It lists tickets alone today, and the search leaves out
   epics and reviews. It moves no row and does not answer the question, but it is the guard against "I could not find
   it". Worth having whatever you decide.
1. **One Work row, over one list.** `/work` lists tickets, tasks and epics together, with a count for each kind: first
   what failed unseen, then what waits on you. Tickets, Tasks, Epics and Chores open under it with today's pages. No
   address moves.

After a week, one question decides: when you wanted something of yours, did you use Work, or one of the four under it?
If the four, stop or revert.

## The path, and what keeps old links working

`models/f-small-sidebar.md` has each step's files, what it redirects, and where it is good to stop.

| # | PR | Old links and commands |
|---|---|---|
| 0 | ⌘K finds tasks, epics, chores, pull requests and pages | nothing moves |
| 1 | The Work row and its list, with a rule in `ui/DESIGN.md` for what gets a nav row | nothing moves |
| 2 | One form on Work for a task, a ticket or an epic | nothing moves |
| 3 | Rows say more: repository, PRs, the last thing said, what it may do | nothing moves |
| 4 | The Tickets, Tasks and Epics lists retire | three redirects to `/work?kind=…` that keep every filter; `/tickets/KEY`, `/tasks/N` and `/epics/N` do not change |
| 5 | Explorations as a kind in Work | their list redirects |

No command, config key, table, event or reference is renamed. Notifications link to pages that do not move. Three
reports whose names clash with other pages may be relabelled, at any time. You can stop for good after any of them.

## The seven, side by side

| | Rows showing | Steps | Best at | Why not |
|---|---|---|---|---|
| Today | 11 | 23 | short paths from Attention | one row for each noun; explorations would be the next |
| A · one work item | 6 | 22 | the smallest sidebar, and the judges' last favorite | one crowded page is inbox, backlog and archive; dear to build and to undo |
| B · by intent | 12 | 20 | verbs on rows; finished work with its result; it names stalled work | a thing moves house when its state changes |
| C · one timeline | 12 | 20 | what happened while you were away | stalled work makes no event; trades nouns for a query language |
| D · nouns behind search | 7 | 23 | finding anything by a word | hides the nouns, and answers nothing |
| E · by subject | 22 | 22 | a page for each repository | twice as long, and it grows with your work |
| **F · a small sidebar** | **8** | **23** | three fewer sections, nothing lost, built in small steps | saves no steps; Attention and Work overlap |

Rows showing include Guide and Settings, but in D, which has neither and counts its Working heading. The concepts a path
asks you to know are 36 or 37 in all of them. Every journey is in `JOURNEYS.md`.

**Worth taking whichever sidebar wins**, each a small PR of its own: a group for open work nobody is moving (B);
finished work with its result on the row (B); filters on Attention by what is asked (D); pull requests grouped by whose
move it is (C); a page for each repository (E).

## Long-term explorations

An exploration is a long-running question that another session is designing (milestone M78). It is work you hand over
that ends, so in F it is a kind in Work, marked `reads`. No new sidebar row. What it has to say comes through Attention.
Each model's paper says where it would live there.

**This needs settling now.** Pull request 2815 suggests a page under Tasks and leaves the place open. The nav has two
levels, so nothing could open under Tasks once Tasks is itself under Work. Until step 1 ships, make its list a tab on
the Tasks page.

## Questions for you

1. **F or A, or neither?** Open `f-small-sidebar.html`, with its `First step` switch, and `a-one-work.html` beside
   `0-today.html`. If A is plainly what you want, say so: F's steps 0 to 3 still come first.
2. **May Epics lose its section?** You settled on one in issue 2125. Milestone M76 will keep epics only if you start a
   second one unprompted, and that trial has not begun. F keeps the row under Work until it has ended.
3. **What was "etc."?** If it was Reports' ten rows, one strip of tabs across the reports is as good a first step, and
   touches none of this.
4. **Is Workspace a good name?** It also means your directory of repositories. F leaves it, since you asked for it.
5. **Should anything be louder?** Two things no page says today: a one-off that failed raises nothing on Attention, and
   nothing lists open work that has stopped moving. The demo has one of the first and four of the second. F gives both
   a group at the top of Work and a number in the sidebar; either could ship without F.

## What was decided without you

- The recommendation, and that a sixth model be made from what survived the first five.
- The ruler: a step is a click, a key chord or a typed query; a concept is a noun you must know. It is in `NOTES.md`.
- How often each journey happens is not weighed, since canopy counts no visits.
- The prototypes share one kit, and open from a file with nothing to build or install.

## Limits

- The demo is one day of a mock journal, at 6a195ec. The judges were agents, not you, and there were few of them.
- Explorations are drawn from the other session's design and marked `invented`. Rows marked `derived` are asks the mock
  journal does not raise itself. Most reports are stubs.
- Few pages of other tools could be opened from here. In `PRIOR_ART.md`, a link marked `(from search)` was not opened,
  so check it before you lean on it.

## Follow-ups, each for a session of its own

1. If you say yes: steps 0 and 1 of `models/f-small-sidebar.md`.
2. Agree the explorations page's place with that session.
3. Found on the way, not fixed here, and worth an issue each once checked on a running loop:
   - a question from a public ticket's worker is not on Attention, though `docs/REQUIREMENTS.md` R5 lists `needs_human`;
   - an epic's run takes a worker's place, but is in neither Runs nor the sidebar's Working list;
   - a task in a repository with no clone waits, and only Attention's item about the repository hints why;
   - a task that failed raises nothing on Attention;
   - the mock journal has four feedback plans waiting on the operator (ABC-133 to ABC-136), and no Attention item for
     them;
   - the guide's glossary has no entry for a task, and calls a chore "a scheduled task".

## The files

| File | What |
|---|---|
| `index.html` | the comparison, with screenshots |
| `0-today.html`, `a-` to `f-*.html` | the prototypes |
| `models/` | each model's paper: the sidebar, a place for all 141 nouns, renames, its critic, what changed |
| `INVENTORY.md` | every noun: what it is, how it truly differs, where it shows, what a rename must not break |
| `PRIOR_ART.md` | how some twenty tools squashed or split their nouns |
| `JOURNEYS.md`, `journeys/` | the twelve journeys, counted |
| `KIT.md`, `kit.js`, `kit.css`, `demo-data.js`, `verify.mjs` | the code the prototypes share. `node verify.mjs FILE` clicks through the journeys; it needs Playwright |
| `NOTES.md` | how the study was run, its rules and its log |
