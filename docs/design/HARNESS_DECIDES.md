# The harness decides

Part of the canopy design, normative like all of it: the decisions the harness records in code before the overseer
runs, and what it leaves to the overseer's judgment. Sections are numbered across the whole design; the
[README](README.md) has the map. Previous: [One-off tasks](TASKS.md).

## 37. The harness decides what needs no judgment

Being built (ROADMAP M38). It waits on §35, and each row on a measurement (below). Built: the decisions the harness
records before the overseer, each marked as its own; a ticket taken or left whole; `decided`; the duties owed only for
the tickets left (§6); the state block's `harness`, naming each ticket taken; and "Order and capacity", the order now
in §7. The rows enabled are those read from the journal alone: `wait` for `running`, and for a private ticket's
`needs_human`; and `chore run` for a due chore with no `when` (§19); and, on their measurement, `done` for a closed
ticket and `skip` for an open one with no queue label that the query returned, each with no worker running and no unit
holding a row, `wait` for `blocked` with no blocker to stack on, `wait` for a ticket whose units' PRs all hold
`ci_running`, all `approved`, or all `green_unreviewed`, and no other row, none of them stacked, since no row says a
blocker merged (§10), and which blocks no open ticket, since the overseer stacks one only on a blocker listed to it, and
no PR of which the operator asked to have reviewed, and on the same terms `done` for a finished ticket whose units' PRs
all `merged` (below); and the operator's review request on a PR that is no ticket's: its
review at an unreviewed head, with no context, its wait, and its end. No ticket's dispatch is enabled: each rests on an
observation. Of the attention list held in code, built:
the items the harness raises from their causes, in §14, which the overseer is refused (`raised`); the three the overseer
keeps, below; and its other items held through a tick that does not give the overseer their subject, until one that
does leaves them out or the ticket is done or stopped (§14), so a ticket with one is the harness's for a `wait`, though
not for a run. Of the cursors, built: the harness's moves
past what needs no handling, and a dispatch's default cursors, for a `resume` of a public ticket, read from fresh
observations, the harness's own `resume` moving them as the overseer's does (What the overseer is left). The rest is
designed, not built. Until it is, §8, §21, and TRUST_MODEL describe canopy as it is; this section says what changes,
and the PR that finishes it changes those sections and cuts this one to what is left.

Once the overseer reads the journal (§30), most of what it decides follows from the observations alone: applied by
hand, §7's rows that are facts agreed with it on all but six of 943 decisions, and an overseer given only the tickets
that need judgment would cost a third less than one given every ticket (MEASUREMENTS 2026-10-15). So the harness
records those decisions itself, before the overseer runs, and the overseer sees only what is left: D008's revisit, one
row at a time.

### What the harness decides

Each is recorded as the harness's decision, so `canopy decisions`, the corpus, and a tick's page say who made it. Its
dispatches carry fixed contexts, never model-written text, and pass §8's guards as the overseer's do.

- `done` for a closed ticket, and for `merged` unless the overseer keeps an item on it (below) or it may be one change
  of a sequence (§18): it is finished only once a PR merged in every repository its plans were dispatched over, or, with
  no plan, in every repository of the workspace, no run of it named work that remains, and the work followed its plan,
  whole and unchanged; `skip` for a ticket the query returned that is not a candidate (§17).
- `wait` for `running`, `ci_running`, `needs_human`, a `resume` for CI alone in its cooldown (§8), a failed latest run
  no human has answered since (§14), and `blocked` with no blocker to stack on (§10): none with a PR, more than one
  open, or `policy.stacking` `never`, and none whose PR closed unmerged.
- `resume` for `pushed_no_pr` and for `conflicted`, each with its fixed context.
- `resume` for `ci` on `ci_red`, naming the failed checks, only for a check whose run started while no notice was in
  force; `wait` while the unit is stacked on a blocker whose own PR is red. A check that ran during a notice stays the
  overseer's even after the notice ends: whether the notice explains it is judgment, which §8 keeps out of code.
- `review run` for `review_pending`, and for the review query's PRs and the operator's requests at an unreviewed head;
  `review wait` for a query match that is a draft or has pending checks, never for a request's draft, which the
  operator asked to have reviewed as it is; a request's end when its PR merged or closed, or is in no repository of
  the workspace (§21).
- `chore run` for a due chore with no `when` (§19).

A ticket is the harness's only when every row that holds for it and for each of its units is one the harness decides,
and none rests on a stale observation. One row of judgment anywhere leaves the whole ticket to the overseer, with the
harness's reading of the rest, so one `resume` still carries everything a unit needs (§8). A ticket whose next run a
plan gates (§25, §32) is left to it too, but for a `blocked` one with no blocker to stack on: its plan, too, waits for
one (§10). A subject's phase is the first row of §7 that holds, so the table's order
becomes normative, and the harness records it for the tickets it decides.

### The evidence gate

