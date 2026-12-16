"""`canopy health`: how the agent runs of the last days ended, the newest failures and their causes, and refusals.

Then, for the operator alone, where the sandbox stands, and, when canopy was installed from git, whether its source's
branch is at another commit now: an agent that read the first from inside one of canopy's own runs would see the
machine as its sandbox shows it, and the second asks the source over the network, which no run's report does.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, assert_never

import click

from canopy.cli.common import open_context
from canopy.cli.spend import cost_text, since_text
from canopy.core import conversation, db, health, reports, spend
from canopy.setup import install_health, sandbox_health

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.core.health import Cause, Duration, Failure, Health
    from canopy.setup.install_health import Standing as Install
    from canopy.setup.sandbox_health import Standing

#: Where the sandbox stands when no command starts in it: said, never flagged, since the sandbox is opt-in (M26).
SANDBOX_OFF: Final = "Sandbox: no command starts in canopy-sandbox. It is opt-in (docs/SANDBOX.md)."
_KIND_WIDTH: Final = 10
_WHAT_WIDTH: Final = 18
_STATUS_WIDTH: Final = 20
_COUNT_WIDTH: Final = 7
_COST_WIDTH: Final = 9
_LENGTH_WIDTH: Final = 9
#: How much of a commit's hash the install's line shows.
_SHORT_SHA: Final = 12
#: The newest failures the text lists; `--json` lists `health.FAILURES`.
_FAILURES: Final = 10
#: What the failures an agent's own words explained are counted as.
_OTHER: Final = "other: an agent's summary, or no note"


@click.command("health")
@click.option(
    "--days",
    type=click.IntRange(min=1, max=spend.MAX_DAYS),
    default=spend.DEFAULT_DAYS,
    show_default=True,
    metavar="N",
    help="How many local days to read, today's so far included.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the report as one JSON object instead.")
@click.pass_context
def cmd_health(click_ctx: click.Context, *, days: int, as_json: bool) -> int:
    """Print how the ticks and runs of the last days ended, the newest failures, and what the guards refused.

    Each kind of run by how it ended and what that cost: the overseer's ticks, workers by kind, plan runs, chores by
    name, and reviews. Then the newest ticks and runs that failed, each with its id for `canopy decisions` or
    `canopy show`, every failure by the harness's note on it, and the overseer's asks a guard refused, by guard, the
    most asks first. Between them, how long each sort of run took against its timeout. Last, whether each command
    starts in canopy-sandbox, and, when any does, whether srt is the pinned one and each template in use loads; and,
    when canopy was installed from git, whether the branch it came from is at another commit now. Both are left out
    inside canopy's runs.
    """
    ctx = open_context(click_ctx)
    operator = _operator()
    if as_json:
        # `install` is null when canopy was not installed from git, and missing inside canopy's runs.
        install = {"install": _install_json(install_health.standing(ctx.runner))} if operator else None
        click.echo(reports.read_health(ctx, reports.Health(days=days), operator=install))
        return 0
    now = datetime.now(UTC)
    # One snapshot, so a run ending between the two reads is in both tables or neither.
    with db.read_snapshot(ctx.conn):
        found = health.report(ctx.conn, now, days)
        durations = health.durations(ctx.conn, now, days, ctx.config)
    for line in render(found, durations):
        click.echo(line)
    if operator:
        click.echo()
        for line in render_sandbox(sandbox_health.standing(ctx.config, ctx.runner)):
            click.echo(line)
        if (install := install_health.standing(ctx.runner)) is not None:
            for line in render_install(install):
                click.echo(line)
    return 0


def render(found: Health, durations: Sequence[Duration] = ()) -> list[str]:
    """The report as `canopy health` prints it, with how long each sort of run took if `durations` holds any.

    Returns:
        Its lines, without line ends.
    """
    days = f"{found.days} day{'s' if found.days != 1 else ''}"
    lines = [f"Runs over {days}, since {since_text(found.since)}, by how they ended."]
    if not found.outcomes:
        return [*lines, "", "No tick or run ended."]
    lines.extend(["", _line("kind", "what", "status", "runs", "spent")])
    lines.extend(
        _line(o.kind, o.what, o.status + (" !" if o.failed else ""), str(o.runs), cost_text(o.cost_usd))
        for o in found.outcomes
    )
    if durations:
        lines.extend(["", *_durations(durations)])
    lines.extend(["", *_failures(found.failures)])
    if found.causes:
        lines.extend(["", *_causes(found.causes)])
    lines.extend(["", *_refusals(found)])
    return lines


def render_sandbox(found: Standing) -> list[str]:
    """Where the sandbox stands as `canopy health` prints it: one line when no command starts in it, else each's.

    When one does, each outside it is flagged, as are an srt other than the pinned one and a template a run would
    refuse. Nothing is flagged when none does: the sandbox is opt-in.

    Returns:
        Its lines, without line ends.
    """
    if not found.sandboxed:
        return [SANDBOX_OFF]
    width = max(len(c.what) for c in found.commands) + 2
    lines = ["Sandbox, by the config in force (! outside it, or what keeps a run from starting in it):"]
    for c in found.commands:
        if c.role is None:
            state = f"outside the sandbox: {c.key} !"
        else:
            state = f"{c.role}.json" + (f" in {', '.join(c.repos)}" if c.repos else "")
        lines.append(f"  {c.what:<{width}}{state}")
    if found.srt is None:
        lines.append(f"  srt {found.pinned}, as pinned")
    else:
        lines.append(f"  {found.srt}: run `canopy sandbox setup` !")
    if loading := [f"{role}.json" for role, problem in found.templates.items() if problem is None]:
        lines.append(f"  {', '.join(loading)} load{'s' if len(loading) == 1 else ''}")
    lines.extend(f"  {role}.json: {problem} !" for role, problem in found.templates.items() if problem is not None)
    return lines


def render_install(found: Install) -> list[str]:
    """Where a git install stands as `canopy health` prints it: flagged when its source's branch is elsewhere now.

    The source is not fetched, so a commit other than the one installed is said to differ, not counted as newer. A
    source that did not answer is said without a flag: the network, not the install, may be at fault. Nor is an install
    pinned to a tag or a commit, which follows no branch.

    Returns:
        Its lines, without line ends.
    """
    at = f"Install: from {found.url} at {found.installed[:_SHORT_SHA]}"
    if found.pinned:
        return [f"{at}, pinned to {found.revision}, which follows no branch."]
    branch = "its default branch" if found.branch is None else f"its branch {found.branch}"
    if found.remote is None:
        return [f"{at}; {branch} could not be read: {found.problem}"]
    if not found.behind:
        return [f"{at}, where {branch} is."]
    return [f"{at}, but {branch} is at {found.remote[:_SHORT_SHA]} now !", f"  to install it: {found.reinstall}"]


def _install_json(found: Install | None) -> dict[str, object] | None:
    """Where a git install stands as `canopy health --json` gives it, or None when canopy was not installed from git.

    Returns:
        Its fields, with whether the branch is at another commit and the command that installs that one.
    """
    if found is None:
        return None
    return {**dataclasses.asdict(found), "behind": found.behind, "reinstall": found.reinstall}


def _operator() -> bool:
    """Whether the operator runs this, not an agent inside one of canopy's own ticks or runs.

    Returns:
        True outside them.
    """
    try:
        conversation.check_operator()
    except conversation.Refused:
        return False
    return True


def _line(kind: str, what: str, status: str, runs: str, spent: str) -> str:
    left = f"{kind:<{_KIND_WIDTH}}{what:<{_WHAT_WIDTH}}{status:<{_STATUS_WIDTH}}"
    return f"{left}{runs:>{_COUNT_WIDTH}}{spent:>{_COST_WIDTH}}"


# Each sort's lengths in minutes against its timeout, `-` for none; a median at three quarters of it or more is flagged.
def _durations(durations: Sequence[Duration]) -> list[str]:
    lines = [
        "How long they took, in minutes (! a median at three quarters of the timeout or more):",
        _length_line("kind", "what", "median", "p90", "longest", "timeouts", "limit"),
    ]
    for d in durations:
        limit = d.limit_minutes
        close = limit is not None and d.median_minutes >= health.BANDS[2] * limit
        lines.append(
            _length_line(
                d.kind,
                d.what,
                f"{d.median_minutes:.1f}" + (" !" if close else ""),
                f"{d.p90_minutes:.1f}",
                f"{d.longest_minutes:.1f}",
                str(d.timeouts),
                "-" if limit is None else str(limit),
            ),
        )
    return lines


def _length_line(kind: str, what: str, *numbers: str) -> str:
    return f"{kind:<{_KIND_WIDTH}}{what:<{_WHAT_WIDTH}}" + "".join(f"{n:>{_LENGTH_WIDTH}}" for n in numbers)


# The newest failures, each with what `canopy decisions` or `canopy show` takes to read it whole.
def _failures(failures: Sequence[Failure]) -> list[str]:
    if not failures:
        return ["No tick or run failed."]
    lines = ["Newest failures (! above):"]
    for f in failures[:_FAILURES]:
        lines.append(f"  {f.started_at[:16].replace('T', ' ')}  {_ref(f)}  {f.status}")
        if f.note:
            lines.append(f"    {f.note}")
    if len(failures) > _FAILURES:
        lines.append(f"  and {len(failures) - _FAILURES} more; --json lists up to {health.FAILURES}")
    return lines


# Every failure by the harness's note, the most first, each with its newest to read whole; the agents' own words last.
def _causes(causes: Sequence[Cause]) -> list[str]:
    lines = ["Failures by cause:"]
    for c in causes:
        note = c.note if c.note is not None else _OTHER
        lines.extend((f"  {c.runs:>{_COUNT_WIDTH - 2}}  {note}", f"    {', '.join(c.kinds)}; latest {_ref(c.latest)}"))
    return lines


# What names a failure to the command that shows it whole: a tick to `canopy decisions`, the rest to `canopy show`.
def _ref(f: Failure) -> str:
    match f.kind:
        case "overseer":
            return f"tick {f.id} ({f.what})"
        case "workers" | "plans":
            return f"run:{f.id} {f.what} of {f.subject}"
        case "chores":
            return f"chore:{f.what} run {f.id}"
        case "reviews":
            return f"review {f.id} of {f.subject}"
        case "tasks":
            return f"{f.subject} run {f.id}"
        case _:
            assert_never(f.kind)


def _refusals(found: Health) -> list[str]:
    if not found.refusals:
        return ["No guard refused anything."]
    lines = ["Refused by a guard:"]
    # Each ask counts once, so one stuck tick after tick reads as one, beside its ticks (#2448).
    lines.extend(
        f"  {r.guard}: {r.subjects} ask{'s' if r.subjects != 1 else ''}, {r.decisions} time"
        f"{'s' if r.decisions != 1 else ''} in {r.ticks} tick{'s' if r.ticks != 1 else ''}, last in tick {r.last_tick}"
        for r in found.refusals
    )
    return lines
