"""The monthly report's months that have ended, kept between reads (DESIGN §11), over the mock's journal.

Each test reads the report through the API and tells which months it read again by the ones `monthly.months_of` was
asked for; a month kept is served as a server that kept none reads it.
"""

import dataclasses
import sqlite3
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Final
from unittest import mock

from canopy.core import db, records, run_models, runtime_sessions
from canopy.core.vocab import ModelsRead
from canopy.runtime.report import ModelUse, SessionPage, SessionSpend
from canopy.serve import closed_months, monthly
from canopy.serve.backend import Backend
from canopy.serve.mock import T0
from tests.canopy.helpers import present
from tests.canopy.web_helpers import client

#: Every month of the year the report reads by default, the mock's October, which holds its clock, last.
YEAR: Final = [f"2025-{m}" for m in ("11", "12")] + [f"2026-{m:02d}" for m in range(1, 11)]


@contextmanager
def months_read() -> Generator[list[list[str]]]:
    """Each read's months that were read from the journal, rather than served as kept, by name, a list a read."""
    read: list[list[str]] = []
    real = monthly.months_of

    def reads(conn: sqlite3.Connection, spans: Sequence[monthly.Span], *, state_dir: Path) -> list[monthly.Month]:
        read.append([s.month for s in spans])
        return real(conn, spans, state_dir=state_dir)

    with mock.patch.object(monthly, "months_of", autospec=True, side_effect=reads):
        yield read


def report(backend: Backend, months: int = monthly.DEFAULT_MONTHS) -> object:
    """The monthly report `backend` serves, as the browser gets it."""
    response = client(None, backend).get("/api/reports/monthly", params={"months": months})
    assert response.status_code == 200, response.text
    return response.json()


def unkept(backend: Backend) -> object:
    """The report a server over the same journal and config that has kept no month serves."""
    return report(dataclasses.replace(backend))


def test_a_month_that_has_ended_is_read_once_then_served_as_kept(backend: Backend) -> None:
    with months_read() as read:
        first = report(backend)
        again = report(backend)
    # The month holding the clock is read every time; those before it once.
    assert read == [YEAR, ["2026-10"]]
    assert again == first == unkept(backend)
    assert len(backend.closed_months) == len(YEAR) - 1


def test_a_late_cost_reads_its_month_again(backend: Backend) -> None:
    report(backend)
    [august] = [s for s in monthly.spans(T0, 3) if s.month == "2026-08"]
    with backend.open() as ctx:
        ran = records.select(records.Run).where("started_at >= ? AND started_at < ?", august.since, august.until)
        first = present(ran.order_by("started_at").one(ctx.conn))
        # Its session read now, a model's replies with it: the month's cost by model is no longer what was kept.
        due = run_models.Due("runs", first.id, "ses_late", 0)
        run_models.record(ctx.conn, due, ModelsRead.FOUND, [ModelUse("acme/late", 2, 0.5)])
    with months_read() as read:
        found = report(backend)
    assert read == [["2026-08", "2026-10"]]
    assert found == unkept(backend)
    months = client(None, backend).get("/api/reports/monthly", params={"months": 3}).json()["months"]
    assert "acme/late" in [m["model"] for m in months[0]["models"]]


def test_a_session_read_late_into_a_month_that_has_ended_reads_it_again(backend: Backend) -> None:
    before = report(backend)
    started = int(datetime(2026, 9, 10, 12, tzinfo=UTC).timestamp() * 1000)
    mine = SessionSpend("ses_mine", None, "/home/me/notes", started, started, 1.5, 100, 20, 5, 300, 40)
    with backend.open() as ctx:
        runtime_sessions.record(
            ctx.conn,
            SessionPage("found", (mine,), cursor=(started, "ses_mine")),
            now=db.format_time(T0),
        )
    with months_read() as read:
        after = report(backend)
    assert read == [["2026-09", "2026-10"]]
    assert after == unkept(backend)
    assert after != before


def test_a_config_read_again_or_an_hour_reads_every_month_again(backend: Backend) -> None:
    now = [0.0]
    served = dataclasses.replace(backend, monotonic=lambda: now[0])
    report(served)
    # The loop read its config again: whatever changed, the months are read on the new one.
    served.use(served.config.model_copy(), served.workspace)
    with months_read() as read:
        report(served)
        report(served)
        now[0] += closed_months.KEEP_SECONDS - 1
        report(served)
        now[0] += 1
        report(served)
    assert read == [YEAR, ["2026-10"], ["2026-10"], YEAR]


def test_the_months_kept_are_as_many_as_a_report_reads(backend: Backend) -> None:
    report(backend, monthly.MAX_MONTHS)
    assert len(backend.closed_months) == monthly.MAX_MONTHS - 1
    # A year on, a report of as many months keeps its own, and the oldest go.
    later = dataclasses.replace(backend, clock=lambda: T0.replace(year=T0.year + 1))
    later.closed_months = backend.closed_months
    with months_read() as read:
        report(later, monthly.MAX_MONTHS)
    assert len(read[0]) == 13
    assert len(backend.closed_months) == closed_months.MOST
