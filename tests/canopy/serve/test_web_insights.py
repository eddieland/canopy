"""What changed on the web (DESIGN §11): the API over the mock journal, and each figure against its own runs."""

from typing import Any, get_args
from unittest import mock

import pytest

from canopy.core import evidence
from canopy.serve import insight_views
from canopy.serve.backend import Backend
from canopy.serve.insights import WINDOWS, Metric, Verdict
from canopy.serve.schema import insights as schema
from tests.canopy.web_helpers import client


def found(backend: Backend, days: int | None = None) -> dict[str, Any]:
    """What the API answers for `days`, or for none."""
    response = client(None, backend).get("/api/reports/insights", params={} if days is None else {"days": days})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_api_s_words_are_the_figures_own() -> None:
    for alias, vocabulary in ((schema.InsightMetric, Metric), (schema.InsightVerdict, Verdict)):
        assert set(get_args(get_args(alias.__value__)[0])) == {v.value for v in vocabulary}


def test_the_mock_s_month_moved_for_the_better_the_worse_and_neither(backend: Backend) -> None:
    """With no days asked for, the month is read, since a week and a fortnight hold too few of the mock's runs."""
    month = found(backend)
    assert (month["days"], month["picked"]) == (30, False)
    assert (month["before"], month["after"]) == (
        {"first": "2026-05-12", "last": "2026-09-08"},
        {"first": "2026-09-09", "last": "2026-10-08"},
    )
    moved = [f for f in month["figures"] if f["verdict"] == "moved"]
    assert [(f["metric"], f["reason"], f["good"]) for f in moved] == [
        ("answer_wait", None, True),
        ("cost_to_land", None, None),
        ("time_to_land", None, False),
        ("resumed_for", "ci", False),
        ("new_failure", None, False),
    ]
    assert [f["score"] for f in moved] == sorted((f["score"] for f in moved), reverse=True)
    assert "pre-receive hook declined" in moved[-1]["note"]
    assert {f["verdict"] for f in month["figures"]} == {"moved", "steady", "thin"}
    still = [f for f in month["figures"] if f["verdict"] != "moved"]
    assert {f["good"] for f in still} == {None}
    # The failures seen before are told apart by their notes, moved or not.
    assert [f["note"] for f in still if f["note"]] == ["the worker ran past its 60 minutes and was stopped"]


def test_a_fortnight_is_quiet_and_a_week_too_thin(backend: Backend) -> None:
    fortnight, week = found(backend, 14), found(backend, 7)
    assert (fortnight["picked"], {f["verdict"] for f in fortnight["figures"]}) == (True, {"steady", "thin"})
    assert sum(f["verdict"] == "thin" for f in week["figures"]) == len(week["figures"]) - 1
    # A side too thin to say has no figure, only how many it had; a new failure is a count alone, with no share.
    sides = [f[side] for f in week["figures"] if f["metric"] != "new_failure" for side in ("before", "after")]
    assert all((side["value"] is None) == (side["n"] < 10) for side in sides)


@pytest.mark.parametrize("days", WINDOWS)
def test_each_figure_opens_exactly_the_runs_it_counted(backend: Backend, days: int) -> None:
    """Every share's hits and samples, and every median's runs, are the run explorer's total for the same search."""
    c = client(None, backend)
    report = found(backend, days)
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
                runs = c.get("/api/reports/runs", params=search).json()
                assert runs["total"] == behind["total"], (figure["metric"], figure["kind"], figure["reason"], name)
                # A median's runs are its tickets', or its questions': as many or more. Every other count is of runs, or
                # of tickets by one run each.
                assert behind["total"] >= count if side["hits"] is None else behind["total"] == count
                opened += 1
    assert opened > 20


def test_more_runs_than_a_link_holds_are_the_latest_with_how_many_there_are(backend: Backend) -> None:
    """The ids are the newest, and the total still says how many the figure was read from."""
    whole = {f["metric"]: f for f in found(backend, 30)["figures"]}["cost_to_land"]["after"]["of"]
    with mock.patch.object(insight_views, "MAX_IDS", 5):
        capped = {f["metric"]: f for f in found(backend, 30)["figures"]}["cost_to_land"]["after"]["of"]
    assert (capped["total"], capped["ids"]) == (whole["total"], whole["ids"][-5:])
    assert whole["total"] <= evidence.MAX_IDS


def test_only_the_offered_windows_are_read(backend: Backend) -> None:
    c = client(None, backend)
    for days in (0, 8, 31, "week"):
        assert c.get("/api/reports/insights", params={"days": days}).status_code == 422
