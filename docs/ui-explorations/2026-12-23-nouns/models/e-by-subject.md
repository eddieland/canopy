# Model E: outline by subject

## The idea

The sidebar is a tree of what the operator's work is about: their goals and their repositories, by name, with every
ticket, one-off and pull request living under exactly one of them. The kinds (ticket, task, epic, exploration) become a
chip on a row, and only two things that are not work keep a block of their own: the chores, which never end, and the
loop. It borrows from Things, where a few fixed lists sit over the user's own areas and the projects in them:
[Things' guide](https://culturedcode.com/things/guide/) (from search). Four rules carry the model:

1. **One home.** A thing in a goal lives in the goal, otherwise in its repository. Nothing is counted twice.
2. **A goal is what ends and gathers**: an epic or an exploration. It is the one new word, and no old one is renamed.
3. **The sidebar holds subjects.** Work shows there only while it runs, in place of the Working block.
4. **An address names the thing, never its place**, so a ticket that moves into a goal keeps its link.

## The sidebar

Exact labels, in order, with the demo's rows. A caption in capitals is a link to that group's own page.

| Row | Demo badge | The question it answers | Opens |
|---|---|---|---|
| Search box, and **New** beside it | | "Where was that?", "Do this for me" | palette; composer |
| **Attention** | 15 | What needs me, and which is worst? | `/attention` |
| **All work** | | Everything, wherever it lives; what got finished | `/work` |
| caption **GOALS** | | What am I trying to get done? | `/goals` |
| Move billing to the v2 API everywhere it is… | 2 | Where does it stand? | `/epics/1` |
| — ABC-104 (running line) | dot | What is working on it now? | `/tickets/ABC-104` |
| Show a customer's order history in the mobile… | 1 | | `/epics/2` |
| Replace the feature flags read from the… | dot | Is its plan written? | `/epics/3` |
| Could checkout move to server components? (invented) | 1 | What does it think now? | `/explorations/1` |
| Why do mobile cold starts vary so much… (invented) | | | `/explorations/2` |
| caption **REPOSITORIES** | | Which code? | `/repos` |
| **api** | 2 | What is going on in api? | `/repos/api` |
| **mobile** | 1 | | `/repos/mobile` |
| — task:6 Add a dark launch screen… (running line) | dot | | `/tasks/6` |
| **web** | 5 | | `/repos/web` |
| — ABC-101 Sign in with SSO (running line) | dot | | `/tickets/ABC-101` |
| **No repository yet** | 2 | What has canopy not placed? | `/unplaced` |
| caption **CHORES** | | Are my watchers healthy? | `/chores` |
| Build health | dot | What did it find, when is it next? | `/chores/build-health` |
| Dependency advisories | 1 | | `/chores/deps` |
| caption **THE LOOP** | | Is canopy itself all right? | `/workspace` |
| **Runs and ticks** | | What ran, what was decided, what holds a worktree? | `/workspace/runs` |
| **Memory** | 2 | What do agents learn and get told? | `/memory` |
| **Reports** | | Is it paying for itself? | `/reports` |
| **Settings** | | How do I change it? | `/settings` |
| foot: `24h $20.56`, `30d $32.13`, Guide, version | | What did today cost? | `/reports/spend`, `/guide` |

That is 17 rows, 3 running lines and 4 captions, against today's 9 sections. Six rows are fixed pages; the rest are the
operator's own names. The header stays. The rail grows from 13rem to 16, since a title needs about 32 characters.

**The badges.** In the tree a number means one thing: open Attention entries whose home is that row, in the color of the
worst. The tree sums to Attention: 2 + 1 + 1 + 2 + 1 + 5 + 2 + 1 = 15 (one is the invented exploration's, and the kit
derives ABC-105's plan). Memory's 2 is the only other count: lessons waiting for a yes. A pulsing dot means running.
Open work is not counted in the sidebar at all.

**Order.** Goals by when they were opened, repositories by name, chores as in the config; never by activity, since a map
should hold still. A group over eight rows shows seven, any with a badge or a dot among them, then `+N more`. A goal
leaves the sidebar when it ends; a repository with nothing open folds into `N quiet`.

### The hard cases

- **Work in two repositories.** A goal in several repositories sits in GOALS; a goal in one nests under it. Every live
  goal in the demo spans several, so none nests; epic:4, web only, would, but it is stopped. A loose ticket in two lives
  in the first it got a worktree in, for good. The other lists it under **Also here**, dim and uncounted, as every
  repository lists what goals hold there, by run or by the epic's plan.
- **Work with no goal** sits directly in its repository. That is normal: 12 of the demo's 16 open tickets have none. No
  "other" goal is made up, and nothing asks for one.
- **Forty tickets in one repository** are still one sidebar row. The page groups them by whose move it is, folds a group
  past ten, and has a filter box and a board view. The tree does not help inside that page.
- **One repository.** REPOSITORIES and No repository yet would say nothing, so they go; All work is that repository.
- **No repository yet** exists because a ticket has none until a run takes a worktree. It shows only when it holds
  something, in the demo ABC-102, ABC-105 and ABC-150, and empties as runs start.

### Routes the builder makes

| Page | Address | Its lists, in order |
|---|---|---|
| All work | `/work?kind=&repo=&show=&q=&view=` | open work grouped by home in the sidebar's order; `show=finished`, newest first; `view=board` |
| Goals | `/goals` | Open (5), Finished (epic:4 stopped; exploration 3, invented) |
| A goal | `/epics/N`, `/explorations/N` | an epic: what needs you, its entries with their tickets, members under no entry, held work, plan, conversation |
| Repositories | `/repos` | a row each: open work, needs you, worktrees held, checklist items, lessons |
| A repository | `/repos/web`; No repository yet is `/unplaced` | composer; **Work**: Needs you, Running, Waiting on others, Queued; **Also here**; **Finished** (folded) |
| its Rules tab | `/repos/web?tab=rules` | its checklist (4 items), its lessons and proposals, its worktree pool, its CI |
| Runs and ticks | `/workspace/runs`, tabs to `/ticks`, `/worktrees`, `/sessions` | as today |

The composer heads every repository's page, its repository chosen, and New, `t` and `r` open it anywhere. Words make a
task, or an epic or exploration by a second choice; a ticket's key starts it privately; a PR's URL asks for a review.

### Row anatomy

One row for every kind, in every list: **state dot** · **title** · **ref** · **kind chip** · marks · PRs · what it
waits for · age · cost, and under them the last thing said about it. A public ticket has no kind chip, only the mark
`public`. The chip's hover says whose words started it, whether it can push, whether strangers' text reaches it, and
whether it comes back. `reads only` and a schedule are always printed, never left to the hover.

| Kind | Demo row |
|---|---|
| Ticket, public | amber · Debounce search input · ABC-099 · `public` · web#88 · 3 replies to send, a feedback plan to approve |
| Ticket, private | amber · Export reports as CSV · ABC-102 · `private ticket` · asks "Should the export button be red or blue?" |
| Task | green · Find out why the Android build takes twelve minutes · task:5 · `task` · "R8 runs twice, once per flavor" |
| Someone's PR | amber · Retry the upstream on a 503, with backoff · api#14 · `PR by carol` · `reads only` · 2 reviews to read |
| Epic entry | grey · Mobile's billing screens on v2 · B3 · mobile · no ticket yet |
| Exploration (invented) | grey · Could checkout move to server components? · `exploration` · `reads only` · leading idea changed · a round a day |
| Chore | grey · Dependency advisories · chore:deps · `reads only` · 1 finding · every 6h, due in 1h 30m |
| Also here, in web | dim · Move billing to the v2 API · ABC-103 · web#91 · in "Move billing to the v2 API everywhere…" |

`/repos/web` reads: Needs you (ABC-099, task:4, and ABC-101, which also runs), Queued (web#95, a review asked for), Also
here (ABC-100, ABC-103, ABC-104, ABC-107), Finished (11 tickets, task:1, task:3, epic:4).

## Where every noun goes

| # | Nouns | Fate in E |
|---|---|---|
| 1 | Reference | a mono label on every row; typed into search or the composer |
| 2, 7, 16 | Ticket, task, follow-up ticket | a row under its goal or repository, a task with a chip, a follow-up saying whose run filed it; their pages stay |
| 3, 6 | Public or private ticket, phase | a mark on the row; its "what it waits for", and the page's groups |
| 5, 50 | Unit; pull request, canopy's own | "unit" goes; the PR is on its ticket's or task's row, and lists alone only by a filter |
| 8, 25 | Epic, exploration (planned) | a goal: a sidebar row under its own title while it is open |
| 9, 10, 14, 71 | Epic entry, member, plan, close-out | on the goal's page; membership is the tree's one filing rule |
| 4, 11, 12, 13, 15, 17, 18, 19, 23, 96 | Tracker ticket, tracker epic, plan, feedback plan, split, attachment, artifact, desk, forget, ticket note | on the page of what it is about; a plan that waits is on Attention; notes are listed in Memory too |
| 20, 22 | Start and stop, attempt limit and grant | New and the composer; Stop and "Allow one more" on the thing's page |
| 24 | Repository | **promoted from a filter to a place**: a sidebar row and a page |
| 26, 31, 32, 33 | Run, epic run, run kind and reason, run state | Runs and ticks, epic runs at last among them; a line in the tree while running, or a dot for a goal's or chore's own run; a chip |
| 27, 28, 29, 30, 34, 35, 37 | Worker, task, chore and review run; progress, transcript, what a run changed | the run's page, reached from the thing it worked on or from Runs and ticks |
| 36, 46 | Session, worktree | tabs of Runs and ticks; a repository's pool also on its Rules tab |
| 38, 39, 106, 107, 108 | Agent role, model, skill, tool, code outline (planned) | a chip on a run for the first two; Settings and Reports |
| 40, 41, 42 | Tick, overseer, decision and refusal | the header and a tab of Runs and ticks; a decision also on its ticket and goal |
| 43, 48, 86, 93, 121, 122 | Loop, daemon and pause; host; notice to workers, loop-down band; spend, budget | the header and the band over every page, as today; spend at the rail's foot and in Reports |
| 47, 72, 119, 120, 123 to 129 | Connector, reviewer's scores, report, monthly report, router page, checklist, health, CI, reviews and plans reports, trial | Reports, one page of cards with no sidebar rows under it |
| 51, 55, 56 | Someone's pull request, review request, review queue (planned) | a row under the PR's repository; the queue is All work with `kind=pr` |
| 52, 53, 54, 58, 59, 60 | Review, its findings, verdict and impact, draft, revision; draft reply | on the PR's row and page and the review's own page; every draft of both sorts under Attention's `drafts` filter |
| 62 to 68 | Review thread, coworker's review, feedback, held finding, CI check, gate, flaky check | the PR's page; the row says which of them it waits for; Attention for a held finding or a flaky check |
| 70 | Seen mark | a `new` chip that keeps an unread review under Needs you in its repository; no sidebar count |
| 73, 74, 88, 89, 92 | Attention item, attention reason, hidden ticket, dismissal, counts | Attention, each entry naming its home, with its "N hidden" and Dismiss; the tree's badges |
| 75, 76, 90 | Question, progress question, needs-human | an Attention entry, and Needs you on the page of its home, where a public ticket's shows at last |
| 77 to 81, 94 | Conversation, reply, agent's message, tracker comment, artifact comment, question to canopy (planned) | on the thing's page |
| 91 | Working list | gone as a block: its lines are in the tree |
| 95, 97 to 101, 104 | Memory, proposal, lesson, lesson history; checklist, checklist item, workspace map | Memory for the first four; a repository's own of all seven on its Rules tab |
| 110 to 118 | Chore; its finding, note, try, schedule, finding limit, example and drift, summary, step and gate | a sidebar row under CHORES, and all the rest on its page; a finding is also an Attention entry, counted on the chore, and a ticket filed from it lives in a repository |
| 131, 141 | Workspace; guide and glossary | THE LOOP in the sidebar, the CLI keeps "workspace"; the rail's foot, the glossary gaining "goal" |
| 21, 44, 45, 49, 61, 69, 82, 83, 84, 87, 102, 103, 105, 132 to 135, 138 to 140 | Queue label; capacity, timeout, housekeeping; review replies, trusted people; notification, sink, event and digest, done comment; standing instructions, persona, prompt override; settings, loop settings, config, doctor; sign-in, sandbox, telemetry | Settings; a queued row says "no room yet" where capacity holds it |
| 136, 137 | Search, jump palette | one box on top, which learns goals, repositories, tasks, PRs and chores |
| 57, 85, 109, 130 | Shadow review, Slack reply, the canopy skill, CLI-only measurements | not in the UI, as today |

## What changes in truth

**Presentation only:** the whole tree. A home is computed from `epic_members` (a guard keeps a ticket to one epic), then
`tasks.repo`, the PR's URL, or the earliest `run_slots.repo` or `ticket_units.repo`; `epic_repos` says whether an epic
nests. The API must send a home on each summary. No table, command, reference, prompt or config key changes.

**Would need the journal or the CLI**, and the model works without:

- **A short name for a goal**, the change the model most wants. `epics` has only `text`, so the sidebar shows a cut
  first sentence. It takes a nullable `epics.name` and a command to set it, and the same for `explorations`.
- **A task or a PR in a goal.** `epic_members` holds ticket keys only, so task:4, which renames the `billing_v1` flag,
  sits in web and not under the billing goal it plainly serves.
- **Correcting a home.** Only `canopy epic add` and `remove` move it; naming a repository needs a column and a verb.
- **A chore's repository.** `[chores.NAME]` names none, so chores are a block, though `deps` found something in web.

## Long-term explorations

An exploration is a goal: it ends, it gathers rounds, sources and a brief, and the operator returns to it. It has a row
under GOALS while it is open or stuck, and its badge is its `exploration_changed` entry. A round shows as a dot, never a
line. It belongs to no repository, so it never nests. Once a conclusion can become an epic, that is a new row beside it.

**A second new noun** gathers work, is work, or recurs forever: so it is a goal, a row under a home, or a neighbour of
the chores, for a chip, a page and a line in the function that computes homes. One that is none of these costs a block.

## Journeys

From `/attention`, as the baseline starts. E's counts are what `node verify.mjs e-by-subject.html` printed, and today's
are `journeys/0-today.json`. The concepts follow the Rulings in `NOTES.md`.

| Journey | Path in E | Steps, E / today | Concepts, E / today |
|---|---|---|---|
| J1 answer ABC-102 | its Attention entry · type "Blue, to match the toolbar." · Send | 3 / 3 | Attention, ticket, question: 3 / 3 |
| J2 approve ABC-105's plan | its entry · Approve | 2 / 2 | Attention, ticket, plan: 3 / 3 |
| J3 why run 40 failed | ABC-100's entry · Open run 40: "the worker exited 1 without a result line" | 2 / 2 | Attention, ticket, run: 3 / 3 |
| J4 send replies on web#88 | ABC-099's drafts entry · Send all | 2 / 2 | Attention, ticket, draft, PR: 4 / 4 |
| J5 publish the review of api#14 | its entry, reviews 5 and 6 · Publish | 2 / 2 | Attention, PR, review, draft: 4 / 4 |
| J6 hand over a one-off | `web` · type it · Submit | 3 / 3 | repository, task: 2 / 2 |
| J7 the Android build | `mobile` · task:5's row under New to read: "R8 runs twice, once per flavor" | 2 / 2 | repository, task: 2 / 2 |
| J8 file the lodash advisory | its entry · File a ticket (or Dependency advisories, then the same) | 2 / 2 | Attention, chore, finding, ticket: 4 / 4 |
| J9 where billing v2 stands | `Move billing to the v2 API…`: 2 of 4 entries have a ticket, none merged, ABC-104 running | 1 / 2 | epic: 1 / 2 |
| J10 running now, today's cost | none: the lines and dots in the tree, `24h $20.56` at the foot | 0 / 0 | the tree, run, spend: 3 / 3 |
| J11 promote the web tests lesson | Memory · Promote on "Run web's tests with `npm test -- --run`" | 2 / 2 | Memory, proposal, lesson: 3 / 3 |
| J12 why ABC-107 has not started | its entry: epic:1's C1 changed since plan 11 was approved | 1 / 1 | Attention, ticket, epic, plan: 4 / 4 |
| **Total** | | **22 / 23** | **36 / 37** |

The sidebar has 22 entries showing and 22 in all, against today's 11 and 28; the 3 running lines are apart from both.
No journey got longer, but the total proves little: seven of the twelve start on Attention and never touch the tree.
Those are settled beside the list, as today; only J3 leaves it, for the run's page. Four use the tree (J6, J7, J9, J10),
and J9 alone is shorter. J7 is two steps only if the operator recalls the job was mobile's, or reads `new` on that row;
if not, three by All work and a typed word.

## Renames and redirects

| Old | New | What keeps it working |
|---|---|---|
| `/tickets`, `/tasks`, `/pull-requests` | `/work?kind=ticket`, `task`, `pr` | redirect routes, `repo`, `q`, `show` and `view` carried over |
| `/epics`; planned `/tasks/explorations` | `/goals` | redirect; explorations open at `/explorations/N`, best agreed before that session ships |
| `/pull-requests/reviews`, and the older `/reviews` | `/work?kind=pr&reviewed=true`, canopy's own PRs included | redirect, both pointed straight there |
| `/pull-requests/drafts`; `/workspace/checklists` | `/attention?ask=drafts`; `/repos`, whose rows open each Rules tab | redirects |
| every page of one thing (`/tickets/KEY`, `/workspace/runs/N`, …), and every list not named above | unchanged | nothing to do: notifications keep working |
| CLI commands, config keys, event names, tables | unchanged | none renamed; the CLI has no word "goal", which the glossary must say |

`ui/DESIGN.md` names a list for its noun, never for how it is cut. E's list is Work, but its groups (Needs you, Running,
Also here) are cuts, so the rule would need an exception for groups inside a list.

## The case against

1. **The home is a guess, sometimes wrong and sometimes missing.** Three of the demo's 16 open tickets have no
   repository, ABC-102 and its open question among them. "Fix the flaky checkout test" sits under billing because
   somebody added it to that epic. An operator in the wrong branch finds a dim line or nothing, and cannot drag it over.
2. **Questions across subjects lose their place.** "Every review", "every draft" and "every worktree" become a filter or
   a tab. Reviews and Worktrees each got a sidebar row once because nobody could find the page, and this model takes
   both away. All work is the way out, and it is model A's list: if the operator lives there, the tree is decoration. A
   clean review nobody has opened no longer lights anything in the sidebar.
3. **The tree may be nearly empty, or too long.** No epic had run real work by 2026-12-18 and explorations are off by
   default. Without them the tree is repository names, and with one repository it is nothing. With goals it is 24 lines
   at rest, captions included, where today has nine sections and three running rows; cut titles look alike, and rows
   shift as runs start and end. `PRIOR_ART.md` found no tool that gives one person such a tree as the whole sidebar.

## The critic

Checked against the code, the demo and the kit. The badge sum (15), the 17 rows, the 12 goalless open tickets and the
totals as added are right. What breaks, most serious first:

1. **On the day the loop breaks, the tree says nothing.** "The tree sums to Attention" fails for every item about the
   workspace. Ten reasons are recorded with no ticket, chore, PR or repository: `canopy_unavailable`, `disk_low`,
   `model_missing`, `model_list_failed`, `connector_failed`, `git_too_old`, `archive_unpushed`, `trial_ended`,
   `lesson_review`, `lesson_wrong` (`loop/tick.py`, `memory/attention.py`). Disk is low, nothing starts, Attention says
   1, and no row below it does. Fix: THE LOOP's caption is their home and carries a badge.
2. **A one-off's answer arrives in silence.** A task that ends `done` raises no attention item. task:5 is under Needs
   you only because canopy failed to record its ticket, OPS-7. The ordinary one-off goes straight to Finished, folded,
   with no badge: the operator who asked yesterday sees nothing, and must recall the repository and open the fold. Fix:
   an unread report stays above the fold, marked `new`, as the model does for a review.
3. **With one repository the rules contradict each other.** A goal in one repository nests under it, and that row is
   gone, so every goal has no row. No repository yet goes too, so its badges have none. The Rules tab (checklist,
   lessons, pool, CI) has no way in: the hiding that lost Memory and Worktrees. Fix: keep the row.
4. **The rail does not fit on the demo's ordinary day.** `ui/DESIGN.md` holds the sticky rail to an 800px window. By the
   kit's sizes, 17 rows, 3 running lines and 4 captions take about 800px before the search box and the foot, or 730
   if every row is dense. So THE LOOP is under a scroll, today, not "with ten goals". The kit counts 11 entries showing
   today; this has 21, running lines apart. The complaint was a confusing sidebar, and this one is twice as long.
5. **Two of the four walls are in a hover.** `INVENTORY.md` says a merged row must show whose words started it, whether
   it can push, whether strangers' text reaches it, and whether it comes back. E prints the last, and `reads only`; a
   row that can push is known by a missing chip. ABC-102's `private ticket` says who reads the conversation, not that
   tracker text steers a run that pushes, and it looks as safe as task:4, which is all the operator's words. Fix: print
   `pushes` and `reads others' text` where true, and test that they still get read.
6. **The worst item in web is dim in web.** ABC-100, the only Broken entry, is a flaky checkout test with a PR in web.
   It belongs to the billing epic, so `/repos/web` lists it under Also here, uncounted, below the queue. "Is web all
   right?" gets a wrong answer. Fix: Also here comes second, at full strength, when something in it needs you.
7. **"Goal" is not a new word.** The glossary calls an epic "your goal in your own words", every plan opens with a
   `Goal` heading, and `epic submit` takes "the epic's goal". So a goal would have a goal, over an address that says
   `epics`. "Why do mobile cold starts vary so much" is a question. Fix: caption the group "Epics and explorations".
8. **The map does not hold still.** Order is fixed "since a map should hold still", yet a quiet repository folds into
   `N quiet`, a goal leaves when it ends, and running lines push rows down. On an empty day all three repositories fold,
   and J6 loses its first click. With nine badged goals, "shows seven, any with a badge among them" cannot be obeyed.
   Fix: never fold a repository; dim it.
9. **Working loses what it was for.** Today's rail gives a run's age, phase, step meter and `asks you`. E's line is a
   dot and a title, and ABC-104 has no title. Its progress says it is stuck on a cut-short CI log; the line cannot.
10. **Old links arrive somewhere else.** `/tickets?show=done`, `working`, `waiting` and `blocked` are carried to a page
    that knows `finished`. Bare `/tickets` lists all 37, `/work` only open ones. `/attention?ask=drafts` drops a hidden
    ticket's drafts, which `/pull-requests/drafts` lists (`draft_views.unsent` ignores hides): words waiting to go out
    in the operator's name, with no list. Fix: map the values, and let that filter include hidden tickets. The guide's
    links to the four lists that go, and its pages named for them, are not costed. Notifications and the CLI are safe.
11. **It grows by itself.** Each epic, exploration, repository and chore is a row nobody has to approve. M77's review
    queue needs rank, reasons and a bar, which `kind=pr` on All work cannot give, so Reviews would ask for its row a
    third time. Forty items in one repository are one badge reading 40: the tree sorts least where the day is worst.

**The counts, recounted.** J1, J3, J4, J5, J9 and J12 stand. J6 is 2 concepts, not 1: the composer also makes epics and
explorations, so one must know a one-off. J7 is 2 concepts, repository and task, and 3 steps once task:5 is in the fold.
J10 is 0 steps only in a tall window: at 800px Build health's dot is at or under the edge. As the demo stands that is 22
steps and 35 concepts, not 33; on an ordinary day, 23 or 24 steps, no better than today's 23.

**What it gets right that the others do not.** The repository becomes a place: its checklist, lessons, worktree pool and
CI on one page answer "what is web told, and is it healthy?", now spread over four. J9's one step is real. Nothing in
the journal, CLI or prompts changes, and the page of one thing keeps its address. Chores and tickets stay unlike.

Verdict: borrow in parts, not as the sidebar: the repository page with its Rules tab, home as a grouping of one work
list, addresses that never name a place, and an epic's work listed under it; drop the tree, the badges and "goal".

## Changed after the critic

The prototype differs from the sections above in these ways; by the critic's numbers.

- **1, taken.** An entry about the workspace has a home: THE LOOP's caption carries the number, and `/workspace` lists
  it first. The demo has none, so the badge is not on screen. An entry that names a repository counts there.
- **2, taken.** A repository's page has a group **New to read** above the fold: a one-off that ended, or a review, that
  nobody has opened, and any entry that only tells something. Its row in the tree says `new`, a word, so the numbers
  still sum to Attention. The journal must then record that a task's report was read, which it does only for reviews.
- **3, taken.** With one repository its row stays, and so does No repository yet while it holds something.
- **4, in part.** Rows are 26px and THE LOOP and the spend are pinned under the tree, which scrolls in itself. All of it
  fits an 800px window on the demo's day. Every group folds, and a folded one shows its sum and a dot. It is still
  twice today's length, and nothing folds by default, since hiding has failed here before.
- **5, taken.** Every row prints two lines, `pushes` or `reads only`, then `others' text` or `your words`; the hover has
  all four. Whether they still get read is not tested.
- **6, taken.** Also here comes second when something in it needs you, with that work at full strength and what broke
  first. The badge on `web` still leaves it out, because one home is the model.
- **7, taken.** "Goal" is gone: the group is Epics and explorations, at `/epics`, which then needs no redirect.
- **8, mostly taken.** A repository never folds away; a quiet one is dimmed. Past eight rows a group shows every row
  with a badge or a dot, fills up to seven, then `+N more`. Epics come before explorations, each by when it was opened.
  Running lines still push rows down: reserving room would cost the height that 4 asks for.
- **9, taken, on one line.** A running line says its run's percent, or `stuck`, or `asks you`, and its age. The title
  and what it does now are on hover, so ABC-104 still has no name there.
- **10, taken.** `/tickets?show=` is mapped value by value, bare `/tickets` lists all 37, and Attention's Drafts filter
  says it includes hidden tickets. The guide's cost stands.
- **11, not taken.** A row per epic, repository and chore is the model, and Reviews gets none: `kind=pr` on All work has
  no rank and no bar. Forty items in one repository are still one row; its page groups, filters and has a board.
- **Counts, taken.** J6 and J7 are two concepts each. J10 is three, not two: today's rail is counted, so the tree is.

Not drawn: starting a new ticket by its key or a review by a PR's URL, which the kit cannot do; one it holds is opened.
Nor are Stop and "Allow one more" on a thing's page, a repository's idle worktrees (its Rules tab lists the held ones),
or the workspace of one repository, since the demo has three.
