"""What can happen in a world: each kind of event, how it changes the world, and how often a drawn plan holds it.

An event is a function of the world and a few numbers or words, declared with `event`. A number names a ticket or a
choice counted round, so any number is valid; an event that does not apply, such as a review of a ticket with no PR,
does nothing. That is what lets a failing plan be shrunk by taking events out. A subsystem's events are added here,
beside a comment naming it.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import explorations
from canopy.core.vocab import ExplorationStatus, SourceState
from canopy.runtime.implementation import Version
from tests.soak import deaths
from tests.soak.detached import STAGES

if TYPE_CHECKING:
    from tests.soak.deaths import DiesAt
    from tests.soak.detached import Stage
    from tests.soak.world import Fate, Overseer, World

#: Who comments on tickets and reviews PRs: a person the config trusts, and one it does not.
REPLIER: Final = "alice"
STRANGER: Final = "mallory"

#: An event's arguments, as a plan holds them.
type Args = tuple[int | str, ...]


@dataclass(frozen=True)
class Event:
    """One thing that happens in the world at the start of a step: `kind` names one of `KINDS`, `args` its arguments."""

    kind: str
    args: tuple[int | str, ...] = ()

    def __str__(self) -> str:
        return f"{self.kind}({', '.join(map(repr, self.args))})"


@dataclass(frozen=True)
class Step:
    """One step of a plan: what happens, then a tick, then `minutes` pass."""

    events: tuple[Event, ...] = ()
    minutes: int = 10

    def __str__(self) -> str:
        return f"{'; '.join(map(str, self.events)) or 'nothing'}; +{self.minutes}m"


@dataclass(frozen=True)
class Kind:
    """One kind of event."""

    #: What it does to the world, given its arguments.
    does: Callable[..., None]
    #: How often a drawn plan holds it, against the others.
    weight: float
    #: Draws its arguments.
    args: Callable[[random.Random], Args]


#: Every kind of event, by name, in the order they are declared.
KINDS: Final[dict[str, Kind]] = {}


def happens(world: World, event: Event) -> None:
    """Make `event` happen in `world`."""
    KINDS[event.kind].does(world, *event.args)


def numbers(*limits: int) -> Callable[[random.Random], Args]:
    """Draws one number below each of `limits`."""
    return lambda rng: tuple(rng.randrange(limit) for limit in limits)


def one_of(*choices: int | str) -> Callable[[random.Random], Args]:
    """Draws one of `choices`; one given twice is drawn twice as often."""
    return lambda rng: (rng.choice(choices),)


def _nothing(rng: random.Random) -> Args:
    del rng
    return ()


def event[F: Callable[..., None]](weight: float, args: Callable[[random.Random], Args] = _nothing) -> Callable[[F], F]:
    """Declare the function below as a kind of event, by its name, drawn with `weight` and with arguments by `args`."""

    def declare(does: F) -> F:
        KINDS[does.__name__] = Kind(does, weight, args)
        return does

    return declare


# The tracker


@event(6)
def files(world: World) -> None:
    """A new ticket is filed, open and labeled for canopy."""
    world.file_ticket()


@event(1, numbers(12))
def closes(world: World, index: int) -> None:
    """A ticket is closed, as done."""
    if ticket := world.ticket(index):
        ticket.open = False


@event(0.5, numbers(12))
def reopens(world: World, index: int) -> None:
    """A closed ticket is opened again."""
    if ticket := world.ticket(index):
        ticket.open = True


@event(1, numbers(12))
def unlabels(world: World, index: int) -> None:
    """A ticket loses canopy's label."""
    if ticket := world.ticket(index):
        ticket.labeled = False


@event(1, numbers(12))
def relabels(world: World, index: int) -> None:
    """A ticket gets canopy's label back."""
    if ticket := world.ticket(index):
        ticket.labeled = True


@event(5, numbers(12, 4))
def comments(world: World, index: int, who: int = 0) -> None:
    """Someone comments on a ticket: a person the config trusts to reply, or, with `who` odd, a stranger."""
    if ticket := world.ticket(index):
        author = STRANGER if who % 2 else REPLIER
        said = {"id": str(world.next_id()), "author": author, "time": world.time(), "body": f"A word from {author}."}
        ticket.comments.append({**said})


