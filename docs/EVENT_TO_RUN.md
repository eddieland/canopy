# From an event to its run

Status: a proposal, not normative, written 2026-12-23 for issues #2710, #2709, and #2706. The design
([design/](design/README.md)) says what canopy does. Nothing below is built unless it says so, and what the operator
adopts moves into DESIGN §6 and §37 with the PR that builds it. Steps 1 to 3 and 6 are built, and the path and the
numbers below are those from before them. It answers #2710's first question: the whole-queue
tick stays the unit, and the overseer's part of it becomes per change.

## Measured

One workspace: seven repositories, about 45 tickets and 70 to 90 PRs, `connect.every_minutes = 1`,
`loop.min_gap_minutes = 3`. The numbers are the operator's, from the issues (2026-12-17, over 14 days) and from
`canopy latency` on #2706 (2026-12-21, over 7).

| leg | measured | where it went |
|---|---|---|
| event to observed | about 52 s (2m12s less 1m20s) | waiting for a poll, then its read: `tracker` 20 s, then `vcs` 56 s |
| observed to the acting tick's start | 75 s median between ticks, 90 s behind one | not broken down; see below |
| tick start to the ask | about 2m20s | reconcile 6 s, the sources again 76 s, code 13 s, 53 s of the overseer |
| ask to run start | 32 s mean, 26 s median on 12-21 | the overseer's last 18 s, then the spawns in turn, 13 s |
| event to run start | 5m22s median, 8m56s p90, on 12-21 | |

- One event in five lands behind a running tick, after its read: 271 s at the median to a tick that acts, not 120 s.
- A tick a change woke has 2 tickets with anything new at the median and 7 at p90, and its overseer decides about 24.
- 88.9% of the overseer's decisions are `wait`. Of 9,252 repeated on a ticket nothing changed on, 8 went the other way
  on judgment alone (MEASUREMENTS 2026-12-17). Its run takes 21 s for 1 to 5 tickets and 54 to 62 s for 16 or more.

