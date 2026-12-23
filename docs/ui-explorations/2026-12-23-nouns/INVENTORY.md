# Inventory: every noun canopy's operator meets

Read from the code and docs at `6a195ec`. It is the list the five models are held to: each one must say where every
noun in the master table goes, and calls it by the name used there. Nothing here changes the product.

## In short

- There are 141 nouns in the master table, five of them planned and not built.
- The sidebar has 9 sections and 17 sub-pages, 26 rows in all, of which at most 19 show at once. The rail under it lists
  four kinds of run (worker, review, chore, task) and links Spend, Search, Guide and Settings. Epic runs are in neither
  the rail nor the Runs page (`ui/src/lib/run-state.ts`), though they take a worker's place (`SLOT_TABLES` in
  `core/db.py`).
- Five differences are real and must survive any merge: whose words the agent takes as instruction, whether the work
  recurs or ends, whether it may write code, whether a stranger's words reach it, and whether the record is canopy's or
  the tracker's.
- One thing under two names: a chore finding on Attention and an attention item; a review and its run; a review request
  and a review not started; a loop PR and a ticket's unit; a worktree and a slot; a connector and a source; progress and
  a card; a piece and a follow-up. Notes, proposals and lessons are one table, and so are replies, notes to a chore, and
  messages to a run.
- Many words mean several things. The worst are review, plan, finding, report, note, draft, run and task: the
  glossary defines a chore as "a scheduled task". It has no entry for Task, Checklist, Session, Artifact, Attachment or
  Trial.
- The sidebar follows the journal's tables more than the operator's day. The study of 2026-10-19 said so, the sidebar
  was squashed from 11 rows to 8 on 2026-10-24, and it has since gained Epics and twelve new sub-pages. Pages
  left without a row got lost: Spend, Memory, Ticks, Worktrees and Reviews were each given one for that reason.
- Only a few nouns are places the operator goes daily: Attention, a ticket, a PR, a review, drafts. Most of the rest are
  a glance, a setting, or something met inside one of those.
- Every frequency here is an estimate, and every verdict a first opinion.

## What is really different

What the operator hands canopy, or what carries work. An exploration is planned by another session; its details may
change.

| | Ticket, public | Ticket, private | Task | Epic | Chore | Review request | Pull request | Exploration (planned) |
|---|---|---|---|---|---|---|---|---|
| Identity | `PROJ-1`, `repo#N` | the same | `task:N` | `epic:N` | `chore:NAME` | a PR's URL, then `review:ID` | `repo#N` or URL | `exploration:N` |
| Where the record lives | the tracker; `tickets` is canopy's copy | the tracker, and `starts` | journal, `tasks` | journal, `epics` and ten tables | private config, `[chores.NAME]`; no row | journal, `review_requests` | GitHub; canopy keeps its URL | journal, `explorations` |
| Whose words instruct it | others', read as data; a label lets it run | others', as data; yours by reply | yours | yours, and a tracker epic's as data | yours, in a prompt file | yours, as notes | nobody's: it is output, or a subject | yours |
| Reads strangers' words | yes | yes | yes, as data, once it runs; none can start or steer it | yes, its source and tickets | yes, on purpose | yes, the PR | carries them | yes, its sources |
| Who starts a run | the overseer, or the harness | the same, after `canopy start` | the harness, at once; the overseer never sees its text | your submit or reply | the overseer if it has a `when`, else the harness; or you | the harness, on your request | its ticket's runs | you open it; the harness runs rounds |
| Ends or recurs | ends when its PRs merge | the same | ends; a reply runs it again | ends with its tickets | recurs until removed from config | ends in one review | merges or closes | recurs, then ends: stuck, done, spent, stopped |
| Worktree and pushes | yes | yes | yes, its own branch | planner reads; its tickets push | never | reads; never pushes | is what was pushed | never |
| What comes out | PRs | PRs, no tracker comments | a report, a branch, maybe a draft PR and tickets | a plan, then tickets | findings, a summary | findings, a verdict, a draft | a merge | a brief that gets better |
| Run table | `runs` | `runs` | `task_runs` | `epic_runs` | `chore_runs` | `review_runs` | none; `review_runs` name it | `chore_runs`, named `exploration:N` |
| States | 18 phases (one retired), 9 run states | the same | 9 run states, or stopped | its plan's and its entries' | 6 run states (`ok`, not `done`) | 6 run states | its phase, checks, reviews | open, stuck, done, spent, stopped |
| Capacity | `max_workers` (2) | the same | in `max_workers`, at most `max_tasks` (1) | in `max_workers` | `max_chores` (1), apart | in `max_workers`, at most `max_reviews` (1) | none | `max_explorations` (0), and `max_chores` |
| Verbs on its reference | 14 | 14 | 5 | 7 | 3 | 5 on a review | 5 | show, reply, stop |

The operator must see four of these on any merged row: whose words started it, whether it can push, whether strangers'
text reaches it, and whether it comes back. They are what someone relies on to know what a thing could have done while
they slept. They must also see whether a ticket's conversation is public, because coworkers and clients read it. The
rest is for the code: which run table, which capacity counter, who picks the moment, whether the record is a row or a
config table. Capacity matters only when something waits, and then as one sentence, not as a noun. The verb counts
(`VERBS` in `core/conversation.py`) show the merge is uneven: a ticket takes 14 verbs and a chore 3, and `reply` means
different things. A ticket's reply wakes the loop once, a task's queues its next run, and a chore's is a standing note
that wakes nothing.

## The master table

One row per noun. "Journal" is `none` where canopy has no table for it. "How often" and the last column are estimates
and a first opinion. The verdicts:

- `own page`: a place of its own, wherever the model puts it.
- `facet`: a filter, chip or state on something else.
- `inside its parent`: met only on the page of the thing it belongs to.
- `behind search`: reached by search, a link or a readout, with no row in the sidebar.
- `settings`: set once and left, or read from the config.
- `rename`: keep it, under a word that collides less.
- `drop the word`: the thing stays, the operator stops meeting the name.

### Work

