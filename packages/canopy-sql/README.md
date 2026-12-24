# canopy-sql

How canopy writes and reads its journal (D125), for any program with a database of its own: `canopy_sql.sql` builds
statements from literal SQL and bound values, and `canopy_sql.orm` reads and writes rows as typed records. It is a
library on `sqlite3`, with no command, no dependency, and no import from canopy. It opens no connection and runs no
migration: a program brings both, and its row types.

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
