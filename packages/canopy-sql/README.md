# canopy-sql

How canopy writes and reads its journal (D125), for any program with a database of its own: `canopy_sql.sql` builds
statements from literal SQL and bound values, and `canopy_sql.orm` reads and writes rows as typed records. It is a
library for SQLite and Postgres, with no command, no dependency, and no import from canopy. It opens no connection and
runs no migration: a program brings both, and its row types.

```python
from dataclasses import dataclass
from typing import ClassVar, LiteralString

from canopy_sql import orm


@dataclass(frozen=True)
class Page(orm.Row):
    TABLE: ClassVar[LiteralString] = "pages"

    id: int
    title: str
    draft: bool


drafts = orm.select(Page).where("draft = ?", True).order_by("id").all(conn)
orm.update(Page).set(draft=False).where("id = ?", drafts[0].id).run(conn)
```

What it promises:

- **SQL stays SQL, and never carries data.** Each clause is literal text, which the type checker holds to a
  `LiteralString`; a value goes in as a `?` and is bound, and a piece built elsewhere goes in as a `{}`.
- **A row is its type.** Reading a query refuses, before any row, columns that do not fit the type, and a value that
  does not fit its field. A misspelled field is a type error where it is read.
- **A write is held to its table's row type** as it is built: a column the type has no field for, or a value its field
  would not read back, is refused before anything runs.
- **A write of every row says so.** An `UPDATE` or a `DELETE` with no condition is refused unless it calls
  `everything()`.

## On Postgres

A statement runs on a `sqlite3.Connection` as it is. On Postgres it runs on a class of the program's own over its
driver, a `sql.Connection`, which turns the `?`s into the driver's marks, gives rows as tuples, and binds a JSON object:

```python
class Connection:
    def __init__(self, conn: psycopg.Connection[Any]) -> None:
        self._conn = conn

    def execute(self, text: str, params: Sequence[Any], /) -> psycopg.Cursor[TupleRow]:
        return self._cursor().execute(sql.for_psycopg(text).encode(), [bound(p) for p in params])

    def executemany(self, text: str, params: Iterable[Sequence[Any]], /) -> psycopg.Cursor[TupleRow]:
        cur = self._cursor()
        cur.executemany(sql.for_psycopg(text).encode(), ([bound(p) for p in row] for row in params))
        return cur

    def _cursor(self) -> psycopg.Cursor[TupleRow]:
        return self._conn.cursor(row_factory=tuple_row)


def bound(value: object) -> object:
    return Jsonb(value, dumps=partial(json.dumps, default=as_dict)) if isinstance(value, Mapping) else value


def as_dict(value: object) -> dict[str, object]:
    """A mapping that is not a dict, as json writes one: anything else it cannot write is refused."""
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(f"a JSON object cannot hold a {type(value).__name__}")
```

- A row type's field may then also be a `datetime`, for a `timestamptz`, or a `Mapping[str, object]`, for a `jsonb`. In
  a clause, such a value goes in a `{}`: `.where("at > {}", sql.value(since))`.
- `Select.for_update` locks the rows a query finds. SQLite has no such clause, and Postgres no `or_ignore` or
  `or_replace`: `on_conflict` is in both.
- A clause is the program's own SQL, so it is as portable as what the program writes there. A Postgres operator spelled
  with a `?`, as some of jsonb's are, reads as a value's mark: use the function behind it, such as `jsonb_exists`.
- Postgres is strict where SQLite is not. A `boolean` takes `True`, never 1. A `sum` of a `bigint`, an `avg`, and a
  `numeric` need a cast (`::bigint`, `::float8`) to be read as an int or a float, and so does a `?` alone, as in
  `?::text IS NULL`. A view's fields are selected by their bare names, and a bare `user` is Postgres's own function:
  write the columns out, as `t.user`.