| # | Noun | What it is | Journal | In the UI today | CLI and config | The operator's question there | How often | Nearest twin | First verdict |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Reference | how any subject is typed: `KEY`, `task:4`, `epic:2` | `subject_kind`, `subject_id` columns | printed on every page | the `REF` argument | none; it is typed, not visited | constantly | ticket | drop the word |
| 2 | Ticket | work recorded in the tracker, driven to a merged PR | `tickets` | Tickets | 14 verbs on `KEY` | "Where is ABC-102, and does it need me?" | constantly | task | own page |
| 3 | Public or private ticket | whether the conversation goes on the tracker or stays in canopy | `starts` for private; a label for public | chip on a ticket | `canopy start`, `tracker.private` | "Will my coworkers see what the agent writes?" | daily | task | facet |
| 4 | Tracker ticket | the page in Jira or GitHub canopy reads | `observed_tickets` | link out from a ticket | `[tracker]` | "Is what canopy shows what Jira says?" | when it breaks | ticket | inside its parent |
| 5 | Unit | one ticket's work in one repository: its branch and PR | `ticket_units`, `unit_changes` | a PR line on a ticket | `--repo` on `grant` | "Which of this ticket's PRs is red?" | daily with several repositories | pull request | drop the word |
| 6 | Phase | where a ticket or PR stands, 18 values | `tickets.phase`, `ticket_units.phase` | a chip everywhere | `canopy show`, `status` | "What is it waiting for?" | constantly | run state | facet |
| 7 | Task | one-off work in your own words, no ticket | `tasks`, `task_tickets` | Tasks | `canopy task submit`, `list`; `max_tasks` | "What did it find, and is it done yet?" | weekly | private ticket | facet |
| 8 | Epic | a feature planned as several tickets | `epics` and ten `epic_*` | Epics | `canopy epic` group; `max_epic_tickets` | "What is left to file, and how far is each part?" | rarely | planning task | own page |
| 9 | Epic entry | one ticket-to-be in an epic's plan, with requirements and contracts | none; read from the plan's file | the board on an epic | `--entry B1` | "Which entries still have no ticket?" | rarely | piece | inside its parent |
| 10 | Epic member | a ticket that belongs to an epic | `epic_members`, `epic_member_entries` | a line on a ticket | `canopy epic add`, `remove` | "What is this ticket part of?" | rarely | follow-up | facet |
| 11 | Tracker epic | the tracker's own epic an epic is made from | `epics.tracker_epic` | link out from an epic | `canopy epic submit` | "Which Jira epic is this?" | rarely | epic | inside its parent |
| 12 | Plan | what a worker proposes before it writes code | `plans`, `plan_threads`, `plan_replies` | a card and page on a ticket | `canopy plan KEY`; `policy.plan` | "Is this what I meant, and is it small enough?" | daily when on | feedback plan | inside its parent |
| 13 | Feedback plan | what a run proposes to do about each review comment | `feedback_plans` and five more | on a PR's page | `canopy plan KEY --approve --item N`; `policy.feedback_plan` | "Which of these comments should the agent act on?" | daily when on | plan | inside its parent |
| 14 | Epic plan | an epic's design and list of entries | `epic_plans` | `/epics/N/plan` | `canopy plan epic:N`, `epic revise` | "Is this the right shape before I file tickets?" | rarely | plan | inside its parent |
| 15 | Split and pieces | a plan's proposal to divide a ticket | `plans.split`, `follow_ups.reason` | plan page; a ticket's Work panel | `plan --approve --split`, `start --pieces` | "Is this too big, and how would it divide?" | weekly | epic | inside its parent |
| 16 | Follow-up ticket | a ticket a run filed for later | `follow_ups`, `task_tickets` | no list | `canopy show KEY` | "What did it leave behind, and did I act on it?" | weekly | piece | facet |
| 17 | Attachment | a file you give the agents | `attachments` | a panel on a ticket, task, epic | `canopy attach`, `detach` | "How do I get this doc in front of the worker?" | weekly | artifact | inside its parent |
| 18 | Artifact | a page a worker publishes for a ticket | none; `observed_artifact_*` for comments | Attention, when a stranger comments | `[connect.sources]` of kind `artifacts`; `canopy-artifacts` | "What did it publish, and who commented?" | rarely | pull request | inside its parent |
| 19 | Desk | your own checkout of a ticket's branch | none; `checkouts/KEY/` | a button on a ticket | `canopy desk KEY` | "Can I just fix this myself?" | rarely to weekly | worktree | inside its parent |
| 20 | Start and stop | letting canopy work on something, and ending that | `starts`; `stopped_at` columns | forms on Tickets, Tasks, Epics; key `t` | `canopy start`, `stop`, two `submit`s | "How do I hand this over? How do I make it stop?" | daily; stop rarely | queue label | inside its parent |
| 21 | Queue label | the tracker label that lets canopy take a ticket | `observed_tickets.labels` | Settings | `tracker.labels` | "Why did it pick this one up?" | rarely | start | settings |
| 22 | Attempt limit and grant | how many runs of a kind a ticket or PR gets, and one more | five `*_grants` tables | "Allow one more" on Attention and a ticket | `canopy grant REF KIND`; `[policy]` | "Is it worth letting it try again?" | when stuck | start | drop the word |
| 23 | Forget | dropping a ticket's work so it starts clean | `forgets` | a button on a ticket | `canopy forget KEY` | "This went wrong; can it start clean?" | rarely | stop | inside its parent |
| 24 | Repository | which code a thing is about | `repo` columns | group headings, pickers | `--repo`; `MAP.md` | "Which repository is this about?" | daily, as a filter | unit | facet |
| 25 | Exploration (planned) | a question the agents keep thinking about, with a brief | `explorations` and four more | planned: `/tasks/explorations` | planned: `canopy exploration` | "Has its view changed since I last read it?" | weekly, a guess | chore | own page |

### Runs and the loop

