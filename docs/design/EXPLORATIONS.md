# Explorations

Part of the canopy design, normative like all of it: a question the operator opens for canopy to research over days
or weeks, round by round, in a brief it keeps and revises. Sections are numbered across the whole design; the
[README](README.md) has the map. Previous: [The comment on a done ticket](DONE_COMMENTS.md). Next:
[Whether a change helped](EVALS.md).

## 47. Explorations

REQUIREMENTS R31, ROADMAP M78: rounds are off until the operator raises `capacity.max_explorations`, which
waits for their live check.

An **exploration** is a question the operator opens in their own words, with the sources to read, how often to work,
a budget, and when to stop. canopy works it in **rounds**, one agent run each, and keeps a **brief**: what it thinks
now, the candidate answers with the evidence for and against each, the open questions, and the dead ends with why.
The operator drops in, reads what changed, and leaves advice; otherwise it works alone, and speaks up only when it
has something to say. It is neither a task (§36), which runs once for each word of the operator's and may write
code, nor a chore (§19), which config defines and which reports findings about the world rather than refining one
answer. Like a task it is private (§22): nothing of it touches the tracker.

### Opening

The operator opens one with its question and its sources, and may set the time between rounds, a budget in rounds
and in dollars, and a stopping rule in words; `exploration:N` names it afterwards (D075). Opening authorizes the work.
Only the operator's channels write it, refused inside a tick or any
agent's run (TRUST_MODEL T1), and the same holds for advice, a change of budget, a stop, and the mark that the
operator read the brief. The operator's shell and local MCP session may open and steer one. Its
question, stopping rule and advice are the operator's instructions; everything a round reads, and
everything an earlier round wrote, is data. An exploration never reaches the overseer, so no tracker or PR text
reaches one through it.

With only a prompt, or with `--scope` and any opening sources, the first round is a **scoping round**. It pays
the usual cost and has the usual single result tool. It may start with no text. It gets the prompt, advice and
the same selection of accepted files as any round, and the number of places left. It returns no brief. A structured
draft holds a question, stopping rule, gaps and zero or more specific proposals with reasons. Remembered addresses
are unverified. Reject an invalid set together. A draft counts as progress. A failed attempt needs fresh input to retry.
An accepted report waits indefinitely for the signed-in operator to accept the wording, edited or unchanged.
Advice, budget and edits cannot release that hold. Source decisions are independent. A CLI question with sources goes straight
to research unless asked to scope it. MCP openings default to scoping. With sources, the operator can specify `scope: false`.
Existing explorations have no draft to approve.

### A round

A tick starts a due round in code, as it starts a task (§36); a dry run starts none (D036). A round is due when the
exploration is open, none of its rounds is running, and either the time between rounds has passed since the last one
started or there is new advice, wording, an approved source or changed page text. Code allows one round per
exploration at a time and at most `capacity.max_explorations` rounds at once, 0 by default. It checks the budget
against the journal at each start.
An exploration whose rounds have reached their bound, or whose rounds' recorded
cost has reached its dollar bound, is spent, and starts no round until the operator raises the budget. A round that
reported no cost still counts as a round, so the bound in rounds is the one that always holds. A round a guard
holds waits.

After a successful round with no new read or change that counts, canopy compares the next selection before
spending a round. If the same paths from the same sources would supply the same bytes, with no new advice or
edit or new duty, it stops as stuck. A file taking its turn or a different candidate to test counts as
different input. Finishing all the tests or the passage of time alone buys no retry.

A round is a chore's run (§19) in every way its lifecycle cares about: the chores' command, started detached in a
directory of the exploration's own, with a timeout and no lease, branch, or push, counted within `capacity.max_chores`,
and closed by reconcile when its process dies. Its agent is its own, `canopy-exploration`, whose one tool is its result
(D133): a round reads the operator's own files, so nothing it could call may carry what it read anywhere (TRUST_MODEL
T6). Rejected: a run table of the rounds' own, a member of every closed list of run tables for a lifecycle the chore's
run already has.

A **source** names a file, directory or HTTPS address, its origin, proposer and reason. There are eight slots,
including rejected proposals, so a name in a citation always means the same thing. Even opening sources start
undecided. Earlier openings retain their authorization. One pending proposal holds every new round. Attention
says how many decisions wait and reveals nothing of the sources. A round already started finishes on its own
snapshot. A Yes counts as an edit for scheduling and a concurrent result cannot conclude the new work.

