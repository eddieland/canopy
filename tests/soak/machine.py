"""Plays a plan in a fresh world, checks every invariant after each step, and shrinks a plan that broke one."""

from __future__ import annotations

import shutil
import tempfile
import time
import traceback
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Final

from canopy.core import explorations, records
from canopy.core.vocab import CheckInStatus, ExplorationStatus
from tests.soak import invariants
from tests.soak.events import Event, Step
from tests.soak.invariants import Violation
from tests.soak.world import Settings, World, opened

#: The quiet steps a world is left alone for before `settled` invariants are asked: every held run goes on, every
#: source answers, and the clock runs well past each cooldown and staleness limit.
SETTLING: Final = (
    Step((Event("finishes"), Event("calms")), 60),
    *(Step((Event("finishes"),), 60) for _ in range(5)),
)


@dataclass(frozen=True)
class Played:
    """How a plan played: what it broke, if anything, and the story up to there."""

    plan: Sequence[Step]
    #: What broke, all of one step's; empty when everything held.
    violations: Sequence[Violation]
    #: The step it broke at, counted from 1; the plan's length plus one or more while it settled. None if none did.
    broke_at: int | None
    story: Sequence[str]
    seconds: float
    #: How much time passed in the world, in days.
    days: float
    ticks: int
    #: Where the world is, when it was kept.
    kept: Path | None = None

    @property
    def ok(self) -> bool:
        """Whether every invariant held."""
        return not self.violations

    def __str__(self) -> str:
        """What broke, and the last of the story."""
        took = f"{self.ticks} ticks, {self.days:.1f} simulated days, {self.seconds:.1f}s"
        if self.ok:
            return f"held: {took}"
        where = f"\nThe world is at {self.kept}" if self.kept else ""
        broke = "\n".join(f"  {v}" for v in self.violations)
        story = "\n".join(self.story[-25:])
        return f"broke at step {self.broke_at} ({took}):\n{broke}\nThe story:\n{story}{where}"


def play(
    plan: Sequence[Step],
    settings: Settings | None = None,
    *,
    settle: bool = True,
    keep: bool = False,
    findings: Collection[int] = (),
) -> Played:
    """Play `plan` in a fresh world, checking after each step, and stop at the first step that breaks an invariant.

    With `settle`, the world is then left alone for `SETTLING`, and the `settled` invariants are asked. With `keep`,
    the world's directory stays, for a look at its journal and logs. The promises the open `findings` break are asked
    too.

    Returns:
        How it played. An exception the world raised is a violation too: canopy raised it, or the machine has a bug.
    """
    tmp = Path(tempfile.mkdtemp(prefix="soak-"))
    began = time.monotonic()
    found: list[Violation] = []
    broke_at: int | None = None
    try:
        with opened(tmp, settings) as world:
            for n, (step, when) in enumerate(_steps(world, plan, settle=settle), start=1):
                found = _step(world, step, when, findings)
                if found:
                    broke_at = n
                    break
            days = world.clock.offset.total_seconds() / 86400
            return Played(
                plan,
                found,
                broke_at,
                tuple(world.story),
                time.monotonic() - began,
                days,
                len(world.ticks),
                tmp if keep else None,
            )
    finally:
        if not keep:
            _remove(tmp)


def _steps(world: World, plan: Sequence[Step], *, settle: bool) -> Iterator[tuple[Step, invariants.When]]:
    for step in plan:
        yield step, "always"
    if settle:
        # Seed 23 had queued tasks using one worker throughout all six ticks. Give each outstanding leg
        # one quiet tick, bounded once here so a stuck task cannot extend its own test.
        live = (
            records.select(records.TaskCheckIn)
            .where("status IN (?,?)", CheckInStatus.ALLOWED, CheckInStatus.PENDING)
            .all(world.conn)
        )
        extra = sum(c.max_returns - c.number + 1 + int(c.status is CheckInStatus.ALLOWED) for c in live)
        # One chore slot can go to earlier questions on every tick. Bound the extra turns by the
        # unspent round budgets at the start of quiet time, even if nothing ever starts.
        rounds = _remaining_rounds(world)
        for step in SETTLING[:-1]:
            yield step, "always"
        for _ in range(extra):
            yield SETTLING[-1], "always"
        for _ in range(rounds):
            if not any(invariants.exploration_makes_progress(world)):
                break
            yield SETTLING[-1], "always"
        yield SETTLING[-1], "settled"