| # | Noun | What it is | Journal | In the UI today | CLI and config | The operator's question there | How often | Nearest twin | First verdict |
|---|---|---|---|---|---|---|---|---|---|
| 26 | Run | one agent process, whatever it is for | five run tables, `ticks` beside them | Workspace > Runs; the rail's Working | `canopy status`, `health` | "What is working right now, and is it stuck?" | constantly | each kind below | behind search |
| 27 | Worker run | a run on a ticket | `runs` | `/workspace/runs/N`; a ticket's Runs panel | `show run:ID`, `reply run:ID` | "Why did it fail? What did it change?" | daily | task run | inside its parent |
| 28 | Task run | a run of a task | `task_runs` | `/tasks/N/runs/M` | `show task:N` | "Did it answer what I asked?" | weekly | worker run | inside its parent |
| 29 | Chore run | a run of a chore | `chore_runs` | `/chores/NAME/runs/N` | `canopy chore history` | "What did it look at, and why did this one fail?" | rarely | worker run | inside its parent |
| 30 | Review run | the run behind a review | `review_runs` | `/pull-requests/reviews/N/run` | `canopy review show` | "Why did it say that, and what did it cost?" | rarely | review: the same row | inside its parent |
| 31 | Epic run | a planner's or close-out's run on an epic | `epic_runs`, `epic_run_slots` | a panel on an epic; no page, not in Runs | `show epic:N`, `stop epic:N` | "Is the plan being written yet?" | rarely | a ticket's plan run | inside its parent |
| 32 | Run kind and reason | `implement`, `resume`, `plan`, `feedback-plan`, and why it resumed | `runs.kind`, `run_reasons` | a chip on a run | `grant KEY KIND` | "Was that the first try or a fix-up?" | daily, a glance | phase | facet |
| 33 | Run state | how a run ended or that it runs | `status` columns, three vocabularies | a colored dot | `canopy status` | "Is it fine?" | constantly | phase | facet |
| 34 | Progress | the steps and note an agent shows while it works; the code says card | `card_*` columns | leads a run's page; the rail | `canopy cards` | "How far along is it?" | constantly | a run's summary | inside its parent |
| 35 | Transcript | everything an agent said and did, with its prompt and output | none; files at `log_path` | lower half of a run's page | `show` prints the path | "What was it thinking?" | weekly | session | inside its parent |
| 36 | Session | a conversation in the agent runtime, yours or canopy's | `runtime_sessions` | Workspace > Sessions | `canopy sessions`; `sessions.search` | "Where is that conversation from Tuesday?" | rarely | run | behind search |
| 37 | What a run changed | the commits and files of one run | `run_changes`, `run_change_files`, `run_commits` | Diff on a run's page | `show run:ID --diff` | "What did this run actually change?" | daily | the PR's diff | inside its parent |
| 38 | Agent role | worker, planner, reviewer, chore, overseer | none; derived | Settings > Models; Skills; Tools | `canopy agents` | "What is this agent allowed to do?" | rarely | persona | facet |
| 39 | Model | which model an agent runs on | `run_models`, `ticket_overrides`, more | Settings; a ticket; Spend; `/reports/spend` by router | `canopy model`, `models`; `runtime.models` | "Which model did this, and should it be another?" | weekly | persona | settings |
| 40 | Tick | one look at the world, and what the loop then started | `ticks` | Workspace > Ticks; header | `canopy tick`, `decisions` | "When did it last look?" | constantly, in the header; page weekly | overseer run | behind search |
| 41 | Overseer | the agent that decides what each tick does | `overseer_runs` | words on a tick's page | none | "Who decided that, and why?" | weekly at most | the loop | inside its parent |
| 42 | Decision and refusal | what a tick chose, and what a guard turned down | `decisions` | panels on a tick and a ticket | `canopy decisions`, `agreement` | "Why did this ticket sit still?" | weekly | attention item: the same table | inside its parent |
| 43 | Loop, daemon and pause | whether canopy is running, and holding it | `pause` | header | `canopy loop`, `daemon`, `pause`, `resume` | "Is it running? Stop everything for a while." | constantly, a glance | tick | behind search |
| 44 | Capacity | how many runs of each sort may go at once | none; `effective_configs` | a line on Runs; Loop settings | `[capacity]` | "Why won't anything start?" | weekly | slot | settings |
| 45 | Timeout | how long a run may take | none | Loop settings | `[runtime]` | "Should I raise the limit?" | rarely | cost cap | settings |
| 46 | Worktree | a checkout a run holds; also called slot, in a pool | `run_slots`, `slots` | Workspace > Worktrees | `canopy workspace slots`, `release`; `[pools]` | "Is a slot stuck or dirty?" | when it breaks | desk | behind search |
| 47 | Connector | a program that reads the tracker, GitHub or artifacts; also called source | `connector_runs`, `observed_feeds` | Reports > Connectors | a section of `canopy status`; `[connect.sources]` | "Is canopy still seeing GitHub?" | when it breaks | sink | behind search |
| 48 | Host | the machine's disk, memory and processes | none | header, to `/system` | none | "Is the box OK, and what is eating it?" | when it turns amber | health report | behind search |
| 49 | Housekeeping | cleaning old logs and worktrees, and repository upkeep | `gc_passes`, `upkeep_runs` | two bands of Loop settings | `canopy gc`; retention keys | "Where did that transcript go?" | rarely | worktree | settings |

### Pull requests and reviews