A **page** is one exact ASCII HTTPS address (up to 1,000 characters, default port, no credentials or fragment).
Canopy checks it on Yes, on request, or once a day if asked while open. A live tick with capacity checks at most
one due page before dispatch, including a first copy delayed by the host limit. One host gets one attempt per
minute per journal, one source at most 1,000 attempts. Each has 15 seconds in a separate process, three seconds
per socket operation. It reads only the origin's robots.txt (64 KiB, Python's robots rules, wait at least a second,
decline waits over five) and the approved page (512 KiB, uncompressed UTF-8 text/plain or text/html). It follows
no redirect. Even a same-host target needs a fresh decision if new and eligible. There is no search provider.

Keep just the latest usable text in the private journal, up to 128 KiB after extracting HTML text. Record each
attempt with times, before and after SHA-256 of the text and line counts on change. Failure leaves the last good
copy intact. Only a changed copy brings work forward. A page enters the rotation as `page.txt`, under the same
bounds. Changed pages go first and stay marked until a round receives their text. Attention counts changes
and overdue daily checks without naming the pages. No round sees an address as a tool it can call.

Before each round canopy copies each accepted local source,
up to 400 files apiece, 512 KiB each and 16 MiB in all, into that directory, records what it copied by content,
puts the copies' text into the round's message,
marked as somebody else's, and removes them before the agent starts. One message holds 256 KiB of source text, so canopy
gives a round whole files. After changed pages and files named in advice, those earlier rounds used least and
then those that waited longest go first. Canopy names or counts
for it every file it was not given: a cut never reads as the whole, and a source larger than one round is read over
several. Rejected: a tool that returns the copies by name, a second tool for the agent to be steered through, until one
round's text proves too little. What is not plain text, and what is past the bounds of the copy, is left out and
counted. A source that cannot be read is named to the round and shown with the exploration; when none can, no run starts
and the exploration is stuck. The agent never chooses what is copied.

`exploration files` and the page read one round's snapshot and its own reported reads, including repeats. They
separate files given, reported used, waiting and too large. Entries skipped before hashing leave counts alone,
by reason where recorded. A skipped directory counts once. Looking at files leaves the brief's read mark alone.

canopy counts UTC days from the first round that saw these bytes at this source and path, even if the file had to
wait its turn. A copy or checkout can reset the modification date, so canopy shows it for context only. An exact
first line `Fetched: YYYY-MM-DD` can move the date earlier. The round gets today and each file's age, and puts a
claim the leading idea rests on in open questions if its support is old. A citation shows the age today of the
last read by that version. A source shows its oldest file in the latest copy.

Each round takes one step of its own choosing, the most valuable it sees, and says which and why, on a prompt of
canopy's own that sets the operator's words apart from everything else, which is data.

### The brief

The brief is structured, not free text: a paragraph of what canopy thinks now, naming the leading idea and how
confident it is; candidates, each a claim with the evidence for and against it; open questions; and dead ends, each
with why. canopy renders it for the operator, keeps every version, and shows what changed between any two. A round
sends the whole revised brief in its result, and canopy adopts it as the next version only if it holds to rules
checked in code, the same ones the agent is held to while it can still put a refusal right (§13). A revision
refused leaves the brief as it was. Rejected: a file the agent edits, as a planner's (§25), which would leave every
rule below to a reading of its prose.

Each rule answers one way an exploration goes wrong:

- **Circles.** What a round rules out stays ruled out: canopy remembers every dead end's name, and no candidate may
  take one. A candidate leaves the brief only by becoming a dead end, with why. An idea ruled out comes back only as
  a new candidate under a new name, which the digest shows as added, so nothing returns quietly. A leading idea
  that keeps going back to one it left leaves the exploration stuck.
- **Drift.** The question is canopy's line, never part of what a round revises. Every piece of evidence cites a
  file of a named source that some round reported reading, and a reported read is of a file whose text canopy gave that
  round.
- **Bloat.** Each part is bounded, and so is the whole. Near the bound, a round that revises it must
  leave it smaller; dead ends may then leave the brief, their names still remembered.
- **Repeats.** canopy keeps what each round reported reading, by content. A round is told what was read, what it
  yielded, and which files have changed since; a read of unchanged content is recorded as a repeat, and counts as
  nothing new.