Merged since the issues: the sources run side by side (#2711), a tick takes a poll's read that just ended (#2715),
each ask starts as it is recorded (#2712), `canopy latency` reports event to run start (#2707, #2718), and the harness
took three more rows on 2026-12-22 (§37). The report of 12-21 straddles them: nothing live is measured after them yet.

## The path today

1. **Event to observed.** A poll is due `connect.every_minutes` after the last poll began, or after a tick ended,
   though that tick read the sources a minute or more before it ended. None runs during a tick. A read costs its
   slowest source, about 56 s.
2. **Observed to tick start.** The loop sees a wake between polls, on its one thread. Two waits here protect nothing.
   After a poll that took at least `connect.every_minutes`, the wait runs one more whole poll before the tick it has
   already chosen to start: read in the code, and the measured reads took 76 s against 60, which fits the 75 s. And
   `loop.min_gap_minutes` counts from the previous tick's end, so a 153 s tick at 3 minutes allows one every 333 s.
3. **Tick start to the ask.** Reconcile; then the sources, at no cost when each one's newest poll is fresh and asked
   all the tick asks, else the slowest it must read; then the derivation, the harness's rows, the block, and the
   checks, in code and over the whole queue, 13 s. Then the overseer is listed every ticket the harness left, and asks
   late in a run that grows with them.
4. **Ask to run start.** Every guard at the ask and again at the start, under the dispatch lock. An ask starts as it
   is recorded unless a start ahead of it in §7's order waits for the overseer's end. What is left is the lease and
   the checkout, one run at a time.

## The target path

The tick stays whole-queue in code, which costs seconds. On a tick a change woke, the overseer is listed only the
tickets with something new, and no second is spent on a poll or a gap that protects nothing:

- A poll sees the change, and the tick starts as the wake is seen, held only by the gap (steps 1, 2, and 6).
- The tick takes that poll's read, derives every ticket, and records the harness's rows, as now.
- New: for each ticket the overseer last waited on, in an `ok` tick less than `loop.idle_max_minutes` ago, the harness
  records that `wait` again when all of this holds: what the block would show of the ticket and of its open blockers
  is what it showed then; so is what a wait can hang on (a worker free after the reserved share, a slot free in each
  of its repositories, a review free to start, the notices, the config); no harness gate has opened since; and it
  blocks no open ticket. The block names it under `harness`, the overseer's verbs about it are refused `decided`, and
  no duty is owed for it, as for any ticket the harness decides (§37).
- Every other tick lists everything, as now: the timer's, a gate's, the loop's first, one the operator asks for or
  runs by hand, and a dry run. So the timer stays the overseer's second look (§6).
- The ask and the start are untouched: §7's order, capacity, `reserved`, the slots, the attempts and cooldowns, one
  worker per ticket, and the claims check all hold at the moment of acting, against the journal.

Estimated from the measured parts, for the benchmark and a week of `canopy latency` to confirm or refute: tick start
to the ask about 35 s on a tick a change woke and, where the gap does not hold it, event to run start about 2 minutes
at the median. Event to observed is not shortened here.

## Answers to #2710

1. **One subject per change, or a whole-queue tick?** The tick. Acting on one subject outside it would need its own
   copy of what is one tick's today: the lock, the recorded runs, the duties, and an attention list that is the latest
   `ok` tick's. What needs the whole queue at the moment of acting is already code and cheap: the derivation, since a
   ticket's row rests on its blockers, and §7's order and capacity, which the guards check against the journal. What
   costs the minute is the overseer deciding 24 tickets again when 2 have anything new. Checked against the journal
   instead of by the overseer: that nothing it was shown of a ticket has changed since it waited on it.
2. **May ticks overlap?** No. Two open ticks would each record decisions, duties, and attention for the same tickets,
   and "the latest `ok` tick's list" and the abandoned-tick rule would stop meaning anything. What overlap would buy,
   a read during the overseer's run, is worth less once that run takes 21 s.
3. **Is `loop.min_gap_minutes` the right bound?** Yes for what it protects, how often the overseer runs (T3), but it
   counted from the wrong moment: a long tick paid for the gap twice. It counts from the tick's start since step 6.
4. **What should latency measure?** Event to run start, in the four legs above. `canopy latency` has all but tick
   start to the ask (step 3). A run's first push is the worker's time, and the journal keeps no time for one.

## Steps

In order, each a small PR with a scenario test. Steps 1 to 3 change no stated promise; 4 to 6 wait for the operator.

1. `fix(loop)`: a wake whose time has come starts the tick without another poll: a whole read saved on each such
   wake, whenever a read runs past `connect.every_minutes`.
2. `fix(loop)`: the first poll after a tick is due from the tick's read, as a poll's is from its own, not from the
   tick's end. An event behind a tick is read up to a whole interval sooner. §6 already says "after the last read".
3. `feat(latency)`: `canopy latency` reports the acting tick's start to the ask, per kind of run. The ruler for 5.
4. `feat(loop)`: record what the overseer was shown of each ticket it waited on. A table, and no behavior.
5. `feat(loop)`: the harness repeats the overseer's `wait` on a ticket nothing changed on (The target path). Changes
   §37's rule that a ticket is the harness's only when every row on it is one the harness decides, and D008 with it.
6. `feat(loop)`: `loop.min_gap_minutes` counts from the tick's start. Changes §6, The loop, step 5; T3's bound becomes
   one tick per gap from start to start. In one PR with step 2, which alone gains nothing at a gap of 3 minutes.

`make bench-loop` replays this queue over the fakes, with one event, between ticks or behind one (`WHEN`), at the gap
`GAP` says. Between ticks it shows steps 4 and 5: the tickets listed, the overseer's run, event to ask. Behind one it
shows steps 2 and 6. Step 1 shows in scenario tests on the loop's clock, and all of it in a week of `canopy latency`.

## For the operator to settle

- May the harness repeat the overseer's own `wait` (steps 4 and 5)? Recommended: yes. The cost: the reversal on
  judgment alone, 8 in 9,252, comes at the next full tick instead of the next tick, and `canopy agreement` compares
  fewer repeated waits, though no fewer situations.
- How long may such a wait stand unseen? Recommended: `loop.idle_max_minutes`, and no new key.
- Count the gap from the tick's start (step 6)? Settled by the operator, by merging it. At 3 minutes it lets the
  overseer run about 20 times an hour in a storm, not 11; a higher `loop.min_gap_minutes` buys that back.
- A run's first push in `canopy latency` (#2710, "ideally")? Recommended: not now. It needs a time the journal lacks.
- §40's Open item, runs in parallel: its recommendation stands. These numbers were taken with one run a tick.

## Not now

- Reading only what changed (#2706 option 2), the one way to shorten event to observed: after the reader's open PRs.
- The operator's requested reviews started before the overseer (option 3), which reverses a Rejected line of §37;
  spawns side by side (option 4), where the lock keeps capacity true; asks before waits in the overseer's prompt
  (option 5). Each after #2712 and step 5 have a live week of numbers.
- A poll's fetch during the overseer's run, and webhooks (#395).
