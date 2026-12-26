# Connectors

Part of the canopy design, normative like all of it: the programs that read the tracker and GitHub into the journal,
and what canopy derives from what they read. Sections are numbered across the whole design; the [README](README.md)
has the map. Previous: [Review replies](REVIEW_REPLIES.md). Next: [Personas](PERSONAS.md).

## 30. Connectors

D003, D008. An overseer re-reading the tracker and GitHub every tick mostly reads what has not changed, and once the
queue settles that is most of canopy's spend (MEASUREMENTS 2026-10-15). So deterministic programs read the world into
the journal, the overseer decides from it, and the harness checks the overseer's claims against it (§7).

A **connector** is a deterministic program that reads one source and prints what it saw as JSON lines. canopy runs it,
validates and bounds each line, and records it as an **observation**: a dated copy of a fact about the world. Authority
stays with the source (§4 principle 1, §22): an observation says what a connector saw and when, never what is true now.
Rejected: the harness calling the APIs (D003, TRUST_MODEL T2: the process that holds the journal and enforces the
guards never opens a connection or reads a token); an agent as the connector (a model run as a poll, against §4
principle 4, printing a claim, not an observation); MCP servers driven from Python (a client in the harness, and their
credentials with it).

There is at most one source of each kind, `tracker`, `vcs`, `artifacts` (an artifact store's comment feed, §38), and
`slack` (the operator's replies in the Slack sink's threads and mentions of its bot, §20), each a command run with no
shell (§20). Every `connect.*` key is private (§12, TRUST_MODEL T7), since each runs a command with the operator's
credentials. A `tracker` source is required, with no default, since the harness never branches on `tracker.provider`
(§17): the overseer reads no tracker itself (§13), so it could do nothing with a ticket no source observes. The `vcs`
source defaults to canopy's own (§29), so PRs are observed with nothing configured. canopy's connectors, for GitHub
(`vcs`, and GitHub Issues as a `tracker`), Jira Cloud (only at the site the operator names), and Slack, are uv
workspace members importing nothing from canopy (§5), each holding its own credentials (TRUST_MODEL T2).

### The contract

On stdin, one JSON object naming what to observe, and a connector reads only what it is given: the tracker query, the
tickets the state block lists (§6 step 4), and the follow-ups not yet seen closed (§18); the PRs the loop follows (§21,
§29) and any last observed open, so none stays open unread; a review watch's search (§21), whose PRs it reads as facts
alone, no title, text, or diff, and a PR the search no longer returns leaves the journal; a feed's cursor; or the sink's
threads and the `operators` whose replies alone it prints.

A merged or closed PR leaves routine polling after a short grace period. Its last terminal state still serves the
ticket's local completion rules. Dispatches and reviews check the age of what they read. A run, review query, or
operator request can bring the PR back. A live dispatch refused for age asks for a bounded reread. Repeated refusals
can ask for another after a pause.

On stdout, one JSON line per observation, naming its
kind, and last an `end` line naming what the run read whole, every page of it (REQUIREMENTS R1), or for a feed the
cursor its next run reads from. The output determines what is recorded. A poll also needs each connector to exit
successfully before a tick can take its read. A connector of the operator's own speaks this same contract.

- Ids, states, times, and bounded text; never logs, diffs, PR descriptions, or a credential.
- A tracker source is asked for the tracker epic of each epic due a plan run too, whose text that run reads (§43).
- CI is observed by named context, never the combined status, which read green PRs as pending (MEASUREMENTS 2026-10-15).
- A kind the source does not own is skipped, so one source's program never writes another's facts. Unknown kinds and
  fields are ignored, so a newer connector works with an older canopy.

### Validating, and the tick

Each line is validated against its kind (D026), as §29's reads are. Text is cut and marked, as a tracker comment's is
(§22); a field whose cut would change what it says, such as an id or a state, refuses the line, which leaves its
subject not whole this run, so a line canopy could not read never looks like a review or a check gone. A run with no
`end` line records nothing: without it, canopy cannot tell what is missing from what is not there. A subject read whole
has its observations replaced in one transaction, so what is gone from the source is gone from the journal; one not
read whole keeps its old rows and their age. A feed is never read whole: each change is read once, past the cursor,
and a refused one holds the cursor before it, so none is missed. The connector moves no cursor and records no decision.

Comments are observed once each, the workers' marks (D069) read in code, and each is recorded in its ticket's
conversation when first observed (§22). What a `slack` source reads is no observation: a reply from one of its
`operators`, on a ticket canopy knows, is the operator's message, recorded as `canopy reply` records one, once per
Slack message (§22, TRUST_MODEL T1); the harness checks the id against config in code, whatever the connector printed,
and a dry run records none (D036). A `tracker` source's `operators` are tracker account ids: a comment one of them
wrote on a private ticket since its latest start, without the workers' marks, is recorded the same way when the source
first observes it (§22), in a dry run too, since the source reads each comment once.

A comment whose whole text a pattern of `connect.ignore_comments` matches, such as a sign-off required of every
reviewer, is observed and marked ignored, on a ticket or a PR: no feedback, in no conversation, and shown to no agent,
until no pattern names it; a review so marked still holds its state. The key is private, as the workers' marks are
(§8): a shared file must not pick whose words go unread.

In §6 step 3, after the reconciles, the tick reads its sources side by side or takes the observations of a whole poll.
A poll cut short, or one with a source that failed or read short, cannot stand in for a tick. The `vcs` read is §29's
reconcile read.
a tick whose reconcile failed runs none, and a dry run observes as a live tick does. A source that fails, or reads less
than it was asked, keeps its previous observations and raises the harness's `connector_failed` (§14), naming what was
not read, each tick until a run reads everything. A tracker or VCS reader that reports a rate limit in its output
names when it lifts. The journal bounds the hold, records each skip, and raises one item for the episode
with the time it lifts. The overseer's view of the list leaves these items out. The tick goes on:
what was not read ages until it is stale (below), when the harness waits on it and no dispatch rests on it (§7, §37).
Open: whether one failed run should raise `connector_failed`, or only one that leaves an observation stale.

### What the overseer is shown

- Each subject the state block shows (§6 step 4), a ticket or one of its units, is `fresh`, read whole within
  `connect.max_age_minutes`; `stale`, past it or never read, naming what; or `unobserved`, when no source covers it.
  The overseer reads neither world itself (§13): a candidate resting on a stale or unobserved subject is the
  harness's `wait` and is not listed to it (§37), and no dispatch rests on a stale subject (§7).
- Every ticket the block lists or the query returned is a candidate or not by its observed labels and state, decided
  in code (§17); one that is not is shown by key and why, with none of its text (TRUST_MODEL T7).
- A candidate shows what the overseer decides from, its body only until its first unit and its items only past their
  cursors (§7). The harness marks in code whether each comment's author is an authorized replier and whether it is a
  worker's (D069), and whether each review item's author is trusted (D089).
- A review item's text is shown once, on the first live tick closed `ok` whose overseer decided the ticket with it
  listed, and not while the subject can only wait; after that it is listed by number and marks, and one tool (§27)
  reads it again. Rejected: moving the cursor on a wait, which loses feedback.
- Each subject shows the rows of §7 the derivation found holding (below), which the overseer may overrule, and each
  query its result as its source last read it whole (§7, §21). It shows a fixed number of new items, oldest first, and
  counts the rest, which stay new (§35).

### The derivation

D008 moves a rule from the prompt into code one at a time, on a measurement against the `decisions` corpus (§37). Each
tick the harness derives, from the observations and the journal, what §7 and §14 derive: the candidates (§17), each
ticket's and unit's phase, its next action and the actions a choice allows, and the attention reasons; and for each of
the operator's review requests (§21), whether §37 would start its review, wait, or end it. A subject that depends on a
stale or missing observation is derived as stale and counted apart, never as a disagreement. It records every row of
§7 that held, as §7 has no order yet, beside the phase the overseer left each subject at, and agrees when that phase is
one of the rows and the overseer's decision one that row allows, or a `wait` beside an attention item that stands on
the ticket (§14); a request agrees when the overseer started, waited on, or ended it as derived. The overseer is shown
a ticket's (above), not a request's; by itself it changes no attention item, cursor, phase, or guard.

### Checks that are not CI

Some contexts are not CI: a deploy approval or an ownership sign-off stays pending until a person acts, and a merge
queue's is never green on an open PR. Counted as CI, one holds a green PR at `ci_running` and never raises
`needs_reviewer`. So each repository gives such a check a role in the map (§18), which is shared, a fact about the
repository that runs, spends, and authorizes nothing (TRUST_MODEL T7): `human`, `merge`, `rollup` for a job that only
fans the others in, `advisory` for one that only recommends, such as an optional test pending until someone runs it,
or `ignore`; every other is `ci`. It names a check exactly or by a pattern, an exact name first, then the most
specific pattern, though one that catches a CI job hides it red. A non-CI check never holds a unit at
`ci_running`, makes it `ci_red`, has to pass, becomes a feedback plan's item, makes a waiting one stale, or counts a run
on the CI report (§11). A `human` or `merge` one is a gate: the overseer is shown it apart from CI, and
`needs_reviewer` and `ready_to_merge` name one pending or failed, so the operator, not a worker, sees to it; what a
gate says of itself, its writer's text, is shown to the operator alone and read by no agent. An `advisory` one is
shown apart from CI too, pending, passed, or failed; pending it asks nothing, and failed it is named as a gate's
failure is, unless the map counts its failure as CI's: then it fails as CI does, though pending it still holds
nothing. A failure is the operator's by default, as a recommended test may fail for reasons no code fix answers. A CI
check the map requires holds a unit at `ci_running` until it reports at the head, so CI not yet started is not green;
once every check it requires has completed there, the build has given its verdict, and a check pending beside them,
as an aborted build leaves its stages, holds nothing. A unit held at `ci_running` with nothing at its head changing
for an hour, by a check that is not CI, a required one misnamed, or a build aborted, lost, or never started, raises
`check_stuck` (§14): it only asks, and the role stays the operator's. The map names the exceptions, not the CI: a
job left off a list of CI would hide a red build, while a check left off this one holds a PR where the operator sees
it waiting. Rejected: branch protection's required checks (reading them needs admin, and one can be the human check);
a time past which a pending check counts as human (a slow build crosses any threshold).
