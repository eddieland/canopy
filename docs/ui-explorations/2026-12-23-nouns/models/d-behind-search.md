# Model D: nouns behind search

## The idea

No noun is merged, renamed or moved. The sidebar stops being a list of nouns and holds four things: Attention, what is
working, what you pinned, and what you had open last. Every other page is reached from one search field that knows
every page, every thing and every word for them.

It borrows pins first, the full list elsewhere, from [Amp](https://ampcode.com/docs/threads) (from search), and recent
pages with a quick search from [Datadog](https://www.datadoghq.com/blog/datadog-quick-nav-menu/) (from search).

## The sidebar

Top to bottom, 15rem wide, the same on every page.

| # | Label | Opens | Holds | The question it answers |
|---|---|---|---|---|
| 1 | `Search, or just type` (a real field) | results under it; empty, the directory | `⌘K`, `/` or any letter reaches it | "Where is that thing?" |
| 2 | **Attention** | `/attention`, the home page | a count in three colors | "What needs me?" |
| 3 | **Working** (a heading, and a link) | `/workspace/runs?state=running` | a row per run, oldest first, up to six, then `+N more` | "What is running, and what has it cost?" |
| 4 | **Pinned** (a heading) | each pin's own page | seeded with **Tickets** and **Pull requests**; you add, drop and order the rest | "Where do I always go?" |
| 5 | **Recent** (a heading) | each one's own page | the last five things or pages opened in this browser | "Where was I, and where am I?" |

There is no foot: the version, Guide and Settings move to the right end of the header, which otherwise stays as it is.
With 28px rows a full sidebar (six runs, seven pins, five recents) is about 650px, inside the rail's 800px window.

- **Working** in the demo is `chore:build-health`, `epic:3`, `ABC-101`, `task:6`, `ABC-104`. Today's rail shows three
  rows and never shows an epic's run. Its heading carries the cost: `Working 5 · $20.56 in 24h`, the figure linking to
  `/reports/spend`. Runs that ended to ask you something are on Attention, not here.
- **Pinned** takes any page, thing or saved filter: `Chores`, `epic:1`, `Tickets, web only`. A pin icon shows on hover
  on every row and beside every page's title. canopy never adds, drops or reorders a pin after the two seeds.
- **Recent** always contains the page you are on, highlighted, unless it is already lit above. A page already listed
  keeps its place, so rows do not move under your hand.

**The counts** are three, and none sits on a page you must search for.

| Where | In the demo | Means |
|---|---|---|
| Attention | 1 red, 9 amber, 6 muted | broken; waiting on you; everything else, a chore's finding included |
| Working | 5 | runs of any kind working now |
| A pinned thing | a dot | that thing is on Attention; a pinned list page shows no number |

The 16 rows are the journal's 13, plus ABC-105's plan (the ticket says it waits, the mock's list lacks it), plus two
rows this model adds from today's other badges: "2 proposals wait" (Memory's badge) and "1 review not opened",
`review:2` (Pull requests' badge). The Drafts badge is on Attention already, as `drafts_waiting`.

### Search

One field replaces the search box and the jump palette. With no field focused, typing any letter starts a search, so
`R` and `T`, which open dialogs today, become `Shift+R` and `Shift+T`. Settings can turn letter typing off.

**Empty, it is the directory**: today's 26 sidebar rows, and Settings' own pages, System and the Guide, in four columns
(Work, The loop, Reports, Setup), each with its one-line hint. One click on the field shows them all.
**With words**, it gives one row per subject, at most twelve, in this order:

1. an exact reference (`run:40`), then a page or command by name or by another word for it (`cost` finds Spend);
2. pinned and recent matches, then matches on Attention, then titles, newest first;
3. a parent goes ahead of its members, which are indented under it: `billing v2` gives `epic:1`, then `ABC-103`;
4. text said inside things, under a heading of its own, `Said`;
5. last, always: `Hand this to canopy as a task`, which opens the form filled in. It never submits.

A result row is: state dot, kind in full (`ticket`, `report`, `command`), reference, title, where it stands, age. The
selected row adds a line with the facts the inventory says must be seen: `others' words · may push · ends · private`.
Pages say their section, `Reviews · Reports` against `Reviews · Pull requests`. A command never shares a group with
titles, since a stranger can write a ticket's title and could call it "Pause the loop".

### Hiding failed here before: what is different

| Why they were lost | What differs in this model | Does it hold? |
|---|---|---|
| Search could not find a page. Today's palette jumps to tickets only, and the search page lists journal rows | Pages are results, under every word for them. A test types every inventory name that has a place and all 56 glossary terms, and fails if the first result is not that place | Yes, by a test |
| Nothing said the page existed (#1746) | The empty field lists every page, one click away on every page | Partly. It is still a list you must open |
| Nothing said where you were (#1746) | The page you are on is a lit row in the sidebar, and pages keep their trail | Yes |
| A waiting thing sat behind the hidden page (reviews, proposals) | The rule: nothing that waits on you may live only behind search. Each lost badge is a row on Attention | Yes, if Attention is right |
| Getting a row back took an issue, a PR and days (#445, #645, #1791) | It takes one click on a pin | Yes. This is the largest difference |
| canopy chose what to hide | canopy still chooses the start; you choose from then on | Half |

**Conceded.** A page you have forgotten, or never knew, is as lost as Spend was. A header readout did not save Memory,
so the header is no answer either. GitHub nearly removed its palette for low use.

**So it ships with a way out and a stop rule.** `Pin today's nine sections` is a command and a Settings button. For two
weeks the browser counts, for itself only, searches that found nothing and pages opened from the directory. If the
operator once more reports a page they could not find, or pins six or more list pages, the model has failed.

## Where every noun goes

Every page keeps its address. "Behind search" means a result, a line in the directory, and pinnable.

| Nouns, by inventory number | Fate | Where, exactly |
|---|---|---|
| 2 ticket; 50, 51 pull request | page, seeded pin | `/tickets`, `/pull-requests` |
| 73 attention item | page, sidebar row | `/attention` |
| 26 run; 91 working list | sidebar block; page behind search | Working; `/workspace/runs` |
| 7 task; 8 epic; 110 chore; 95 memory | page behind search | `/tasks`, `/epics`, `/chores`, `/memory` |
| 52 review; 60 draft reply | page behind search; waiting ones on Attention | `/pull-requests/reviews`, `/pull-requests/drafts` |
| 25 exploration, 56 review queue (planned) | page behind search | `/explorations`; the reviews page |
| 36 session; 40 tick; 46 worktree; 100 checklist | page behind search | `/workspace/…`; the latest tick also in the header |
| 47 connector; 48 host | page behind search | `/reports/connectors`; `/system`, also from the header |
| 119, 120 reports; 121 spend; 123 router; 124 to 129 the other reports; 72 reviewer's scores | page behind search | `/reports` and its pages; 72 on `/reports/reviews`; spend also in Working's heading |
| 131 workspace | page behind search | `/workspace` |
| 132 settings; 133 loop settings; 102 instructions; 106 skill; 107 tool; 141 guide | page behind search | `/settings…`, `/reports/skills`, `/reports/tools`, `/guide`; settings and guide also in the header |
| 1 reference | what you type; an exact one is the first result | every row prints it |
| 136 search; 137 jump palette | folded into one field | the sidebar's first row, `/search` |
| 3 private; 6 phase; 24 repository; 32 run kind; 33 run state; 38 role; 54 verdict | chip or filter, unchanged | on rows; a repository's name in search offers each list filtered by it |
| 66 check; 67 gate; 68 flaky check; 70 seen mark; 74 reason; 88 hidden; 89 dismissal | chip or state, unchanged | on the PR, the review, or Attention (`1 hidden`: ABC-103) |
| 12 plan; 13 feedback plan; 14 epic plan | inside its parent; waiting ones on Attention | `/tickets/KEY/plan`, the PR's page, `/epics/N/plan` |
| 4 tracker ticket; 5 unit; 9 to 11 entry, member, tracker epic; 15 to 19 split, follow-up, attachment, artifact, desk; 22 grant; 23 forget | inside its parent, unchanged | the ticket, task or epic; entries and pieces are found by title |
| 20 start and stop | command, and on its page | `Start a ticket`, `Submit a task`, `Submit an epic` |
| 27 to 31 runs of each kind; 34 progress; 35 transcript; 37 what a run changed | inside its parent, unchanged | five run addresses as today; found by `run:40`, `task:4#4` |
| 41 overseer; 42 decision | inside its parent | a tick's page and a ticket's page; a decision's words are under `Said` |
| 43 loop and pause | header, and commands | `Pause the loop`, `Tick now` |
| 53 finding; 58 review's draft; 59 revision; 62 to 64 thread, coworker's review, feedback; 71 close-out | inside its parent, unchanged | the review, the PR, the epic |
| 55 review request | command | `Review a PR`, or paste its URL into the field |
| 65 held finding; 75, 76 questions; 90 needs-human; 97 proposal; 111 chore finding | row on Attention, and inside its parent | 90 is new there: a public ticket's question is missing from Attention today |
| 77 to 81 conversation, reply, agent's message, tracker and artifact comments | inside its parent, unchanged | the subject's page; found under `Said` |
| 92 counts; 93 loop-down band; 86 notice | chrome | the counts above; the bands stay on every page |
| 94 question to canopy (planned) | command | a last row in search, `Ask canopy about this` |
| 96 ticket note; 98 lesson; 99 history; 101 checklist item | inside its parent, unchanged | `/memory`, `/workspace/checklists`; found by their text |
| 112 to 118 note, try, schedule, limit, example, summary, step (planned) | inside its parent, unchanged | a chore's page or its run's |
| 21 queue label; 39 model; 44 capacity; 45 timeout; 49 housekeeping; 61 review replies; 69 trusted people; 103 persona; 122 budget; 134 config; 138 sign-in | settings, behind search | the word opens the band of Settings that holds it |
| 82 to 85 notification, sink, event, Slack reply; 87 done comment; 104 map; 105 prompt override; 108 outline; 109 the canopy skill; 130 CLI-only measurements; 135 doctor; 139 sandbox; 140 telemetry | no page, as today | search answers with the guide's page or the command to run, such as `canopy doctor` |
| 57 shadow review | not in the UI, as today | nowhere |

**List pages** keep their filters, and share one row: dot, reference, title, where it stands, chips, age, pin.

| Page | What stands between the title and the age | A row from the demo |
|---|---|---|
| Attention | reason, severity; list left, the item's words and its action right | `ABC-102` Export reports as CSV · awaiting_reply |
| Tickets | phase, private, epic, PRs, run at work, cost | `ABC-104` untitled · CI red · private · `epic:1` · `run:43` |
| Pull requests | whose (canopy's or an author), phase, review's verdict, draft | `api#14` Retry the upstream on a 503 · carol · 2 drafts wait |
| Reviews | PR, verdict, findings and worst, persona, draft | `review:6` `api#14` · 1 major · skeptic · draft waits |
| Drafts | ticket, PR, count, each reply's first line | `web#88` ABC-099 · 3 wait |
| Tasks | repository, standing, last run's first line, PRs and tickets left | `task:5` Find out why the Android build… · mobile · done |
| Epics | standing, entries with a ticket, members | `epic:1` Move billing to the v2 API… · approved · 2 of 4 · 4 tickets |
| Chores | every, next look, open findings, last summary | `chore:deps` Dependency advisories · every 6h · 1 finding |
| Runs | kind of run, subject, state, summary, cost | `run:40` ABC-100 · fix-ci · failed · $0.18 |
| Ticks | woken by, decisions, idle, cost | `tick:2` · timer · 5 decisions · idle · $0.31 |

Reports, Workspace, Pull requests and Settings show their sub-pages as tabs: moving between two is still one click.

## What changes in truth

**Nothing in the journal, the CLI, the config or the prompts.** All of this is presentation.

- Pins and recents live in this browser's `localStorage`, as `canopy-recent-tickets` does now, widened from tickets to
  any page or thing. D127 says such a thing needs no CLI verb. A second browser starts with the two seeds.
- The other words for each page are one typed table beside `report-pages.ts`, with the hints now in `nav.tsx`.
- `/api/search` reads tickets, tasks, messages, chore runs, decisions and ticks. Titles of epics, PRs, reviews and runs
  can be matched in the browser. Their text (a review's findings) needs new sources there, with no migration.
- Three sorts of Attention row are computed in the page: proposals, unopened reviews, and public tickets in
  `needs_human`. So the page and `canopy status` differ, as they already do for `run_question`. Making them agree is
  Python work, and `memory/attention.py` holds a proposal back until its ticket is done on purpose.
- `ui/DESIGN.md` changes: "the nav lists the sections by how often the operator opens them" goes, and so do the
  sub-pages under a section. Its rule on naming lists holds. A section's color stays on its pin and its results.

## Long-term explorations

An exploration keeps its own page, `/explorations`, its reference `exploration:N`, and no sidebar row. It is met in
four places: `Start an exploration` in search, a round at work under Working, its three reasons (`exploration_changed`,
`_stuck`, `_ended`) on Attention, and a pin if you care about one. The prototype's are invented for this study; one
adds a row to Attention, 17 in all.

A second new noun costs one line in the directory, one entry in the word table, and no sidebar row. That is cheap, and
a danger: nothing pushes back when the next noun is proposed.

## Journeys

Every journey starts on Attention with nothing typed. A step is a click, a chord or one typed query; Enter is a step.
Typing with nothing focused is one step here. No step uses a page you kept yourself, or a recent. Both columns are
`verify.mjs`'s, walked in `0-today.html` and `d-behind-search.html`, with nouns counted by the Rulings in `NOTES.md`.

| J | Path in this model | Steps, today → D | Nouns to know, today → D |
|---|---|---|---|
| J1 | click `ABC-102 awaiting_reply` ("Should the export button be red or blue?"); type `Blue`; Send | 3 → 3 | 3 → 3 |
| J2 | click `ABC-105 plan_review`, Schedule report exports; Approve | 2 → 2 | 3 → 3 |
| J3 | click `ABC-100 worker_failed`; open `run:40`: "the worker exited 1 without a result line" | 2 → 2 | 3 → 3 |
| J4 | click `ABC-099 (web) drafts_waiting`, whose replies show beside it; Send all | 2 → 2 | 4 → 4 |
| J5 | click `api#14 review_waiting`, whose two reviews show beside it; Publish `review:6`, 1 major. Opening its page first adds a step in both | 2 → 2 | 4 → 4 |
| J6 | click `New…`; type the job, with Task already chosen; Submit. Today: Tasks, type, Submit | 3 → 3 | 2 → 2 |
| J7 | type `android`; Enter on `task:5`: "R8 runs twice, once per flavor". Today: Tasks, the row | 2 → 2 | 2 → 1 |
| J8 | click `chore:deps lodash-advisory`, "lodash 4.17.20 has a prototype pollution advisory"; File a ticket | 2 → 2 | 4 → 4 |
| J9 | type `billing v2`; Enter on `epic:1`: approved, 2 of 4 entries have tickets. Today: Epics, the row | 2 → 2 | 2 → 2 |
| J10 | look: Working lists all five runs, and `$20.56 in 24h` | 0 → 0 | 3 → 3 |
| J11 | click Memory, in the sidebar with its `2` while proposals wait; Promote `web-tests` ("Run web's tests with `npm test -- --run`"). Today: the same | 2 → 2 | 3 → 3 |
| J12 | click `ABC-107 epic_changed`: `epic:1`'s plan changed C1 after you approved plan 11, so its run waits | 1 → 1 | 4 → 4 |
| | **Total** | **23 → 23** | **37 → 36** |

- **The tie depends on typing anywhere.** With `⌘K`, or a click on the field first, J7 and J9 each cost one more step
  than today, and the total is **25**. J6 no longer depends on it.
- **Nothing got shorter, and one noun is saved.** J7 needs only the search. J9 still needs the word epic, to tell
  `epic:1` from `ABC-103`, and J6 the word task, to choose it.
- **Seven of the twelve are the same clicks on Attention as today.** They say little about this sidebar.
- J10 is 0 in both, but today's rail shows three rows and `+N more`, one click away, and leaves `epic:3`'s run out.
- **Typing anywhere has a price in J1.** The answer box must be clicked before typing, as today, but here `Blue` typed
  too soon opens a search over the question. In J6 the cursor starts in the box, so the brief cannot go astray.
- **What the twelve do not show:** a glance at an unpinned list page (Chores, Tasks, Epics, Memory, Reports) is one
  click today and two steps here, until you pin it.
- J9 leans on the rule that a parent goes ahead of its members: `ABC-103`, "Move billing to the v2 API", matches too.
  In J12 the harness holds the run; the mock journal has no overseer decision about ABC-107.

## Renames and redirects

| What | Change | What keeps the old one working |
|---|---|---|
| URLs | none renamed; `/search` with no words shows the directory | the 12 existing redirects stay, and notifications still land |
| CLI commands, references, config keys, events, reasons | none | nothing needed |
| "Jump palette" and "Search" | one field, called Search | `⌘K` and `/` both focus it |
| `R` and `T` | `Shift+R`, `Shift+T` | typing `r` or `t` lists `Review a PR` or `Start a ticket` first, for good |
| Sidebar rows removed | six sections, and the 17 pages under sections | `Pin today's nine sections` puts the sections back |

## The case against

1. **It does not answer the question asked.** The operator said chores, tasks, epics and tickets are confusing. Here
   they are still four nouns, with four pages and four sets of verbs. They are out of sight in the sidebar and side by
   side in every result, where `Reviews` and `Checklist` each still appear twice. Someone unsure whether a thing was a
   task or a ticket is helped to find it, and not helped to understand it.
2. **It fails the way hiding failed before, only later.** Search needs a word. The next Trials or Connectors page will
   ship with a line in a directory nobody opens, and the operator will learn of it by accident. If they answer by
   pinning everything, they rebuild today's sidebar by hand, without its structure. The test on words protects pages
   that are looked for, and does nothing for pages that are not.
3. **It bets everything on Attention and the keyboard.** With the other badges gone, a thing Attention misses is missed
   altogether, and it already has 53 reasons, six with no explanation, and 16 rows in the demo. A longer list hides its
   own urgent rows. And with a hand on the mouse, three of the twelve journeys are slower than today.

## The critic

1. **The next noun arrives hidden, the failure this repository already had.** The operator asked for explorations, and
   they ship here as a directory line and a search word. #445 records that week for Spend: "the operator who asked for
   it did not find it there". An exploration that has not changed, stuck or ended raises nothing, so once five other
   things are opened, nothing on screen leads back to it. A pin does not help: you pin what you have found. Fix: a new
   page starts as a pin marked new until the operator drops it. That is a sidebar row, so the claim of none goes.
2. **The pins move under the hand all day.** Working, nought to six rows, sits above Pinned, so a run that starts or
   ends as the pointer nears Tickets shifts it a row, and the click opens something else. Today Working is below the
   nav, and no nav row moves. Recent shifts too: a sixth thing goes in and pushes one out, so "rows do not move" is true
   only of repeats. Fix: the order Attention, Pinned, Working, Recent.
3. **It leaves the complaint where it was, and saves nothing.** Chores, tasks, epics and tickets stay four nouns with
   four pages. The paper concedes it, and its own total is 23 → 23, or 26 with a mouse. Only J6, J7 and J9 touch this
   sidebar, and each costs a mouse one more step. A look at Chores, Epics, Memory and Tasks is four clicks today and
   eight steps here, until pinned.
4. **J6 holds only for one short line.** The form takes 4,000 characters over many lines; search takes 200
   (`SEARCH_MAX`) in a field with no line breaks. `task:1` in the demo is a paragraph and a list. A real brief goes
   `task`, Enter, type, Submit: four steps against three. The last row also offers only a task, so whoever wanted a
   ticket or an epic is steered without being told. Fix: `New…` opens an empty form that names each kind in a line.
5. **Two of the "0 nouns" are 1.** J6's row says `as a task`, and choosing it means knowing a task is not a ticket. J9
   lists `epic:1` "Move billing to the v2 API everywhere…" and `ABC-103` "Move billing to the v2 API": only the word
   epic tells them apart. Nouns go 37 → 33, not 31. I recounted J1, J3, J6, J7, J9, J10, J11 and J12: their steps hold.
6. **Enter does not mean the same thing twice.** Pinned and recent matches come first (rule 2), and parents come before
   members (rule 3). With ABC-103 open an hour ago, the paper does not say which wins `billing v2`, so J9's Enter may
   open the ticket. Commands rank first too: a reply of `pause`, typed after the box lost focus, may pause the loop on
   Enter. Fix: recents only in the empty field, and a command asks before it runs.
7. **"Yes, by a test" cannot pass as written.** It wants one right first result for each noun, but the inventory lists
   review, plan, finding, draft and note as words for several things, and Reviews, Skills and Checklist(s) each name two
   pages. The loser is hidden under a green test. Fix: such a word shows every meaning first, and the test asserts that.
8. **On a day with 40 items, the lost badges are lost again.** Proposals and unopened reviews become muted rows under a
   screen of red and amber; today each has a number on every page. An unopened review also leaves once you look, against
   Attention's own promise that "an item leaves when its cause is gone". And `memory_proposal`, raised once a ticket is
   done, would list a proposal twice. Fix: a page with something waiting shows under Pinned, with its number.
9. **The way out trips the stop rule.** Six pinned list pages mean failure, and `Pin today's nine sections` pins more in
   one click. The height is short too: 650px leaves out `+N more` and the gaps between blocks (24px each today). With
   them it is about 750 of the 752 under the header, before pins eight and nine.
10. **`Pin` is taken.** On a lesson, on Memory and in Attention's `lesson_review`, Pin means "never ask me to review
    this again" (`canopy memory pin`). The wrong one of two pins exempts a rule every worker reads. Fix: call this one
    `Keep here`.
11. **The walls show on one row at a time.** Only the selected result says whose words, may push or private; Working,
    Pinned and Recent never do. ABC-102 (private) and ABC-099 (public) look alike there, though coworkers read the
    second's thread. Fix: put `private` and `others' words` on every result and sidebar row.
12. **Costs left out.** Under `lg` the rail is a strip of icons, and `task:6` has none. Some 40 lines in 7 of the
    guide's 27 pages say "the nav" or "the rail". The browser holds only the running runs and the last 50
    (`RECENT_RUNS`), so older titles are not found. A stopped loop stops `/api/search`, so match page names in the
    browser.

**Other days.** An empty day leaves Attention at 0, no runs and two pins. That is when reports get read, and nothing
points to them: put the directory on the all-clear page. One repository changes nothing. Old links, notifications and
the CLI are safe. **In three months** canopy will not have regrown the sidebar, but the directory and Attention will
have grown: sub-pages went from 0 to 17 in eight weeks, and each new noun's asks must go to Attention.

**What it gets right.** No address, reference or command changes, and it can be undone in a day. Every model wants one
search; this one says best what the empty field shows and how results rank, and that part could ship under today's
sidebar, where ⌘K knows tickets only and `spend` does not open Spend. Epic runs in Working, commands kept apart from
titles a stranger wrote, and "nothing that waits on you may live only behind search" are right whichever sidebar wins.

Verdict: borrowed from in parts, not built as the sidebar: the one search (pages, things of every kind, other words,
commands), recents of every kind in its empty field, epic runs in Working, and the rule that nothing waiting is hidden.

## Changed after the critic

Built in `d-behind-search.html`. Where the sections above differ from this one, this one is what was built.

**Accepted**

- **1.** A page canopy adds holds a row marked `new` until you drop it. Explorations does, so it costs a row after all.
- **2.** What you keep sits above everything that changes. Working went to the foot, not the middle, so its rows move
  nothing. Recent has five fixed slots: a sixth thing takes the slot opened longest ago, and no other row shifts.
- **4.** `New…`, beside the name, opens an empty form of many lines that says each kind in a line. Search's last row
  opens the same form with your words in it, and no longer says "as a task".
- **5.** Counted again by the Rulings: 36 nouns, not 31 or 33.
- **6.** What you kept or opened never changes the order of results; recents show in the empty field and the sidebar
  only. `Pause the loop` asks for a second Enter.
- **7.** A word for several pages shows them all first, under a line saying so. 133 words were tried; none missed.
- **8.** A page with something waiting shows under Kept here, with its number: Memory `2`, Pull requests `1`. They are
  no longer rows on Attention, which holds 15 in the demo, not 17.
- **9.** No rule about six pins: using `Keep today's nine sections` is itself the sign of failure. The middle of the
  sidebar scrolls, and Working stays on screen at 800px.
- **10.** It is called `Keep here`, with a star.
- **11.** Every result for a thing says whose words it holds and whether it is private. Tickets and pull requests in
  the sidebar say `private` or `public`; who wrote the words is left to the results, for want of width.
- Page names match in the browser, and the all-clear page is the directory.

**Not accepted**

- **3.** The four nouns stay four. Merging them is another model's idea, and this one is only worth judging without it.
  The cost stands: a glance at Chores, Tasks or Epics is two steps until you keep the page.
- **12.** True, and not drawn: the narrow strip of icons, the guide's wording, and titles older than the last 50 runs.

**Changed while building**

- `Shift+R` and `Shift+T` are gone, since a capital letter starts a search too. `r` or `t`, then Enter, does the same.
- Attention has a filter by what is asked. Rows there have no star; the one in the header of the thing's page serves.
- Attention names the hidden ticket and when it is back. Keeping or dropping a row leaves a half-written answer alone.
- `Ask canopy about this`, a planned command, is left out. Order is changed with arrows under Edit, not by dragging.
