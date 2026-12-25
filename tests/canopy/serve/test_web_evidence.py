"""The run explorer's API (DESIGN §11): the runs behind a report's figure. Reads only."""

import itertools
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient

from canopy.core.vocab import PlanEffort, ResumeReason, RunKind, RunStatus
from canopy.serve.backend import Backend
from canopy.serve.schema import evidence as schema
from tests.canopy.web_helpers import client


def found(c: TestClient, **params: str | int) -> dict[str, Any]:
    """What the explorer answers `c` for `params`; `from_` is its `from`.

    A test asks through one client: each new one builds the app and its routes again.
    """
    query = {name.rstrip("_"): value for name, value in params.items()}
    response = c.get("/api/reports/runs", params=query)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_api_s_words_are_the_journal_s() -> None:
    """Each closed list the API sends or takes holds every value of its vocabulary."""
    for alias, vocabulary in (
        (schema.WorkerRunKind, RunKind),
        (schema.WorkerRunStatus, RunStatus),
        (schema.RunReason, ResumeReason),
        (schema.RunEffort, PlanEffort),
    ):
        assert set(get_args(get_args(alias.__value__)[0])) == {v.value for v in vocabulary}


def test_a_week_s_runs_are_counted_and_listed_with_what_each_was(backend: Backend) -> None:
    """The mock's week: every count adds up, and a run says what it was on, where, why, and by which models."""
    c = client(None, backend)
    week = found(c, from_="2026-10-02", to="2026-10-08")
    assert (week["first"], week["last"], week["total"], len(week["runs"])) == ("2026-10-02", "2026-10-08", 14, 14)
    for counts in (week["by_status"], week["by_kind"]):
        assert sum(c["runs"] for c in counts) == week["total"]
        assert sum(c["cost_usd"] or 0 for c in counts) == pytest.approx(week["cost_usd"])
    assert sum(k["failed"] for k in week["by_kind"]) == sum(s["runs"] for s in week["by_status"] if s["failed"]) == 1
    assert week["priced"] == sum(r["cost_usd"] is not None for r in week["runs"])
    started = [r["started_at"] for r in week["runs"]]
    assert started == sorted(started, reverse=True)
    joint, searched = (next(r for r in week["runs"] if r["id"] == run_id) for run_id in (43, 39))
    assert (joint["repos"], joint["reasons"], joint["minutes"]) == (["mobile", "web"], ["ci", "review"], None)
    assert (searched["ticket_key"], searched["ticket_title"]) == ("ABC-099", "Debounce search input")
    assert [m["model"] for m in searched["models"]["models"]] == [
        "anthropic/claude-opus-4-1",
        "anthropic/claude-sonnet-4-5",
    ]


def test_a_page_passes_over_the_newer_runs_and_keeps_the_totals(backend: Backend) -> None:
    """Two pages are the list in two, each with the whole match's counts."""
    c = client(None, backend)
    whole = found(c, from_="2026-10-02")
    pages = [found(c, from_="2026-10-02", limit=8, offset=offset) for offset in (0, 8)]
    assert [r["id"] for r in itertools.chain(*(p["runs"] for p in pages))] == [r["id"] for r in whole["runs"]]
    assert [p["total"] for p in pages] == [whole["total"]] * 2


def test_each_figure_of_the_health_report_opens_as_many_runs(backend: Backend) -> None:
    """The same window, kind, and status find the runs Health counted, at the same cost, whatever the window."""
    c = client(None, backend)
    for days in (7, 30, 366):
        health = c.get("/api/reports/health", params={"days": days}).json()
        window = {"from_": health["per_day"][0]["day"], "to": health["per_day"][-1]["day"]}
        counted = [o for o in health["outcomes"] if o["kind"] in {"workers", "plans"}]
        assert counted
        for outcome in counted:
            behind = found(c, **window, kind=outcome["what"], status=outcome["status"])
            assert (behind["total"], behind["cost_usd"]) == (outcome["runs"], pytest.approx(outcome["cost_usd"]))
            assert [s["failed"] for s in behind["by_status"]] == [outcome["failed"]]
        # The kind's own figures, over its sorts and statuses together.
        for kind in ("workers", "plans"):
            of = [o for o in counted if o["kind"] == kind]
            sorts = ",".join(dict.fromkeys(o["what"] for o in of))
            ended = ",".join(dict.fromkeys(o["status"] for o in of))
            assert found(c, **window, kind=sorts, status=ended)["total"] == sum(o["runs"] for o in of)


@pytest.mark.parametrize(
    "query",
    [
        "ids=",
        "ids=1,x",
        "ids=" + ",".join(map(str, range(501))),
        "tickets=" + ",".join(f"P-{i}" for i in range(101)),
        "kind=review",
        "kind=plan,",
        "status=ok",
        "reason=mood",
        "effort=huge",
        "from=2026-13-01",
        "from=0001-01-01",
        "to=9999-12-31",
        "limit=501",
        "offset=-1",
    ],
)
def test_a_filter_that_reads_as_nothing_is_refused(backend: Backend, query: str) -> None:
    """A value outside its vocabulary, a day that is none, and a list too long are the caller's error, not no runs."""
    assert client(None, backend).get(f"/api/reports/runs?{query}").status_code == 422


def test_as_many_runs_and_tickets_as_a_filter_holds_are_read(backend: Backend) -> None:
    """The longest lists are read, and a ticket's key is a value, never SQL."""
    c = client(None, backend)
    assert found(c, ids=",".join(map(str, range(1, 501))))["total"] > 0
    assert found(c, tickets=",".join(f"P-{i}" for i in range(99)) + ",ABC-099")["total"] == 4
    assert found(c, tickets="ABC-099' OR 1=1 --")["total"] == 0
