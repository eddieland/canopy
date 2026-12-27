# Commands

Every canopy command an operator uses. `canopy <command> --help` gives each one's options.

canopy runs only in a workspace, even for one repository. Run these anywhere in it: they find the nearest
`canopy-workspace.toml` above the current directory.

| Command | What it does |
|---|---|
| `canopy status` | The last tick, attention list, started tickets still in progress (`--all` lists the done ones too), running workers, chores, and sinks. Start here. `--json` prints the loop's state, what runs now with each run's progress, and the runs that ended last. |
| `canopy show REF` | A ticket's phase, PRs, runs, conversation, and comments; or `run:ID`, `chore:NAME`, or `task:N`. |
| `canopy task submit TEXT` | Hands canopy one-off work in your words, about no ticket (`-` reads stdin; `--repo`, `--project`). The next tick starts it on `<branch_prefix>task/N`; `canopy task list` lists them. |
| `canopy task submit --allow-check-in TEXT` | Allows one timed return within this task's budget. `canopy status` shows the time and reason. `canopy show task:N` adds the next step and time left. |
| `canopy check-in wake task:N`, `canopy check-in postpone task:N WHEN`, `canopy check-in cancel task:N` | Make a pending return due, move it later (RFC 3339 with offset, 3 minutes to 24 hours from now), or cancel it. Only a live tick starts it. |
| `canopy reply task:N [TEXT]` | Answers a task (TEXT, or stdin without it or with `-`): the next tick starts its next run, on its branch, with the conversation so far. A waiting loop wakes. |
| `canopy stop task:N [--now]` | No tick starts the task again, and a queued one is dropped; `--now` ends its run. |
| `canopy start KEY` | Works a ticket privately: no label, and nothing canopy writes reaches the ticket. It stays private whatever labels it carries. |
| `canopy stop KEY [--now]` | No dispatch of a started ticket until `canopy start`; `--now` ends its run. |
| `canopy desk KEY [--repo NAME]` | The operator's own checkout of a ticket's branch, a leased slot per repository, linked from `checkouts/KEY/` with a `.code-workspace`; `--close` returns the slots, `--discard` losing unpushed work. |
| `canopy reply KEY [TEXT]` | Answers a ticket (TEXT, or stdin without it or with `-`); never posted to the ticket. A waiting loop wakes. |
| `canopy reply chore:NAME TEXT` | A note the chore's next runs follow, such as a finding to leave out until a date. |
| `canopy dismiss chore:NAME ID...` | Keeps findings off the attention list until the chore stops reporting them; `--undo`. |
| `canopy dismiss review:ID N...` | Holds a review's findings back from workers and the overseer; `--undo`. |
| `canopy hide KEY... [--for DURATION]` | Keeps a ticket's items off the attention list and out of notifications, for a while or until `--undo`; the loop works it as before. |
| `canopy send review:ID N...` | Sends findings to a worker: a reply on the review's ticket, the operator's go-ahead. |
| `canopy start URL --review` | Reviews another's PR once, at its head; nothing is posted. `--notes TEXT`: what to look at; `--persona NAME`: its voice, again for one review in each. |
| `canopy stop URL` | Ends a PR's review request; a running review finishes. `canopy show URL` shows it and its reviews. |
| `canopy review show [ID]` | canopy's PR reviews of the last 14 days; with ID, one in full. |
| `canopy brief run [--repo NAME] [--about TEXT]` | Has an agent that only reads write a derisking brief of a repository: how it works, what it rests on, what would settle its risks, each claim marked a fact, inferred, or a guess. `--ticket KEY` and `--document FILE` add what it reads; `--dry-run`. Off until `[brief] enabled`; with `second_reader` there, a second agent checks it first. |
| `canopy brief show N [ITEM]` | A brief, or one item of it in depth, such as `A1`; `--json`. `canopy brief list` lists them. Its claims are an agent's: check one before acting on it. |
| `canopy forget KEY` | Forgets a ticket's branch and PRs so its next implement starts over; runs still count. |
| `canopy grant KEY KIND` | One more run of KIND for a ticket at its attempt limit; `--runs N` for more. |
| `canopy grant epic:N plan` | One more plan run for an epic at `max_plan_attempts`; `--runs N` for more. A reply still asks for the run. |
| `canopy grant URL review` | One more review for a PR at `max_reviews_per_pr`; `--runs N` for more. |
| `canopy reply review:ID TEXT` | Asks an agent to revise the draft of a review of another's PR; it posts nothing. |
| `canopy grant review:ID revision` | One more revision for a draft at `max_revisions_per_draft`; `--runs N` for more. |
| `canopy plan KEY` | Has a ticket planned before its implement; `--approve` the plan as its file stands (a feedback plan whole, or `--item N` or `--leave N` by the item's number in `canopy show`, with `--message`), `--skip` it. |
| `canopy pause`, `canopy resume` | No tick starts until resumed; running workers keep going. `p` in the loop too. |
| `canopy memory list`, `proposals`, `lessons`, `search` | Read memory: see [memory.md](memory.md). |
| `canopy memory promote ID [--text T]` | Makes a proposal a lesson in your words; `reject ID` ends one instead. |
| `canopy memory renew ID` | Keeps a lesson due for review. |
| `canopy memory pin ID` | Pins a lesson: never due for review, served first; `unpin` undoes it. |
| `canopy memory edit ID --text T` | Rewrites a lesson (`--repo R`, `--every-repo`); the old version stays in its history. |
| `canopy memory history ID` | Every version of a lesson or note, newest first, with how each was made. |
| `canopy memory forget ID`, `purge` | Deletes one memory's text, or many (`--ticket`, `--run`, `--all`); the rows stay. |
| `canopy draft list [KEY\|URL]` | PR comments workers drafted for you under `trust.review_replies = "approve"`, and ticket comments canopy could not post, with hashes. |
| `canopy draft send run:ID N@HASH...` | Posts drafts as your words, one comment review a PR; also `edit` (text, `--react`, `--to ticket` for a ticket draft's wrong page), `drop`, `settle`. |
| `canopy notice 'TEXT' [--for 4h]` | Every run dispatched until it lapses hears TEXT, such as a CI outage (`-` reads stdin); `--clear` lifts it. |
| `canopy decisions [TICK]` | A tick's decisions and rationales (default: latest) and its overseer output file; `--ticket KEY`. |
| `canopy waiting [--since TIME]` | JSON of what waits on the operator: the attention list, open PRs' reviews and unhandled feedback by author, and counts since TIME (default a day). The `briefing` chore reads it. |
| `canopy config show` | Each number, switch, and choice in the config, its default, and the file that set it; `--json`. |
| `canopy config commands` | Each agent's command as a run starts it, and the keys it is made of; `--json`. |
| `canopy instructions check AGENT [FILE]` | Whether a run would take text as AGENT's standing instructions (`worker`, `overseer`, `reviewer`, `chore`): FILE, stdin with `-`, `--text T`, or with none the file its runs read now. Bytes used of 4096; exits 1 when every run would be refused; `--json`. Writes nothing. |
| `canopy agents` | The MCP servers and skills each canopy agent is offered, after OpenCode merges the operator's config; `--json`. |
| `canopy personas` | Each persona, canopy's and the operator's in `paths.personas`, and the agents `[personas]` gives it; exits 1 when an agent's would refuse. |
| `canopy persona KEY [NAME]` | Sets the ticket's workers' persona until `--clear`; `--agent planner` or `reviewer` for its others. No NAME prints each agent's next persona and where it comes from. `--next`: its next run alone, as `canopy start KEY --persona` and `canopy plan KEY --persona` set it. A PR's URL sets its open review request's. |
| `canopy models` | The models OpenCode lists, and the agents `[runtime.models]` gives each; exits 1 when the list cannot be read or an agent's is not on it. |
| `canopy model KEY [MODEL]` | Sets the ticket's workers' model until `--clear`; `--agent planner` or `reviewer` for its others. MODEL must be one `canopy models` lists. No MODEL prints each agent's next model and where it comes from. |
| `canopy tick --dry-run` | One tick: the overseer plans, nothing is dispatched. Then `canopy decisions`. |
| `canopy chore install [NAME]` | Sets up a shipped example chore, replacing its prompt and table; no NAME lists them, marking those installed and those canopy now ships a newer version of. |
| `canopy chore diff NAME` | An installed example chore's prompt and agent: what canopy changed since the install, and what the operator changed. Read it before installing again, which loses the edits. |
| `canopy chore install NAME --merge` | Merges what canopy changed in an installed example chore's prompt and agent into the copies, keeping the operator's edits and the table; writes nothing on a conflict. |
| `canopy chore try NAME` | Runs a chore now, in the foreground, and records the run, so the operator sees its findings in `canopy status` and the web UI. Suggest `--no-record`, which records nothing, only while a new prompt is first being drafted. |
| `canopy chore history NAME` | A chore's runs, newest first, with what each found; `--run ID` one in detail. |
| `canopy loop [--dry-run] [--every MINUTES] [--ticks N]` | The loop, in the foreground. The operator runs this. |
| `canopy daemon start [LOOP OPTIONS]`, `stop [--wait]` | The loop, detached; output in `.canopy/daemon.log`. `stop` refuses while runs run; `--wait` stops it once they end. The operator runs these. |
| `canopy daemon status` | Whether the detached loop runs, since when, and where its output is. |
| `canopy init [--provider NAME] [[NAME=]URL...]` | Sets up a workspace here and its private config; adds and syncs URLs. |
| `canopy workspace sync [--dry-run]` | Converges `repos/` on the map and each pool on its declared size. |
| `canopy workspace add [NAME=]URL...` | Adds repositories to the map by clone URL, then syncs. |
| `canopy notify test [SINK]` | Sends a test message to every notification sink, or one. Changes nothing. |
| `canopy notify events` | Lists every event name a sink's `events` can match, example fields, and which sinks take it. |
| `canopy skill [NAME] [--install [DIR]]` | Prints this skill's SKILL.md, or with NAME one reference (`canopy skill attention`); `--install` saves the whole skill in `DIR/canopy/`, `~/.agents/skills` by default. |
| `canopy attach REF FILE [--name NAME]` | Gives a ticket's, `task:N`'s, or `epic:N`'s runs a UTF-8 text file (stdin with `-`), read as data. A ticket no tick has seen takes one too, for its first run. |
| `canopy detach REF NAME` | Removes an attachment: later runs lose it, a running one keeps its copy. |
| `canopy epic submit TEXT` | Hands canopy work that spans several tickets, `--member KEY`, `--branch`, `--pr` for work already under way; `epic add epic:N KEY...` and `remove` set its members, `epic list` lists them. `canopy plan epic:N --approve` approves its plan, `--keep KEY` or `--keep-all` keeping members' approved plans the change would hold. `epic revise epic:N` asks for a revision for what merged and was found. |
| `canopy exploration open PROMPT` | One budgeted round drafts a question and stopping rule, identifies gaps and proposes sources. Use `--scope` with opening sources for this too. Only the signed-in operator can accept the draft, edited or unchanged. |
| `canopy exploration open QUESTION --source NAME=PATH` | Start with a defined question. Repeat for files, directories or public HTTPS addresses. Use `-` for stdin, `--every`, `--rounds`, `--usd`, `--until`. No round starts at `capacity.max_explorations` 0, the default. |
| `canopy exploration add exploration:N NAME=PATH --why TEXT` | Propose another source. Eight slots including rejections. Each needs Yes or No in the web UI, even one named at opening. Every undecided proposal holds the next round. A page can be refreshed or checked daily after Yes. |
| `canopy exploration list` | List explorations and outstanding decisions. `canopy exploration budget exploration:N` sets the budget. |
| `canopy exploration edit exploration:N --question TEXT --until TEXT` | Change either or both in your shell. Use `--clear-until` to remove the rule. Like advice, this makes a round due within budget. A running round finishes on its old wording. `show` dates each wording. |
| `canopy exploration files exploration:N [--round N] [--source NAME] [--all]` | Shows which files the round received, which it reported using and what was left out. Defaults to the latest round and three names per group. `--all` lists every recorded path. Leaves the read mark alone. |
| `canopy exploration fresh exploration:N research=30d` | Or give `--fresh research=30d` at opening. Repeat per source. Ask for one reminder when its oldest file passes 30 UTC days since canopy first saw those bytes or an earlier first line `Fetched: YYYY-MM-DD`. A checkout can reset the modification date. `research=off` clears the limit. |
| `canopy exploration snooze exploration:N research=7d` | Put off the reminder for this copy for seven days. Check the numbered claims in the brief. Only you update the source. |
| `canopy reply exploration:N [TEXT]` | Advice makes the next round due now or after the running round, skipping the interval. It answers you and counts against the budget. Advice reopens stuck or done work within budget. Omit TEXT or use `-` for stdin. |
| `canopy stop exploration:N` | No round of the exploration starts again; a running one finishes. `canopy show exploration:N` shows its question, budget, rounds, your advice with each answer, and what its brief changed since you last read it. |
| `canopy exploration brief exploration:N` | Prints the exploration's brief, what it thinks now, and marks it read. `--peek` reads without marking; `--version N` prints an earlier version. |
| `canopy archive DIR [--conversations]` | Exports every plan, with its prompt, approval, and your comments, into DIR, for a private repository of plans. |
| `canopy doctor` | Checks what a first tick needs (config, git, treehouse, the runtime, clones, sinks, sandbox), with a fix for each; `--json`. |
| `canopy health [--days N]` | How ticks and runs ended, the newest failures, what the guards refused, and run times against timeouts; `--json`. |
| `canopy spend [--days N]` | What agent runs cost per day and kind, and the ticks by what they bought; `--json`. |
| `canopy sessions [WORDS]` | The agent runtime's sessions outside canopy, newest first, with the command that reopens each; `--canopy` for canopy's runs'. |
| `canopy agreement [--days N]` | How the harness's phase table agreed with the overseer's decisions, by row and pattern (M38); `--json`. |
| `canopy cards [--days N]` | How often runs' progress cards went stale, per role; `--json`. |
| `canopy latency [--days N]` | How long an external event (a comment, a review, a check) waited for the tick that acted on it, each kind of event to the run that answered it, and each kind of run from its tick's start to its ask, and from its ask and from the event to its start; `--json`. |
| `canopy orientation [--days N]` | What runs spent before reaching their work, per role and repository; `--json`. |
| `canopy tool-results [--days N]` | What tool calls returned into runs' context, per role and tool; `--json`. |
| `canopy plans [--days N]` | How ticket plans were approved, by the level the planner was offered; `--json`. |
| `canopy checklist [--days N] [--repo NAME]` | How worker runs answered each checklist item: see [checklists.md](checklists.md). |
| `canopy trial report AGENT` | Compares each arm of a model trial under `[runtime.trials]` with its control. |
| `canopy gc --dry-run` | What canopy keeps of its history and what a retention pass would remove. `--vacuum`, `--git`, and `--caches` act; the operator runs those. |
| `canopy sandbox setup`, `check` | Installs what sandboxed runs need, and checks the sandbox holds on this machine (docs/SANDBOX.md). |
| `canopy secret [--rotate]` | Prints the web UI's sign-in secret, making one first; `--rotate` signs every browser out. |
| `canopy completion SHELL` | Prints the shell completion script for bash, zsh, or fish. |
| `canopy mcp [--workspace DIR]` | Serves `status --json` and the read-only reports (`waiting`, `health`, `spend`, `decisions`, `show` of a run or chore, the memory listings, `config show`, `agents`) as MCP tools over stdio, for the operator's own agent harness, the read-only `explorations` tool and one tool that acts, `act`, with `pause`, `resume`, `start`, `stop`, `reply` and `explore`. Add it with `claude mcp add canopy -- canopy mcp --workspace DIR`, and keep the harness asking before each `act`. It serves nothing inside canopy's own ticks and runs. |
| MCP `explorations` | Omit arguments to list or pass `{"id":1}` to show one. Data only. No preview, page body or read mark. |
| MCP `act` for explorations | Only at the operator's request, e.g. `{"verb":"explore","exploration":{"action":"open","prompt":"Look into checkout"}}`. Scoping defaults on. Other actions take numeric `id`. Use `edit` with `question` or `until`, `propose` with `source` (name, kind, absolute path or HTTPS address in path, reason), `budget` with `rounds` or `usd`, or `refresh` with `source_id`. Use `reply` and `stop` with `ref` as usual. Never decide or accept for the operator. |
| `canopy --version`, `canopy --help` | As usual; `canopy <command> --help` for options. |
