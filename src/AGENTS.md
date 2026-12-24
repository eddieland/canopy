# src/AGENTS.md

How to write canopy's Python and SQL, in `src/`, `packages/`, `codemods/`, and, where it applies, `tests/`. The
repository's `AGENTS.md` still applies and holds the rules that span the codebase; this adds what is specific here.

## Types

- A parameter takes the most general type its body needs; a return keeps the concrete type it builds. `Iterable` for one
  pass; `Collection` for `len`, `in`, or more than one pass; `Sequence` for indexing, slicing, `reversed`, or an order
  the output keeps; `Mapping` for a dict only read. A `set` or `frozenset` tested with `in` becomes
  `collections.abc.Set`, imported as `AbstractSet`, not `Collection`: a `Collection[str]` would also take a bare `str`,
  where `in` is a substring test. A parameter stays concrete when the function mutates, stores, or returns it, or hands
  it to `json.dumps` or `isinstance`; a click command's parameters stay the tuple click passes. The `general-params`
  codemod widens the parameters whose every use it knows to be a read; review holds the rest.
- A frozen dataclass holds no mutable collection type: a field is typed `Sequence`, `Collection`, `Mapping`, or
  `Set` (as `AbstractSet` where imported so) by what its readers need, as a parameter is, so the type checker refuses
  a change through it. A class that keeps state it changes is not frozen. `tests/canopy/test_frozen.py` fails on a
  `list`, `dict`, or `set` field.
- A run's and a tick's status, a run's kind, and a ticket's phase are closed vocabularies in `core/vocab.py`, each a
  `StrEnum`. New code writes and compares them through its members, not bare strings, and converts a value read from the
  journal where it branches on it. A branch over one is a `match` ending in `case _: assert_never(...)`, so a new value
  fails the type check until every branch handles it. click matches an enum choice by its name, so a `click.Choice` over
  one takes its values.

## Modules

- Modules are small and named for what they own, in the package for their layer (DESIGN §5): `core/db.py`,
  `infra/lock.py`, `runs/dispatch.py`, `loop/attention.py`, `cli/main.py`. Only `cli/` imports click, besides the two
  programs canopy ships in its own package, the desktop sink and `python -m canopy.serve`.
- Every module is in newspaper order, so it reads top-down from what to how: the docstring, then the public names
  other modules use, most important first, then the private helper functions, each below the first function that
  calls it. What Python needs at import time comes first regardless: constants, type aliases, and anything used as a
  base class, decorator, or default value. `runs/dispatch.py` and `notify/deliver.py` are examples. A module still out
  of order is never a reason to hold a change, and needs no bulk fix: write new modules in order, and reorder an old
  one when a PR is already changing it, if that is cheap.
- Options or setup two programs share, such as reading an operator-only secret file, go in a common workspace member,
  never copied into each.
- `runtime/implementation.py` alone imports the runtime's implementations. `tests/canopy/test_layers.py` fails on a
  string outside them that names OpenCode, or an import past it.
- Log with `logging`, JSON lines to `.canopy/canopy.log` in the workspace. Every tick has an id that appears in every
  log line it produces.

## Names, comments, and docstrings

- A module constant is `UPPER_CASE` and `Final`: `LIMIT: Final = 3`, or `Final[Sequence[str]]` where it had an
  annotation; `make fmt` writes the `Final`. A module's object with state of its own, such as its logger, has a
  lowercase name and none.
- A public module, class, or function has a Google docstring, with Returns, Yields, and Raises sections that match its
  body (D018). Every docstring, a test's included, opens with a one-line summary ending in a period, and a blank line
  before anything more. A function whose parameters its signature does not explain should have an Args section; it is
  not required, and older code without one needs no bulk fix: add it to a function a PR is already changing.
- A comment that says what a name is, for a module's constant or type alias, a class attribute, a field of a
  dataclass, pydantic model, or `NamedTuple`, or an enum member, is a Sphinx doc comment: lines starting `#:`
  directly above the name, so editors and doc tools attach it to the name. A note on why the code is so stays a plain
  `#`. A class's docstring says what the class is; what one field holds goes on that field, not in the docstring.
  `runs/dispatch.py` is an example. `make fmt` writes the `#:` (the `doc-comments` codemod) above a module's constant
  or type alias, a field of a dataclass or `NamedTuple`, and an enum member, so a comment directly above one of those
  is its doc comment whatever it says: a note on why goes inside the value or a blank line above, or is worded as part
  of what the name is. Above any other class's attribute the `#:` is written by hand.
- The exception is a field of an API model, a `canopy.serve.schema.Model`: what it holds is the docstring directly
  below it, which pydantic makes its description in the schema. pydantic reads no comment, so a `#:` there would
  describe the field to nobody who reads the API; a comment above such a field is a note kept out of the schema, and
  stays a plain `#`. `serve/schema/ticket.py` is an example. A model whose schema an agent reads, such as a tool's
  arguments, describes a field in `Field(description=...)`. A pydantic model that publishes no schema, such as the
  config's, takes `#:`.

