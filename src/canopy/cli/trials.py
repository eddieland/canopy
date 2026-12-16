"""`canopy trial report`: a model trial's arms against its control, within each plan size (DESIGN §13)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

import click

from canopy.cli.common import open_context
from canopy.core import trials

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.core.trials import Line, Report

#: The report's columns after the size and the arm.
_COLUMNS: Final = ("tickets", "runs/ticket", "resumes/ticket", "failed/run", "$/ticket", "")


@click.group("trial")
def trial_group() -> None:
    """Read the model trials configured under `[runtime.trials]`."""


@trial_group.command("report")
@click.argument("agent", type=click.Choice([trials.WORKER]))
@click.option(
    "--until",
    metavar="YYYY-MM-DD",
    help="The trial to report, by its last day; the newest any ticket was drawn into if not given.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the report as one JSON object instead.")
@click.pass_context
def cmd_trial_report(click_ctx: click.Context, agent: str, *, until: str | None, as_json: bool) -> int:
    """Compare each arm of AGENT's trial with its control, within each plan size.

    A line per arm and size: the tickets drawn into it, and their worker runs: runs and resumes per ticket, the share
    of runs that ended failed, crashed, timed out, unpushed, or unknown, and the cost per ticket. An arm with fewer
    than 10 tickets of a size is marked too few to read. AGENT is `worker`, the one agent trials cover so far.
    """
    ctx = open_context(click_ctx)
    named = until or trials.latest(ctx.conn)
    if named is None:
        click.echo(f"No ticket was drawn into a {agent}s' trial.")
        return 0
    found = trials.report(ctx.conn, named)
    if as_json:
        click.echo(json.dumps(_as_json(found), indent=2))
    else:
        click.echo("\n".join(render(found)))
    return 0


def render(found: Report) -> list[str]:
    """The report as `canopy trial report` prints it.

    Returns:
        Its lines, without line ends.
    """
    tickets = sum(line.tickets for line in found.lines)
    head = f"The workers' trial until {found.until}: {tickets} ticket{'s' * (tickets != 1)} drawn."
    if not found.lines:
        return [head]
    rows = [(line.bucket, line.arm, *_cells(line)) for line in found.lines]
    uncosted = sum(line.uncosted for line in found.lines)
    notes = [
        "",
        f"Each arm is read against the control of its size. Under {trials.TOO_FEW} tickets, its rates are too few.",
    ]
    if uncosted:
        notes.append(f"$/ticket leaves out runs whose cost is unknown, on {uncosted} ticket{'s' * (uncosted != 1)}.")
    return [head, "", *_table(("size", "arm", *_COLUMNS), rows, left=2), *notes]


def _cells(line: Line) -> tuple[str, ...]:
    """A line's cells after its size and arm.

    Returns:
        Each, as the table prints it.
    """
    runs, resumes, cost = line.per_ticket(line.runs), line.per_ticket(line.resumes), line.per_ticket(line.cost_usd)
    failed = line.failed / line.runs if line.runs else None
    return (
        str(line.tickets),
        _rate(runs, 1),
        _rate(resumes, 1),
        _rate(failed, 2),
        _rate(cost, 2),
        "too few" if line.too_few else "",
    )


def _rate(value: float | None, places: int) -> str:
    """A rate as the table prints it, `-` for none.

    Returns:
        The text.
    """
    return "-" if value is None else f"{value:.{places}f}"


def _table(heads: Sequence[str], rows: Sequence[Sequence[str]], *, left: int) -> list[str]:
    """A table, its first `left` columns left-aligned and the rest right-aligned, each as wide as its widest cell.

    Returns:
        Its head, then a line per row, without trailing space.
    """
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(heads)]

    def line(cells: Sequence[str]) -> str:
        aligned = [f"{c:<{w}}" if i < left else f"{c:>{w}}" for i, (c, w) in enumerate(zip(cells, widths, strict=True))]
        return "  ".join(aligned).rstrip()

    return [line(heads), *(line(row) for row in rows)]


def _as_json(found: Report) -> dict[str, object]:
    """The report as `--json` prints it.

    Returns:
        Its trial and lines, each with its counts.
    """
    return {
        "agent": trials.WORKER,
        "until": found.until,
        "too_few_under": trials.TOO_FEW,
        "lines": [
            {
                "size": line.bucket,
                "arm": line.arm,
                "tickets": line.tickets,
                "runs": line.runs,
                "resumes": line.resumes,
                "failed": line.failed,
                "cost_usd": round(line.cost_usd, 6),
                "uncosted_tickets": line.uncosted,
                "too_few": line.too_few,
            }
            for line in found.lines
        ],
    }
