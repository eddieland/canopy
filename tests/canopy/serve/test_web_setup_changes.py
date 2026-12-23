"""Changes on the web (DESIGN §11): the API over the mock journal, and each figure against the runs it was read from."""

from typing import Any, get_args

import pytest

from canopy.core.vocab import RunKind
from canopy.serve.backend import Backend
from canopy.serve.schema import setup_changes as schema
from canopy.serve.setup_changes import WINDOWS, ChangeKind
from tests.canopy.web_helpers import client


def compared(backend: Backend, **params: str | int) -> dict[str, Any]:
    """What the API answers for a comparison."""
    response = client(None, backend).get("/api/reports/compare", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_api_s_words_are_the_log_s_own() -> None:
    assert set(get_args(get_args(schema.SetupChangeKind.__value__)[0])) == {k.value for k in ChangeKind}
    assert set(get_args(get_args(schema.SetupAgent.__value__)[0])) == {"overseer", *(k.value for k in RunKind)}


def test_the_mock_s_log_has_a_change_of_each_kind(backend: Backend) -> None:
    report = client(None, backend).get("/api/reports/changes").json()
    assert report["total"] == len(report["changes"])
    assert report["window"] == {"first": "2025-10-09", "last": "2026-10-08"}
    settings, models, *_ = report["changes"]
    assert (settings["kind"], settings["tick_id"], settings["settings"][0]) == (
        "settings",
        2,
        {"key": "capacity.max_workers", "before": "2", "after": "3"},
    )
    assert [s["key"] for s in models["settings"]] == ["runtime.models.overseer"]
    [snapshot] = [c for c in report["changes"] if c["kind"] == "definitions"]
    assert (snapshot["day"], snapshot["agents"]) == ("2026-09-24", ["implement"])
    assert [c["at"] for c in report["changes"]] == sorted((c["at"] for c in report["changes"]), reverse=True)


def test_resumes_for_ci_rose_around_the_end_of_august_and_what_else_changed_is_beside_it(backend: Backend) -> None:
    month = compared(backend, at="2026-08-28", days=30)
    assert (month["picked"], month["days_after"]) == (True, 30)
    assert (month["before"], month["after"]) == (
        {"first": "2026-07-29", "last": "2026-08-27"},
        {"first": "2026-08-28", "last": "2026-09-26"},
    )
    [moved] = [f for f in month["figures"] if f["verdict"] == "moved"]
    assert (moved["metric"], moved["reason"], moved["good"]) == ("resumed", "ci", False)
    assert [(moved[s]["hits"], moved[s]["n"]) for s in ("before", "after")] == [(0, 11), (20, 51)]
    assert {f["verdict"] for f in month["figures"]} == {"moved", "steady", "thin"}
    assert {c["day"] for c in month["changes"]} == {"2026-09-17", "2026-09-24"}


def test_with_no_day_it_opens_on_the_newest_change_with_a_fortnight_since(backend: Backend) -> None:
    found = compared(backend)
    assert (found["at"], found["picked"], found["days"], found["days_after"]) == ("2026-09-24", False, 14, 14)


@pytest.mark.parametrize("days", WINDOWS)
@pytest.mark.parametrize("at", ["2026-05-13", "2026-08-28", "2026-10-08"])
def test_each_figure_opens_exactly_the_runs_it_counted(backend: Backend, at: str, days: int) -> None:
    """Every share's hits and samples, and every median's runs, are the run explorer's total for the same search."""
    c = client(None, backend)
    report = compared(backend, at=at, days=days)
    opened = 0
    for figure in report["figures"]:
        for name in ("before", "after"):
            side = figure[name]
            for behind, count in ((side["counted"], side["hits"]), (side["of"], side["n"])):
                if behind is None:
                    assert not count
                    continue
                if behind["ids"] is not None:
                    search = {"ids": ",".join(map(str, behind["ids"]))}
                else:
                    search = {"from": report[name]["first"], "to": report[name]["last"]}
                    search |= {"kind": ",".join(behind["kinds"])} if behind["kinds"] else {}
                    search |= {"status": ",".join(behind["statuses"])} if behind["statuses"] else {}
                    search |= {"reason": behind["reason"]} if behind["reason"] else {}
                total = c.get("/api/reports/runs", params=search).json()["total"]
                assert total == behind["total"], (figure["metric"], figure["kind"], figure["reason"], name)
                assert total >= count if side["hits"] is None else total == count
                opened += 1
    assert opened > 5


def test_a_day_to_come_and_a_window_not_offered_are_refused(backend: Backend) -> None:
    c = client(None, backend)
    refused = c.get("/api/reports/compare", params={"at": "2026-10-09"})
    assert (refused.status_code, refused.json()["detail"]) == (422, "at must be today or before")
    for params in ({"days": 8}, {"at": "yesterday"}, {"at": "1999-12-31"}):
        assert c.get("/api/reports/compare", params=params).status_code == 422
