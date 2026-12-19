"""An epic's plan held to what merged (DESIGN §43, M76 stage 4).

When a member's PR merges after the epic's plan was last approved, the plan may be behind it: what was built is the
design now, whether it kept to the plan or not. The harness reads each merge from what it records as a PR ends
(`unit_changes`, §45), for the PRs of a member's units, and the epic raises one attention item, `epic_behind`, named
`epic:N`, read from the journal as the list is listed: while a member's PR merged after the plan's latest approval and
after the operator's last reply to the epic. So they hear once, and decide.

One action answers it, `revision_ask`: the operator's message to the epic, written for them, naming what merged since
the approval and the findings still open, which asks the next plan run to read the merged work and propose a revision
where the plan is behind it, and none where it is not. It is a reply like any other: it starts the next plan run, and
the plan it proposes waits on the operator's approval. A member a coworker built by hand, which canopy never worked,
has no unit and is not read here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from canopy.core import conversation, epic_findings, epics, records, sql
from canopy.core.items import Item
from canopy.core.vocab import PrState

if TYPE_CHECKING:
    import sqlite3

#: The attention reason a merge the plan may be behind raises, about the epic.
REASON: Final = "epic_behind"


def merged_since(conn: sqlite3.Connection, epic_id: int) -> list[records.UnitChange]:
    """Return the PRs of epic `epic_id`'s members that merged since its plan was last approved, the oldest first.

    Returns:
        Each merge as the harness recorded it; none while no plan of it is approved.
    """
    plan = epics.approved_plan(conn, epic_id)
    if plan is None or plan.approved_at is None:
        return []
    keys = [m.ticket_key for m in epics.members_of(conn, epic_id)]
    if not keys:
        return []
    query = records.select(records.UnitChange).where("state = ? AND recorded_at > ?", PrState.MERGED, plan.approved_at)
    query = query.where("{}", sql.in_("ticket_key", keys))
    return query.order_by("recorded_at, ticket_key, repo").all(conn)


def items(conn: sqlite3.Connection) -> list[Item]:
    """Return an `epic_behind` item for each epic whose plan may be behind what merged, as the list lists it (§43).

    One is open while a member's PR merged after the plan's latest approval and after the operator's last reply to the
    epic, and the epic is not stopped. It names the members, never the plan's text: an epic is private (§36).

    Returns:
        The items, by epic, each open since the oldest such merge.
    """
    found: list[Item] = []
    for epic in reversed(epics.every(conn)):
        if epic.stopped_at is not None:
            continue
        replied = max((m.at for m in epics.messages_of(conn, epic.id)), default="")
        merged = [m for m in merged_since(conn, epic.id) if m.recorded_at > replied]
        if not merged:
            continue
        ref = f"{conversation.EPIC}:{epic.id}"
        keys = ", ".join(dict.fromkeys(m.ticket_key for m in merged))
        detail = (
            f"{keys} merged since you approved {ref}'s plan, which may be behind what was built: "
            f"`canopy epic revise {ref}` asks its planner to read it and propose a revision"
        )
        found.append(Item(ref, REASON, detail, merged[0].recorded_at))
    return found


def revision_ask(conn: sqlite3.Connection, epic_id: int) -> str | None:
    """Return the operator's message asking epic `epic_id`'s next plan to catch up with what merged and was found.

    Written for them by `canopy epic revise`: what merged since the plan was approved, each PR with its member and,
    where recorded, the commits its branch spanned, and the open findings by id. Their command is their word for it.

    Returns:
        The message, or None when nothing merged since and no finding is open.
    """
    merged = merged_since(conn, epic_id)
    found = epic_findings.open_of(conn, epic_id)
    if not merged and not found:
        return None
    lines = [
        (
            "Bring the plan up to date with the work: read what merged and what was found since I approved it, and "
            "propose a revision where the plan is behind it, keeping its ids; change nothing where it is not."
        ),
    ]
    if merged:
        lines.append("\nMerged since:")
        lines.extend(f"- {m.ticket_key}'s PR {m.pr_url}{_span(m)}" for m in merged)
    if found:
        refs = ", ".join(dict.fromkeys(f.ref for f in found))
        lines.append(
            f"\nFindings still open, against {refs}: the section on what its tickets found lists each.",
        )
    return "\n".join(lines)


def _span(merged: records.UnitChange) -> str:
    """Return where a merged PR's branch left its base and its head, as the harness recorded them, if it did."""
    if merged.merge_base_sha is None or merged.head_sha is None:
        return ""
    return f", its branch from {merged.merge_base_sha[:12]} to {merged.head_sha[:12]} in `{merged.repo}`"
