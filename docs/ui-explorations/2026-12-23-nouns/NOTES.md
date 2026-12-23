# Working notes: nouns and navigation study, 2026-12-23

State of the study, kept here so no one context has to hold it. A fresh agent reads this file first. It is rewritten
as work lands, and the last commit of the study turns it into the list of follow-ups.

## The ask

The operator, 2026-12-22: "I also wonder if in canopy we need to squash some nouns together or rethink presentation.
It gets confusing to have chores, tasks, epics, tickets, etc. all in the sidebar. This is probably more of a
research/exploration task than anything else."

Research and design only: nothing here changes the product. One open PR, docs only, under
`docs/ui-explorations/2026-12-23-nouns/`. The operator is asleep: take the sensible default and record it in the PR.

Later, from the operator: commit the inventory and research first, then give each model and prototype to its own fresh
subagent with a short brief, keep state in this file, and when done list follow-ups instead of continuing.

**Stop time, from the operator, replacing the earlier word:** after 06:45 UTC on 2026-12-23 no new work or agents; push
what there is, leave the PR in a clear state, and finish with a short summary by 07:15 UTC. Check `date -u` between
steps. Most valuable piece first.

## Rules every agent here follows

- Write only under `docs/ui-explorations/2026-12-23-nouns/`. Never touch `ui/`, `src/`, or another session's PR.
- Do not run `make`, the test suite, `npm`, or `uv sync`. Chromium and Playwright are installed for checking pages.
- Do not commit or push: the lead session does. Do not start a server on a port another agent may use; open pages by
  `file://` path.
- Markdown wraps at 120 columns (tables, links and code exempt). HTML, CSS and JS here are not wrapped.
- The demo data is the mock journal, `demo-data.js`. Nothing invented goes in it; a row a model must invent (an
  exploration, say) is flagged as invented where it is shown.

## Deliverables and where each stands

| File | What | State |
|---|---|---|
| `INVENTORY.md` | every noun the operator meets | done: 141 nouns |
| `PRIOR_ART.md` | how other tools collapsed or split nouns, with links | done: 11 pages opened, the rest marked (from search) |
| `demo-data.js` | the mock journal's API at 6a195ec, trimmed | done |
| `kit.css`, `kit.js`, `KIT.md`, `verify.mjs` | what every prototype shares | done |
| `0-today.html` | the baseline: today's sidebar on the kit | done: 23 steps, 37 concepts, 11 entries showing, 28 in all |
| `a-…html` to `f-…html`, `screenshots/` | one clickable prototype per model | done; F and A had a second round |
| `models/*.md` | each model: definition, where every noun goes, the case against, its critic, what changed | done |
| `JOURNEYS.md`, `journeys/` | twelve journeys walked through each model, steps and concepts counted | done |
| `index.html` | the short comparison page | done |
| `README.md` | outcome: recommendation, first step, migration, open questions, follow-ups | done |

