"""`canopy doctor`: whether this machine has what a first tick needs, a line for each check, for the operator alone.

It reads and runs local commands only (`canopy.setup.doctor`), so it can be run again after any upgrade. It reads the
commands canopy starts its agents with, as `canopy config commands` does, so it is refused inside canopy's own runs.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import TYPE_CHECKING, Final

import click

from canopy.cli.common import CliError, runner_of
from canopy.core import conversation, reports
from canopy.setup import doctor

if TYPE_CHECKING:
    from collections.abc import Sequence

    from canopy.setup.doctor import Finding

#: How wide the status is printed, so the check names line up.
_STATUS_WIDTH: Final = 6
#: How wide a check's name is printed at least; a longer name widens every line's, keeping a space after the longest.
_CHECK_WIDTH: Final = 14


@click.command("doctor")
@click.option("--json", "as_json", is_flag=True, help="Print the checks as one JSON object instead.")
@click.pass_context
def cmd_doctor(click_ctx: click.Context, *, as_json: bool) -> int:
    """Check what a first tick needs, and print a line for each check: ok, warn, fail, or skip, with the fix.

    The config and its state directory, git, treehouse, the runtime's programs and release, what the runtime offers
    canopy's agents, each repository's clone and push URL, the sinks' and sources' programs, and the sandbox. It writes
    nothing, starts no agent, and reaches no network. Exits 1 when a check failed; a warning leaves it 0.
    """
    try:
        conversation.check_operator()
    except conversation.Refused as r:
        raise CliError(f"doctor refused ({r.guard}): {r.reason}") from None
    found = doctor.run(Path.cwd(), runner_of(click_ctx))
    if as_json:
        click.echo(reports.report_json({"checks": [dataclasses.asdict(f) for f in found]}))
    else:
        for line in render(found):
            click.echo(line)
    return int(doctor.failed(found))


def render(found: Sequence[Finding]) -> list[str]:
    """The findings as `canopy doctor` prints them: one line each, what it found lined up, its fix after.

    Returns:
        Its lines, without line ends.
    """
    width = max([_CHECK_WIDTH, *(len(f.check) + 1 for f in found)])
    return [
        f"{f.status:<{_STATUS_WIDTH}}{f.check:<{width}}{f.found}" + (f". Fix: {f.fix}" if f.fix else "") for f in found
    ]
