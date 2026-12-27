"""Operator-only exploration reads and the exploration verb of act (DESIGN §27, §47).

The list and detail are projections, never a file preview, a page body or a mark that a brief was read.
An act carries one typed change. Advice and stop already have their own verbs on act.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Annotated, Final, Literal, assert_never

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr

from canopy.core import conversation, db, exploration_age, exploration_budget, exploration_rounds, explorations, reports
from canopy.core.exploration_result import Suggestion  # noqa: TC001  (Pydantic schema)
from canopy.explorations import pages

if TYPE_CHECKING:
    from canopy.core import records
    from canopy.core.context import Context

TOOL: Final = "explorations"
Id = Annotated[StrictInt, Field(ge=1, le=2**53 - 1)]


class Browse(reports.Request):
    """A list, or a single exploration."""

    id: Id | None = Field(None, description="Omit to list explorations. Give a numeric exploration id to show one.")


class Open(reports.Request):
    """An opening prompt, optional sources and budget."""

    action: Literal["open"] = Field(description="Open a new exploration.")
    prompt: StrictStr = Field(max_length=explorations.MAX_QUESTION, description="The operator's prompt or question.")
    scope: StrictBool = Field(
        default=True,
        description="Draft a question and stopping rule first. Always on without sources.",
    )
    sources: tuple[Suggestion, ...] = Field(
        (),
        max_length=explorations.MAX_SOURCES,
        description="Proposals, each with a reason. The operator decides on each in the UI.",
    )
    until: StrictStr | None = Field(None, description="Optional stopping rule in the operator's words.")
    every_minutes: StrictInt = Field(explorations.DEFAULT_EVERY_MINUTES, description="Minutes between rounds.")
    rounds: StrictInt = Field(explorations.DEFAULT_ROUNDS, description="Round budget.")
    usd: StrictFloat | None = Field(None, description="Optional dollar limit.")


class Target(reports.Request):
    """An existing exploration."""

    id: Id = Field(description="The exploration's numeric id.")


class Edit(Target):
    """Change either or both of the operator's instructions."""

    action: Literal["edit"] = Field(description="Edit the question or stopping rule. Cannot accept a draft.")
    question: StrictStr | None = Field(None, description="Replacement question.")
    until: StrictStr | None = Field(None, description="Replacement stopping rule.")
    clear_until: StrictBool = Field(default=False, description="Remove the existing stopping rule.")


class Propose(Target):
    """One proposal, no decision."""

    action: Literal["propose"] = Field(description="Propose a single source for the operator to decide on.")
    source: Suggestion = Field(description="An exact path or address with a name, kind and reason.")


class Budget(Target):
    """Replace budget limits."""

    action: Literal["budget"] = Field(description="Set the round or dollar limit, or both.")
    rounds: StrictInt | None = Field(None, description="Total round limit.")
    usd: StrictFloat | None = Field(None, description="Total dollar limit.")


class Refresh(Target):
    """Request a check of a previously approved address, by id alone."""

    action: Literal["refresh"] = Field(description="Ask canopy to check an accepted page once.")
    source_id: Id = Field(description="The id of an accepted page returned by explorations.")


Change = Annotated[Open | Edit | Propose | Budget | Refresh, Field(discriminator="action")]


def perform(ctx: Context, change: Change) -> str:
    """Perform an exploration change as part of act.

    Returns:
        Acknowledgement without fetched content.

    Raises:
        Refused: inside a run, or when the command's guard refuses it.
    """
    conversation.check_operator()
    match change:
        case Open():
            opened = explorations.open_(
                ctx.conn,
                change.prompt,
                scope=change.scope,
                sources=[explorations.Source(s.name, s.path, s.kind, s.reason) for s in change.sources],
                agent=True,
                until=change.until,
                every_minutes=change.every_minutes,
                max_rounds=change.rounds,
                max_cost_usd=change.usd,
            )
            return f"Opened exploration:{opened.id}. Decisions wait for the operator in the web UI."
        case Edit():
            explorations.edit(
                ctx.conn,
                change.id,
                question=change.question,
                until=change.until,
                clear_until=change.clear_until,
            )
            return f"Edited exploration:{change.id}."
        case Propose():
            s = change.source
            row = explorations.propose(
                ctx.conn,
                change.id,
                explorations.Source(s.name, s.path, s.kind),
                reason=s.reason,
                agent=True,
            )
            return f"Proposed source {row.id} for exploration:{change.id}. Decide in the web UI."
        case Budget():
            result = explorations.set_budget(ctx.conn, change.id, max_rounds=change.rounds, max_cost_usd=change.usd)
            return f"Set budget of exploration:{change.id}. It is {result.exploration.status}."
        case Refresh():
            return pages.refresh(ctx, change.id, change.source_id)
        case _ as unreachable:
            assert_never(unreachable)


def browse(ctx: Context, request: Browse) -> str:
    """Read the operator's explorations, without raw source content.

    Returns:
        The list or one exploration, as JSON.

    Raises:
        reports.Refused: no such exploration.
    """
    if request.id is None:
        return json.dumps([_summary(ctx, e) for e in explorations.every(ctx.conn)])
    e = explorations.get(ctx.conn, request.id)
    if e is None:
        raise reports.Refused("no such exploration")
    scope = explorations.pending_scope(ctx.conn, e.id)
    version, brief = exploration_rounds.current(ctx.conn, e.id)
    last = explorations.latest_round(ctx.conn, e.id)
    ages = exploration_age.summaries(ctx.conn, e.id, last, db.parse_time(db.now()))
    return json.dumps(
        {
            **_summary(ctx, e),
            "until": e.until,
            "every_minutes": e.every_minutes,
            "status_reason": e.status_reason,
            "draft": {"question": scope.question, "until": scope.until, "missing": scope.missing}
            if scope and scope.round_id
            else None,
            "sources": [
                {
                    "id": s.id,
                    "name": s.name,
                    "kind": s.kind,
                    "path": s.path,
                    "origin": s.origin,
                    "proposer": s.proposer,
                    "reason": s.reason,
                    "state": s.state,
                    "fetched_at": s.fetched_at,
                    "sha256": s.sha256,
                    "fetch_note": s.fetch_note,
                    "refresh_at": s.refresh_at,
                    "age": ages.get(s.name),
                }
                for s in explorations.resources(ctx.conn, e.id)
            ],
            "version": version,
            "brief": brief.model_dump(mode="json") if version else None,
            "latest_round": {"number": last.n, "summary": last.summary, "said": last.said, "outcome": last.outcome}
            if last
            else None,
            "pending_advice": [m.body for m in explorations.pending_advice(ctx.conn, e.id)],
        },
    )


def _summary(ctx: Context, e: records.Exploration) -> dict[str, object]:
    used = exploration_budget.spent(ctx.conn, e.id)
    return {
        "id": e.id,
        "question": e.question,
        "status": e.status,
        "waiting": explorations.waiting(ctx.conn, e.id),
        "rounds": used.rounds,
        "cost_usd": used.cost_usd,
        "max_rounds": e.max_rounds,
        "max_cost_usd": e.max_cost_usd,
    }