| # | Noun | What it is | Journal | In the UI today | CLI and config | The operator's question there | How often | Nearest twin | First verdict |
|---|---|---|---|---|---|---|---|---|---|
| 50 | Pull request, canopy's own | a PR a run opened for a ticket | none; `ticket_units.pr_url` | Pull requests | `canopy show URL` | "Is the next move mine?" | constantly | its ticket | inside its parent |
| 51 | Pull request, someone else's | a coworker's PR you asked canopy to read | none; `review_runs.pr_url` | the same list | `canopy start URL --review` | "What do I tell them?" | weekly | review | own page |
| 52 | Review | canopy's reading of a PR at one commit | `review_runs` | Pull requests > Reviews; Runs | `canopy review show`, `export` | "What did it find, and which of it matters?" | daily | review run | own page |
| 53 | Review finding | one problem a review names, numbered | none; in `result_json`; `review_answers`, `review_dismissals` | on a review | `canopy send`, `dismiss review:ID N` | "Is this real, and who should hear it?" | daily | a coworker's comment | inside its parent |
| 54 | Verdict and impact | a review's outcome, and how much the PR could break | none; in `result_json` | two columns on Reviews | none | "Clean or not? Must I read it properly?" | constantly, a glance | severity | facet |
| 55 | Review request | asking canopy to read a PR | `review_requests` | a form on Reviews; key `r` | `canopy start URL --review`; `review.query` | "Can you read this before I do?" | weekly to daily | review | facet |
| 56 | Review queue (planned) | open PRs ranked by which need you, M77 | planned | planned: Reviews | planned: `canopy review queue` | "Which PRs need my review, and in what order?" | each morning, planned | `review.query` | own page |
| 57 | Shadow review | a review that posts nothing | `review_runs` | none | none | none | never | review: it is one | drop the word |
| 58 | Review's draft | a review written up to post as you | `review_drafts`, `review_draft_versions` | on a review; not on Drafts | `canopy review draft`, `publish`, `discard` | "Would I sign this?" | weekly | draft reply | rename |
| 59 | Revision | asking for a review's draft to be reworded | `review_runs.revises`, `review_draft_notes` | on a review | `canopy reply review:ID` | "Can you reword this for me?" | rarely | review run | inside its parent |
| 60 | Draft reply | an answer to a coworker, written by a run, not sent | `drafts`, `draft_versions` | Pull requests > Drafts, counted | `canopy draft` group | "What is about to be said in my name?" | daily | review's draft | own page |
| 61 | Review replies | whether answers to reviewers wait for you or go | `run_replies` | a line on a PR | `trust.review_replies` | "Do I want to read these before they go?" | once | draft reply | settings |
| 62 | Review thread | a coworker's comment on a line, and its answers | `observed_reviews` rows with `item` | on a PR | none | "What did they say, on which line?" | daily | artifact comment | inside its parent |
| 63 | Coworker's review | a person's or bot's review on GitHub, approval included | `observed_reviews` | a phase; Reports > Reviews | none | "Has anyone approved this yet?" | daily | review, in name only | rename |
| 64 | Feedback | review comments not yet answered, or passed over | `passed_reviews`, `feedback_plan*` | panels on a PR and a ticket | `canopy send KEY N` | "What is still unanswered before I merge?" | daily | review finding | inside its parent |
| 65 | Held finding | a finding the worker and reviewer dispute, or a late one | `review_holds` | Attention; a review | `canopy send review:ID N` | "Which of them is right?" | weekly | dismissal | facet |
| 66 | CI check | one check on a PR's commit | `observed_checks`, `observed_check_runs`, `observed_status_runs` | a phase; a PR's page; Reports > CI | roles in `MAP.md` | "Is it green?" | constantly, a glance | gate | facet |
| 67 | Gate | a check that waits on a person or the merge, not on CI | `observed_checks` with its role | on a PR | roles in `MAP.md` | "It is green, so what is it waiting on?" | daily for some teams | CI check | facet |
| 68 | Flaky check | a failure a worker thinks is not its doing | `flaky_kicks` | Attention; Reports > CI | `trust.max_flaky_kicks` | "Is that red real, or do I press rerun?" | weekly | CI report's flaky count | facet |
| 69 | Trusted people | who may steer the loop: operators, repliers, authors, reviewers | none | Settings | `trust.authorized_repliers`, `trust.trusted_reviewers`, `artifacts.authorized_authors`, a source's `operators` | "Do I let this person drive my workers?" | rarely | each other | settings |
| 70 | Seen mark | which reviews you have opened | `seen`, reviews only | the count beside Pull requests | `canopy review show` | "Anything new since I looked?" | constantly | attention count | facet |
| 71 | Epic close-out | a check that an epic's tickets built its plan | `epic_runs`, `epic_review_requests` | on an epic | `canopy epic review` | "Did we build what the plan said?" | rarely | review, in name only | rename |
| 72 | Reviewer's scores | how noisy the reviewer is, and how it does on known PRs | none; computed, or files | Reports > Reviews | `canopy review noise`, `eval` | "Is this reviewer worth trusting?" | weekly at most | Reviews report | inside its parent |

### Attention and messages

