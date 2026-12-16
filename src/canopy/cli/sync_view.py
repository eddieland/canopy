"""What `canopy workspace sync` and `add` print of each step, as they go (D043).

On a terminal, each step is a row: the repository's name, once for the steps that run together on it, then a mark and
the outcome, colored by what it means for the operator, then its detail; a clone shows git's progress on a spinner.
Anywhere else, as to a file or a pipe, each step is the plain line `name: outcome: detail`, and a long clone's
progress is a line at most every `PROGRESS_SECONDS`.
"""

from __future__ import annotations

import contextlib
import sys
import time
from typing import TYPE_CHECKING, Final

import click
from rich.console import Console
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable

    from canopy.setup import workspace as setup_workspace

#: How long a clone runs before sync echoes its progress, off a terminal, and then how often.
PROGRESS_SECONDS: Final = 10

#: The look of a step that changed what was there: its mark, and the style of the mark and the outcome.
_CHANGED: Final = ("✓", "green")
#: The look of a step that found what is declared, with nothing to do.
_UNCHANGED: Final = ("✓", "dim")
#: The look of a step under way, or of what a dry run would do.
_PLANNED: Final = ("→", "cyan")
#: The look of a step for the operator to look at.
_ATTENTION: Final = ("!", "yellow")
#: The look of each outcome a step can end with. One not here is shown plain.
_LOOKS: Final[dict[str, tuple[str, str]]] = {
    "added": _CHANGED,
    "cloned": _CHANGED,
    "fast-forwarded": _CHANGED,
    "moved": _CHANGED,
    "removed": _CHANGED,
    "present": _UNCHANGED,
    "up to date": _UNCHANGED,
    "slots": _UNCHANGED,
    "cloning": _PLANNED,
    "to clone": _PLANNED,
    "to fetch": _PLANNED,
    "to move": _PLANNED,
    "to remove": _PLANNED,
    "kept": _ATTENTION,
    "not fast-forwarded": _ATTENTION,
    "warning": _ATTENTION,
    "--seed not used": _ATTENTION,
    "failed": ("✗", "bold red"),
}
#: The outcome column's least width: the longest outcome above, so the details line up.
_OUTCOME_WIDTH: Final = max(map(len, _LOOKS))


def stdout_console() -> Console:
    """Return the console sync prints to: rich's view of standard output, drawn only when that is a terminal.

    Returns:
        The console; `is_terminal` is false whenever standard output is not a terminal, whatever FORCE_COLOR says.
    """
    return Console(highlight=False, force_terminal=None if sys.stdout.isatty() else False)


class SyncView:
    """Prints sync's steps to standard output: as aligned, colored rows on a terminal, else as plain lines."""

    def __init__(self, names: Iterable[str] = (), console: Console | None = None) -> None:
        """Print the steps of the repositories in `names`, whose longest sets the name column's width."""
        #: Where the rows go; plain lines go through click instead when it is not a terminal.
        self.console = console if console is not None else stdout_console()
        #: The name column's width.
        self.width = 0
        #: The repository of the row printed last, whose name the next row of the same repository leaves out.
        self.last: str | None = None
        self.widen(names)

    def widen(self, names: Iterable[str]) -> None:
        """Make the name column wide enough for each of `names` as well."""
        self.width = max((self.width, *map(len, names)))

    def step(self, name: str, outcome: str, detail: str = "") -> None:
        """Print what a step did, or found, for repository `name`."""
        if not self.console.is_terminal:
            click.echo(f"{name}: {outcome}: {detail}" if detail else f"{name}: {outcome}")
            return
        mark, style = _look(outcome, detail)
        row = Table.grid(padding=(0, 1))
        row.add_column(width=self.width, no_wrap=True, style="bold")
        row.add_column(width=1, no_wrap=True)
        row.add_column(min_width=_OUTCOME_WIDTH, no_wrap=True)
        row.add_column(overflow="fold")
        shown = "" if name == self.last else name
        row.add_row(Text(shown), Text(mark, style=style), Text(outcome, style=style), Text(detail))
        self.console.print(row)
        self.last = name

    def report(self, checked: setup_workspace.Checked) -> setup_workspace.Checked:
        """Print what a step found or did.

        Returns:
            `checked`, as it was.
        """
        self.step(checked.repo.name, checked.outcome, checked.detail)
        return checked

    def say(self, text: str) -> None:
        """Print `text`, which is about no one repository."""
        if not self.console.is_terminal:
            click.echo(text)
            return
        self.console.print(Text(text))
        self.last = None

    @contextlib.contextmanager
    def cloning(self, name: str, detail: str) -> Generator[Callable[[str], None]]:
        """Print that repository `name` is being cloned, as `detail` says, and show the clone's progress until it ends.

        Yields:
            What takes each line of git's progress.
        """
        if not self.console.is_terminal:
            click.echo(f"{name}: cloning {detail}")
            yield _Progress(name)
            return
        self.step(name, "cloning", detail)
        if not self.console.is_interactive:  # a terminal that cannot draw a spinner in place, as TERM=dumb says
            yield _Progress(name)
            return
        with self.console.status(Text(f"cloning {name}"), spinner="dots") as status:
            yield lambda line: status.update(Text(f"cloning {name}: {line}"))


def _look(outcome: str, detail: str) -> tuple[str, str]:
    """Return the mark and style of a step that ended `outcome`, as `detail` says.

    A pool's step is `slots` whether it changed the pool or not, so its detail tells the two apart: the words its count
    goes on with when sync made or removed slots, or would in a dry run (`setup_workspace.converge_pool`).

    Returns:
        The mark, and the style for it and the outcome.
    """
    if outcome == "slots":
        if ", would " in detail:
            return _PLANNED
        if ", made " in detail or (", removed " in detail and ", removed none" not in detail):
            return _CHANGED
    return _LOOKS.get(outcome, ("·", ""))


def warn(text: str) -> None:
    """Print `text` to standard error, in yellow on a terminal."""
    console = Console(stderr=True, highlight=False, force_terminal=None if sys.stderr.isatty() else False)
    if not console.is_terminal:
        click.echo(text, err=True)
        return
    console.print(Text(text, style="yellow"))


class _Progress:
    """Echoes a clone's progress, so a long one is not taken for a hang: a line at most every `PROGRESS_SECONDS`.

    The first comes only once the clone has run that long, so a quick clone prints none.
    """

    def __init__(self, name: str) -> None:
        """Echo the progress of the clone of repository `name`."""
        #: The repository each line names.
        self.name = name
        #: When the next line may be echoed, on the monotonic clock.
        self.after = time.monotonic() + PROGRESS_SECONDS

    def __call__(self, line: str) -> None:
        """Echo `line`, a line of git's progress, unless one was echoed too recently."""
        now = time.monotonic()
        if now < self.after:
            return
        self.after = now + PROGRESS_SECONDS
        click.echo(f"{self.name}: {line}")
