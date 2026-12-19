"""What a member's worker found of its epic's plan that could not hold, reaching the epic (DESIGN §43, M76 stage 2).

A member's `implement` or `resume` names in its result each requirement or contract of the approved plan it worked
within that could not hold, with a sentence, as its planner names `drift`. The harness holds each id to that plan's
requirements and contracts, dropping any other, and records what is left as findings on the epic, in the transaction
that closes the run. A finding is data (TRUST_MODEL T1): it changes no plan and reaches no other member. It is open
while the plan it was found against is still the epic's latest approved one, so an approval of a revision settles it.

The epic's open findings raise one attention item, `epic_finding`, named `epic:N`, read from the journal as the list is
listed, as an epic's `plan_review` is: while a finding against a requirement or a contract the plan does not mark
provisional is newer than the operator's last reply to the epic. Their reply starts the next plan run, as any reply
does, and that run reads every open finding beside it (`prompt_lines`), so the operator carries no text between
sessions. A finding against a provisional contract is expected news: recorded, and read by the next plan run, but it
raises nothing.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from canopy.core import contract, conversation, db, epic_outline, epics, records
from canopy.core.items import Item

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Sequence

#: The attention reason the open findings raise, about the epic.
REASON: Final = "epic_finding"
#: The group of a member's worker's result's fields that names them, asked of a member with an approved epic plan.
GROUP: Final = "epic"
#: The most findings one run's result is read for, and the longest a finding's reason is kept: a sentence.
MAX_FINDINGS: Final = 20
MAX_WHY: Final = 300


class FindingReport(BaseModel):
    """One finding, as a worker's `result` call names it."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    id: StrictStr = Field(description="The requirement or contract of the epic's plan, by its id: `R2`, `C1`.")
    why: StrictStr = Field(description="In a sentence, what you found that it could not hold, and what you did.")


class Group(BaseModel):
    """What a member's worker found of its epic's plan, a group of its result's fields (`core.run_result`)."""

    model_config = ConfigDict(frozen=True, defer_build=True)

    findings: list[FindingReport] = Field(
        default_factory=list,
        max_length=MAX_FINDINGS,
        description="Each requirement or contract of the epic's plan that this work found could not hold as the plan "
        "says, each with why; whatever your status. Leave the field out when the work kept to the plan.",
    )


@dataclass(frozen=True)
class Finding:
    """A finding the harness keeps: an id the approved plan holds, and why, cut to one line."""

    ref: str
    why: str


def parse(text: str) -> object:
    """Read the `findings` field of `text`, the result a run reported, as it reported it (DESIGN §13).

    Returns:
        The field's value as JSON gave it, None when there is no such field or no valid result.
    """
    found = contract.last_line(_Reported, text)
    return found.findings if found is not None else None


def check(reported: object, outline: epic_outline.Outline) -> list[Finding]:
    """Hold what a run's `findings` field names to `outline`, the approved plan it worked within (DESIGN §43).

    The field is model text: an entry that is not an object of an `id` and a `why`, or whose id the plan does not hold
    as a requirement or a contract, is dropped, never a reason to refuse the run's result. An id named twice is kept
    once, with its first reason.

    Returns:
        The findings to record, in the result's order, at most `MAX_FINDINGS`.
    """
    if not isinstance(reported, list):
        return []
    held = frozenset(outline.requirements) | frozenset(outline.contracts)
    found: dict[str, str] = {}
    for entry in cast("list[object]", reported)[:MAX_FINDINGS]:
        if not isinstance(entry, dict):
            continue
        fields = cast("dict[str, object]", entry)
        ref, why = fields.get("id"), fields.get("why")
        if isinstance(ref, str) and ref in held and isinstance(why, str) and why.strip() and ref not in found:
            line = " ".join(why.split())
            found[ref] = line if len(line) <= MAX_WHY else f"{line[: MAX_WHY - 3]}..."
    return list(itertools.starmap(Finding, found.items()))


def record(
    conn: sqlite3.Connection,
    findings: Sequence[Finding],
    *,
    plan: records.EpicPlan,
    run_id: int,
    key: str,
    provisional: Iterable[str],
) -> None:
    """Record `findings`, from run `run_id` of member `key`, against approved plan `plan`, in the caller's transaction.

    `provisional` are the contracts that plan marks provisional.
    """
    if not findings:
        return
    marked = frozenset(provisional)
    rows = records.insert_rows(
        records.EpicFinding,
        ("epic_id", "epic_plan_id", "run_id", "ticket_key", "ref", "why", "provisional", "at"),
    )
    now = db.now()
    rows.many(conn, [(plan.epic_id, plan.id, run_id, key, f.ref, f.why, f.ref in marked, now) for f in findings])


def open_of(conn: sqlite3.Connection, epic_id: int) -> list[records.EpicFinding]:
    """Return epic `epic_id`'s open findings: those against its latest approved plan, the oldest first."""
    plan = epics.approved_plan(conn, epic_id)
    if plan is None:
        return []
    query = records.select(records.EpicFinding).where("epic_id = ? AND epic_plan_id = ?", epic_id, plan.id)
    return query.order_by("id").all(conn)


def items(conn: sqlite3.Connection) -> list[Item]:
    """Return an `epic_finding` item for each epic whose open findings wait on the operator, as the list lists it (§43).

    One waits while a finding against what the plan does not mark provisional is newer than the operator's last reply
    to the epic, and the epic is not stopped. Each item names the epic and the ids, never a finding's words: the list
    reaches sinks whose audience may not be the operator, and an epic is private (§36).

    Returns:
        The items, by epic, each open since its oldest such finding.
    """
    found: list[Item] = []
    for epic in reversed(epics.every(conn)):
        if epic.stopped_at is not None:
            continue
        replied = max((m.at for m in epics.messages_of(conn, epic.id)), default="")
        waiting = [f for f in open_of(conn, epic.id) if not f.provisional and f.at > replied]
        if not waiting:
            continue
        ref = f"{conversation.EPIC}:{epic.id}"
        ids = ", ".join(epic_outline.ordered({f.ref for f in waiting}))
        count = f"{len(waiting)} {'finding' if len(waiting) == 1 else 'findings'}"
        detail = (
            f"{ref}'s members found its plan could not hold {ids} ({count}): read them with `canopy show {ref}`, "
            f"then reply to it for a revised plan (`canopy reply {ref}`), which reads them"
        )
        found.append(Item(ref, REASON, detail, waiting[0].at))
    return found


def prompt_lines(conn: sqlite3.Connection, epic_id: int) -> str | None:
    """Return the open findings as an epic's next plan run reads them: one line each, the worker's words as data.

    Returns:
        The lines, or None while the epic has none open.
    """
    lines: list[str] = []
    for f in open_of(conn, epic_id):
        mark = " (a provisional contract)" if f.provisional else ""
        lines.append(f"- {f.ref}{mark}, from {f.ticket_key}'s run {f.run_id}: {conversation.printable(f.why)}")
    return "\n".join(lines) or None


class _Reported(BaseModel):
    """A run's `findings` field, of any shape: `check` reads it."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    findings: object = None
