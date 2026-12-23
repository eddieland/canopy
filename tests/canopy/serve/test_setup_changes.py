"""Changes (DESIGN §11): the log of a workspace's setup from a journal written by hand, and a comparison's windows."""

import json
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from typing import Final

import pytest

from canopy.core import db, records
from canopy.core.vocab import RunKind, RunStatus
from canopy.serve import setup_changes
from canopy.serve.insights import Metric, Verdict
from canopy.serve.setup_changes import HIDDEN, Change, ChangeKind, SettingChange
from tests.canopy.helpers import in_zone, present, worker_ran

NOW: Final = datetime(2026, 11, 30, 12, tzinfo=UTC)
OPUS: Final = "anthropic/claude-opus-4-5"
SONNET: Final = "anthropic/claude-sonnet-4-5"


@pytest.fixture(autouse=True)
def utc() -> Iterator[None]:
    """This machine's clock in UTC, so a day starts where the tests say."""
    with in_zone("UTC"):
        yield


def at(day: int, hour: int = 9, month: int = 11) -> str:
    """The journal time of an hour in 2026, in November unless told."""
    return db.format_time(datetime(2026, month, day, hour, tzinfo=UTC))


def ticked(
    conn: sqlite3.Connection,
    when: str,
    settings: Mapping[str, object] | None = None,
    *,
    dry_run: bool = False,
    digest: str | None = None,
    model: str | None = None,
) -> int:
    """A tick that ran under `settings`, with the snapshot its overseer loaded and the model it asked for: its id."""
    name = None
    if settings is not None:
        text = json.dumps(settings)
        name = f"digest of {text}"
        records.insert(records.EffectiveConfig, digest=name, settings=text, recorded_at=when).or_ignore().run(conn)
    tick = records.insert(
        records.Tick,
        started_at=when,
        dry_run=int(dry_run),
        config_digest=name,
        definitions_digest=digest,
        model=model,
    )
    return present(tick.run(conn).lastrowid)


def ran(
    conn: sqlite3.Connection,
    when: str,
    *,
    kind: RunKind = RunKind.IMPLEMENT,
    digest: str | None = None,
    asked: str | None = None,
    served: str | None = None,
) -> int:
    """A worker run that loaded a snapshot, asked for one model, and was served by one: its id."""
    run_id = worker_ran(conn, kind, when, key="A-1")
    records.update(records.Run).set(definitions_digest=digest, model=asked).where("id = ?", run_id).run(conn)
    if served is not None:
        served_by = records.insert(
            records.RunModel,
            run_table="runs",
            run_id=run_id,
            model=served,
            replies=1,
            cost_usd=1.0,
        )
        served_by.run(conn)
    return run_id


def logged(conn: sqlite3.Connection) -> list[Change]:
    """The log's changes, the newest first."""
    return list(setup_changes.log(conn, NOW).changes)


def test_a_setting_a_tick_ran_under_is_a_change_from_the_tick_before_it(conn: sqlite3.Connection) -> None:
    """Back to what it was is a change too, though the settings are the first tick's, recorded once."""
    two, three = {"capacity": {"max_workers": 2}}, {"capacity": {"max_workers": 3}}
    ticked(conn, at(1), two)
    ticked(conn, at(2), two)
    up = ticked(conn, at(3), three)
    # A tick from before canopy recorded any, and a dry run, change nothing.
    ticked(conn, at(4))
    ticked(conn, at(5), two, dry_run=True)
    ticked(conn, at(6), three)
    back = ticked(conn, at(7), two)
    assert [(c.kind, c.tick_id, c.day, list(c.settings)) for c in logged(conn)] == [
        (ChangeKind.SETTINGS, back, date(2026, 11, 7), [SettingChange("capacity.max_workers", "3", "2")]),
        (ChangeKind.SETTINGS, up, date(2026, 11, 3), [SettingChange("capacity.max_workers", "2", "3")]),
    ]