| # | Noun | What it is | Journal | In the UI today | CLI and config | The operator's question there | How often | Nearest twin | First verdict |
|---|---|---|---|---|---|---|---|---|---|
| 73 | Attention item | one thing that may need you, while its cause holds | none; `decisions` rows, `attention:<reason>` | Attention, the home page | `canopy status`, `waiting`; `attention.md` | "What needs me, and which is worst?" | constantly | notification | own page |
| 74 | Attention reason | the word for why, 53 fixed ones | the suffix of `decisions.action` | a chip on an item | shown by `status` | "What does this word mean, and what do I do?" | often at first | phase | facet |
| 75 | Question | a run that stopped to ask you | `messages` of kind `question` | Attention for private tickets, planners, tasks | `canopy reply KEY` | "What is it asking, and what do I say?" | daily | progress question | facet |
| 76 | Progress question | a lettered choice from a run that carries on meanwhile | `card_*` columns | Attention in the web UI only; the rail | `canopy reply run:ID B` | "It goes with A unless I object: is A right?" | weekly | question | facet |
| 77 | Conversation | everything said on one subject | `messages` | a panel on a ticket, task, epic, chore | `canopy show` | "What has been said, and did it hear me?" | constantly | tracker thread | inside its parent |
| 78 | Reply | your words to a subject, or to a run at work | `messages` of kind `reply`; `to_run_id` | the box on Attention and every conversation | `canopy reply REF` | "Did my reply land, and has it been read?" | constantly | note to a chore | inside its parent |
| 79 | Agent's message | a run's report, or canopy's own line in a conversation | `messages`, kinds `report`, `note` | a conversation | `canopy show` | "Did it hear me, and what did it do?" | constantly | decision | inside its parent |
| 80 | Tracker comment | what people write on the ticket | `observed_comments`, `messages` | a conversation | `canopy show`; `trust.authorized_repliers` | "What did the reporter say, and did the agent see it?" | daily if public | reply | inside its parent |
| 81 | Artifact comment | what people write on a published page | `observed_artifact_threads`, `_comments` | Attention, from an unlisted author | `canopy reply` | "Do I pass this on?" | rarely | review thread | inside its parent |
| 82 | Notification | a push to your desktop or Slack | `notifications`, `notify_events` | none | `canopy notify test` | "Do I need to go and look?" | constantly, outside canopy | attention item | settings |
| 83 | Sink | where notifications go | `notify_sinks` | none | `[notify.sinks.*]`; `canopy status` | "Why did it not tell me?" | when it breaks | connector | settings |
| 84 | Event and digest | something that happened, sent alone or in a batch | `notify_events` | none | `canopy notify events`; a sink's `events` | "What happened while I was not looking?" | daily, in Slack | attention item | settings |
| 85 | Slack reply | answering from Slack; deferred with M64 | `messages.channel` | none | `[connect.sources]` of kind `slack` | "Can I answer from my phone?" | never today | reply | drop the word |
| 86 | Notice to workers | a passing message to every run, such as an outage | `notices` | a band on every page; Settings | `canopy notice` | "How do I tell all of them at once?" | when it breaks | standing instructions | rename |
| 87 | Done comment | what canopy writes on a ticket when it merges | `done_comments` | none | `trust.done_comment` | "Did the ticket get told it is done?" | rarely | draft reply | settings |
| 88 | Hidden ticket | a ticket kept off Attention for a while | `attention_hides` | "N hidden" on Attention | `canopy hide KEY` | "I know; can it stop telling me until Monday?" | weekly | dismissal | facet |
| 89 | Dismissal | one finding set aside | `finding_dismissals`, `review_dismissals` | a button on a finding | `canopy dismiss REF ID` | "Is this one noise?" | weekly to daily | hidden ticket | facet |
| 90 | Needs-human | a public ticket whose run asked something | `tickets.phase`; the tracker's label | a phase chip; not on Attention | `tracker.needs_human_label` | "Which tickets are stuck on me?" | daily | question | facet |
| 91 | Working list | what runs now, and what waits on you | none | the rail | `canopy status` | "What is in flight?" | constantly | Runs page | behind search |
| 92 | Counts | the badges, the tab's number, the away note | `seen`, else none | sidebar, tab, Attention | none | "Do I need to look?" | constantly | each other | facet |
| 93 | Loop-down band | the page saying it lost the loop | none | a band on every page | none | "Is this page telling me the truth?" | when it breaks | pause | behind search |
| 94 | Question to canopy (planned) | asking a model about what you are looking at, M73 | planned | planned: a box on three pages | planned: `canopy ask` | "Can you explain this to me?" | not built | question, in name only | inside its parent |

### What agents are told

| # | Noun | What it is | Journal | In the UI today | CLI and config | The operator's question there | How often | Nearest twin | First verdict |
|---|---|---|---|---|---|---|---|---|---|
| 95 | Memory | the umbrella for notes, proposals and lessons | `memories`, `run_memory` | Memory, counted | `canopy memory` group; `[memory]`, off by default | "What have my workers picked up?" | weekly | standing instructions | own page |
| 96 | Ticket note | what one run leaves for the ticket's next | `memories`, scope `ticket` | Memory; a ticket; a run | `canopy memory list`, `search`, `forget` | "What was it told by the run before?" | when it breaks | agent's message | inside its parent |
| 97 | Proposal | a lesson a worker suggests | `memories`, scope `proposal`; `proposal_seconds` | Memory; Attention | `memory proposals`, `promote`, `reject` | "Is this worth telling every worker?" | weekly | draft reply | facet |
| 98 | Lesson | a rule you approved for every later run, up for review in time | `memories`, scope `lesson` | Memory | `memory lessons`, `renew`, `pin`, `edit` | "What do I tell every worker, and is it still true?" | rarely | standing instructions | inside its parent |
| 99 | Lesson history | a lesson's earlier wordings | the `supersedes` chain | Show versions on Memory | `memory history` | "What did this say when run 40 read it?" | when it breaks | instructions' versions | inside its parent |
| 100 | Checklist | questions a worker must answer before it pushes | `checklist_answers`, `checklist_pushes`; the list is a file | Workspace > Checklists; Reports > Checklist | `canopy checklist` prints the answers | "What exactly will the next worker be asked?" | weekly while tuning | standing instructions | rename |
| 101 | Checklist item | one of those questions | `checklist_answers.item` | rows on both pages and a run | a line of `canopy checklist` | "Is this rule being missed or argued with?" | weekly while tuning | lesson | inside its parent |
| 102 | Standing instructions | your text added to every prompt of a role | none; four files | Settings | `canopy instructions check` | "How do I make every worker always do X?" | rarely | lesson | settings |
| 103 | Persona | a voice or point of view for a run or review | `ticket_overrides`, `persona_texts`, more | pickers on a ticket and a review request | `canopy persona`, `personas`, `--persona` | "Who should review this one?" | weekly | standing instructions | settings |
| 104 | Workspace map | the file that tells canopy about each repository | none; `MAP.md` | none | `canopy workspace add` | "Why did the overseer pick that repository?" | when it breaks | standing instructions | settings |
| 105 | Prompt override | your copy of one of canopy's prompts | none; files | none | files in the config directory | "Did my copy fall behind?" | when it breaks | standing instructions | settings |
| 106 | Skill | a how-to the runtime offers an agent | `run_offers`, `run_offered_skills` | Settings > Skills; Reports > Skills | `canopy agents` | "What is it carrying that it never uses?" | rarely | tool | inside its parent |
| 107 | Tool | a call an agent may make, from an MCP server | `run_offered_tools`, `run_tool_calls` | Reports > Tools | `canopy agents`, `tool-results` | "Which server can I take away?" | rarely | skill | inside its parent |
| 108 | Code outline (planned) | a map of the code given to a run, M70 | none | none | `canopy orientation` measures the need | "Are runs wasting time finding the file?" | rarely | workspace map | settings |
| 109 | The canopy skill | what teaches your own sessions to use canopy | none | none | `canopy skill` | "How does my agent drive canopy?" | once | guide | drop the word |

### Chores

