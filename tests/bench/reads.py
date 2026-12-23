"""Time the web UI's reads on a large journal: each report and its card's figures, cold and warm.

`python -m tests.bench.reads WORKSPACE` times every report on the workspace `journal` wrote, over its default window
and a year; `--path /api/...` times other paths instead, and `--plans` prints the slowest statements behind each with
SQLite's plan for it. It imports nothing but canopy and its test client, so a copy of this file times any checkout:
`uv run python /path/to/reads.py WORKSPACE` in it.

A cold read is a new server's first of the journal, its pages dropped from the operating system's cache. A warm one
repeats it on that server, and the time given is the median of `--repeat`. The journal is only read.
"""

from __future__ import annotations

import os
import statistics
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, NoReturn
from unittest import mock

import click
from fastapi.testclient import TestClient

from canopy.core import config, db, workspace
from canopy.core.context import db_path
from canopy.infra import procs
from canopy.serve.app import create_app
from canopy.serve.auth import Sessions
from canopy.serve.backend import Backend
from canopy.serve.options import ServeOptions

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Generator, Iterator, Sequence

#: The clock the server is given: the end of the journal `journal` writes.
END: Final = datetime(2026, 12, 22, 12, tzinfo=UTC)
#: The reports read over a window of days, each with a `/summary` beside it.
WINDOWED: Final = ("health", "ci", "reviews", "plans", "checklist", "connectors", "skills", "tools")
#: The windows each is timed over: the pages' default, a month, and the longest there is.
WINDOWS: Final = (7, 30, 366)
PATHS: Final = (
    *(f"/api/reports/{name}{part}?days={days}" for name in WINDOWED for part in ("", "/summary") for days in WINDOWS),
    "/api/reports/monthly?months=1",
    "/api/reports/monthly?months=12",
    "/api/reports/monthly?months=24",
    "/api/reports/trials",
    "/api/reports/trials/summary",
    "/api/spend/breakdown?days=7",
    "/api/spend/breakdown?days=30",
    "/api/spend/breakdown?days=366",
)
#: How many of a read's statements `--plans` prints.
SLOWEST: Final = 4


@click.command("python -m tests.bench.reads", context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("root", metavar="WORKSPACE", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--path", "paths", multiple=True, help="An API path to time, instead of every report. Repeatable.")
@click.option("--match", default="", help="Time only the paths that hold this text.")
@click.option("--repeat", type=click.IntRange(min=1), default=3, show_default=True, help="Warm reads of each path.")
@click.option("--plans", is_flag=True, help="Print the slowest statements behind each path, with their query plans.")
def main(root: Path, paths: Sequence[str], match: str, repeat: int, *, plans: bool) -> None:
    """Time the web UI's reads on the large journal of WORKSPACE, in milliseconds, as a Markdown table."""
    click.echo("| read | cold ms | warm ms | KB |\n|---|---|---|---|")
    for path in paths or PATHS:
        if match not in path:
            continue
        try:
            cold, warm, size = timed(root, path, repeat)
        except UnansweredError as e:
            click.echo(f"| `{path}` | {e} | | |")
            continue
        click.echo(f"| `{path}` | {cold:,.0f} | {warm:,.0f} | {size / 1000:,.0f} |")
        if plans:
            for line in _plans(root, path):
                click.echo(line)


class UnansweredError(Exception):
    """The server answered a path with an error."""


def timed(root: Path, path: str, repeat: int) -> tuple[float, float, int]:
    """How long `path` takes a new server cold, then warm, in milliseconds, and the bytes it answers with."""
    journal = db_path(workspace.load(root))
    with client(root) as browser:
        # The first request a server answers builds its routes, whatever it asks for: not what is timed here.
        browser.get("/api/none")
        _forget(journal)
        first, size = _read(browser, path)
        again = [_read(browser, path)[0] for _ in range(repeat)]
    return first, statistics.median(again), size


def client(root: Path) -> TestClient:
    """A browser of a new server over the workspace at `root`, its clock at the journal's end, signed in to nothing."""
    options = ServeOptions(ui_dir=None, mock_event_seconds=None)
    sessions = Sessions(None, port=options.port, base_path="", hosts=options.hosts)
    return TestClient(
        create_app(options, backend(root), sessions),
        base_url=f"http://127.0.0.1:{options.port}",
        raise_server_exceptions=False,
    )


def backend(root: Path) -> Backend:
    """A Backend over the workspace at `root` that borrows nothing from a loop: a write that needs one is refused."""

    def refused(*_: object) -> NoReturn:
        raise NotImplementedError("the benchmark only reads")

    return Backend(
        config=config.load(root, root / "config" / "config.toml"),
        workspace=workspace.load(root),
        attention=lambda _ctx: [],
        end_run=refused,
        reload=refused,
        tick_now=refused,
        limits=refused,
        review_limit=refused,
        grant=refused,
        try_chore=refused,
        clock=lambda: END,
        runner=lambda: mock.create_autospec(procs.Runner, instance=True),
        sampling=False,
    )


def _read(browser: TestClient, path: str) -> tuple[float, int]:
    began = time.perf_counter()
    response = browser.get(path)
    took = (time.perf_counter() - began) * 1000
    if not response.is_success:
        raise UnansweredError(f"answers {response.status_code}")
    return took, len(response.content)


def _forget(journal: Path) -> None:
    # Drop the file from the page cache. Nothing is written to it, so every page is clean and may be dropped.
    for path in (journal, journal.with_name(f"{journal.name}-wal")):
        if path.exists():
            fd = os.open(path, os.O_RDONLY)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(fd)


# Each statement a read ran, timed again on its own, warm, fetching every row: the slowest, with their plans.
def _plans(root: Path, path: str) -> Iterator[str]:
    ran: list[str] = []
    with _traced(ran), client(root) as browser:
        _read(browser, path)
    conn = db.connect(db_path(workspace.load(root)))
    try:
        found = [(_took(conn, statement), statement) for statement in ran if statement.startswith(("SELECT", "WITH"))]
        yield f"\n{len(found)} queries, {sum(ms for ms, _ in found):,.0f} ms in SQLite. The slowest:\n"
        for ms, statement in sorted(found, reverse=True)[:SLOWEST]:
            yield f"- {ms:,.0f} ms: `{' '.join(statement.split())[:400]}`"
            yield from (f"    - {step[3]}" for step in conn.execute(f"EXPLAIN QUERY PLAN {statement}"))
        yield ""
    finally:
        conn.close()


def _took(conn: sqlite3.Connection, statement: str) -> float:
    began = time.perf_counter()
    conn.execute(statement).fetchall()
    return (time.perf_counter() - began) * 1000


@contextmanager
def _traced(ran: list[str]) -> Generator[None]:
    connect: Callable[[Path], sqlite3.Connection] = db.connect

    def traced(path: Path) -> sqlite3.Connection:
        conn = connect(path)
        conn.set_trace_callback(ran.append)
        return conn

    with mock.patch.object(db, "connect", autospec=True, side_effect=traced):
        yield


if __name__ == "__main__":
    main()
