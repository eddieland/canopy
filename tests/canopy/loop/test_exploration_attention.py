"""An exploration speaking up (DESIGN §47): its items on the attention list, in `canopy status`, and at a sink."""

from pathlib import Path
from typing import Final

from canopy.core import exploration_items, explorations
from canopy.core.vocab import Confidence, ExplorationStatus
from canopy.loop import attention
from tests.canopy.exploration_helpers import (
    FLAT,
    QUESTION,
    accept_sources,
    adopted,
    brief,
    candidate,
    evidence,
    opened,
    reads,
    refutation,
    report,
    revised,
    run_round,
    sourced,
)
from tests.canopy.helpers import context, messages
from tests.canopy.scenario_helpers import Scenario
from tests.conftest import CanopyEnv

REF: Final = "exploration:1"
#: A brief that leads with an idea: a view the empty brief does not hold.
CACHE: Final = brief(leading="cache", confidence=Confidence.MEDIUM, candidates=[candidate("cache")])


def listed(env: CanopyEnv) -> list[tuple[str | None, str]]:
    """The attention list's items as the loop lists them, each as its subject and its reason."""
    return [(item.ticket_key, item.reason) for item in attention.listed(context(env))]


def test_each_reason_is_the_harness_s_and_a_stuck_one_waits_on_the_operator() -> None:
    assert exploration_items.REASONS <= attention.ALWAYS_HARNESS
    stuck = attention.Item(REF, exploration_items.STUCK, "d", "2026-10-19T12:00:00.000Z")
    other = attention.Item("PROJ-1", "needs_reviewer", "d", "2026-10-19T12:00:00.000Z")
    assert [group.about for group in attention.grouped([other, stuck])] == [REF, "PROJ-1"]


def test_a_sink_hears_each_thing_an_exploration_raises_once(
    scenario: Scenario,
    canopy_env: CanopyEnv,
    notified: Path,
) -> None:
    """Changed, read, stuck, advised, ended: each opens with its cause, is told once, and goes with it."""
    conn = scenario.conn
    opened(conn)
    scenario.tick()
    assert messages(notified) == []

    adopted(conn, 1, CACHE)
    assert listed(canopy_env) == [(REF, "exploration_changed")]
    scenario.tick()
    scenario.tick()
    [changed] = messages(notified)
    assert changed.startswith(
        f"canopy attention: 1 new, 0 resolved\n+ {REF} exploration_changed: {REF}'s brief changed its view by version",
    )
    assert f"## {REF}\n\n- exploration_changed, " in (canopy_env.state_dir / "attention.md").read_text()

    # They read it, and it is found stuck: one goes, the other is new.
    scenario.operator("exploration", "brief", REF)
    scenario.time_passes(minutes=5)
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    scenario.tick()
    scenario.tick()
    assert len(messages(notified)) == 2
    assert messages(notified)[1].startswith(
        f"canopy attention: 1 new, 1 resolved\n+ {REF} exploration_stuck: {REF} is stuck after 1 round",
    )
    assert f"- {REF} exploration_changed\n" in messages(notified)[1]

    # Their advice opens it again, and a round concludes.
    scenario.operator("reply", REF, "Look at the cache first.")
    assert listed(canopy_env) == []
    scenario.time_passes(minutes=5)
    explorations.set_status(conn, 1, ExplorationStatus.DONE, "The cache key holds the date.")
    scenario.tick()
    scenario.tick()
    assert len(messages(notified)) == 3
    assert f"+ {REF} exploration_ended: {REF} concluded after 1 round" in messages(notified)[2]
    assert "The cache key" not in messages(notified)[2]

    scenario.operator("stop", REF)
    scenario.tick()
    assert messages(notified)[3].startswith(f"canopy attention: 0 new, 1 resolved\n- {REF} exploration_ended\n")
    assert listed(canopy_env) == []


def test_status_says_how_many_explorations_stand_where(scenario: Scenario) -> None:
    conn = scenario.conn
    assert "Explorations" not in scenario.operator("status").out
    for _ in range(4):
        opened(conn)
    explorations.set_status(conn, 2, ExplorationStatus.STUCK, FLAT)
    explorations.set_status(conn, 3, ExplorationStatus.DONE, None)
    explorations.set_status(conn, 4, ExplorationStatus.SPENT, None)
    out = scenario.operator("status").out
    assert "\nExplorations: 1 open, 1 stuck, 2 ended (2 unread): `canopy exploration list`\n" in out
    assert "  exploration:2\n    exploration_stuck  " in out
    scenario.operator("exploration", "brief", "exploration:3")
    scenario.operator("exploration", "brief", "exploration:4")
    assert "\nExplorations: 1 open, 1 stuck, 2 ended: `canopy exploration list`\n" in scenario.operator("status").out
    for n in range(1, 5):
        scenario.operator("stop", f"exploration:{n}")
    assert "Explorations" not in scenario.operator("status").out