# GitHub: checks, reviews, and what becomes of a PR


@event(14, numbers(12, 4))
def ci(world: World, index: int, passed: int = 1) -> None:
    """The checks at the head of a ticket's PR end: green with `passed` odd, red otherwise."""
    if pr := world.open_pr(index):
        conclusion = "success" if passed % 2 else "failure"
        ended: dict[str, object] = {"name": "unit-tests", "status": "completed", "conclusion": conclusion}
        pr.checks = [{**ended, "run_id": world.next_id()}]


@event(2, numbers(12))
def ci_runs(world: World, index: int) -> None:
    """The checks at the head of a ticket's PR start again."""
    if pr := world.open_pr(index):
        pr.checks = [{"name": "unit-tests", "status": "in_progress", "run_id": world.next_id()}]


@event(8, numbers(12, 3, 4))
def reviews(world: World, index: int, verdict: int = 0, who: int = 0) -> None:
    """Someone reviews a ticket's PR: approves, asks for changes, or comments, by `verdict` counted round."""
    if pr := world.open_pr(index):
        state = ("approved", "changes_requested", "commented")[verdict % 3]
        author = STRANGER if who % 2 else REPLIER
        left: dict[str, object] = {"item": "review", "id": world.next_id(), "author": author, "state": state}
        pr.reviews.append({**left, "time": world.time(), "body": f"{author} says {state}."})


@event(4, numbers(12))
def merges(world: World, index: int) -> None:
    """A person merges a ticket's PR, and its ticket closes with it."""
    if (pr := world.open_pr(index)) and (ticket := world.ticket(index)):
        pr.state = "merged"
        ticket.open = False


@event(1, numbers(12))
def abandons(world: World, index: int) -> None:
    """A person closes a ticket's PR unmerged."""
    if pr := world.open_pr(index):
        pr.state = "closed"


# The agents


@event(
    10,
    one_of("forgets", "fails", "asks", "silent", "times_out", "crashes", "slow", "slow", "slow", "waits", "limited"),
)
def worker(world: World, fate: Fate) -> None:
    """The next runs to start have workers that do `fate`."""
    world.coming.fate = fate


@event(4, one_of(*STAGES))
def run_dies(world: World, stage: Stage) -> None:
    """The next runs to start are killed at `stage` of their own work, an agent at work outliving its run."""
    world.coming.fate = "dies"
    world.coming.dies_at = stage


@event(3)
def sandboxed(world: World) -> None:
    """The workers of the next runs to start commit into their run's own object directory."""
    world.coming.sandboxed = world.sandboxed = True


@event(1)
def untidy(world: World) -> None:
    """The workers of the next runs to start leave their slots so canopy cannot tidy them."""
    world.coming.untidy = True


@event(1)
def puts_right(world: World) -> None:
    """The operator puts every slot canopy kept right, so the next tick can tidy and return it."""
    world.put_slots_right()


@event(5, one_of("greedy", "greedy", "idle", "fails", "silent"))
def overseer(world: World, how: Overseer) -> None:
    """This step's overseer, if the tick runs one, plays `how`."""
    world.now.overseer = how


@event(2)
def late(world: World) -> None:
    """This step's tick starts no run its overseer asks for until the overseer's run has ended."""
    world.now.late = True


@event(1)
def finishes(world: World) -> None:
    """Every run held at work goes on now."""
    for pid in world.slow:
        world.slow[pid] = world.steps


@event(1.5, numbers(4))
def kills(world: World, index: int) -> None:
    """The machine kills a run held at work, as it does when it runs out of memory; its agent goes on."""
    if world.slow:
        world.kill(world.runner.children[sorted(world.slow)[index % len(world.slow)]])


# What goes wrong


@event(3, one_of("tracker", "vcs"))
def down(world: World, source: str) -> None:
    """A source, `tracker` or `vcs`, fails this step's read."""
    world.now.down.add(source)


@event(1.5)
def disk_low(world: World) -> None:
    """This step's tick finds the disk nearly full."""
    world.now.disk_low = True


