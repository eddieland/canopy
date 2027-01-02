# Exploration soak

The plans below run against the real tick, dispatch, result validation and journal. The page reader and agents
are fakes. No source is fetched over the network. The numbers below are local to this investigation.
Open findings are strict expected failures in `tests/canopy/test_soak.py`. Fixed ones run as ordinary tests
there and their invariants run on every seed. Run both with `uv run pytest -q tests/canopy/test_soak.py -rx`.

Each line in a plan gives the events **before** a tick and the minutes **after** it. The shrinker deletes steps
and events and tries one minute for each interval. It finds a small reproducer, with no guarantee of a global
minimum. An empty tick matters when reconcile must close a dead process.

## High — three crashes can buy another round (−2)

TRUST_MODEL T3 and M78 expect three failed rounds in a row to leave the exploration stuck.

1. Open a question, set the clock back 90 minutes, approve its file and kill round one at its agent. Advance 31 minutes.
2. Reconcile closes the first failure. Kill round two and advance 31 minutes.
3. Kill round three and advance one minute.
4. Tick once with no events. Reconcile records failure three but the exploration stays open.
5. Give step three 31 minutes instead and this same last tick starts round four, which costs another $0.25.

Likely cause in `src/canopy/core/exploration_rounds.py`, `_flat`. The query discards rounds with a start time
earlier than `status_at`. All three started after opening in journal order but before opening by the clock.
The independent round and dollar limits still apply.

**Still open.** A clock setback is rare and costs one extra round in this replay. Counting by journal order
without a column recording when work reopened allowed more paid rounds in ordinary use. Keep the strict
expected failure until a replacement also passes these two checks from review (TRUST_MODEL T3).

- Queue four replies before round one. Fail each round and answer one waiting reply at a time. On main the
  third failure stops work. Treating a change in the pending messages as fresh advice delayed the stop to round six.
- Change an approved page daily before each round. On main three consecutive failures still stop work.
  Resetting the count on each page change let failures use the entire budget.

## High — advice can wait indefinitely behind an old result (−3)

DESIGN §47, Advice and edits, makes the next round due on advice within budget.

1. Open a question, approve its file and hold round one at the agent with a question to return. Advance one minute.
2. Reply to the exploration and release the round in the next step. Advance one minute.
3. The journal has the new message. Round one started before that message and did not owe an answer.
4. The old result leaves the exploration stuck with the advice still pending.
5. Even another tick past the cadence starts nothing. The operator has to intervene again.

**Fixed.** A round can answer only the advice it started with. Newer advice makes another round due
even if the old round asks a question, concludes or brings the run of empty rounds to three. A stop stands
and a spent budget holds the advice until raised. The replay covers the question and the round tests cover
all three endings and both holds.
A round answers at most 20 replies. If more than 20 arrive during one round, those past the 20th still wait
behind a question of the next round until the operator writes again. Carrying them over took a second set of
marks in the journal, too much for a case that nobody has met.
Seeds 0–49 passed at 15 steps each plus the quiet ticks.

## Medium — a pending source hides a question or conclusion (−1)

DESIGN §47, Speaking up, keeps a stuck item until the operator acts on it and an end item until read.

1. Open a question and approve its file. Run a round that asks for help. Advance one minute.
2. The attention list shows `exploration_stuck`.
3. Propose another file and tick once. Advance one minute.
4. Only `exploration_sources` remains. The exploration is still stuck.
5. Substitute a successful conclusion in step one and the unread `exploration_ended` item disappears the same way.

**Fixed.** The decision count and the standing notice now appear together. Both endings have replays.
Seed 1 at 50 steps showed that the progress check itself kept just one notice per exploration. It now looks
up the reason as well, so it checks the source count even when the standing notice comes last.
Seeds 0–49 passed at 15 steps each plus the quiet ticks. The longer replay of seed 1 passed too.

## Open — an old browser window can clear a newer ending

Open the brief in a browser, then let the budget run out without a new brief version. Mark the old page read.
On main the browser sends the brief version and the server checks only that version before marking the
exploration read. The unread ending disappears even though the operator never saw it. A read needs to identify
the ending as well as the version it covers.