A row moves into code only when a measurement recorded in MEASUREMENTS shows the derivation (§30) right on it, over the
tickets only that row held for: at least three distinct situations, and every pattern of disagreements on the row ruled
the overseer's mistake, or fixed in the derivation. A disagreement about the phase alone is counted apart and never
against the row. The operator rules once per pattern, and the ruling is kept on record, so a later measurement asks only
about new ones. Rows are enabled one at a time, in code, each by a PR citing its measurement; a row not enabled stays
the overseer's, listed to it with the derivation's reading. What the harness reads from its own journal alone (a run's
status, attempt counts, a review's outcome, a plan's status) needs no measurement. Rejected: a switch per row in config,
which would keep the prompt's procedure for every row in case one is off, the procedure this section removes.

`ci_red`'s `resume` is the row the overseer overruled most, on facts outside the table: a PR humans had shelved with
labels, an outage, a stacked ticket's open blocker, a build still running (MEASUREMENTS 2026-10-15). It moves only if a
measurement with PR labels and every context observed shows the derivation right, and with a shared list of the PR
labels that hold a PR (`policy.hold_labels`), since such a label only holds and authorizes nothing; until then only its
cooldown's `wait` is the harness's. The row allows a `wait` and a `resume` alike, so each tick derives in shadow which
of the two the harness would do, and why, and `canopy agreement` counts each as a row of its own against what the
overseer did. A failure a notice may explain, in force or lately ended, is left out of both.

### Order and capacity

§7 holds the order dispatches take across tickets, whoever decides them.

The harness records its decisions before the overseer runs and makes its dispatches after, in that order, whatever the
overseer's run ended as; a tick that closes before running it (§6 step 5) starts none, and a dry run none (D036). The
state block names them and the capacity they hold, and leaves their tickets out, as it does those decided. The plan is
read from the journal (the tick's derivation, the attention list, the chores' runs) wherever it is needed, never kept,
so the block, the overseer's tools, and the dispatches after it read the same. A dispatch or review of the overseer's
that would leave too little for the harness's that rank above it is refused `reserved`: a requested review goes ahead
of every other start, a human waiting ahead of a conflict, and `ready` gets what is left. Rejected: the harness
dispatching first and reserving for the overseer, whose dispatches it cannot foresee.

### The attention list, held in code

Every item the overseer recorded but three is the harness's, raised from its cause and kept while an observation it
rests on is stale (§14). No item hangs on the overseer recording it again: none can flap (MEASUREMENTS 2026-10-13) or
go because a tick could not read its cause, and nothing needs to tell a partial tick from a whole one.

The overseer keeps the four that are judgment: `needs_author`, `multi_repo`, `notice_rerun`, and `flaky_rerun` (§8,
§23). It records each once, about a ticket, naming what it is about, and the harness holds it whatever later ticks
record, until the cursor passes the item a `needs_author` names, a newer run of the check a `notice_rerun` or
`flaky_rerun` names is observed, the operator answers on the ticket after a `needs_author`, `multi_repo`, or
`flaky_rerun` (a tracker reply is not theirs), or the ticket is done or stopped. One naming nothing that could end it is
refused (`unnamed`). The block lists them with what each names, so none is recorded twice; the overseer drops one only
by moving a cursor past what it names.

### What the overseer is left

The state block lists only the tickets left to the overseer, each with the rows that hold: `ready` (a repository, slug,
title, and context to choose), `blocked` with a blocker to stack on, `changes_requested` and `review_findings` (to
classify), `human_replied` (what the reply asks), a row not enabled, a plan's rows, a check held for a notice, and a
ticket whose observations fit no row; and each due chore with a `when`. Of the rest it names only the harness's
dispatches to come. Anything the overseer records about another ticket, a decision, dispatch, attention item, or
change, is refused `decided`, and its duties (§6) are owed only for what it was listed.

A candidate resting on a subject a source left stale, or that no source reads (§30), is the harness's `wait`, naming
what is old, since the overseer reads the journal alone and could only guess. A stale one's source has raised
`connector_failed`, and the ticket moves again once a read is whole. An unobserved one is a unit whose PR URL names no
PR: no read will end that wait, so the harness raises `unobserved_pr` about the unit (§14), naming its URL, until the
unit names a PR or the operator forgets the ticket's work. A dispatch resting on a stale subject is still refused
`stale` (§7).

A dispatch moves each cursor of its reasons, once the worker starts, to the newest item of that kind the block showed,
short of the first it may not cover (§7); the overseer passes a cursor only to stop shorter. The harness moves the
cursors past what its own decisions handle and what needs no handling: a worker's comment, a reply the operator sent.

The prompt keeps only that judgment; its holds, order, candidates, phase table, cursors, and attention list go.

### Trust model changes, when built

- T1: text on a ticket the harness decided reaches no overseer (its workers and reviewers still read it), and the
  harness's dispatches carry no model-written context. A steered overseer cannot overrule the harness (`decided`).
  Residual: a harness `resume` follows an observation without judgment, so a derivation's mistake starts a run, which
  the evidence gate and T3's limits bound.
- T3: every harness dispatch counts against each limit, cooldown, and capacity; `reserved` keeps new work behind work
  in flight. T5: each decision says whether the harness or the overseer made it.
- D008 and D020 are edited in place: rows move into code on a measurement, and the overseer's items are held until
  what they name is handled.