@event(4, one_of(*deaths.TICK))
def tick_dies(world: World, where: DiesAt) -> None:
    """This step's tick is killed `where` (`deaths.DiesAt`); for one of `ENDING`, the next to end a dead run is."""
    if where in deaths.ENDING:
        world.ending = where
    else:
        world.now.dies_at = where


@event(1)
def interrupted(world: World) -> None:
    """The operator aborts this step's tick with a second Ctrl-C just after its main thread started a run."""
    world.now.dies_at = "interrupt"


@event(1.5, one_of(-90, -5, 16, 31, 45, 600, 1441, 2881, 20160))
def jumps(world: World, minutes: int) -> None:
    """The clock jumps `minutes`, back if negative, as a suspended machine's or a corrected clock does."""
    world.clock.passes(timedelta(minutes=minutes))


# The operator


@event(0.5)
def pauses(world: World) -> None:
    """The operator pauses the loop."""
    world.operator("pause")


@event(1.5)
def resumes(world: World) -> None:
    """The operator resumes the loop."""
    world.operator("resume")


@event(1, lambda rng: (rng.randrange(12), rng.choice(("", "--wrap-up"))))
def stops(world: World, index: int, how: str = "") -> None:
    """The operator stops a ticket's work, its run left to finish or asked to wrap up."""
    if ticket := world.ticket(index):
        world.operator("stop", ticket.key, *([how] if how else []))


@event(3, lambda rng: (rng.randrange(4), rng.choice(deaths.STOP)))
def ends(world: World, index: int, dies_at: DiesAt = "") -> None:
    """The operator ends a running run now, its ticket started in canopy first, as only such a ticket can be stopped.

    The command itself is killed at `dies_at`, if given (`deaths.DiesAt`).
    """
    if running := world.running():
        key = running[index % len(running)]
        world.operator("start", key)
        world.operator("stop", key, "--now", dies_at=dies_at or None)


@event(1, numbers(12))
def restarts(world: World, index: int) -> None:
    """The operator starts a ticket again."""
    if ticket := world.ticket(index):
        world.operator("start", ticket.key)


# Not drawn: what the world does to see that the loop still works once a plan is over (`machine.SETTLING`).


@event(0)
def calms(world: World) -> None:
    """The loop is resumed, the kept slots put right, and a ticket filed that nothing is wrong with, over any limit.

    No run that starts from now on is to go wrong, as an event may have asked of the next ones.
    """
    world.coming = type(world.coming)()
    world.research.fate = "repeat"
    world.research.page = "available"
    world.research.snapshot(world, quiet=True)
    world.operator("resume")
    world.put_slots_right()
    world.last_filed = world.file_ticket(over=True)


@event(5, one_of("file", "page"))
def explores(world: World, kind: str = "file") -> None:
    """Open a question with a local file or a page."""
    world.research.open(world, kind)


@event(10, one_of("yes", "yes", "yes", "no"))
def decides_source(world: World, action: str = "yes") -> None:
    """Decide the oldest outstanding proposal."""
    world.research.act(world, action)


@event(7, one_of("file", "page", "remove", "change"))
def source(world: World, action: str) -> None:
    """Propose another source or remove or change the underlying file."""
    world.research.act(world, action)


@event(8, one_of("edit", "advise", "stop", "budget"))
def steers(world: World, action: str) -> None:
    """Change the question, reply, stop, or increase the budget."""
    world.research.act(world, action)


@event(7, one_of("dies", "slow", "asks", "repeat"))
def round_does(world: World, how: str) -> None:
    """Set the fate of the next round independently of the ticket workers."""
    world.research.fate = how


@event(6, one_of("slow", "changes", "gone"))
def page(world: World, how: str) -> None:
    """The page changes, times out or disappears. Ask to check again."""
    world.research.page = how
    if how == "changes":
        world.research.revision += 1
    for e in explorations.every(world.conn):
        if e.status is not ExplorationStatus.STOPPED:
            for s in explorations.resources(world.conn, e.id):
                if s.path in world.research.urls and s.state is SourceState.ACCEPTED:
                    world.research.refresh(world, e.id, s.id)
                    return


@event(2)
def timed_task(world: World) -> None:
    """Opt a task into a timed return under the supported runtime (§50)."""
    if world.settings.runtime is Version.TWO:
        world.operator("task", "submit", "--allow-check-in", "Compare builds")
