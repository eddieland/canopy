"""The web UI's Trials report (DESIGN §11, §13): a workers' model trial's arms against its control, and each ticket.

Reads only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final
from unittest import mock

from canopy.core import records, trials
from canopy.core.config import Trials, WorkerTrial
from canopy.serve.mock import trials as mock_trials
from tests.canopy.web_helpers import client

if TYPE_CHECKING:
    from canopy.serve.backend import Backend

#: An earlier trial's last day.
EARLIER: Final = "2026-08-31"


def test_the_trials_report_reads_the_mocks_trial_as_the_command_does(backend: Backend) -> None:
    """With no trial named, the one that drew most recently: each size's line, and each ticket behind them."""
    c = client(None, backend)
    found = c.get("/api/reports/trials").json()
    assert (found["until"], found["configured"], found["too_few_under"]) == (mock_trials.UNTIL, None, trials.TOO_FEW)
    [named] = found["trials"]
    assert (named["until"], named["tickets"], named["in_arms"], named["arms"]) == (mock_trials.UNTIL, 3, 1, 1)
    assert named["first_drawn_at"] < named["last_drawn_at"]
    # The command's lines, the control named None as a ticket's draw names it.
    with backend.open() as ctx:
        lines = trials.report(ctx.conn, mock_trials.UNTIL).lines
    assert [
        (n["size"], n["arm"], n["tickets"], n["runs"], n["resumes"], n["failed"], n["uncosted_tickets"], n["too_few"])
        for n in found["lines"]
    ] == [
        (
            line.bucket,
            None if line.arm == trials.CONTROL else line.arm,
            line.tickets,
            line.runs,
            line.resumes,
            line.failed,
            line.uncosted,
            True,
        )
        for line in lines
    ]
    assert [(n["size"], n["arm"]) for n in found["lines"]] == [
        ("small", mock_trials.ARM),
        ("medium", None),
        ("large", None),
    ]
    # The newest draw first; a ticket alone in its line holds the line's figures.
    assert [(t["ticket_key"], t["size"], t["arm"]) for t in found["tickets"]] == [
        ("ABC-103", "small", mock_trials.ARM),
        ("ABC-091", "large", None),
        ("ABC-085", "medium", None),
    ]
    by_size = {n["size"]: n for n in found["lines"]}
    for ticket in found["tickets"]:
        line = by_size[ticket["size"]]
        assert ticket["runs"] > 0
        assert {k: ticket[k] for k in ("runs", "resumes", "failed", "cost_usd")} == {
            k: line[k] for k in ("runs", "resumes", "failed", "cost_usd")
        }
        assert ticket["uncosted"] == bool(line["uncosted_tickets"])


def test_a_trial_is_read_by_its_last_day_and_listed_the_newest_draw_first(backend: Backend) -> None:
    c = client(None, backend)
    with backend.open() as ctx:
        records.insert(
            records.TrialDraw,
            ticket_key="ABC-102",
            agent=trials.WORKER,
            until=EARLIER,
            bucket=trials.UNSIZED,
            arm="acme/strong",
            plan_id=None,
            drawn_at="2026-08-20T09:00:00Z",
        ).run(ctx.conn)
        ctx.conn.commit()
    newest = c.get("/api/reports/trials").json()
    assert [t["until"] for t in newest["trials"]] == [mock_trials.UNTIL, EARLIER]
    assert newest["until"] == mock_trials.UNTIL

    earlier = c.get("/api/reports/trials", params={"until": EARLIER}).json()
    assert earlier["until"] == EARLIER
    assert [(n["size"], n["arm"], n["tickets"]) for n in earlier["lines"]] == [("unsized", "acme/strong", 1)]
    assert [t["ticket_key"] for t in earlier["tickets"]] == ["ABC-102"]
    # A day no trial ended on reports nothing, as the command prints its head alone; a day misspelled is refused.
    none = c.get("/api/reports/trials", params={"until": "2026-01-01"}).json()
    assert (none["until"], none["lines"], none["tickets"]) == ("2026-01-01", [], [])
    assert len(none["trials"]) == 2
    assert c.get("/api/reports/trials", params={"until": "October"}).status_code == 422

    summary = c.get("/api/reports/trials/summary").json()
    assert summary == {"until": mock_trials.UNTIL, "trials": 2, "tickets": 3, "in_arms": 1, "configured": None}


def test_the_report_names_the_trial_configured_now_and_whether_it_still_draws(backend: Backend) -> None:
    """The config's trial, drawing or past its last day on this machine's clock, whichever trial is reported."""
    c = client(None, backend)
    configured = WorkerTrial(arms=("acme/strong", "acme/cheap"), share=0.5, until="2026-12-31")
    runtime = backend.config.runtime.model_copy(update={"trials": Trials(worker=configured)})
    backend.use(backend.config.model_copy(update={"runtime": runtime}), backend.workspace)
    said = {"until": "2026-12-31", "arms": ["acme/strong", "acme/cheap"], "share": 0.5}
    with mock.patch.object(trials, "past", autospec=True, return_value=False):
        assert c.get("/api/reports/trials").json()["configured"] == {**said, "ended": False}
    with mock.patch.object(trials, "past", autospec=True, return_value=True):
        assert c.get("/api/reports/trials").json()["configured"] == {**said, "ended": True}
        assert c.get("/api/reports/trials/summary").json()["configured"] == {**said, "ended": True}


def test_no_trial_reports_none(backend: Backend) -> None:
    """A journal no ticket was drawn in: no trial to name, and nothing to read."""
    c = client(None, backend)
    with backend.open() as ctx:
        records.delete(records.TrialDraw).everything().run(ctx.conn)
        ctx.conn.commit()
    found = c.get("/api/reports/trials").json()
    assert (found["until"], found["trials"], found["lines"], found["tickets"]) == (None, [], [], [])
    assert c.get("/api/reports/trials/summary").json() == {
        "until": None,
        "trials": 0,
        "tickets": 0,
        "in_arms": 0,
        "configured": None,
    }


def test_the_summary_reads_no_run(backend: Backend) -> None:
    """A card counts the draws alone; the report reads the runs of the tickets drawn."""
    c = client(None, backend)
    with mock.patch.object(trials, "report", autospec=True, side_effect=trials.report) as report:
        assert c.get("/api/reports/trials/summary").json()["tickets"] == 3
        assert report.call_count == 0
        c.get("/api/reports/trials")
    assert report.call_count == 1