| # | Noun | What it is | Journal | In the UI today | CLI and config | The operator's question there | How often | Nearest twin | First verdict |
|---|---|---|---|---|---|---|---|---|---|
| 110 | Chore | an agent that looks at something again and again and reports | none; `[chores.NAME]` | Chores | `canopy chore` group, `show chore:NAME` | "Are my watchers healthy, and when does each look next?" | weekly | exploration | own page |
| 111 | Chore finding | a problem a chore reports, which clears itself | none; in `chore_runs.result_json` | Attention; a chore's page | `canopy show chore:NAME` | "Is something wrong that nobody told me about?" | daily | attention item | facet |
| 112 | Note to a chore | your standing correction, re-read on each run | `messages`, kind of subject `chore` | a chore's page | `canopy reply chore:NAME` | "How do I tell it to stop reporting this?" | weekly at most | reply | rename |
| 113 | Chore try | one run now, by your hand | `chore_runs` with no tick | "Try now" on a chore | `canopy chore try` | "What would it say this minute?" | at setup | start | inside its parent |
| 114 | Schedule | how often a chore looks, and why it did not | none | a panel on a chore | `every_minutes`, `when` | "When will it look next?" | rarely | exploration's cadence | inside its parent |
| 115 | Finding limit | how many findings a run may list | none; config | a band on a chore | `max_findings` | "Am I seeing all of it?" | rarely | attempt limit | inside its parent |
| 116 | Example chore and drift | a chore canopy ships, and how far your copy is from it | none; `chore-origins/` | a band on a chore | `canopy chore install`, `diff` | "Did an upgrade leave my copy behind?" | after an upgrade | prompt override | inside its parent |
| 117 | Chore summary | the text a chore writes each time, such as a briefing | in `result_json`; `notify_events` | a run's page; mostly Slack | `canopy chore history` | "What changed since I last looked?" | daily where installed | digest | inside its parent |
| 118 | Chore step and gate (planned) | a chore in stages that can stop early, M75 | planned | planned: a run's page | planned: `chore try --until` | "Which stage failed or cost the money?" | not built | progress step; PR's gate | inside its parent |

### Reports and admin

| # | Noun | What it is | Journal | In the UI today | CLI and config | The operator's question there | How often | Nearest twin | First verdict |
|---|---|---|---|---|---|---|---|---|---|
| 119 | Report | the group of ten pages on how the loop does | none; queries | Reports | none as a group | "Is this paying for itself, and which knob do I turn?" | weekly | Workspace overview | own page |
| 120 | Monthly report | a month in one page | none | the Reports page itself | none | "What did last month cost, and what did I get?" | monthly | spend | inside its parent |
| 121 | Spend | what the agents cost | `cost_usd` columns, `runtime_sessions` | Reports > Spend; the rail; header | `canopy spend` | "What is this costing me, and what is eating it?" | constantly, a glance; page weekly | monthly report | inside its parent |
| 122 | Budget | the month's limit in dollars | none; an event kind | header; Spend | `[spend]` | "Am I going to blow the month?" | daily, a glance | cost cap | settings |
| 123 | Router page | which models a router chose | `run_models` | from Spend | `canopy spend` | "What has `auto` been buying for me?" | rarely | model | inside its parent |
| 124 | Checklist report | how runs answered the checklist | `checklist_answers` | Reports > Checklist | `canopy checklist` | "Which of my rules earn their place?" | weekly while tuning | checklist: the lists | inside its parent |
| 125 | Health report | failures and refusals over time | none | Reports > Health | `canopy health` | "Is the loop quietly failing?" | weekly | host; doctor | inside its parent |
| 126 | CI report | flaky and slow checks | `observed_check_runs`, `flaky_kicks` | Reports > CI | none | "Is CI flaky, or do my agents break it?" | weekly at most | CI check | inside its parent |
| 127 | Reviews report | who reviews canopy's PRs, and how fast | none | Reports > Reviews | none | "Is review the bottleneck?" | monthly | review, in name only | rename |
| 128 | Plans report | how plans fare | `plans`, `plan_metrics` | Reports > Plans | `canopy plans` | "Can the planner approve more of its own?" | monthly | plan | inside its parent |
| 129 | Trial | two models drawn at random over tickets, and its report | `trial_draws` | Reports > Trials; a chip on a ticket | `canopy trial report`; `runtime.trials` | "Is the cheaper model good enough?" | rarely | model | inside its parent |
| 130 | CLI-only measurements | agreement, latency, cards, orientation, tool results | none | none | five commands | "Did that change to the loop work?" | once per milestone | report | drop the word |
| 131 | Workspace | in the sidebar, how the loop runs; in the CLI, your directory of repositories | none | Workspace and five pages | `canopy workspace` group, `init` | "What is it doing?"; "Set this up." | daily; once | host | rename |
| 132 | Settings | how the page looks, and the way to the loop's knobs | none; the browser | rail foot | none | "How do I change how this behaves?" | rarely | config | settings |
| 133 | Loop settings | the limits you can change from the page | `effective_configs`, `web_writes` | `/settings/limits` | `canopy config show` | "Why did it wait, and how do I let it do more?" | weekly at first | config | settings |
| 134 | Config | the files that define all of it | `effective_configs` | Settings > Config | `canopy config`, `init` | "Where is that key, and which file wins?" | at setup | loop settings | settings |
| 135 | Doctor | a check of the install | none | none | `canopy doctor` | "Why won't it start?" | after an upgrade | health report | settings |
| 136 | Search | words across the journal: tickets, tasks, messages, chore runs, decisions, ticks | none | the rail's top; `/search` | `canopy sessions WORDS`, `memory search` | "Where did I see that?" | weekly | jump palette | own page |
| 137 | Jump palette | typing to a ticket; tickets only today | none; the browser | `Mod-k` | none | "Take me back to the ticket I was on." | constantly, by keyboard | search | behind search |
| 138 | Sign-in | proving the browser is yours | `web_writes` | a page; Settings > Session | `canopy secret` | "Why is it asking me again?" | monthly | session, in name only | settings |
| 139 | Sandbox | what an agent's process is walled off from | none | none | `canopy sandbox setup`, `check` | "Is it safe to leave this running?" | once | agent role | settings |
| 140 | Telemetry | canopy's traces and metrics, sent to your tools | none | a guide page | a section of `canopy status` | "Can I watch this from my dashboards?" | once | report | settings |
| 141 | Guide and glossary | 27 pages, and 56 terms | none | rail foot; a book on each page | none | "What does this word mean?" | daily at first | the canopy skill | behind search |

