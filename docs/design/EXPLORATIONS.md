# Explorations

Part of the canopy design, normative like all of it: a question the operator opens for canopy to research over days
or weeks, round by round, in a brief it keeps and revises. Sections are numbered across the whole design; the
[README](README.md) has the map. Previous: [The comment on a done ticket](DONE_COMMENTS.md).

## 47. Explorations

Stage 1 of ROADMAP M78, off until the operator raises `capacity.max_explorations`; what the later stages add is
under Open.

An **exploration** is a question the operator opens in their own words, with the sources to read, how often to work,
a budget, and when to stop. canopy works it in **rounds**, one agent run each, and keeps a **brief**: what it thinks
now, the candidate answers with the evidence for and against each, the open questions, and the dead ends with why.
The operator drops in, reads what changed, and leaves advice; otherwise it works alone, and speaks up only when it
has something to say. It is neither a task (§36), which runs once for each word of the operator's and may write
code, nor a chore (§19), which config defines and which reports findings about the world rather than refining one
answer. Like a task it is private (§22): nothing of it touches the tracker.

### Opening

The operator opens one with its question and its sources, and may set the time between rounds, a budget in rounds
and in dollars, and a stopping rule in words; `exploration:N` names it afterwards (D075). The opening is the
authorization, as a task's submission is: only the operator's channels write it, refused inside a tick or any
agent's run (TRUST_MODEL T1), and the same holds for advice, a change of budget, and a stop. One is opened from the
shell alone, since it names paths on the operator's machine; advice and a stop come from the web UI too. The
question, the stopping rule, and the advice are the operator's instructions; everything a round reads, and
everything an earlier round wrote, is data. An exploration never reaches the overseer, so no tracker or PR text can
open, steer, or stop one.

### A round

A tick starts a due round in code, as it starts a task (§36); a dry run starts none (D036). A round is due when the
exploration is open, none of its rounds is running, and either the time between rounds has passed since the last one
started or the operator has advised since. Guards in code hold it (§4): one round per exploration at a time; at most
`capacity.max_explorations` rounds at once, 0 by default, which starts none; and the budget, counted from the
journal. An exploration whose rounds have reached their bound, or whose rounds' recorded cost has reached its dollar
bound, is spent, and starts no round until the operator raises the budget. A round that reported no cost still
counts as a round, so the bound in rounds is the one that always holds. A round a guard holds waits.

A round is a chore's run (§19) in every way its lifecycle cares about: canopy's chore agent, unchanged, started
detached in a directory of the exploration's own, with a timeout and no lease, branch, or push, counted within
`capacity.max_chores`, and closed by reconcile when its process dies. So a round can edit nothing, run nothing, and
fetch nothing (D077), and its only output is its result (D133). Rejected: an agent definition of its own, which would
widen what the loop's agents may do for a role the chore's already fits.

A **source**, in stage 1, is a file or a directory the operator names. Before each round canopy copies each one,
within bounds, into the round's directory, and records what it copied by content; the agent reads the copies, and
nothing else outside its directory. What does not fit is left out and counted, and the round is told, so a cut never
reads as the whole. A source that cannot be read is named to the round and to the operator; when none can, no run
starts and the exploration is stuck. The agent never chooses what is copied.

Each round takes one step, the most valuable it sees, and says which and why: read what it has not read, try to
refute the leading idea, compare candidates, prune, answer advice, or conclude. Its prompt is canopy's own: the
question, the stopping rule, and the advice it has not answered, as instructions; the brief in force, what earlier
rounds read and did, and the sources, as data to check and not to trust; and the duties below.

### The brief

The brief is structured, not free text: a paragraph of what canopy thinks now, naming the leading idea and how
confident it is; candidates, each a claim with the evidence for and against it; open questions; and dead ends, each
with why. canopy renders it for the operator, keeps every version, and shows what changed between any two. A round
sends the whole revised brief in its result, and canopy adopts it as the next version only if it holds to rules
checked in code. The agent is told a refusal while it can still put it right (§13), the harness checks the same once
the run ends, and a revision refused leaves the brief as it was. Rejected: a file the agent edits, as a planner's
(§25), which would leave every rule below to a reading of its prose.

Each rule answers one way an exploration goes wrong:

- **Circles.** A dead end stays a dead end, and no candidate may take a dead end's name. A candidate leaves the
  brief only by becoming a dead end, with why. A leading idea that returns to one it left, twice, leaves the
  exploration stuck.
- **Drift.** The question is canopy's line, never part of what a round revises. Every piece of evidence cites a
  file of a named source that some round reported reading, and a reported read is of a file canopy copied for that
  round.
- **Bloat.** Each part is bounded, and so is the whole. Past four fifths of the bound, the next round must come back
  smaller.
- **Repeats.** canopy keeps what each round read, by content. A round is told what was read, what it yielded, and
  which files have changed since, and a read of unchanged content is recorded as a repeat.
- **Self-deception.** While the brief has a leading idea, a round that revises the brief or leaves it standing
  carries an attempt to refute that idea, and how it came out; an idea refuted no longer leads.

What a round did is typed, never read out of its prose: revised, unchanged, refused, stuck, done, or failed. Three
rounds in a row that adopt nothing leave the exploration stuck, whatever each said of itself, so a broken setup is
heard as stuck and never as quiet.

### Advice

Advice is a reply to the exploration (§22). It makes a round due at once, and that round answers each piece it has
not answered, in a sentence canopy keeps beside the advice: what it did with it. A result that leaves advice
unanswered is refused. Advice reopens an exploration that is stuck or done; one that is spent waits for its budget,
and one the operator stopped stays stopped.

### Speaking up

An exploration reaches the operator through the attention list (§14), keyed `exploration:N`, in three cases:
`exploration_changed`, when the brief's leading idea or its confidence differs from the version the operator last
read; `exploration_stuck`; and `exploration_ended`, when a round concluded or the budget is spent. Each names the
exploration and what canopy counted, never its question or a round's words. The first and the last go when the
operator reads the brief; a stuck one stays until they reply or stop it. A round that only reads, refines, or prunes
raises nothing.

What is new since the operator last read is a digest canopy builds in code from the versions between: the leading
idea then and now, candidates added and ruled out with why, evidence added, questions opened and closed, advice
answered, and the rounds run with what they cost. No model writes it (D035), and no round decides whether to speak.

### Ending

A round may report that the stopping rule is met, with its conclusion, or that it is stuck, with what it needs from
the operator. Either can only end rounds sooner: nothing a round reports starts one, extends the budget, or reopens
an exploration. A stop is the operator's and final; nothing is deleted, so the versions, the rounds, and what they
cost stay to read.

### Trust model changes

TRUST_MODEL holds them: T1 (the question, the stopping rule, and the advice are the operator's, written only through
the operator's channels; sources, the brief, and every earlier round's words are data), T3 (the cadence, one round
per exploration, `capacity.max_explorations`, and the bounds in rounds and dollars are controls in code), T6 (a
round's agent is the chore's, whose only output is its result; the brief stays in the journal, and an item names the
exploration, never its text), and §7 (the operator answers for the sources they name).

### Open

ROADMAP M78 holds the stages after this one: a sink's event with the digest (§20); handing a conclusion on as a task
(§36) or an epic's submission (§43), the operator's act, the brief travelling as an attachment (§22), which is data;
sources beyond files, each copied by code and never fetched by the agent (D077); and a critic's run, apart from the
rounds' agent, that judges whether the brief got better. Whether rounds should have a run table of their own, should
being a chore's run confine them, is open too.