## The journal

- Migrations apply in order at startup, recorded in a `schema_migrations` table. A new migration gets a companion,
  `tests/canopy/core/migrations/NNNN.sql` for the same version, opening with the migration's sha256 and holding a row
  for each table it creates; `tests/canopy/core/test_db.py` fails on an edited migration, and applies every migration to
  a journal with data in it and fails on any row lost. Two PRs that take the same version conflict on the companion: the
  one merged second renumbers its migration and companion both.
- A table made from M36 on constrains each `status`, `kind`, and `phase` column with `CHECK (column IN (...))`;
  `tests/canopy/core/test_db.py` fails on one that does not.
- Every query on the journal is built with `core/sql.py` (D125), or started by `records.select`, and run through
  `sql.execute`, `sql.execute_many`, `records.fetch_all`/`fetch_one`, a query's `all`/`one`, or a write's `run`: clause
  text is literal SQL, each value a `?`, a piece built elsewhere a `{}`, and a table or column chosen at run time a
  `Literal` or `sql.name`, and a value that differs per row of `sql.execute_many` a `sql.ROW`.
- A query that returns a table's whole rows reads them as that table's row type in `core/records/`, not as
  `sqlite3.Row`: `records.select(records.Run).where(...).all(conn)`, which names the table and its columns from the row
  type, or `records.fetch_all`/`fetch_one` for a statement built elsewhere, and `fetch_each` for a read that stops
  before the last row. A query of some columns, or of a join, is read as a `records.View` defined beside it, its query
  started by `records.view`, which selects the view's fields by name or the columns written out; a table's rows with
  a column or two beside them are a subclass of its row type, as `db.ShownRun` is of `records.Run`. Nothing outside
  `canopy_sql.orm` fetches a cursor's rows or names `sqlite3.Row`; `tests/canopy/test_layers.py` fails otherwise.
- Every table has a row type, and a new table gets its row type in the PR that adds it, in its domain's module of
  `core/records/`. `tests/canopy/core/test_records.py` holds each row type to its table, so a migration that adds a
  column to a typed table adds the field too. A status, kind, or phase column is a field of its `core/vocab.py` enum, so
  the row carries the member and refuses a value the vocabulary does not hold. A helper that reads the same columns from
  several tables takes a union of their row types, such as `db.AnyRun`, or reads them through `records.columns`.
- A query read for less than a record ends in a typed read as well, never an index into a bare row:
  `records.select(records.Run).where(...).exists(conn)` or `.count(conn)`, `records.exists` and `records.count` for a
  statement built with `sql`, and `records.fetch_value(conn, int, query)` or `fetch_values` for a query of one column,
  read as the type named and checked as a field of that type is. `fetch_values` refuses a NULL, so a column that may
  hold one is read as a `View`.
- A write starts from its table's row type too: `records.insert`, `insert_rows`, `insert_from`, `update`, or `delete`,
  ended by its `run(conn)`, `returned(conn)` for the rows it wrote read back as the row type, or `Insert.many` for many
  rows. Each column it names must be a field, and each value one the field reads back, a vocabulary's member included,
  checked as the statement is built. A table chosen at run time is `records.of_table(name)` of a `Literal`. ruff's
  banned-api rule fails the lint on `sql`'s own write builders anywhere else.

## Codemods

`make fmt` applies them with `brash` (github.com/eddieland/brash, LibCST), and `make lint` fails with the diff where one
would still change a file. A convention that can be applied mechanically becomes a codemod, rather than a rule for
review: in brash, by its README's steps, when any project could use it, and in `codemods/` here, registered under
`[tool.brash.codemods]` in `pyproject.toml` and tested in `tests/codemods/`, when it reads canopy's own source.
`uv run brash --list` says what each does; `vocab-members` is canopy's own.

## Dependencies

Stdlib first: `sqlite3`, `tomllib`, `subprocess`, `fcntl`, `json`, `logging`. Adopted so far, and where each is used:

- `click` for every command line (D025), `pydantic` for validating config and anything parsed from another program's
  output (D026), `rich` for terminal output (D043).
- Only in `canopy.serve`: `fastapi` and `uvicorn` for the web UI's server (D074), and `tomlkit` for its edits to the
  private config (D129). Only in `canopy.infra`: `opentelemetry-sdk` for telemetry (D132).
- Only in the workspace member `canopy-http`: `httpx2`, for every HTTP request the programs canopy ships make (D130);
  dev only, for the server's test client too (D079). Only in `canopy-artifacts`: `markdown-it-py`, to render a Markdown
  artifact with its raw HTML off.
- Dev only: `hypothesis` for property tests of input validators, `pytest-xdist` to run the tests in parallel, `syrupy`
  for snapshot tests, `jsonschema` to hold an MCP tool's result to its output schema, `brash` to run the codemods, and
  `libcst` with it for canopy's own, only in `codemods/`.
