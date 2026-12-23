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

from canopy.loop import tick

if TYPE_CHECKING:
    from tests.soak.world import DiesAt, Fate, Overseer, World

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


@event(10, one_of("fails", "asks", "silent", "times_out", "crashes", "dies", "slow", "slow"))
def worker(world: World, fate: Fate) -> None:
    """The runs this step's tick starts have workers that do `fate`."""
    world.now.fate = fate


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


# What goes wrong


@event(3, one_of("tracker", "vcs"))
def down(world: World, source: str) -> None:
    """A source, `tracker` or `vcs`, fails this step's read."""
    world.now.down.add(source)


@event(1.5)
def disk_low(world: World) -> None:
    """This step's tick finds the disk nearly full."""
    world.now.disk_low = True


@event(3, one_of("gc", "reconcile", "connectors", "state", "overseer", "spawn", "spawn"))
def tick_dies(world: World, where: DiesAt) -> None:
    """This step's tick is killed `where`: at a step of `tick.Step` by name, or `spawn`."""
    assert where in set(tick.Step), f"no step of a tick is named {where}"
    world.now.dies_at = where


@event(1.5, one_of(-90, -5, 45, 600, 2880, 20160))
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


@event(1, numbers(12))
def stops(world: World, index: int) -> None:
    """The operator stops a ticket's work."""
    if ticket := world.ticket(index):
        world.operator("stop", ticket.key)


@event(1, numbers(12))
def restarts(world: World, index: int) -> None:
    """The operator starts a ticket again."""
    if ticket := world.ticket(index):
        world.operator("start", ticket.key)


# Not drawn: what the world does to see that the loop still works once a plan is over (`machine.SETTLING`).


@event(0)
def calms(world: World) -> None:
    """The loop is resumed, and a ticket is filed that nothing is wrong with, however many there are."""
    world.operator("resume")
    world.last_filed = world.file_ticket(over=True)