def test_a_change_names_each_key_that_differs_and_sets_the_models_apart(conn: sqlite3.Connection) -> None:
    """A key a tick recorded and the other did not has no value on that side; a key set to nothing is `unset`."""
    ticked(
        conn,
        at(1),
        {"runtime": {"models": {"worker": OPUS}, "version": 2}, "review": {"agent_prs": False}, "loop": {"gap": None}},
    )
    tick = ticked(
        conn,
        at(2),
        {
            "runtime": {"models": {"worker": SONNET}, "version": 2},
            "review": {"agent_prs": True},
            "loop": {"gap": 5, "days": ["mon", "tue"]},
            "chores": {"deps": {"model": OPUS, "every_minutes": 60}},
        },
    )
    settings, models = logged(conn)
    assert (settings.kind, settings.tick_id, models.kind, models.tick_id) == ("settings", tick, "models", tick)
    assert list(settings.settings) == [
        SettingChange("chores.deps.every_minutes", None, "60"),
        SettingChange("loop.days", None, '["mon", "tue"]'),
        SettingChange("loop.gap", "unset", "5"),
        SettingChange("review.agent_prs", "false", "true"),
    ]
    assert list(models.settings) == [
        SettingChange("chores.deps.model", None, OPUS),
        SettingChange("runtime.models.worker", OPUS, SONNET),
    ]


def test_a_value_that_looks_like_a_credential_is_never_shown(conn: sqlite3.Connection) -> None:
    """The journal records none; a value a hand put there all the same is hidden on both sides."""
    ticked(conn, at(1), {"trust": {"trusted_reviewers": ["carol"]}})
    ticked(conn, at(2), {"trust": {"trusted_reviewers": ["ghp_" + "a1B2" * 9]}})
    [change] = logged(conn)
    assert list(change.settings) == [SettingChange("trust.trusted_reviewers", '["carol"]', HIDDEN)]


def test_a_snapshot_no_agent_had_loaded_is_new_once_and_a_journal_s_first_is_not(conn: sqlite3.Connection) -> None:
    """Two kinds that load one the same day are one change; a kind that loads it later is none."""
    ran(conn, at(1), digest="one")
    ran(conn, at(1, 10), kind=RunKind.RESUME, digest="one")
    ticked(conn, at(1, 11), digest="other")
    ran(conn, at(2), kind=RunKind.PLAN, digest="one")
    new = ran(conn, at(3), digest="two")
    ran(conn, at(3, 10), kind=RunKind.RESUME, digest="two")
    ran(conn, at(3, 11), digest="three")
    ran(conn, at(4), kind=RunKind.PLAN, digest="two")
    ran(conn, at(5), digest="one")
    ran(conn, at(6), digest=None)
    [change] = logged(conn)
    assert (change.kind, change.run_id, change.day) == (ChangeKind.DEFINITIONS, new, date(2026, 11, 3))
    assert (list(change.digests), list(change.agents)) == (["two", "three"], [RunKind.IMPLEMENT, RunKind.RESUME])


def test_a_model_is_new_to_a_kind_that_had_asked_for_another(conn: sqlite3.Connection) -> None:
    """The first a journal names is no change, nor is one that a listed setting set, nor one only served as asked."""
    ran(conn, at(1), asked=None, served=OPUS)
    ran(conn, at(2), asked=OPUS, served=OPUS)
    ran(conn, at(3), kind=RunKind.PLAN, asked=SONNET, served=SONNET)
    moved = ran(conn, at(4), asked=SONNET, served=SONNET)
    routed = ran(conn, at(5), asked=SONNET, served="github-copilot/gpt-5")
    ticked(conn, at(6), {"runtime": {"models": {"worker": SONNET}}})
    set_to = ticked(conn, at(7), {"runtime": {"models": {"worker": "openai/gpt-5"}}})
    ran(conn, at(8), asked="openai/gpt-5", served="openai/gpt-5")
    assert [(c.kind, c.tick_id, c.run_id, c.model, c.served) for c in logged(conn)] == [
        (ChangeKind.MODELS, set_to, None, None, False),
        (ChangeKind.MODELS, None, routed, "github-copilot/gpt-5", True),
        (ChangeKind.MODELS, None, moved, SONNET, False),
    ]


def test_the_overseer_s_model_and_snapshot_are_its_ticks(conn: sqlite3.Connection) -> None:
    ticked(conn, at(1), digest="one", model=OPUS)
    # An idle tick loads and asks for nothing.
    ticked(conn, at(2))
    tick = ticked(conn, at(3), digest="two", model=SONNET)
    assert [(c.kind, c.tick_id, c.run_id, c.agents) for c in logged(conn)] == [
        (ChangeKind.MODELS, tick, None, ("overseer",)),
        (ChangeKind.DEFINITIONS, tick, None, ("overseer",)),
    ]


