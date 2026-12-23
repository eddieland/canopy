"""What an exploration's rounds have used of its budget (DESIGN §47), and whether that budget is spent.

An exploration that is `open` is one within its budget: whatever would open one, the operator's advice
(`conversation.reply`) or a new budget (`explorations.set_budget`), asks here first, and leaves one whose budget is
used `spent`. So this sits below both, and reads the journal only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from canopy.core import records

if TYPE_CHECKING:
    import sqlite3


@dataclass(frozen=True)
class Spent(records.View):
    """What an exploration's rounds have used of its budget."""

    #: The rounds it started, one still running among them: each counts, whatever came of it.
    rounds: int
    #: What their runs cost in dollars, as the runtime reported it, and how many of them reported a cost.
    cost_usd: float
    priced: int


def spent(conn: sqlite3.Connection, exploration_id: int) -> Spent:
    """Return what exploration `exploration_id`'s rounds have used of its budget (DESIGN §47).

    A round's cost is its run's, a `chore_runs` row's. A run whose runtime reported no cost adds none, and is left
    out of `priced`, so a reader can say the dollars are a floor.

    Returns:
        Its rounds, what they cost, and how many reported a cost; all 0 for one with no round.
    """
    query = (
        records.view(Spent, "count(*) AS rounds, total(c.cost_usd) AS cost_usd, count(c.cost_usd) AS priced")
        .from_("exploration_rounds r")
        .join("chore_runs c ON c.id = r.run_id")
        .where("r.exploration_id = ?", exploration_id)
    )
    found = query.one(conn)
    return found if found is not None else Spent(rounds=0, cost_usd=0.0, priced=0)


def over_budget(exploration: records.Exploration, used: Spent) -> str | None:
    """Say why `exploration`'s budget is spent, given what its rounds `used`, or None while it is not.

    A round with no cost still counts as a round, so the rounds bound an exploration whose runtime reports no cost.

    Returns:
        The reason, in canopy's words, or None.
    """
    if used.rounds >= exploration.max_rounds:
        return f"it has run {used.rounds} of the {exploration.max_rounds} rounds its budget allows"
    if exploration.max_cost_usd is not None and used.cost_usd >= exploration.max_cost_usd:
        return f"its rounds cost ${used.cost_usd:.2f} of the ${exploration.max_cost_usd:.2f} its budget allows"
    return None
