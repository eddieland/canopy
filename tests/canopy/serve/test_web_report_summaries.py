"""The reports' summaries (DESIGN §11): the figures each card on the Reports page shows, read without the lists.

Each summary's figures are its full report's over the same days, and none of them reads the window before.
"""

from collections.abc import Callable, Hashable, Mapping
from datetime import datetime
from typing import Final
from unittest import mock

import pytest

from canopy.core import plan_lengths, spend
from canopy.serve.backend import Backend
from tests.canopy.web_helpers import client

type Json = dict[str, object]

#: The window each card reads.
DAYS: Final = 30


def _spend(full: Json) -> Json:
    return {k: full[k] for k in ("days", "since", "per_day", "totals", "done")}


def _checklist(full: Json) -> Json:
    items = full["items"]
    assert isinstance(items, list)
    return {
        "since": full["since"],
        "until": full["until"],
        "days": full["days"],
        "items": len(items),
        "repositories": len({i["repo"] for i in items}),
        "held": sum(i["held"] for i in items),
    }


def _health(full: Json) -> Json:
    return {k: full[k] for k in ("days", "since", "until", "per_day")}


def _ci(full: Json) -> Json:
    kicks = full["kicks"]
    assert isinstance(kicks, list)
    per_day = full["per_day"]
    assert isinstance(per_day, list)
    return {
        **{k: full[k] for k in ("days", "since", "until", "heads", "green_first")},
        "kicks": len(kicks),
        "per_day": [{"day": d["day"], "start": d["start"], "red": sum(d["red"])} for d in per_day],
    }


def _connectors(full: Json) -> Json:
    return {k: full[k] for k in ("days", "since", "until", "sources", "runs", "per_day")}


def _reviews(full: Json) -> Json:
    prs = full["pull_requests"]
    assert isinstance(prs, list)
    keys = ("days", "since", "until", "reviews", "median_first_review_hours", "per_day")
    return {**{k: full[k] for k in keys}, "pull_requests": len(prs)}


def _plans(full: Json) -> Json:
    plans, groups = full["plans"], full["groups"]
    assert isinstance(plans, list)
    assert isinstance(groups, list)
    return {
        **{k: full[k] for k in ("days", "since", "until", "outcomes")},
        "plans": len(plans),
        "implemented": sum(g["implemented"] for g in groups),
        "with_resume": sum(g["with_resume"] for g in groups),
    }


def _skills(full: Json) -> Json:
    skills = full["skills"]
    assert isinstance(skills, list)
    keys = ("days", "since", "until", "offered", "unused", "loads", "listed", "counted", "est_call_tokens")
    return {
        **{k: full[k] for k in keys},
        "uncountable": sum(1 for s in skills if not s["countable"] and s["offered"] > 0),
    }


def _tools(full: Json) -> Json:
    return {k: full[k] for k in ("days", "since", "until", "servers", "tools", "unused", "calls", "errors")}


#: Each report's path, and its figures as its summary gives them, read from the full report.
REPORTS: Final[Mapping[str, Callable[[Json], Json]]] = {
    "/api/spend/breakdown": _spend,
    "/api/reports/checklist": _checklist,
    "/api/reports/health": _health,
    "/api/reports/ci": _ci,
    "/api/reports/connectors": _connectors,
    "/api/reports/reviews": _reviews,
    "/api/reports/plans": _plans,
    "/api/reports/skills": _skills,
    "/api/reports/tools": _tools,
}


@pytest.mark.parametrize("path", REPORTS)
def test_a_summary_holds_its_reports_figures_and_none_of_its_lists(backend: Backend, path: str) -> None:
    """The mock's last 30 days, whole and summed up: the same figures, in fewer bytes."""
    c = client(None, backend)
    full = c.get(path, params={"days": DAYS})
    summary = c.get(f"{path}/summary", params={"days": DAYS})
    assert summary.status_code == 200
    found = summary.json()
    # The breakdown says no end; its summary's is the window's, local midnight after today, as the others'.
    if path == "/api/spend/breakdown":
        assert datetime.fromisoformat(found.pop("until")) == spend.window(backend.clock(), DAYS)[1]
    assert found == REPORTS[path](full.json())
    assert "previous" not in found
    assert len(summary.content) < len(full.content)


@pytest.mark.parametrize("path", REPORTS)
def test_a_summary_reads_nothing_of_the_window_before(backend: Backend, path: str) -> None:
    """Every report reads the window before through `spend.window_before`; its summary never does."""
    c = client(None, backend)
    with (
        mock.patch.object(spend, "window_before", autospec=True, side_effect=spend.window_before) as before,
        mock.patch.object(spend, "headline", autospec=True, side_effect=spend.headline) as headline,
    ):
        assert c.get(f"{path}/summary", params={"days": DAYS}).status_code == 200
        assert (before.call_count, headline.call_count) == (0, 0)
        # The full report reads it, so the patch is where it looks.
        assert c.get(path, params={"days": DAYS}).status_code == 200
    if path != "/api/reports/plans":
        assert before.call_count > 0


def test_the_plans_summary_measures_no_plan(backend: Backend) -> None:
    """It shows no length, so it reads no plan's measurements, nor measures a plan from its file."""
    c = client(None, backend)
    with mock.patch.object(plan_lengths, "read", autospec=True, side_effect=plan_lengths.read) as read:
        assert c.get("/api/reports/plans/summary", params={"days": DAYS}).json()["plans"] > 0
        assert read.call_count == 0
        c.get("/api/reports/plans", params={"days": DAYS})
    assert read.call_count == 1


@pytest.mark.parametrize("report", ["ci", "connectors"])
def test_a_heavy_summary_computes_under_a_key_of_its_own(backend: Backend, report: str) -> None:
    """A summary asked while its report computes never waits for the report's result, nor is given it."""
    keys: list[Hashable] = []
    heavy_read = Backend.heavy_read

    def recorded(self: Backend, key: Hashable, read: Callable[..., object]) -> object:
        keys.append(key)
        return heavy_read(self, key, read)

    c = client(None, backend)
    with mock.patch.object(Backend, "heavy_read", autospec=True, side_effect=recorded):
        c.get(f"/api/reports/{report}", params={"days": DAYS})
        c.get(f"/api/reports/{report}/summary", params={"days": DAYS})
    assert len(set(keys)) == 2


@pytest.mark.parametrize("path", REPORTS)
def test_a_summarys_window_is_held_to_the_reports_bounds(backend: Backend, path: str) -> None:
    c = client(None, backend)
    assert c.get(f"{path}/summary", params={"days": 0}).status_code == 422
    assert c.get(f"{path}/summary", params={"days": spend.MAX_DAYS + 1}).status_code == 422
    assert c.get(f"{path}/summary").json()["days"] == spend.DEFAULT_DAYS