def test_a_source_ages_over_weeks_and_only_the_operator_s_words_reach_a_sink(
    scenario: Scenario,
    tmp_path: Path,
    notified: Path,
) -> None:
    ctx = context(scenario.env)
    path = "planted-name.md"
    source = sourced(tmp_path, {path: "planted file"})
    scenario.operator("exploration", "open", QUESTION, "--source", f"docs={source.path}", "--fresh", "docs=30d")
    accept_sources(scenario.conn)
    cited = evidence("planted evidence", path)
    ideas = [
        candidate("first", against=[cited]),
        candidate("planted", supports=[cited], against=[cited]),
        candidate("third"),
    ]
    first = brief(leading="planted", candidates=ideas)
    run_round(ctx, 1, revised(first, reads=reads(path)))
    scenario.operator("exploration", "brief", REF)
    scenario.time_passes(hours=30 * 24)
    scenario.tick()
    assert messages(notified) == []

    scenario.time_passes(hours=24)
    scenario.tick()
    [notice] = messages(notified)
    assert f"+ {REF} exploration_source_stale: {REF} source docs has material 31d old" in notice
    assert "Brief v1 cites it in claims 2 (leading), 1." in notice
    assert "planted" not in notice
    assert source.path not in notice
    assert QUESTION not in notice
    scenario.time_passes(hours=4 * 24)
    scenario.tick()
    assert messages(notified) == [notice]
    assert "oldest 35d" in scenario.operator("show", REF).out
    printed = scenario.operator("exploration", "brief", REF).out
    assert "Claim 2. The planted idea" in printed
    assert f"docs: {path}, 35d old" in printed
    assert listed(scenario.env) == [(REF, exploration_items.STALE)]

    scenario.operator("exploration", "snooze", REF, "docs=7d")
    assert "snoozed until" in scenario.operator("show", REF).out
    scenario.tick()
    assert f"- {REF} exploration_source_stale" in messages(notified)[1]
    scenario.time_passes(hours=6 * 24)
    assert listed(scenario.env) == []
    scenario.time_passes(hours=24)
    scenario.tick()
    assert "42d old" in messages(notified)[2]
    assert len(explorations.rounds_of(ctx.conn, 1)) == 1
    # Only a usual round can notice a change. It cannot make an older version's citation any younger.
    sourced(tmp_path, {path: "new research"})
    run_round(ctx, 1, report("unchanged", reads=reads(path), refutation=refutation("planted")))
    assert listed(scenario.env) == []
    assert "oldest 0d" in scenario.operator("show", REF).out
    assert "42d old" in scenario.operator("exploration", "brief", REF, "--version", "1").out


def test_reminders_of_two_sources_are_independent(scenario: Scenario, tmp_path: Path, notified: Path) -> None:
    ctx = context(scenario.env)
    docs = sourced(tmp_path, {"one": "notes"})
    logs = sourced(tmp_path, {"two": "logs"}, name="logs")
    explorations.open_(ctx.conn, QUESTION, sources=[docs, logs], fresh=["docs=3d", "logs=5d"])
    accept_sources(ctx.conn)
    run_round(ctx, 1, report("unchanged"))
    scenario.time_passes(hours=7 * 24)
    scenario.tick()
    [notice] = messages(notified)
    assert "source docs" in notice
    assert "source logs" in notice
    # Replacing limits between ticks must not give a new reminder an old one's identity at the sink.
    scenario.operator("exploration", "fresh", REF, "docs=off", "logs=off")
    assert listed(scenario.env) == []
    scenario.operator("exploration", "fresh", REF, "logs=10d", "docs=3d")
    scenario.tick()
    assert "source docs" in messages(notified)[1]
    scenario.operator("exploration", "snooze", REF, "docs=30d")
    assert listed(scenario.env) == []
    sourced(tmp_path, {"one": "Fetched: 2001-01-01"})
    run_round(ctx, 1, report("unchanged"))
    [item] = exploration_items.items(ctx.conn)
    assert "source docs" in item.detail
    assert len(explorations.rounds_of(ctx.conn, 1)) == 2