## How to interpret the checks

- Source decisions use the same core operations as the signed-in operator. Removing a file means unlinking it
  on disk. M78 still lists deletion of a proposal as open. Pause and resume are loop controls. Operator events
  steer the newest unstopped question. There are at most three questions, and one round and one chore slot.
- The first and third questions have a six-round limit. The second also has a $0.60 limit. A complete fake agent
  invocation reports two $0.125 steps. Starting a third round at $0.50 is allowed. Starting a fourth at $0.75
  requires a budget increase. An unpriced failure still uses a round.
- An opted-in task under runtime 2 waits 15 minutes twice and finishes on its second return. A round uses a chore slot.
  Tasks share worker capacity with tickets. DESIGN §50 promises no reserved slot and no exact start instant.
- Seed 23 at 100 steps exposed a simulation assumption. Six quiet ticks each ran one task and one ticket.
  The new ticket finished on quiet tick eight in the extended replay. Settling now adds one tick per outstanding
  task leg. Earlier questions can use the only chore slot for more than six ticks. If progress still waits,
  allow up to one extra tick per unspent round of open questions with their sources decided. Both allowances
  are counted once before settling so stalled work cannot keep extending the test.
- `round_does("slow_ask")` and `round_does("done")` are targeted scripts. The ordinary draw mixes deaths, held
  rounds, questions and repeated reads. Quiet ticks release held processes and restore page service.
- This tests attempted copies, snapshots, reported reads, charges and attention text. It cannot establish what
  a provider read or billed, answer quality, a real agent's tool isolation, signed-in web authentication, or
  notification delivery. The fake reader exercises the response boundary. It cannot verify DNS, robots, socket
  timeouts, redirects or process isolation. The simulation advances wall time, not the runtime's monotonic timer.
- These plans do not exhaust the 1,000-fetch limit, file and message size limits, every schedule ordering,
  scoping and draft acceptance, brief revision rules, stale-file reminders, handoff or session continuity.
  They do not establish unbounded fairness. A tick waiting on a real network service is outside this model.

## Original run record (before the review changes)

The scored run covered 280 distinct seeds, 19,460 planned steps and 21,154 steps including quiet ticks.
It counts the completed replay once for each of three false alarms. Seed 23 passed in 112 steps.
Seeds 275 and 277 initially stopped at steps 52 and 41. Both edits came after a question had already ended
the last round. The next preparation reported a missing file. The check now distinguishes that new hold from
a result delivered after the edit. Each passed on replay in 71 steps.
Pilot runs, timing comparisons, shrinking and targeted failures above are separate.

- Seeds 0–35 used 100 steps with the default three slots and twelve-ticket ceiling.
- Seeds 36–279 used 65 steps with two slots and a three-ticket ceiling to fit more seeds in the hour.
- 198 original runs logged a round, 232 ran a task and 163 ran both.
- The first batches ran during development. Seeds 32–34 and 248–279 used `77972767`, including the extra
  invocation count and the settling allowance. The local findings are targeted checks outside the random draw.
  After replay no random failure remained unexplained.

Replay a seed from the repository root with the final checks. A replay can have extra settling ticks.

```python
from tests.soak import machine, plan
from tests.soak.world import Settings

seed = 23
small = seed >= 36
world = Settings(slots=2, max_tickets=3) if small else Settings()
print(machine.play(plan.draw(seed, 65 if small else 100), world))
```

The quick draw remains three seeds of 25 steps each. One comparison during the sweep took 54 seconds on
`06df5650` and 65 seconds on `77972767` (43 and 51 CPU seconds). The plans now do different work and the machine
was busy. This is a timing sample, not a stable benchmark.

## Review replay

All 15 seeds passed the ordinary checks in 925 planned steps and 1,034 ticks including settling.

- Seeds 0, 1 and 2 ran 25 steps each. The same 93 ticks took 40.3 seconds on `60863c71` and 41.8 seconds after
  the review changes in one sequential comparison.
- Seeds 6 and 23 ran 100 steps each with default settings.
- Seeds 38, 68, 114, 158, 163, 164, 225, 231, 275 and 277 ran 65 steps each with two slots and up to three tickets.
