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

**Fixed.** Count the last three completed rounds in round order. The advice each saw and the round numbers
on edits and source changes separate attempts on different input. The replay checks both delays before the
last tick. Neither starts a fourth round.

## High — advice can wait indefinitely behind an old result (−3)

DESIGN §47, Advice and edits, makes the next round due on advice within budget.

1. Open a question, approve its file and hold round one at the agent with a question to return. Advance one minute.
2. Reply to the exploration and release the round in the next step. Advance one minute.
3. The journal has the new message. Round one started before that message and did not owe an answer.
4. The old result leaves the exploration stuck with the advice still pending.
5. Even another tick past the cadence starts nothing. The operator has to intervene again.

Likely cause in `src/canopy/core/exploration_rounds.py`, `_stand`. Its check of `new_input` in
`src/canopy/core/explorations.py` covers edits, approval and page changes but omits newer advice.
`_due_at` checks advice only after `_waiting` has excluded stuck work. The matching edit replay stays open.

## Medium — a pending source hides a question or conclusion (−1)

DESIGN §47, Speaking up, keeps a stuck item until the operator acts on it and an end item until read.

1. Open a question and approve its file. Run a round that asks for help. Advance one minute.
2. The attention list shows `exploration_stuck`.
3. Propose another file and tick once. Advance one minute.
4. Only `exploration_sources` remains. The exploration is still stuck.
5. Substitute a successful conclusion in step one and the unread `exploration_ended` item disappears the same way.

**Fixed.** The decision count and the standing notice now appear together. Both endings have replays.
A new ending also invalidates an earlier read even if the clock went back. The digest keeps the version read.
Seed 1 at 50 steps showed that the progress check itself kept just one notice per exploration. It now looks
up the reason as well, so it checks the source count even when the standing notice comes last.
Seeds 0–49 passed at 15 steps each plus the quiet ticks. The longer replay of seed 1 passed too.

## How to interpret the checks

- Source decisions use the same core operations as the signed-in operator. Removing a file means unlinking it
  on disk. M78 still lists deletion of a proposal as open. Pause and resume are loop controls. Operator events
  steer the newest unstopped question. There are at most three questions, and one round and one chore slot.
- The first and third questions have a six-round limit. The second also has a $0.60 limit. A complete fake agent
  invocation reports two $0.125 steps. Starting a third round at $0.50 is allowed. Starting a fourth at $0.75
  requires a budget increase. An unpriced failure still uses a round.
- A check-in opts in under runtime 2, waits 15 minutes and finishes on return. Round work uses a chore slot.
  Tasks share worker capacity with tickets. DESIGN §50 promises no reserved slot and no exact start instant.
- Seed 23 at 100 steps exposed a simulation assumption. Six quiet ticks each ran one task and one ticket.
  The new ticket finished on quiet tick eight in the extended replay. Settling now adds one tick per outstanding
  task leg, counted once before settling. A stalled task cannot keep extending the test.
- `round_does("slow_ask")` and `round_does("done")` are targeted scripts. The ordinary draw mixes deaths, held
  rounds, questions and repeated reads. Quiet ticks release held processes and restore page service.
- This tests attempted copies, snapshots, reported reads, charges and attention text. It cannot establish what
  a provider read or billed, answer quality, a real agent's tool isolation, signed-in web authentication, or
  notification delivery. The fake reader exercises the response boundary. It cannot verify DNS, robots, socket
  timeouts, redirects or process isolation. The simulation advances wall time, not the runtime's monotonic timer.
- These plans do not exhaust the 1,000-fetch limit, file and message size limits, every schedule ordering,
  scoping and draft acceptance, brief revision rules, stale-file reminders, handoff or session continuity.
  They do not establish unbounded fairness. A tick waiting on a real network service is outside this model.
