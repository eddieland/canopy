"""`canopy agreement`: how the derivation agreed with the overseer over the last days (DESIGN §30, §37; ROADMAP M38)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import click

from canopy.cli.common import CliError, open_context, require_workspace, runner_of
from canopy.cli.spend import since_text
from canopy.core import config, db, spend, sql
from canopy.infra import logs, text
from canopy.loop import agreement

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.loop.agreement import Agreement, Pattern, RowCounts

#: The rows tables' count columns after the row. `phase only` is of the disagreements: the decisions, then the
#: situations. `to rule` is the decisions that still count against the row: neither phase only nor ruled on.
_ROW_COUNTS: Final = (
    "decisions",
    "agree",
    "disagree",
    "phase only",
    "to rule",
    "situations",
    "disagreeing",
    "phase only",
)
#: The sources table's columns after the source.
_SOURCE_COLUMNS: Final = ("kind", "tick runs", "poll runs", "failed", "median s", "s per tick")
#: How many of the sources table's columns are words, the source's name and its kind, aligned left.
_WORDS: Final = 2
#: How many of a pattern's tickets its line names; `--json` gives them all.
_TICKETS: Final = 5


@click.command("agreement")
@click.option(
    "--days",
    type=click.IntRange(min=1, max=spend.MAX_DAYS),
    default=spend.DEFAULT_DAYS,
    show_default=True,
    metavar="N",
    help="How many local days to read, today's so far included.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the agreement as one JSON object instead.")
@click.option(
    "--ci-waits",
    is_flag=True,
    help="Replay recorded waits on red builds by cause, read-only and offline. With --json, keep every differing tick.",
)
@click.pass_context
def cmd_agreement(click_ctx: click.Context, *, days: int, as_json: bool, ci_waits: bool) -> int:
    """Count, per row of the phase table, how the derivation agreed with the overseer over the last days.

    A row moves into the harness only on a measurement that shows the derivation right on it: over the tickets the row
    alone held for, at least three situations and no disagreement left to rule on. This reads the live ticks of the
    window that closed ok and ran their overseer: per row, the tickets compared, how many agreed and disagreed, and the
    distinct tickets (situations), a floor, since one PR decided each tick is one. The operator's review requests are
    one more row, review_request, each counted by its PR. What the harness would do about a red build is two more,
    ci_red_resume and ci_red_wait, over the tickets only ci_red held for: that row allows a resume and a wait alike, so
    its own count cannot say which was right. A ticket under several rows counts against each, so a second
    table counts each row over the tickets it alone held for, the only ones the harness would take. "phase only" counts
    the disagreements where the overseer's decision was one the rows allow and only the phase it left differs, which
    never counts against a row. Each row's disagreements are grouped into patterns, for the operator to rule on once
    each, marked action or both: what the overseer decided that the rows did not allow, or what a guard refused it when
    it decided nothing, the phase it left that none held, how many decisions, the distinct tickets, and a few of the
    overseer's rationales. "to rule" counts the decisions of the patterns not yet ruled on. A pattern ruled on is one
    line with the day of its ruling, and those about the phase alone are only counted. The patterns are over every
    ticket, so a row with none to rule on in the second table may still have some listed. A ticket or request with a
    stale subject is counted apart. Then each connector source's runs and seconds. --json gives every pattern, with its
    ruling, and each disagreement once per ticket or PR and reason, with the ticks it held across and the overseer's
    rationale.
    """
    if ci_waits:
        found = _replay_waits(click_ctx, days)
    else:
        found = agreement.agreement(open_context(click_ctx).conn, datetime.now(UTC), days)
    click.echo(json.dumps(found.as_json(), indent=2) if as_json else "\n".join(render(found, ci_waits=ci_waits)))
    return 0


def _replay_waits(click_ctx: click.Context, days: int) -> Agreement:
    # Keep the workspace's trust checks without starting telemetry, running migrations or loading today's policy.
    root = require_workspace()
    config.check_untracked(runner_of(click_ctx), root)
    state = root / config.WORKSPACE_STATE_DIR
    if not logs.private_dir(state):
        raise CliError(f"{state} must exist and be private to you")
    uri = f"{(state / db.DB_FILE_NAME).as_uri()}?mode=ro"
    try:
        with (
            closing(sqlite3.connect(uri, uri=True, timeout=db.BUSY_SECONDS, factory=sql.Connection)) as conn,
            db.read_snapshot(conn),
        ):
            return agreement.agreement(conn, datetime.now(UTC), days, ci_waits=True)
    except sqlite3.Error as exc:
        raise CliError(f"Cannot replay CI waits from this journal: {exc}") from exc


def render(found: Agreement, *, ci_waits: bool = False) -> list[str]:
    """The agreement as `canopy agreement` prints it: the rows, the disagreements by pattern, then the sources.

    A rationale is the overseer's text, which read tickets and PRs: shown as data, made printable on a line of its own,
    whole, since ruling on a pattern reads all of it.

    Returns:
        Its lines, without line ends.
    """
    head = (
        f"The derivation against the overseer over {_counted(found.days, 'day')}, since {since_text(found.since)}: "
        f"{_counted(found.ticks, 'tick')} compared, {_counted(found.decisions, 'ticket decision')}."
    )
    lines = [head, ""]
    if ci_waits:
        lines.append("Waits proposed for red builds, by cause. Each situation is one distinct ticket per cause.")
        if not found.rows:
            return [*lines, "No recorded CI waits to compare."]
        return [*lines, *_rows(found.rows), "", *_patterns(found.patterns)]
    if not found.rows and not found.stale:
        lines.append("No live tick of the window that ran its overseer derived a ticket.")
    else:
        lines.extend(_rows(found.rows))
        if found.alone:
            lines.extend(["", "Alone: each row over the tickets no other row held for.", *_rows(found.alone)])
        on = _counted(found.stale_tickets, "ticket")
        if found.stale_requests:
            on += f" and {_counted(found.stale_requests, 'review request')}"
        lines.append(f"Stale, counted apart: {_counted(found.stale, 'decision')} on {on}.")
    lines.append("")
    lines.extend(_patterns(found.patterns))
    lines.append("")
    lines.extend(_sources(found))
    return lines


def _counted(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _rows(rows: Sequence[RowCounts]) -> list[str]:
    width = max([len("row"), *(len(r.row) for r in rows)])
    lines = [f"{'row':<{width}}" + "".join(f"  {h}" for h in _ROW_COUNTS)]
    for r in rows:
        counts = (
            r.decisions,
            r.agrees,
            r.disagrees,
            r.phase_only,
            r.to_rule,
            r.situations,
            r.disagreeing,
            r.disagreeing_phase_only,
        )
        lines.append(
            f"{r.row:<{width}}" + "".join(f"  {n:>{len(h)}}" for h, n in zip(_ROW_COUNTS, counts, strict=True)),
        )
    return lines


def _patterns(patterns: Sequence[Pattern]) -> list[str]:
    if not patterns:
        return ["No disagreement."]
    phase_only = [p for p in patterns if p.mismatch == "phase"]
    ruled = [(p, p.ruling.ruled) for p in patterns if p.ruling is not None]
    to_rule = [p for p in patterns if p.mismatch != "phase" and p.ruling is None]
    head = (
        "Disagreements to rule on, by pattern, per row: what the overseer decided that no row allowed, what a guard "
        "refused it when it decided nothing, and the phase it left that none held; a few rationales below."
    )
    lines = [head if to_rule else "No disagreement to rule on."]
    for p in to_rule:
        tickets = ", ".join(p.tickets[:_TICKETS])
        if len(p.tickets) > _TICKETS:
            tickets += f" and {len(p.tickets) - _TICKETS} more"
        lines.append(f"{_pattern(p)} ({tickets})")
        for e in p.examples:
            rationale = " ".join(text.printable(e.rationale).split()) or "(no rationale)"
            lines.append(f"      {e.ticket_key}, tick {e.tick}: {rationale}")
    if ruled:
        lines.append("Already ruled the overseer's mistake, so not counted against the row:")
        lines.extend(f"{_pattern(p)}, ruled {day}" for p, day in ruled)
    if phase_only:
        lines.append(
            f"About the phase alone, never counted against a row: {_counted(len(phase_only), 'pattern')}, "
            f"{_counted(sum(p.decisions for p in phase_only), 'decision')}; --json lists them.",
        )
    return lines


def _pattern(p: Pattern) -> str:
    shared = [f"decided {', '.join(p.decided) or 'nothing'}"]
    if p.refused:
        shared.append(f"refused {', '.join(p.refused)}")
    if p.left:
        shared.append(f"left {', '.join(p.left)}")
    return (
        f"  {p.row}  [{p.mismatch}]  {', '.join(shared)}: {_counted(p.decisions, 'decision')}, "
        f"{_counted(len(p.tickets), 'situation')}"
    )


def _sources(found: Agreement) -> list[str]:
    if not found.sources:
        return ["No connector ran in the window."]
    rows = [
        (
            s.source,
            s.kind,
            str(s.tick_runs),
            str(s.poll_runs),
            str(s.failed),
            "-" if s.median_seconds is None else f"{s.median_seconds:.1f}",
            "-" if s.seconds_per_tick is None else f"{s.seconds_per_tick:.1f}",
        )
        for s in found.sources
    ]
    table = [("source", *_SOURCE_COLUMNS), *rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    # The source and its kind are words, read from the left; the rest are numbers, lined up on the right.
    return [
        "  ".join(
            cell.ljust(w) if i < _WORDS else cell.rjust(w) for i, (cell, w) in enumerate(zip(row, widths, strict=True))
        )
        for row in table
    ]
