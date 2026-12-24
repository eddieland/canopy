import sqlite3
from pathlib import Path
from unittest import mock

import pytest

from canopy.core import db, records, sql
from canopy.core.vocab import TickStatus
from canopy.infra import tracing
from tests.canopy.helpers import spans
from tests.conftest import Journals


@pytest.fixture
def conn(tmp_path: Path, journals: Journals) -> sqlite3.Connection:
    return journals.open(tmp_path / db.DB_FILE_NAME)


def test_a_traced_statement_adds_to_its_span_and_a_slow_one_is_a_span_of_its_text_alone(
    conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    tracing.configure(tmp_path, "file")
    with tracing.span("state"):
        sql.execute(conn, sql.select("count(*)").from_("ticks").where("status = ?", "bound-secret")).fetchone()
        with mock.patch.object(sql, "SLOW_SECONDS", 0):
            sql.execute(conn, sql.select("id").from_("runs").where("branch = ?", "bound-secret")).fetchall()
    tracing.configure(tmp_path, "off")
    slow, state = spans(tmp_path / tracing.TRACES_FILE_NAME)
    assert state["attributes"]["canopy.journal_queries"] == "2"
    assert float(state["attributes"]["canopy.journal_seconds"]) > 0
    assert (slow["name"], slow["parentSpanId"]) == ("SELECT", state["spanId"])
    assert slow["attributes"] == {
        "db.system.name": "sqlite",
        "db.operation.name": "SELECT",
        "db.query.text": "SELECT id FROM runs WHERE branch = ?",
    }
    assert "bound-secret" not in (tmp_path / tracing.TRACES_FILE_NAME).read_text()


def test_many_rows_written_at_once_are_one_traced_statement(conn: sqlite3.Connection, tmp_path: Path) -> None:
    tracing.configure(tmp_path, "file")
    with tracing.span("state"):
        rows = [("2026-12-24T00:00:00Z", TickStatus.OK, False), ("2026-12-24T00:01:00Z", TickStatus.OK, False)]
        records.insert_rows(records.Tick, ("started_at", "status", "dry_run")).many(conn, rows)
    tracing.configure(tmp_path, "off")
    [state] = spans(tmp_path / tracing.TRACES_FILE_NAME)
    assert state["attributes"]["canopy.journal_queries"] == "1"