def _remaining_rounds(world: World) -> int:
    waiting = {key for key, _ in world.research.pending}
    return sum(
        max(0, e.max_rounds - len(explorations.rounds_of(world.conn, e.id)))
        for e in explorations.every(world.conn)
        if e.status is ExplorationStatus.OPEN and e.id not in waiting
    )


def _step(world: World, step: Step, when: invariants.When, findings: Collection[int]) -> list[Violation]:
    found: list[Violation] = []
    try:
        world.play(step, between=lambda: found.extend(invariants.check(world, "always", findings)))
    except Exception:  # noqa: BLE001  (whatever a step raises is a finding, told with its traceback)
        world.story.append(f"{world.steps}. {step} -> raised")
        return [Violation("the_step_raised", "no step of the world raises", traceback.format_exc())]
    return list(dict.fromkeys([*found, *invariants.check(world, when, findings)]))


def _remove(tmp: Path) -> None:
    shutil.rmtree(tmp, ignore_errors=True)


@dataclass
class Shrinker:
    """Makes a plan that breaks an invariant smaller, while it still breaks the same one (delta debugging)."""

    settings: Settings | None = None
    #: The most plans it plays before it gives back the smallest found so far.
    budget: int = 300
    #: Told each time a smaller plan is found.
    on_smaller: Callable[[Sequence[Step]], None] = field(default=lambda _plan: None)
    played: int = 0
    #: Keep the same open promises enabled on every replay.
    findings: Collection[int] = ()

    def shrink(self, broken: Played) -> Played:
        """The smallest plan found that breaks an invariant `broken` broke, as it played."""
        names = {v.invariant for v in broken.violations}
        assert broken.broke_at is not None, "a plan that held has nothing to shrink"
        best = broken
        # Nothing after the step that broke it matters, unless it broke while the world settled.
        if broken.broke_at <= len(broken.plan):
            best = self._try(broken.plan[: broken.broke_at], names, settle=False) or broken
        settle = best is broken
        best = self._fewer_steps(best, names, settle=settle)
        best = self._fewer_events(best, names, settle=settle)
        best = self._shorter(best, names, settle=settle)
        # Taking events out may leave steps that now do nothing.
        return self._fewer_steps(best, names, settle=settle)

    def _try(self, plan: Sequence[Step], names: set[str], *, settle: bool) -> Played | None:
        if self.played >= self.budget:
            return None
        self.played += 1
        found = play(plan, self.settings, settle=settle, findings=self.findings)
        if names & {v.invariant for v in found.violations}:
            self.on_smaller(plan)
            return found
        return None

    def _fewer_steps(self, best: Played, names: set[str], *, settle: bool) -> Played:
        size = max(1, len(best.plan) // 2)
        while size >= 1:
            at = 0
            while at < len(best.plan):
                candidate = [*best.plan[:at], *best.plan[at + size :]]
                found = self._try(candidate, names, settle=settle) if candidate else None
                if found is not None:
                    best = found
                else:
                    at += size
            size //= 2
        return best

    def _fewer_events(self, best: Played, names: set[str], *, settle: bool) -> Played:
        at = 0
        while at < len(best.plan):
            events = best.plan[at].events
            for n in range(len(events)):
                fewer = replace(best.plan[at], events=(*events[:n], *events[n + 1 :]))
                found = self._try([*best.plan[:at], fewer, *best.plan[at + 1 :]], names, settle=settle)
                if found is not None:
                    best = found
                    break
            else:
                at += 1
        return best

    def _shorter(self, best: Played, names: set[str], *, settle: bool) -> Played:
        for at, step in enumerate(best.plan):
            if step.minutes != 1:
                found = self._try(
                    [*best.plan[:at], replace(step, minutes=1), *best.plan[at + 1 :]],
                    names,
                    settle=settle,
                )
                best = found or best
        return best
