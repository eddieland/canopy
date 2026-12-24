"""How canopy builds and runs its queries: `canopy_sql.sql`, and the connection that times each statement while tracing.

Every query canopy runs on its journal is built with these names (D125), which `canopy_sql.sql` explains: a clause is
literal SQL, each value a `?`, and a piece built elsewhere a `{}`.

    q = sql.select("id").from_(table).where("status = ?", RunStatus.RUNNING).order_by("id")
    ids = records.fetch_values(conn, int, q)

While traces are on, each statement a `Connection` runs is timed, to its first row: every span open adds up how many ran
under it and how long they took, and one slower than `SLOW_SECONDS` is a span of its own, holding its SQL text, which is
canopy's code alone, never a value bound to it (D132).
"""

from __future__ import annotations

import contextlib
import sqlite3
import time
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Final, override

from canopy_sql.sql import (
    ROW,
    Arg,
    Bound,
    Composable,
    Delete,
    Fragment,
    Insert,
    PerRow,
    Select,
    Update,
    Value,
    Write,
    all_of,
    any_of,
    delete,
    execute,
    execute_many,
    frag,
    in_,
    insert,
    insert_from,
    insert_rows,
    name,
    not_in,
    select,
    union,
    update,
)

from canopy.infra import tracing

if TYPE_CHECKING:
    from collections.abc import Iterator

# Kept importable from here: canopy's modules build their queries as `sql.select(...)`, from this module.
__all__ = [
    "ROW",
    "SLOW_SECONDS",
    "Arg",
    "Bound",
    "Composable",
    "Connection",
    "Delete",
    "Fragment",
    "Insert",
    "PerRow",
    "Select",
    "Update",
    "Value",
    "Write",
    "all_of",
    "any_of",
    "delete",
    "execute",
    "execute_many",
    "frag",
    "in_",
    "insert",
    "insert_from",
    "insert_rows",
    "name",
    "not_in",
    "select",
    "union",
    "update",
]

#: How long a statement takes, to its first row, for it to be a span of its own while traces are on.
SLOW_SECONDS: Final = 0.05


class Connection(sqlite3.Connection):
    """A connection that times each statement it runs, while traces are on: the `factory` of each canopy opens."""

    @override
    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        """Run `sql`, as `sqlite3.Connection.execute` does.

        Returns:
            The cursor.
        """
        if not tracing.enabled():
            return super().execute(sql, parameters)
        with _timed(sql):
            return super().execute(sql, parameters)

    @override
    def executemany(self, sql: str, parameters: Iterable[Any], /) -> sqlite3.Cursor:
        """Run `sql` once for each of `parameters`, as `sqlite3.Connection.executemany` does.

        Returns:
            The cursor.
        """
        if not tracing.enabled():
            return super().executemany(sql, parameters)
        with _timed(sql):
            return super().executemany(sql, parameters)


@contextlib.contextmanager
def _timed(text: str) -> Iterator[None]:
    """Time the statement `text` the block runs: add it to the open span's totals, and, if slow, record a span of it."""
    start = time.time_ns()
    try:
        yield
    finally:
        end = time.time_ns()
        seconds = (end - start) / 1e9
        tracing.tally(journal_queries=1, journal_seconds=seconds)
        if seconds >= SLOW_SECONDS:
            operation = text.split(None, 1)[0].upper() if text.strip() else "SQL"
            tracing.interval(
                operation,
                tracing.here(),
                start_ns=start,
                end_ns=end,
                standard={"db.system.name": "sqlite", "db.operation.name": operation, "db.query.text": text},
            )
