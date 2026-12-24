"""Typed rows, on a table of their own; `tests/canopy/core/test_records.py` holds canopy's row types to its journal."""

import contextlib
import sqlite3
import typing
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, ClassVar, Final, LiteralString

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


@dataclass(frozen=True)
class Event(orm.Row):
    TABLE: ClassVar[LiteralString] = "events"

    at: datetime
    about: Mapping[str, object]
    seen: bool


class Postgres:
    """A connection as a program has one over psycopg: it keeps each statement run, and answers with the rows given."""

    def __init__(self, columns: Sequence[str], *rows: tuple[object, ...]) -> None:
        self.ran: list[tuple[str, tuple[Any, ...]]] = []
        self._answer = Answer(columns, rows)

    def execute(self, text: str, params: Sequence[Any], /) -> "Answer":
        self.ran.append((sql.for_psycopg(text), tuple(params)))
        return self._answer

    def executemany(self, text: str, params: Iterable[Sequence[Any]], /) -> "Answer":
        for row in params:
            self.execute(text, row)
        return self._answer


class Answer:
    def __init__(self, columns: Sequence[str], rows: Sequence[tuple[object, ...]]) -> None:
        self.description = [(name, None) for name in columns]
        self.rowcount = len(rows)
        self._rows = iter(rows)

    def fetchone(self) -> tuple[object, ...] | None:
        return next(self._rows, None)

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._rows)

    def close(self) -> None:
        self._rows = iter(())

    def __iter__(self) -> Iterator[tuple[object, ...]]:
        return self._rows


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


NOON: Final = datetime(2026, 12, 24, 12, tzinfo=UTC)


def test_another_databases_times_objects_and_booleans_are_read_as_their_fields() -> None:
    row = Event(at=NOON, about={"pr": 7}, seen=True)
    # In the query's order, not the type's.
    postgres = Postgres(("seen", "at", "about"), (True, NOON, {"pr": 7}))
    assert orm.select(Event).where("at > {}", sql.value(NOON)).for_update().all(postgres) == [row]
    assert postgres.ran == [
        ("SELECT events.at, events.about, events.seen FROM events WHERE at > %s FOR UPDATE", (NOON,)),
    ]


def test_a_time_or_an_object_written_is_held_to_its_field() -> None:
    postgres = Postgres(())
    orm.insert(Event, at=NOON, about=MappingProxyType({"pr": 7}), seen=False).run(postgres)
    assert postgres.ran == [("INSERT INTO events (at, about, seen) VALUES (%s, %s, %s)", (NOON, {"pr": 7}, False))]
    with pytest.raises(orm.RowError, match=r"events\.at is str, not datetime"):
        orm.insert(Event, at="2026-12-24")
    with pytest.raises(orm.RowError, match=r"events\.about is str, not dict or Mapping"):
        orm.insert(Event, about="{}")


def test_many_rows_are_written_through_the_programs_connection() -> None:
    postgres = Postgres(())
    orm.insert_rows(Event, ("at", "seen")).many(postgres, [(NOON, True), (NOON, False)])
    assert [params for _, params in postgres.ran] == [(NOON, True), (NOON, False)]


def test_whether_a_row_exists_asks_for_no_more_than_one() -> None:
    postgres = Postgres(("?column?",), (1,))
    assert orm.select(Event).where("seen").exists(postgres)
    assert postgres.ran == [("SELECT 1 FROM events WHERE seen LIMIT %s", (1,))]


def test_a_json_objects_field_may_be_spelled_either_way() -> None:
    @dataclass(frozen=True)
    class Spelled(orm.View):
        about: typing.Mapping[str, object]

    assert orm.view(Spelled).from_("events").all(Postgres(("about",), ({"pr": 7},))) == [Spelled({"pr": 7})]