def test_what_a_change_is_from_is_read_before_the_days_and_a_change_there_is_not_listed(
    conn: sqlite3.Connection,
) -> None:
    ticked(conn, at(1, month=7), {"capacity": {"max_workers": 1}})
    ticked(conn, at(20, month=9), {"capacity": {"max_workers": 2}})
    inside = ticked(conn, at(10), {"capacity": {"max_workers": 3}})
    found = setup_changes.comparison(conn, NOW, date(2026, 11, 10), 7)
    assert [(c.tick_id, c.settings[0].before) for c in found.changes] == [(inside, "2")]


def test_a_comparison_s_sides_meet_at_the_day_s_first_moment(conn: sqlite3.Connection) -> None:
    """The day itself is wholly after, both sides are as long, and what started outside them is in neither."""
    for when in (at(2, 23), at(17, 0)):
        ran(conn, when)
    before = [ran(conn, when) for when in (at(3, 0), at(9, 23))]
    after = [ran(conn, when) for when in (at(10, 0), at(16, 23), at(12))]
    found = setup_changes.comparison(conn, NOW, date(2026, 11, 10), 7)
    assert [str(d) for d in (found.before.first, found.before.last, found.after.first, found.after.last)] == [
        "2026-11-03",
        "2026-11-09",
        "2026-11-10",
        "2026-11-16",
    ]
    [ended] = [f for f in found.figures if (f.metric, f.kind) == (Metric.FAILED, None)]
    assert (ended.before.n, ended.after.n, found.days_after) == (len(before), len(after), 7)


def test_what_differs_on_each_side_of_the_day_has_moved(conn: sqlite3.Connection) -> None:
    """Runs of twelve tickets that did well, then of twelve that failed alike: the share moved, tested as ever.

    That failure was in none of the days before, which is counted, not tested, so it is no figure of its own here.
    """
    for i in range(12):
        worker_ran(conn, RunKind.IMPLEMENT, at(4, i), key=f"A-{i}")
        failed = worker_ran(conn, RunKind.IMPLEMENT, at(11, i), key=f"B-{i}", status=RunStatus.FAILED)
        noted = json.dumps({"harness": "the push was refused"})
        records.update(records.Run).set(result_json=noted).where("id = ?", failed).run(conn)
    found = setup_changes.comparison(conn, NOW, date(2026, 11, 10), 7)
    moved = [f for f in found.figures if f.verdict is Verdict.MOVED]
    assert {(f.metric, f.kind) for f in moved} == {(Metric.FAILED, None), (Metric.FAILED, RunKind.IMPLEMENT)}
    assert [(f.before.hits, f.after.hits, f.good) for f in moved] == [(0, 12, False)] * 2
    assert Metric.NEW_FAILURE not in {f.metric for f in found.figures}


def test_a_day_with_too_few_since_ends_with_today(conn: sqlite3.Connection) -> None:
    found = setup_changes.comparison(conn, NOW, date(2026, 11, 28), 30)
    assert (found.days, found.days_after, str(found.after.last)) == (30, 3, "2026-11-30")
    assert str(found.before.first) == "2026-10-29"
    today = setup_changes.comparison(conn, NOW, NOW.date(), 7)
    assert (today.days_after, today.after.first, today.after.last) == (1, NOW.date(), NOW.date())


def test_with_no_day_it_is_the_newest_change_with_the_days_since(conn: sqlite3.Connection) -> None:
    """A change too new for its days waits its turn; with none old enough, it is the last days against those before."""
    assert setup_changes.comparison(conn, NOW, None, 7).at == date(2026, 11, 24)
    for day, workers in ((1, 1), (23, 2), (24, 3), (25, 4)):
        ticked(conn, at(day), {"capacity": {"max_workers": workers}})
    found = setup_changes.comparison(conn, NOW, None, 7)
    assert (found.at, found.days_after, len(found.changes)) == (date(2026, 11, 24), 7, 3)
    assert setup_changes.comparison(conn, NOW, None, 14).at == date(2026, 11, 17)


def test_an_empty_journal_has_no_change_and_every_figure_too_thin(conn: sqlite3.Connection) -> None:
    assert logged(conn) == []
    found = setup_changes.comparison(conn, NOW)
    assert {f.verdict.value for f in found.figures} == {"thin"}
    assert Metric.NEW_FAILURE not in {f.metric for f in found.figures}