- **Self-deception.** While an idea leads, canopy asks a round to try to refute it. Once it holds against the
  files given, the duty passes to the next candidate yet to hold against those files. Editing the question
  or stopping rule invalidates previous tests. A report testing the leader remains valid, but cannot discharge
  another candidate's duty. A refuted idea no longer leads. canopy checks that the attempt is there. Its
  quality is for the operator to judge.

A test that relies on an earlier result for the leader cannot extend automatic work. A quiet test can pass
the duty on within the same three-round limit. If it changes the brief, adds a read or answers advice,
canopy keeps that work and asks for direction. After an early pause, new input gives the exploration
one follow-up within its budget. It must finish or wait again. A skipped attempt cannot reset the limit.

What a round did is typed, never read out of its prose. A run of rounds that bring nothing new that canopy counts, no
file not read before, no evidence, candidate, or question added or closed, the leading idea and its confidence as they
were, leaves the exploration stuck, and the reason says which it was: rounds that failed or were refused, or rounds
that found nothing new, and how many were which when both. So a broken setup is never heard as quiet. An exploration
is **stuck** when it cannot go on without the operator: a round said so, with its question; no source could be read;
or a rule above stopped it.

A round that needs the operator asks one question, says why it matters, and gives two to four likely answers
with what each would change. The page and `canopy show exploration:N` show it whole, once, above the history
while it waits. Older questions keep their place on their rounds. All of this is model text, separate from
canopy's reason and absent from attention items. When canopy itself stops a repeat before another round can
ask, or three successful rounds run out of news even as files change, it asks for new information or a
narrower question in its own words. Neither case calls another agent. A question without the explanation,
as an older round gives it, still stops work at once.

### Advice and edits

Advice is a reply to the exploration (§22). It makes the next round due at once within the same budget.
The page and `canopy show` give each question the journal id of its round. The reply must name this id.
Canopy checks the current question and links its reply in one transaction. When a round gets that advice,
it sees the question and possible answers as data in the history. Only what the operator wrote is advice.
An example answer never fills or sends a reply. No reply grants a source, changes a limit or starts a run
outside a live tick. The original limit of twenty messages per round applies in order, even to a reply.
A retried web form sent before the question cannot answer it. A question canopy asked stays beside its reply.
A prompt missing the history needed for an answer leaves the exploration stuck without spending a round.
A round answers each message it was given, in a sentence canopy keeps beside the advice. A result that
leaves one out is refused. If the round reports done while other advice waits, the exploration stays stuck
until the operator acts. Advice reopens an exploration that is stuck or done; one that is spent waits for its budget,
and one the operator stopped stays stopped.

An edit has the same effect on when work resumes. A running round finishes on the old wording and counts, but
cannot end work on the new wording. The next round gets both to reconsider the same brief under the same rules.
canopy keeps every wording with its date.

### Speaking up

The attention list (§14) carries an exploration's news under `exploration:N`. A change of leading idea or
confidence since the version last read raises `exploration_changed`. A conclusion or spent budget raises
`exploration_ended`. Reading the newest version clears either. Only the operator can mark it read.
An `exploration_stuck` item stays until they reply, edit or stop it. No item quotes the question, a round or a file.

For an open or stuck exploration the operator can set a limit per source. Past it, one `exploration_source_stale`
item names the source and its age and numbers the current claims citing it, leading idea first. It stays until a
round sees no file over the limit. The operator can put it off for this copy or remove the limit. No reminder
starts a round or renews a source.

What is new since the operator last read is a digest canopy builds in code from the versions between. No model
writes it (D035), and no round decides whether to speak.

### Ending

A round may report that the stopping rule is met, with its conclusion, or that it is stuck. It reports done only
saying the rule is met, with the brief's final version, so the last version is the conclusion; the operator's advice
steers a round and never relaxes the rule. Either can only end rounds sooner: nothing a round reports starts one,
extends the budget, or reopens an exploration. A stop is the operator's and final; nothing is deleted, so the
versions, the rounds, and what they cost stay to read.

### Trust model changes

TRUST_MODEL T1, T3, T6, and §7 hold them, each added with the code that makes it true (ROADMAP M78). The one to
read first is T6: what a round reaches, and the one place its sources' text goes.

### Open

ROADMAP M78 holds the stages after this one, and what the operator has yet to settle.