A session of your own, the web UI's demo journal (`--mock`), and the version number are not rows: the operator uses
them, but nothing in the navigation has to hold them.

## Words that mean several things

| Word | What it means today | Which should keep it |
|---|---|---|
| review | canopy's reading of a PR; a coworker's on GitHub; an epic's close-out; `plan_review` and `lesson_review`, which are approvals; two pages called Reviews | canopy's reading of a PR; the rest become approval, close-out, "who reviews" |
| plan | a ticket's; a feedback plan; an epic's; a run kind; the verb `canopy plan`; the report `canopy plans`; a dry run's | a ticket's, and an epic's when it says so |
| finding | a review's, numbered in one run; a chore's, with a lasting id; an epic's (`epic_findings`) | a review's and a chore's, if both can be sent on or dismissed alike |
| report | the Reports pages; a task's file; an agent's message; what a chore does | the pages |
| draft | a reply not sent; a review's text; a draft PR | words waiting to go out as you, both kinds |
| note | a ticket note; a note to a chore, a review request or a draft; canopy's line in a conversation | a ticket note |
| notice | the message to workers; one letter from note, one word from notification | none; say "message to every run" |
| run | six tables; a CI check's run; the prefix `run:`, which reads a worker's only | an agent's run, of any kind |
| task | the noun; "a scheduled task", the glossary's chore; a ticket, in the guide's overview; a plan's checkbox | the noun, if it stays |
| phase, state, status, stage | a ticket's phase; a run's status, called state in the UI; what a run is doing (`run-phase.ts`); a planned milestone's stages | phase for tickets, state for runs |
| private | a ticket's conversation; a config key only your own file may set; an agent's name | the conversation |
| epic | canopy's; the tracker's | canopy's; the other is always "tracker epic" |
| split | a retired run kind; a retired phase; a plan's section | the plan's section |
| desk | your checkout; a run's directory of links (`desks/KEY/`) | your checkout |
| slot | a pool's worktree; a unit of capacity | neither; say worktree, and "room for" |
| session | the runtime's conversation; the web UI's sign-in | the conversation |
| workspace | the sidebar's section; the directory of repositories | the directory |
| memory | notes and lessons; the machine's RAM; a third-party index in the docs | notes and lessons |
| checklist | the lists; the answers, one letter apart in the sidebar | the lists |
| skill | what an agent is offered; the canopy skill for your own sessions | what an agent is offered |
| thread | a PR's; an artifact's; a plan's | any, inside its parent |
| request | asking canopy for a review; asking for a close-out; GitHub asking you | asking canopy |
| reply | yours to the loop; a worker's to a coworker; a worker's to the reviewer; a resume reason | yours |
| severity | a finding's; an attention item's; a checklist item's | a finding's |
| watch | the planned review queue; reviewing one PR again at each commit | the queue |
| item | an attention item; a checklist's; a feedback plan's | an attention item |
| forget | dropping a ticket's work; deleting a memory's text | dropping a ticket's work |
| held | a disputed finding; a checklist answer; a push; a slot | a disputed finding |
| history | one lesson's versions; the retired memories; a chore's runs | none needs it as a noun |
| digest | a batch of notifications; notes as served to a run; a hash | the batch |
| step, gate | a plan's or progress's step, and a chore's (planned); a PR's gate, and a chore's (planned) | the first of each; M75 should pick others |
| limit | attempts; reviews; findings; the Loop settings page | attempts and reviews |
| try, trial | one chore run by hand; a model trial | trial for models; "run now" for a chore |
| drift | a plan departing from its epic's; a chore behind its example | the plan |
| resume | the loop after a pause; a run kind | the loop |
| waiting on you | a severity; a run's label in the rail; `canopy waiting` | all of them, if they always give one number |

Four planned milestones reuse a taken word: question (M73), step and gate (M75), finding (M76), watch (M77). The rule in
`PRODUCT.md` is to use the glossary's words and invent no synonyms, so a renamed noun is renamed there too.

## Attention reasons

53 fixed reasons, and beside them each chore finding's own id. 47 have a meaning in `ui/src/lib/meanings.ts`; the six
marked * are raised without one, so the UI shows the bare word. The groups are the severities in `core/items.py`, in the
order the page shows them. Four are the overseer's to keep: `needs_author`, `multi_repo`, `notice_rerun`, `flaky_rerun`.

| Reason | What it asks for | Noun |
|---|---|---|
| Broken | | |
| `worker_failed`, `crashed` | read the log; a reply tries again | worker run |
| `unpushed`, `unknown_result` | read the log: work was not pushed, or no result could be read | worker run |
| `attempt_limit` | take the ticket over, or allow one more | attempt limit and grant |
| `chore_failed` | read the log of a chore that could not look | chore |
| `review_failed` | read why the review did not finish | review |
| `review_limit` | allow another review, or read the PR yourself | attempt limit and grant |
| `epic_plan_failed` * | read what the planner said, then reply | epic plan |
| `model_missing`, `model_list_failed` | choose another model, or fix the runtime | model |
| `canopy_unavailable`, `disk_low` | fix the install, or free disk: nothing runs until then | loop; host |
| Waiting on you | | |
| `awaiting_reply` | answer a private ticket's worker, a planner or a task | question |
| `run_question` | answer by letter, or let it go on | progress question |
| `untrusted_review` | say what to do with a comment from someone not listed | trusted people |
| `untrusted_artifact_comment` | reply to pass on an unlisted author's comment | artifact comment |
| `plan_review` | approve, or say what to change | plan; feedback plan; epic plan |
| `epic_changed`, `epic_drift` | approve again, or ask for a new plan | plan, of an epic's member |
| `review_rebuttal`, `review_late` | send the finding on, or dismiss it | held finding |
| `flaky_rerun` | rerun the check, or say it is real | flaky check |
| `drafts_waiting` | edit, drop or send each | draft reply |
| `review_waiting` | publish or discard | review's draft |
| `review_unsettled` | finish it on GitHub, or see whether it was posted | review's draft |
| Other | | |
| `needs_reviewer`, `ready_to_merge` | review it, or merge it; shown last, and never blocking | pull request |
| `ticket_changed` | nothing must be done; you may approve again or plan anew; shown last | plan |
| `needs_author` | decide a point of design or scope | feedback |
| `multi_repo` | decide, or ask for a split | split and pieces |
| `notice_rerun` | rerun a check that failed in an outage | notice to workers; CI check |
| `plan_changed` | approve the changed file again, plan anew, or skip | plan |
| `memory_proposal` | promote or reject | proposal |
| `lesson_review`, `lesson_wrong` | renew or forget | lesson |
| `work_remains` * | say whether to do what the run left | worker run |
| `epic_finding` * | read what members found, and reply for a new plan | epic plan |
| `epic_behind` * | ask for a revision after a merge | epic plan |
| `follow_up_unrecorded`, `task_ticket_unrecorded` | check a ticket canopy did not record | follow-up ticket |
| `repo_missing`, `auto_maintenance_on` | run `canopy workspace sync` | repository |
| `upkeep_failed` *, `archive_unpushed` | read why, and fix the clone or the archive | housekeeping |
| `git_too_old` | upgrade git | doctor |
| `connector_failed`, `unobserved_pr` | what you see may be stale; or forget the ticket's work | connector |
| `check_stuck` * | a check never ends: say whether it is CI | CI check |
| `persona_missing`, `bad_persona` | write or fix the file | persona |
| `fix_ci_override` | remove your copy of a retired prompt | prompt override |
| `trial_ended` | read the report, remove the trial | trial |
| Finding | | |
| the finding's own id | start work on it, or dismiss it | chore finding |