Scratch (not in the repo): `/tmp/claude-0/s/339830345904/scratchpad/` holds `dump/` (the mock API's JSON),
`build_data.py` (writes `demo-data.js`), and `research/` (each reader's and researcher's full notes).

## The models (five, and today's as the baseline)

- **0 · Today.** The sidebar as built: Attention, Tickets, Tasks, Epics, Pull requests (Reviews, Drafts), Workspace
  (Runs, Ticks, Worktrees, Checklists, Sessions), Chores, Reports (ten pages), Memory, Settings.
- **A · One work item.** Tickets, tasks, epics, chores and PRs to review become one noun with facets (kind, source,
  schedule, parent). One list, filters, one detail page.
- **B · By intent.** The sidebar is what the operator wants to do: Needs me, In motion, Scheduled, Done, Learn. The
  nouns survive as chips on rows.
- **C · One timeline.** Everything is an event in one stream; the sidebar is saved views over it.
- **D · Nouns behind search.** The nouns stay as they are; the sidebar holds an inbox, pins and recents, and
  everything else is reached by the palette.
- **E · Outline by subject.** The sidebar is a tree of areas (repositories) and goals (epics) with work under them,
  after Things; routines (chores) and one-offs are areas of their own.

The other session's new noun, **long-term explorations**, is placed in every model
(`research/explorations-session.md` holds what is known of its design).

## Journeys (the same twelve walked through every model)

Daily: J1 answer the worker's question on ABC-102. J2 approve the plan waiting on ABC-105. J3 find why ABC-100's
fix-ci run failed and read what it said. J4 send the three drafted replies on web PR 88. J5 read canopy's review of
api PR 14 and publish it. J6 hand canopy a one-off job in your own words. J7 find what the one-off about the Android
build found. J8 see what the dependency chore found and file it as a ticket. J9 see where the billing v2 epic stands.
J10 see what is running now and what today cost.

Weekly: J11 promote a lesson a worker proposed. J12 find why canopy did not start ABC-107 (what the overseer decided).

Counting: a step is one click, one key chord, or one typed query. A concept is a noun the operator must already know
to choose that path.

Rulings, so every model is counted with one ruler (the critics caught four designs that were not):

- The page or list a path goes through is a concept whatever its name: "Needs you" and "Attention" each count one.
- An item chosen in a list of what needs you is charged for its kind (ticket, chore, pull request), in every model
  alike: the row is the same row. A's first count left that out, and its lead of six concepts was only that.
- The kind chosen in a form is a concept.
- J2 does not add a step for reading the plan, in any model.
- J7 may not use task:5's row on Attention: it is there only because canopy failed to record a ticket. The ordinary
  one-off that ends well raises nothing.
- J10 is 0 steps where a running list and today's spend are both on screen, even if the list ends in `+N more`.
- A path never relies on which item a page happens to open with: J3 is two steps in a list beside its detail.
- Steps do not show a page change. Today's Attention settles most asks beside the list (`ui/src/routes/attention.tsx`),
  so a model says separately whether an ask leaves the list.

## What each model's agents deliver

Three fresh agents per model, one after another, each briefed in a paragraph: a designer writes the paper (file 2), a
critic attacks it, and a builder makes the prototype (file 1) and changes the paper where the critic was right. Files:
`a-one-work`, `b-by-intent`, `c-timeline`, `d-behind-search`, `e-by-subject`.

1. `<letter>-<name>.html`: the clickable prototype on the kit, copied from `0-today.html` and reshaped. Its
   `paths` hold the shortest honest path for each of the twelve journeys, and `node verify.mjs <file> --shots`
   passes.
2. `models/<letter>-<name>.md`, at most 220 lines, with these sections in this order:
   - **The idea**, in three sentences, and the tool it borrows from, with a link from `PRIOR_ART.md`.
   - **The sidebar**, entry by entry, each with the question it answers.
   - **Where every noun goes**: a table of every noun in `INVENTORY.md`: kept as a page, folded into which noun,
     shown as a facet or a chip, moved behind search, or gone from the UI. No noun may be missing.
   - **What changes in truth**: which merges are only presentation, and which would need the journal, the CLI,
     the config or the prompts to change. Name the tables, commands and keys.
   - **Long-term explorations**: where the other session's new noun lives, and what a second new noun would cost.
   - **Journeys**: all twelve, step by step, with steps and concepts counted by hand and the ones that got longer than
     today's called out. The builder replaces the counts with what `verify.mjs` printed.
   - **Renames and redirects**: every old URL, CLI command and config key the model renames, and what keeps the old
     one working.
   - **The case against**, written honestly by the model's own author: the three ways this fails the operator.

The critic appends **The critic**. The builder appends **Changed after the critic**: what it changed and what it
did not accept, with why. The lead weighs all three.

## Evidence every model must face

From the inventory and the history; `INVENTORY.md` has the detail.

- The sidebar holds 26 rows: 9 sections and 17 pages under them, Reports 10 of those. It has been squashed once
  already (11 sections to 8 on 2026-10-24) and grew back.
- **Hiding has failed here before.** Spend, Memory, Ticks, Worktrees and Reviews each lost a nav entry or never had
  one, and each got one back because the page could not be found.
- The CLI and the journal already have one noun: a reference (`KEY`, `task:N`, `epic:N`, `chore:NAME`, `run:ID`,
  `review:ID`) under shared verbs (D075). Only the sidebar splits the work by kind.
- Attention is a view, not a table (D020), and already merges kinds: one `plan_review` covers three sorts of plan.
- Real walls: tracker text is a stranger's data and a task's text is the operator's own instruction, though a task's
  worker still reads tickets, comments and CI output once it runs (`.agents/prompts/task.md`); a chore reads
  strangers' text and so may never write; a chore is private config, not a row; a loop PR may be pushed to and anyone
  else's may not; a worker's memory crosses tickets only when the operator promotes it.
- Epics had run no real work as of 2026-12-18, yet hold the fourth place in the sidebar.
- Mailroom (2026-10-19) was marked keep and its shell was never built.
- Old URLs already redirect (12 small routes), and notifications still link to the old paths. The CLI has no aliases,
  and `tests/canopy/cli/test_cli.py` forbids one command under two names.
- `ui/DESIGN.md` says a list is named for its noun, "never for how it is cut". Models B and C break that rule and must
  say so.
- No visit counts exist: every frequency is an estimate.

## Decisions taken without the operator (each goes in the PR)

- Prototypes share one kit and one look (today's dark tokens), so only the nouns and the navigation differ.
- A baseline prototype of today's sidebar is built on the same kit, so the counts compare like with like.
- Screenshots are JPEG at 1720px wide, 2x, kept few: the repository keeps no LFS rule for this directory.

## Log

- 03:50 UTC start. Scouted the earlier studies, the nav, the mock API. Dumped the mock journal.
- 03:54 Workflow `wf_3138a735-19b`: seven inventory readers, a nav map, a history, the explorations session, nine
  prior-art researchers.
- 04:14 The workflow finished: 19 of 19 agents. Three agents running: the kit, `INVENTORY.md`, `PRIOR_ART.md`.
- Next: check and commit the two documents, open the draft PR, then one fresh agent per model once the kit passes.
- 04:18 `INVENTORY.md` and `PRIOR_ART.md` committed; draft PR eddieland/canopy#2817 open, CI green on the first push.
- 04:20 Workflow for the five paper designs and their critics started (`models/*.md`).
- 04:26 Kit and baseline done and re-verified. **Today already wins on steps** (23 over twelve journeys): the attention
  list with its actions inline does that. A model has to win on concepts and on the size of the sidebar.
- Kit limits to say in the README: ABC-105's attention row and ABC-107's hold are derived, not the mock's own; seven of
  ten reports are stubs; explorations are invented.
- Next: when the paper workflow ends, one builder per model (briefs in "What each model's agents deliver").
- 04:33 Five designs and five critics done. **Every critic said borrow in parts, not as the sidebar.** Parts that
  survived: A's one page and one list for tickets and tasks, the walls as words on every row, and a new noun that costs
  a kind and no row; B's verbs on rows, answer sentences, and *Standing still* (open work nobody is moving); C's news
  with quiet folds, *Coming up*, and one Loop page; D's one search over every noun and page, and "nothing that waits on
  you may live only behind search"; E's repository page, and an epic's work listed under it.
- So a sixth model, **F**, is made from those parts, criticised and built like the rest. It is the likely
  recommendation.
- Next: two kit additions (a list beside its detail, asks as links inside a row), then five builders, then F.
- 04:36 Kit additions in (`K.ui.split`, asks inside a row); baseline unchanged at 23 and 37. Five builders started.
- 04:41 F's paper is in (`models/f-small-sidebar.md`): six rows, chores opening under Work, no tabs, because tabs in
  place of rows were tried on 24 October and undone on 30 October (#1746). It saves no steps and says so. Its two
  critics (operator, maintainer), then its builder and checker, run as one workflow.
- After both workflows: read every "Changed after the critic", then write `JOURNEYS.md`, `index.html`, `README.md`.
- Product findings for the follow-up list, not fixed here: a public ticket's question never reaches Attention though
  `PRODUCT.md` and `REQUIREMENTS.md` say so; epic runs take a worker's place but show in neither Runs nor Working, and
  `core/spend.py` may not count them; a task in a repository with no clone waits without saying why.
- 04:43 Stop time is back (above). Order of value: F and its README recommendation, the comparison page, then polish.
- 05:03 All six prototypes built and checked, 20 to 23 steps, 36 or 37 concepts: **the counts do not separate the
  models.** Three judges now use and rank them; the two best get a second round.
- `JOURNEYS.md` is written by a script from `journeys/*.json`.
- 05:08 Three judges used all seven. Rankings, best first: **F, A, today, C, D, E, B** (a busy day); **A, B, F, E, C, D,
  today** (a newcomer, or back after ten days); **F, D, A, today, C, B, E** (a year on). So F and A get the second
  round: deepened, attacked by a critic who has not seen them, settled. All three would change today's sidebar, two of
  them to F; the third would build one list, and calls F's sidebar the safe first step.
- 05:32 Second round done for F and A. Its critics found that four of the "eight stalled tickets" wait on the operator
  (a feedback plan; the mock's Attention lacks the item), that `review_pending` is canopy's own move, and that the
  tickets list holds the latest 200, so the longest still fall off first. All fixed in F and A. Last: a fact check of
  the README, and two fresh judges on F, A and today.
- 05:36 The fact check corrected eleven statements in the README. **Both final judges put the reworked A before F, and
  today last.** The recommendation keeps F first because it costs less to be wrong, and says so; A is where it may lead.
- 05:40 Last fixes in A and F, all seven prototypes verified again, PR ready. The study ends here; the follow-ups are in `README.md`.
