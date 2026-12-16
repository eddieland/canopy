"""`canopy workspace sync` draws its steps as aligned, colored rows on a terminal, and as plain lines anywhere else."""

import io
from unittest import mock

import pytest
from rich.console import Console

from canopy.cli import sync_view
from canopy.cli.main import main
from canopy.core import config
from tests.canopy.conftest import Ws, map_text
from tests.conftest import git


def terminal(out: io.StringIO, *, color: bool = False) -> Console:
    """Return a console that takes itself for a terminal, writing to `out`, in color or with none."""
    color_system = "standard" if color else None
    return Console(file=out, force_terminal=True, force_interactive=False, width=300, color_system=color_system)


def test_on_a_terminal_sync_names_each_repository_once_and_lines_up_its_steps(ws: Ws) -> None:
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", ws.origins["api"].as_uri())),
    )
    out = io.StringIO()
    with mock.patch.object(sync_view, "stdout_console", autospec=True, return_value=terminal(out)):
        assert main(["workspace", "sync"]) == 0

    api, web = (git("rev-parse", "--short", "HEAD", cwd=ws.clone(name)) for name in ("api", "web"))
    rows = [row.rstrip() for row in out.getvalue().splitlines()]
    url = ws.origins["api"].as_uri()
    assert rows == [
        "api  ✓ present",
        f"     ✓ up to date         main at {api}",
        f"docs → cloning            {url} into {ws.clone('docs')}",
        "     ✓ cloned",
        "web  ✓ present",
        f"     ✓ up to date         main at {web}",
    ]


def test_on_a_terminal_a_failed_step_is_red(ws: Ws) -> None:
    git("remote", "remove", "origin", cwd=ws.clone("web"))
    out = io.StringIO()
    with mock.patch.object(sync_view, "stdout_console", autospec=True, return_value=terminal(out, color=True)):
        assert main(["workspace", "sync"]) == 1

    assert "\x1b[1;31mfailed " in out.getvalue()


def test_off_a_terminal_sync_prints_plain_lines(ws: Ws, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["workspace", "sync", "--dry-run"]) == 0

    out = capsys.readouterr().out
    assert "\x1b[" not in out
    assert "api: present\napi: to fetch: would fetch origin" in out


@pytest.mark.parametrize(
    ("detail", "style"),
    [("2 of 2", "\x1b[2m"), ("2 of 2, made 2", "\x1b[32m"), ("0 of 2, would make 2", "\x1b[36m")],
    ids=["unchanged", "made", "would make"],
)
def test_on_a_terminal_a_pool_that_changed_looks_changed(detail: str, style: str) -> None:
    out = io.StringIO()
    sync_view.SyncView(["api"], console=terminal(out, color=True)).step("api", "slots", detail)

    assert f"{style}slots " in out.getvalue()


def test_a_terminal_that_draws_no_spinner_still_shows_a_long_clones_progress(
    capsys: pytest.CaptureFixture[str],
) -> None:
    view = sync_view.SyncView(["docs"], console=terminal(io.StringIO()))
    with mock.patch.object(sync_view, "PROGRESS_SECONDS", 0), view.cloning("docs", "a URL into a path") as progress:
        progress("Receiving objects: 50% (1/2)")

    assert capsys.readouterr().out == "docs: Receiving objects: 50% (1/2)\n"


def test_on_a_terminal_the_rows_add_prints_line_up_with_the_maps_longer_names(ws: Ws) -> None:
    out = io.StringIO()
    with mock.patch.object(sync_view, "stdout_console", autospec=True, return_value=terminal(out)):
        assert main(["workspace", "add", f"io={ws.origins['api'].as_uri()}"]) == 0

    rows = [row.rstrip() for row in out.getvalue().splitlines()]
    assert rows[0] == "io  ✓ added"
    assert "api ✓ present" in rows
