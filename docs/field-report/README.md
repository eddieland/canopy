# Field report: what others build in canopy's space

Dated 2026-12-23. It compares canopy, as of [6a195ec](https://github.com/eddieland/canopy/commit/6a195ec), with other
tools and says what to take from them. It adds to `docs/PRIOR_ART.md` and does not repeat it. Nothing here is built or
decided.

- [PROMPTS.md](PROMPTS.md): a ready-to-run prompt for each idea ranked below.
- [MILESTONES.md](MILESTONES.md): four proposed milestones, not on the roadmap until you accept them.
- [REPORT_IDEAS.md](REPORT_IDEAS.md): ten ideas for canopy's reports, written first for the reports session.

## One-page summary

**Keep canopy for the ticket loop. Try Paseo beside it for two weeks for interactive and phone work.** Do not run
canopy's workers on Paseo.

**Is canopy still worth it?** Yes, but for a narrower reason than you gave. I tested your three claims:

| Your claim | Verdict |
| --- | --- |
| It is tuned for you | True, and the strongest reason. No tool read has Jira intake, approved plans, attempt limits that never reset, and "never merges" together. |
| It holds a lot of your data | True. The value is that cost, ticket, plan, review, and CI are joined in one journal. A switch would lose the joins as well as the history. |
| Its reports show what no one else does | Partly true. Reports on plans, and on a run's cost joined to its ticket and PR, turned up nowhere else for one operator. Cost per merged PR is common. On three questions others are ahead: what happens after merge, how reviewer findings fare over time, and how much of a subscription is left. |

**The best case for Paseo** is stronger than `PRIOR_ART.md` says. A Paseo plugin already does much of canopy's job with
Jira: triage, optional plan first, a second agent's review, draft PRs, and CI follow-up that stops after three failed
pushes. With Paseo's phone app and live steering, that is a real alternative. You would still give up your history, the
joined reports, and limits enforced in one place, and you would take on a young plugin and a daemon that ships a
release about every two days.

**What to take first:**

1. **Hold new runs when the model provider is down.** Today an outage can use up the attempts of ticket after ticket.
   Several tools wait it out instead. [#2618](https://github.com/eddieland/canopy/issues/2618) has the design, and
   [#2655](https://github.com/eddieland/canopy/pull/2655), open, builds a narrower form, off by default: a run that
   crashed does not count.
2. **Record what is thrown away when a worktree goes back to the pool.** canopy discards uncommitted work and says
   nothing. Four other tools save it, or refuse to delete it.
3. **Stop re-running an `implement` that pushed nothing.** canopy records it as `done` and starts it again.

**What to refuse:** merging, one overall score, agents that can raise their own limits, and settings read from the
repository.

**How far to trust this.** Paseo's code and IBM's documentation for Bob's dashboard were read closely, though neither
product was run. About 30 other tools are marked **unchecked**. You asked for no more checking rounds, so [what is
unchecked](#what-is-checked-and-what-is-not) lists the gaps.

**Your decisions:** whether to run the Paseo trial, and which proposed milestones to accept.

## The closest tools compared

These are Paseo, IBM Bob, and the five tools whose loop or worktrees come closest to canopy's. "Partly" is explained
below the table.

| | canopy | Paseo | Copilot cloud agent | Robin (Open SWE) | oh-my-symphony | emdash | worktrunk | IBM Bob |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Starts from a tracker | Jira, GitHub | Partly | Jira, GitHub, Linear, Azure | Linear, GitHub, Slack | Jira, Linear, files | You pick each issue | No | No queue found |
| Fixes CI and answers reviews | Yes | Partly | Yes | Yes | Not checked | Shows them only | Shows them only | Not found |
| Attempt limit that never resets | Yes | No | None found | No, resets on a push | Not checked | None found | No agents | Not found |
| Can merge | Never | Yes | Desktop app can | Yes | Not checked | Yes, by hand | Yes, by hand | Not found |
| Plan approved before work | Yes | By plugin | By prompt, not from Jira | No gate found | Not checked | None found | No | Has a plan mode |
| Cost per run, kept | Yes | Shown, not kept | Partly | Yes | Tokens only | No | No | In its shell |
| Reports | 11 pages | By plugin | Yes, for managers | Yes | Some | No | No | Yes, Enterprise plan |
| Phone | Slack notices | Yes | Yes | Yes | Web page | No | No | None found |
| Sandbox | Opt-in | No, plugins can add one | On by default | On by default | Not checked | None found | None found | Optional |
| Hosted for you | No | No | Yes | No, you host it | No | No | No | Dashboard only |

- **Paseo, tracker:** the daemon has none. Its separate Hub takes GitHub and Linear, and a plugin takes Jira.
- **Paseo, CI:** an agent can subscribe to a PR and is woken by failed checks and comments, with no attempt limit found.
  Merge conflicts wake nobody.
- **Copilot, cost:** GitHub says you "generally cannot trace" credits to one session ([GitHub docs][gh-spend]).
- **Robin** is the renamed Open SWE. Its limits on fix pushes and comment wake-ups clear when the head moves or CI goes
  green ([source][robin-sit]).
- **oh-my-symphony** is the most active descendant of OpenAI's Symphony that I read. Its column is **unchecked**.

Others, from the first pass, **unchecked** unless `PRIOR_ART.md` covers them:

- **Desktop apps for many live agents** (Conductor, cmux, Superset, Vibe Kanban, Cline's kanban, Nimbalyst, Claude
  Squad): better than canopy for steering an agent as it works. None was found to follow CI unattended with coded
  limits.
- **Cloud agents** (Devin, Cursor, Codex, Jules, Factory, Amp, OpenHands, Rovo Dev, Sentry Seer): they run with your
  laptop closed, in a sandbox by default, and react to events in seconds. canopy takes minutes: a median of 5m22s from
  an event to its run on 2026-12-21, before the steps in [EVENT_TO_RUN.md](../EVENT_TO_RUN.md) meant to shorten it.
- **Gas Town:** many agents watching other agents, one of which merges. Its own README now sends users to a successor.

This field moves fast. Terragon shut down in February 2026, and Ona's cloud wound down in October after OpenAI bought it
(secondary). emdash now calls its app "Classic" and builds elsewhere. canopy depends on none of them.

## Paseo

`PRIOR_ART.md` surveyed Paseo on 2026-12-17. This is what changed or was missed, read at
[27d206a][paseo] (v0.22.4) and [Hub cdfc2cf][hub]. Nothing was run.

### Corrections to our earlier survey

- **Hub can follow CI, on its unreleased main branch.** A workflow can wait for checks, loop back to a fixing agent up
  to a set limit, and merge ([source][hub-ci]). It is not in v0.12.0 and not documented. It accepts GitHub and manual
  events only, so Jira would need a script of yours.
- **Paseo shows cost** per turn and per session for some providers, since 0.17.2. It keeps it as display text, so
  nothing can be added up.
- **Archiving a worktree no longer silently deletes work.** It refuses when there are uncommitted changes, unless
  forced. An agent may pass that force; only its instructions say to ask you first.

### The fair case for switching

[paseo-orchestrator][orch] is one developer's plugin, and its rule is "agents prepare, you decide". Its README describes:

- Jira tickets triaged, then started directly or planned first with your approval;
- a reviewer with fresh context, stopping after 2 rounds without approval;
- a draft PR, checked every 5 minutes without a model, that stops after 3 pushes in a row without green CI;
- replies that need judgment held as drafts for you to post;
- reviews of PRs where you are requested, prepared as a pending review only you can see.

Add what canopy will not have: a phone app, live steering, and a choice of 30 coding agents. If canopy did not exist,
this is where I would start.

### What you would lose

- **The journal:** every past run, plan, conversation, and review, and each report built on them.
- **Limits in one place.** Paseo itself has no spend, turn, or agent-count limit that I found. An agent can start
  another with looser permissions than its own ([source][paseo-tools]).
- **Trust lists.** Another plugin, [paseo-auto-fix][autofix], passes on review text whatever the author's role.
- **Never merging.** The plugin has an "Approve & merge" button for bot PRs, and Paseo's app can merge any PR.
- **Your own fit.** The plugin is version 0.0.0, needs macOS, and is shaped around its author's team.

### What you would depend on

One main maintainer, by their own account without outside funding. There were 173 releases on 124 days this year, six
with breaking changes. Pull requests from outsiders are closed by default. Three security advisories were found, one
critical and said to be fixed (secondary). The license is Apache-2.0, so a fork is allowed, but it is a lot of code for
one person.

### Paseo as a part of canopy

| Option | Verdict | Why |
| --- | --- | --- |
| Run it beside canopy for your own sessions | **Try it** | No code. It keeps its own worktrees, and the ports differ. |
| Send canopy's attention list to its phone app | Later, if the trial sticks | Possible through a plugin. Ticket text would pass through Expo's push service. |
| Use its relay to reach canopy's web UI | No | Only its desktop app can, and a paired client could then reach any local port. |
| Run canopy's workers on it | No | More possible than we thought, but it adds a second daemon, a new event reader, and a second place that holds run state. canopy also rules out a second runtime for now. |

**During the trial,** set a daemon password, and leave the relay and Hub off. Never open a worktree that canopy has
leased. Do not resume a canopy worker's session in Paseo: its agent definition may not be found there, and OpenCode may
then fall back to an agent that allows everything. That last point is inferred from the code, not tested.

**Suggested test:** keep Paseo if you open it on at least five of ten working days. If you mostly use it to answer
canopy from your phone, build a phone-width attention page instead.

## Do canopy's reports really show more?

You said canopy's reports give insights seen nowhere else except some enterprise tools. That holds for how things
connect, and not for most single figures.

**Not found elsewhere** in anything read, for one operator:

- how plans fare: approved as written, edited, or sent back;
- worker models compared by random assignment;
- a landed ticket's cost with the overseer and chores included.

"Not found" is weaker than "does not exist": most enterprise products could not be opened.

**Common elsewhere:** cost per merged PR (Waydev, Jellyfish, and Larridin, all secondary), spend by model or day, time
to first review, and merge rate by model, which Robin has.

**Where others are ahead:**

| Question | Who answers it | canopy today |
| --- | --- | --- |
| Did merged work hold up? | Cursor's readiness report counts reverts within 14 days. Robin measures how far the merged patch moved from the agent's first one. | Never looks at a merged PR again |
| Are the reviewer's findings acted on, and is that improving? | GitHub shows an address rate by severity. Cursor publishes one for Bugbot. | `canopy review noise` has the counts, in the terminal, with no trend |
| Will my subscription last until it resets? | Paseo and emdash | Dollars only |

### IBM Bob

Bob's dashboard, Bobalytics, is mostly for managers. This comes from [IBM's documentation][bob], read 2026-12-23; the
product itself was not seen.

- It needs the Enterprise plan. It shows spend against a budget, tasks done, AI-written lines, and active users against
  seats, for a person, a team, or the organization.
- Its headline "Bob factor" mixes the share of lines Bob wrote with tasks per person. It has no term for cost, tests, or
  merges. In canopy, where agents write nearly every line, it would sit near 100% and tell you nothing.
- In an outside test (Vals AI, 2026-12-17, secondary), 15 of Bob's first attempts failed the target tests, and in 14 of
  them Bob reported a pass. That suggests a better question for canopy: did "passes" mean passes? (idea 11 below).
- For one operator, canopy already has the useful parts: budget, daily spend, and task history.
- Bob has three things canopy lacks: a landing page about your own day, a personal time-of-day view, and boards you pin
  yourself. A fourth, a written digest of what changed, canopy gained with
  [#2842](https://github.com/eddieland/canopy/pull/2842). Bob's editor can also turn your PRs and tasks into a weekly
  update or a self-review ([changelog][bob-log]).
- Nothing in the documentation ties spend to a merged PR or a ticket, or reports on review rounds, CI, or plans.

So canopy's reports suit one operator better than Bob's: Bob measures use, and canopy measures what the work led to.
Your claim holds against Bob.

## The ranked list

Ranked by value to you against effort. Each has a prompt in [PROMPTS.md](PROMPTS.md). **You decide** marks work that
touches trust, security, or permissions, or gives the loop a new action. S is about a day's PR or less, M is several
PRs.

| # | Idea | Value | Effort | Seen in | Fit |
| --- | --- | --- | --- | --- | --- |
| 1 | Hold new runs while the provider is down | High | M | Gas Town, Terragon, Nimbalyst, Conductor | Limit in code (T3). **You decide** |
| 2 | Record what a returned worktree threw away | High | S | Paseo, worktrunk, Superset, Claude Squad | Paths only, never contents |
| 3 | Stop re-running an `implement` that pushed nothing | High | S | Automattic's Symphony fork, Sentry Seer | T3 |
| 4 | Try Paseo beside canopy for two weeks | High | S | This report | No code |
| 5 | Check the cost figures for double counting | High | S | agentsview, git-ai | Read-only. Every report rests on it |
| 6 | Give M77 a "whose turn is it" signal and a strict ready list | High | S | Gerrit, PR-Agent | Changes a draft milestone only |
| 7 | Watch merged work for reverts and follow-up fixes | High | M | Cursor, Robin, Jellyfish | Facts from git, no model |
| 8 | Keep workspace files off canopy's import path | High | S | canopy's own survey | Hardening (T7). **You decide** |
| 9 | Remove one worktree's record, not every missing one | Medium | S | worktrunk | Before M45 changes its default |
| 10 | Put the reviewer's record on the Reviews page, with a trend | Medium | S to M | GitHub, Cursor | For the reports session |
| 11 | Compare "pass" claims with what CI then said | Medium | M | Vals AI's test of Bob | Read-only. Measure first |
| 12 | Hold new tickets while many PRs wait on you | Medium | M | [A Neon engineer's loop][spray] | T3. Measure first. **You decide** |
| 13 | Order attention by what one answer releases | Medium | M | The same engineer | Read-only |
| 14 | Wrap up a run whose ticket closed | Medium | M | Symphony, Sentry Seer | New action. **You decide** |
| 15 | Do not count a repeated CI failure at the same commit as new | Medium | S to M | agent-orchestrator | T3 |
| 16 | Let the web UI listen on a Tailscale IPv4 address | Medium | S | Paseo | Listener rule (T8). **You decide** |
| 17 | Withhold environment variables you name from agents | Medium | S to M | emdash | T2, T4. **You decide** |
| 18 | Show how much of a subscription is left | Unknown | S to find out | Paseo, emdash | Only if your models run on one |

Notes on the top ones:

- **1.** A crash in the first seconds spends an attempt that never resets, so an unattended night can end with every
  ready ticket waiting on you. canopy only stops today if the overseer fails too.
- **2 and 3** are small and were already listed as gaps in `PRIOR_ART.md`. I checked both in the code: they are still
  open. The return is always forced (`src/canopy/core/treehouse.py`), and the push check looks only at commits
  (`src/canopy/runs/worker.py`).
- **7.** Jellyfish reports that 0.5% to 2.2% of merged agent PRs are reverted within 30 days (secondary). For one
  operator that is few PRs, so list them rather than show a rate.
- **8.** `python -m canopy` starts in the workspace's root, so a file there named like one of Python's modules could be
  imported in its place. canopy's tool servers already guard against this with `-P`; six other places that start canopy
  do not. A trial fix passed its tests here and was not kept.
- **9.** `git worktree prune` drops every worktree whose directory is missing at that moment. In a throwaway repository,
  one that came back could not be repaired. No such failure has been seen in canopy.

The ten in [REPORT_IDEAS.md](REPORT_IDEAS.md) are ranked there. Its first three are worth as much as ideas 5 to 7 here.

## Do not copy

- **Merging, or approving "safe" changes.** Robin, Hub, and Copilot's desktop app can merge by themselves.
  Copilot's own changelog lists a fix for merging a PR that had become empty.
- **Limits an agent can lift.** In Paseo an agent can force a deletion or start a child with looser permissions. Robin's
  limits clear when its own push moves the branch.
- **One score or grade.** The Bob factor and agentsview's letter grades hide what canopy can state as fact.
- **Settings in the repository.** worktrunk, Symphony, and Paseo read commands from it. A teammate could then configure
  your agents (T7).
- **Passing on anyone's review text,** as paseo-auto-fix does. canopy's trusted reviewers are the better design (T1).
- **Long-lived sessions fed by events.** Paseo's issues show turns lost and prompts repeated at a usage limit.
- **A model that judges outcomes inside canopy.** GitHub uses one to decide whether a comment was addressed. canopy has
  the recorded answers.
- **Team measures:** seats, rankings, share of AI-written code, hours saved. There is one of you.

## What is checked, and what is not

| Mark | What it covers |
| --- | --- |
| Checked by a second agent | The first pass on Paseo, desktop apps, cloud agents, worktree tools, tracker loops, and review queues. Of 194 claims, 136 held, 47 were corrected, and 11 could not be verified. This report uses the corrected ones. |
| Read once, in source | The deeper notes on Paseo and Hub, and on Copilot (GitHub's own docs), Bob's dashboard (IBM's own docs), Robin, emdash, worktrunk, and the Symphony family. I read paseo-orchestrator's README myself; its code had one partial reading. |
| Search excerpts only (secondary) | Waydev, Jellyfish, Larridin, Conductor, the Vals AI test, Bob's rows in the comparison table other than cost and reports, and most prices, dates, and user complaints. |
| **Unchecked** | Every tool in the "Others" list, though some first-pass claims about them were checked, and every report comparison outside GitHub, GitLab, and agentsview. |

- **Sites that were blocked during the research:** Hacker News, Reddit, and most vendors. You have since allowed IBM,
  whose pages were then read, and Hacker News and Amp, whose pages were not.
- **Not tried:** no tool was installed or run, Paseo included. "None found" means a search came up empty, not that a
  feature is missing.
- **canopy's own data was not available here,** so no figure in this report comes from your journal, except the
  event-to-run time quoted from [EVENT_TO_RUN.md](../EVENT_TO_RUN.md). Ideas marked "measure first" need it.

[autofix]: https://github.com/RoryDotGG/paseo-auto-fix
[bob]: https://bob.ibm.com/docs/ide/features/bobalytics
[bob-log]: https://bob.ibm.com/docs/ide/changelog
[gh-spend]: https://github.com/github/docs/blob/736ba06071b5d2c8f5fb6e1309cf69c1947bb98e/content/copilot/how-tos/manage-and-track-spending/monitor-ai-usage.md
[hub]: https://github.com/getpaseo/hub/tree/cdfc2cf
[hub-ci]: https://github.com/getpaseo/hub/blob/cdfc2cf/src/integrations/github/internal/wait-ci.ts
[orch]: https://github.com/oarbusi/paseo-orchestrator/tree/4d18148
[paseo]: https://github.com/getpaseo/paseo/tree/27d206a
[paseo-tools]: https://github.com/getpaseo/paseo/blob/27d206a/packages/server/src/server/agent/tools/paseo-tools.ts
[robin-sit]: https://github.com/langchain-ai/open-swe/blob/ce57f18/openswe/baby_sit.py
[spray]: https://github.com/neondatabase/website/blob/f08a865/content/blog/posts/we-let-a-software-factory-work-on-database-storage-for-a-month.md
