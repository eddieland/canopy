"""Typed rows, on a table of their own; `tests/canopy/core/test_records.py` holds canopy's row types to its journal."""

import contextlib
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, LiteralString

import pytest
from canopy_sql import orm, sql


class State(StrEnum):
    OPEN = "open"
    DONE = "done"


@dataclass(frozen=True)
class Page(orm.Row):
    TABLE: ClassVar[LiteralString] = "pages"

    id: int
    title: str
    state: State
    draft: bool
    score: float | None


@dataclass(frozen=True)
class InState(orm.View):
    state: State
    pages: int


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    with contextlib.closing(sqlite3.connect(":memory:", autocommit=True)) as opened:
        opened.execute(
            "CREATE TABLE pages (id INTEGER PRIMARY KEY, title TEXT NOT NULL, state TEXT NOT NULL,"
            " draft INTEGER NOT NULL, score REAL)",
        )
        yield opened


def test_a_row_written_reads_back_as_its_type(conn: sqlite3.Connection) -> None:
    [made] = orm.insert(Page, title="one", state=State.OPEN, draft=True, score=2).returned(conn)
    assert made == Page(id=1, title="one", state=State.OPEN, draft=True, score=2.0)
    [changed] = orm.update(Page).set(state=State.DONE).where("id = ?", made.id).returned(conn)
    assert changed.state is State.DONE
    assert orm.select(Page).where("state = ?", State.DONE).one(conn) == changed
    [gone] = orm.delete(Page).where("id = ?", made.id).returned(conn)
    assert (gone, orm.select(Page).exists(conn)) == (changed, False)


def test_a_view_reads_what_a_query_computes(conn: sqlite3.Connection) -> None:
    rows = [("a", State.OPEN, False), ("b", State.OPEN, True), ("c", State.DONE, True)]
    orm.insert_rows(Page, ("title", "state", "draft")).many(conn, rows)
    counted = orm.view(InState, "state, count(*) AS pages").from_("pages").group_by("state").order_by("state")
    assert counted.all(conn) == [InState(State.DONE, 1), InState(State.OPEN, 2)]
    assert orm.fetch_values(conn, str, sql.select("title").from_("pages").order_by("id")) == ["a", "b", "c"]


def test_a_write_its_row_type_would_not_read_is_refused_before_it_runs(conn: sqlite3.Connection) -> None:
    with pytest.raises(orm.RowError, match="pages has no column titel"):
        orm.insert(Page, titel="x")
    with pytest.raises(orm.RowError, match=r"pages\.title is int, not str"):
        orm.update(Page).set(title=3)
    with pytest.raises(orm.RowError, match="'lost', which is not a State"):
        orm.update(Page).set(state="lost")
    with pytest.raises(ValueError, match="no condition"):
        orm.delete(Page).run(conn)


def test_a_query_that_does_not_fit_its_type_is_refused_before_any_row(conn: sqlite3.Connection) -> None:
    with pytest.raises(orm.RowError, match="query does not fit Page: missing draft, score, state, title"):
        orm.fetch_all(conn, Page, sql.select("id").from_("pages"))
