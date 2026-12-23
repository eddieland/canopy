"""Plans: what happens in a world, step by step, drawn from a seed.

A plan is data, a list of `Step`s, so the same plan plays the same way, a failing one can be written down, and one
with steps or events taken out is still a plan. `draw` is the only place the soak machine uses a random number.
"""

from __future__ import annotations

import json
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from tests.soak.events import KINDS, Event, Step

#: How long a step may take, in minutes: mostly a loop's pace, sometimes a night or a weekend.
MINUTES: Final = (1, 2, 5, 5, 10, 10, 10, 15, 30, 30, 60, 240, 720, 2880)


#: The weights of a plan with much going on at once: tickets to work, workers and overseers that misbehave, and few of
#: the events that keep a tick from doing anything.
ROUGH: Final[Mapping[str, float]] = {
    "files": 16,
    "worker": 26,
    "overseer": 26,
    "comments": 14,
    "ci": 20,
    "tick_dies": 6,
    "pauses": 0.3,
    "disk_low": 0.3,
    "down": 1,
}


@dataclass(frozen=True)
class Profile:
    """How a plan is drawn: how busy each step is, and which kinds of event it may hold.

    The defaults are rough on purpose: a plan in which little goes on at once meets no guard, and holds with the guard
    taken out of canopy too.
    """

    #: The chance a step holds an event at all, and then another, and another.
    busy: float = 0.92
    #: The weight of each kind, by name, where it differs from `KINDS`'; 0 leaves a kind out.
    weights: Mapping[str, float] = field(default_factory=lambda: ROUGH)


def draw(seed: int, steps: int, profile: Profile | None = None) -> list[Step]:
    """Draw a plan of `steps` steps from `seed`: the same seed, steps, and profile give the same plan.

    It opens with a few tickets filed, so a short plan has something to work.
    """
    profile = profile or Profile()
    rng = random.Random(seed)  # noqa: S311  (a seed for a test's plan, not a secret)
    names = list(KINDS)
    weights = [profile.weights.get(name, KINDS[name].weight) for name in names]
    plan = [Step((Event("files"),), 5) for _ in range(rng.randint(1, 3))]
    while len(plan) < steps:
        events: list[Event] = []
        while rng.random() < profile.busy and len(events) < 3:
            [name] = rng.choices(names, weights)
            events.append(Event(name, KINDS[name].args(rng)))
        plan.append(Step(tuple(events), rng.choice(MINUTES)))
    return plan[:steps]


def dumps(plan: Sequence[Step]) -> str:
    """`plan` as JSON, a line a step, which `loads` reads back."""
    lines = [json.dumps({"events": [[e.kind, *e.args] for e in step.events], "minutes": step.minutes}) for step in plan]
    return "[\n" + ",\n".join(f"  {line}" for line in lines) + "\n]\n"


def loads(text: str) -> list[Step]:
    """The plan `dumps` wrote as `text`."""
    return [
        Step(tuple(Event(str(kind), tuple(args)) for kind, *args in step["events"]), int(step["minutes"]))
        for step in json.loads(text)
    ]


def as_code(plan: Sequence[Step]) -> str:
    """`plan` as the Python that makes it, for a regression test's body."""
    lines: list[str] = []
    for step in plan:
        events = ", ".join(f"E({e.kind!r}{''.join(f', {a!r}' for a in e.args)})" for e in step.events)
        lines.append(f"    S({events}{', ' if events else ''}minutes={step.minutes}),")
    return "[\n" + "\n".join(lines) + "\n]"
