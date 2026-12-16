# Agent memory

Part of the canopy design, normative like all of it: what workers record of what they learn, who reads it, and who
decides. Sections are numbered across the whole design; the [README](README.md) has the map. Previous: [The overseer's
tools](OVERSEER_TOOLS.md). Next: [Review replies](REVIEW_REPLIES.md).

## 28. Agent memory

§7, §8, §12, §14, and §22 describe canopy with memory off; this section says what memory changes in each. Off by
default, and with it off nothing a run, a tick, or the overseer reads changes. TRUST_MODEL T1, T7, and T8 hold what it
lets the loop do.

Agents gain from short, verified lessons, not raw history; they skip memory tools, so what must be seen is pushed into
the prompt; and memory is poisoned when an agent that read untrusted text writes a store a broader context reads. So
memory comes in two tiers, split by who can make text reach another ticket:

- **Ticket notes**: keyed entries a ticket's runs write, read only by that ticket's later runs, as data.
- **Workspace lessons**: workers only propose them, and a proposal reaches no prompt. A lesson is the operator's text,
  promoted from a proposal or a note, beside the standing instructions, and only the operator retires it.

The overseer writes no memory and reads none, since it reads every ticket's text (T1). Reviews and chores get neither
tier: a reviewer stays independent of the author's beliefs.

Each tier has its own private key (§12, T7), since the tiers carry different risk: `off`, `record`, or `use`. `record`
writes and serves nothing, so the operator can judge a tier before it reaches a prompt; `use` writes and serves, what
was recorded too. Turning a key down deletes nothing. A run keeps the modes its prompt was rendered under (§8, step 3).
With both off, every shipped prompt is as before memory existed, and what a worker sends of memory is stored nowhere.

### The contract

An `implement`'s and a `resume`'s `result` tool (§13) lists each optional memory field only while its tier allows it,
with what the field is for: `notes` and `proposals` while their tier is not off; `drop_notes`, `memory_used`, and
`memory_wrong` at `use`. A prompt override that lacks what its mode needs is refused. At `use` the prompts carry the
ticket's notes, capped, framed as its previous runs are: data to check against the branch, kept off the tracker, the
PRs, and commits. A plan's and a feedback plan's ask only for `memory_used` and `memory_wrong`, at `use`: a planner
pushes nothing a merge can check.

### Writing

A run's memory is written in the transaction that closes it (§8, step 7), only from a valid result, and only for
the run's own ticket as its journal row names it, so no run writes another ticket's notes. Memory is never stored with
the result, so `purge` can reach it. A new note under a key supersedes the old, and notes from failed or blocked runs
are kept: a dead end is what a retry most needs. A report of a note wrong retires it; of a lesson, it only records the
report. Only memories rendered into the run's own prompt count, so a worker cannot renew or retire what it never saw.
What a run had refused is recorded in the harness's words, never its text.

### Bounds

Enforced in code at write, and for a lesson's text at promotion. Each entry is refused alone, never cut or cleaned, so
one bad entry costs only itself. Texts and their number a run are bounded, so one run cannot fill the queue. A text is
plain text, its lines broken sparingly, with no character that can hide text from the operator while a model still reads
it; a prompt quotes each of its lines, so a line break cannot end the quote. A text that looks like a secret is refused,
and so is one that repeats a note in force or a lesson.

### Retention

A ticket's notes are invalidated when it is marked done and on `canopy forget`, as its previous runs are; `canopy stop`
keeps them, since a stopped ticket may start again. A pending proposal nobody reviews expires (§6, step 3). §26's pass
deletes the text of notes and proposals `memory_days` after they left force, keeping the row, as `forget` does, so
that also bounds how far back a worker's search reaches into its ticket's replaced notes; a lesson, and each version an
edit replaced, keeps its text until the operator forgets it.

### Proposals and lessons

- Past a cap on pending proposals a new one is refused, so a flood cannot push older ones out.
- A proposal under a pending one's key and repository, or in its words, seconds it and writes no row, so a second
  never counts against the cap: independent tickets reaching one lesson is the best evidence it holds, so each ticket
  counts once and the proposal's own never does, and the operator's lists put the most seconded first.
- The operator promotes a proposal or a note into a lesson, under the same bounds, or rejects a proposal; both work at
  `record`. Promoting a private ticket's run's own words warns that they come from a conversation kept off the
  tracker, which a lesson would carry into public tickets' runs.
- An edit writes a lesson anew, the old words kept as history and served to no run. Rejected: an edit in place, which
  would leave a run's citations naming words it never read. An edit may give a lesson a new key. One that changes only
  the key is the same words to the same runs, so it keeps the review date, any report, the reads and citations, and a
  run's citation of the old version reaches it. An old key is free for another lesson to take.
- At `use`, lessons are in the prompts of `implement`, `resume`, `plan`, and `feedback-plan` runs (§8), framed as the
  operator's words that the prompt's obligations come before; capped, pinned lessons kept first, and a lesson naming a
  repository only in runs that lease it. A plan and a feedback plan hear only the lessons naming a repository they
  lease: planners rarely cite one for every repository, and each plan paid for all of them.
- A lesson unused for a while comes up for review, and so, before its date, does one many runs read since it was last
  vouched for and none cited; past the cap, those are left out first. The operator renews it, pins it, graduates it into
  a repository's AGENTS.md or a skill through a PR they merge, or forgets it. A pinned lesson never comes up for review,
  and keeps its pin through each new version under its key until the operator unpins it; a run's report that it is
  wrong still raises `lesson_wrong`.
- The attention items (§14), none while proposals are off: `memory_proposal` once a ticket is done, so proposals are
  judged after a merge checked the work, and at `use`, `lesson_review` and `lesson_wrong`.

### Search

`canopy memory search` finds memories by their words, past what the digests' caps leave out, and replaces none of them.
In a worker's run it finds only what that run's prompt could be served: its ticket's notes and its leased repositories'
lessons, each tier only at `use`. An ended run finds nothing, a review or a chore no memory, and the overseer is
refused. The operator finds every memory that keeps its text; the index holds no copy of one. It is the one `canopy`
command the worker definitions allow (§13); a sandboxed worker's policy denies the journal (§24). Rejected: embeddings,
weakest on facts that changed.

### Commands

`canopy memory` lists every tier with its mode, and its verbs make, keep, and forget memories. `forget` and `purge`
delete text, leaving no copy in free pages, so a purged poison or leaked secret is gone. Every verb that writes refuses
inside a tick or a run (T1).

The web UI takes every verb but `purge` through the same functions and guards, as the web channel (§22, T8). A promote
that would replace a lesson in force or promote a private ticket's run's own words is never one click. Forget shows on a
ticket's notes even with proposals off, so a leaked secret can leave from where the operator sees it. Recorded memory
never reads as memory in use, and a worker's text shows as plain text, never Markdown or a link (D113), every character
the bounds refuse named.

### Open

- Whether promoted lessons and the standing-instructions file become one surface the operator edits.
- A chore that drafts proposals from transcripts, only if workers' own proposals prove too few.