`needs_human` is a phase, not a reason, though `PRODUCT.md` and `docs/REQUIREMENTS.md` list it as one. A public
ticket's question is therefore not on Attention: `conversation.awaiting()` reads started, private tickets only.
`run_question` is on the page alone, never in `canopy status` or a notification. The design names two more,
`epic_suggestion` and `epic_ticket_unrecorded`, that the code does not raise. An exploration would add
`exploration_changed`, `exploration_stuck` and `exploration_ended`.

## What a rename must not break

| What | Who holds it | How canopy has kept it before |
|---|---|---|
| URL paths | bookmarks, Slack messages already sent, and new ones: `src/canopy/notify/message.py` still writes `runs/N`, `reviews/N`, `ticks/N` and `spend` | 12 old addresses each have a redirect route in `ui/src/routes/`, such as `runs.$id.tsx`; none was ever removed |
| References | people's fingers, scripts, the UI's links: `KEY`, `repo#N`, `run:`, `review:`, `task:`, `epic:`, `chore:` (`parse_ref`) | never renamed since release; `initiative:` became `epic:` a day after it appeared |
| CLI commands | 57 public commands, scripts, the canopy skill | no old spelling was ever kept (#2010, #1723) |
| Config keys and tables | each operator's private files | `REMOVED_KEYS` in `src/canopy/core/config.py`: 11 keys, each an error that says what to write instead, not an alias |
| Event names and groups | `events` in a sink's config; seven groups: attention, loop, runs, chores, reviews, tasks, replies | `src/canopy/core/event_names.py` says a rename needs an alias there; none has been needed |
| Attention reasons | `decisions.action`, items' fingerprints, so a rename notifies again; a sink cannot filter by reason | never renamed |
| Tables and columns | the journal | a migration may rename; it is declared in `RENAMES`, `tests/canopy/core/test_db.py`, empty today |
| Vocabularies | rows already written | retired values stay readable: `fix-ci`, `split`, `needs-plan` in `core/vocab.py` |
| Prompts and placeholders | operators' overrides: `{{TICKET_MEMORY}}`, `{{WORKSPACE_LESSONS}}`, `{{STANDING_SECTION}}`, `{{PERSONA}}`, `{{NOTICE}}`, `{{CHECKLIST}}`, `{{ATTACHMENTS}}` | a retired prompt raises `fix_ci_override`; no alias |
| Agents' tools and files | the overseer's and chores' prompts: `canopy_attention`, `canopy_run_*`, `canopy_reports_*`; `attention.md` | replaced outright, with their prompts, in one PR |

References already work the way a merged noun would: D075 settled that the CLI has one set of verbs over any subject,
not a group per kind. A merge in the UI goes with that, and the prefixes must keep parsing.

The recipe for a page is settled and has been used five times: move the route file, leave the old one as a
`redirect` that keeps the search and the hash, point any older redirect at the final address so none chains, and add a
browser test that opens the old address (`ui/e2e/navigation.spec.ts`, `reports.spec.ts`, `reviews.spec.ts`). The typed
`PAGE_GUIDES` in `ui/src/lib/guide.ts` fails the type check until the new route is named. A label can also change while
its address stays: "Limits and trust" became "Loop settings" at `/settings/limits` (#2094).

There is no recipe for a command. `tests/canopy/cli/test_cli.py` requires every command to be registered once under its
own name, so an old spelling would have to be a hidden command that forwards to the new one. That is new work, and a
model that renames a CLI noun has to count it. The cheapest rename touches only labels: the sidebar, page titles, the
guide and the glossary, with references, commands, keys, events and tables left as they are. Its cost is that the UI
and the CLI then use different words, as they already do for card and progress, and for status and state.

## How often

The frequencies are estimates by the agents that read the code, the guide and the requirements. Nobody measured use.
canopy records no page views, so nothing in the repository can say which pages are opened. One fact is recorded: on
2026-12-18 `docs/REQUIREMENTS.md` said the operator had run no epic through M67, which built them.

What would settle it, cheapest first:

- The operator's own journal, read once. `web_writes` keeps the path of every write from the web UI, `channel` on
  `messages`, `starts`, `tasks` and `epics` says CLI or web, and row counts give the rate of each noun: tasks a week,
  chores configured, findings dismissed, reviews asked for.
- A count of page visits by route, kept on the operator's machine for two weeks. It would show which of the 26 sidebar
  rows are opened, and from where.
- Asking the operator which rows they have never clicked.

Until then, a model should not lean on the order of two estimates that are close. It can lean on the large gaps:
Attention and tickets against epics, reports and settings.
