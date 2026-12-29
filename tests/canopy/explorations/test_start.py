"""Starting an exploration's round (DESIGN §47): what is due, the guards in code, and the round's prompt."""

import errno
import json
from collections.abc import Collection, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from unittest import mock

import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.core import chore_runs, exploration_budget, exploration_rounds, explorations, prompts, records
from canopy.core.context import Context
from canopy.core.exploration_brief import Brief
from canopy.core.exploration_result import Report
from canopy.core.vocab import ChoreRunStatus, ExplorationStatus
from canopy.explorations import round as exploration_round
from canopy.explorations import sources, start
from canopy.infra import logs, procs
from canopy.runtime.implementation import Version
from tests.canopy.exploration_helpers import (
    QUESTION,
    a_round,
    accept_sources,
    advised,
    brief,
    candidate,
    evidence,
    opened,
    reads,
    report,
    revised,
    run_round,
    sourced,
)
from tests.canopy.helpers import context, in_tick, present
from tests.canopy.scenario_helpers import Scenario

FILES: Final = {"a.md": "the cache misses nightly", "b.md": "the disk is slow"}


@pytest.fixture
def spawned() -> Iterator[list[list[str]]]:
    """The command of every process canopy would start, started by no one: each round stays running."""
    started: list[list[str]] = []

    def spawn(_runner: procs.SubprocessRunner, argv: Sequence[str], **_how: object) -> int:
        started.append(list(argv))
        return 424242

    with mock.patch.object(procs.SubprocessRunner, "spawn", autospec=True, side_effect=spawn):
        yield started


def allowed(scenario: Scenario, *, rounds: int = 1, chores: int = 1) -> Context:
    """The workspace's context once the operator allows `rounds` rounds at once, within `chores` chore runs."""
    scenario.configures(capacity={"max_explorations": rounds, "max_chores": chores})
    return context(scenario.env)


def start_due(ctx: Context) -> list[start.Started]:
    with in_tick(ctx.conn) as tick_id:
        return start.start_due(ctx, tick_id, logs.for_tick(tick_id))


def explored(
    ctx: Context,
    tmp_path: Path,
    name: str = "docs",
    *,
    max_rounds: int = explorations.DEFAULT_ROUNDS,
    max_cost_usd: float | None = None,
) -> records.Exploration:
    return opened(ctx.conn, QUESTION, sourced(tmp_path, FILES, name), max_rounds=max_rounds, max_cost_usd=max_cost_usd)


def test_nothing_starts_while_the_operator_allows_no_round(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    ctx = context(scenario.env)
    exploration = explored(ctx, tmp_path)
    assert ctx.config.capacity.max_explorations == 0
    assert start_due(ctx) == []
    assert explorations.rounds_of(ctx.conn, exploration.id) == []
    assert spawned == []


def test_a_due_round_is_started_once_and_not_again_before_its_time(
    scenario: Scenario,
    tmp_path: Path,
    spawned: Sequence[list[str]],
) -> None:
    ctx = allowed(scenario)
    exploration = explored(ctx, tmp_path)
    [started] = start_due(ctx)
    assert spawned[-1][-2:] == ["_explore", str(started.round_id)]
    run = present(chore_runs.get_chore_run(ctx.conn, started.run_id))
    assert (run.chore, run.status, run.pid) == ("exploration:1", ChoreRunStatus.RUNNING, 424242)
    # One round per exploration at a time.
    assert start_due(ctx) == []
    exploration_rounds.settle(ctx.conn, started.round_id, revised(the_brief(), reads=reads("a.md")))
    assert start_due(ctx) == []
    now = datetime.now(UTC)
    assert start.due(ctx.conn, now + timedelta(minutes=exploration.every_minutes - 1)) == []
    assert [e.id for e in start.due(ctx.conn, now + timedelta(minutes=exploration.every_minutes + 1))] == [1]
    assert exploration_rounds.next_due(ctx.conn, now) is not None
    # The operator's advice makes one due at once.
    advised(ctx.conn, exploration.id, "Look at the disk.")
    assert len(start_due(ctx)) == 1


def test_a_new_date_and_a_change_outside_the_message_buy_no_round(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    ctx = allowed(scenario)
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, {"a.md": "data", "big": "x" * 400}))
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        run_round(ctx, exploration.id, unchanged(), now=datetime.now(UTC) - timedelta(days=2))
        sourced(tmp_path, {"a.md": "data", "big": "y" * 400})
        assert start_due(ctx) == []
        assert spawned == []
        held = present(explorations.get(ctx.conn, exploration.id))
        assert held.status is ExplorationStatus.STUCK
        assert "same files" in present(held.status_reason)
        assert not sources.copied(ctx.state_dir)
        assert start_due(ctx) == []
        assert present(explorations.get(ctx.conn, exploration.id)) == held
        assert chore_runs.get_chore_run(ctx.conn, 2) is None
        advised(
            ctx.conn,
            held.id,
            "Consider the weekend jobs.",
            question_id=present(explorations.latest_round(ctx.conn, held.id)).id,
        )
        assert len(start_due(ctx)) == 1


def test_a_reworded_brief_is_still_quiet(ctx: Context, tmp_path: Path) -> None:
    exploration = explored(ctx, tmp_path)
    run_round(ctx, exploration.id, revised(brief("First wording."), reads=reads("a.md")))
    run_round(ctx, exploration.id, revised(brief("Same answer.")))
    with pytest.raises(start.NotStarted, match="no new input"):
        start.prepare(ctx, exploration, tick_id=None)
    assert len(explorations.rounds_of(ctx.conn, exploration.id)) == 2


def test_the_capacity_for_rounds_and_for_chore_runs_holds(
    scenario: Scenario,
    tmp_path: Path,
    spawned: Collection[list[str]],
) -> None:
    ctx = allowed(scenario, rounds=1, chores=2)
    explored(ctx, tmp_path, "one")
    explored(ctx, tmp_path, "two")
    assert [s.exploration_id for s in start_due(ctx)] == [1]
    assert start_due(ctx) == []
    ctx = allowed(scenario, rounds=2, chores=1)
    # The round running is a chore run, and fills `max_chores`.
    assert start_due(ctx) == []
    ctx = allowed(scenario, rounds=2, chores=2)
    assert [s.exploration_id for s in start_due(ctx)] == [2]
    assert len(spawned) == 2


def test_a_budget_used_up_leaves_it_spent_and_starts_nothing(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    ctx = allowed(scenario, rounds=2, chores=2)
    by_rounds = explored(ctx, tmp_path, "one", max_rounds=1)
    by_dollars = explored(ctx, tmp_path, "two", max_cost_usd=5.0)
    a_round(ctx.conn, by_rounds.id)
    a_round(ctx.conn, by_dollars.id, cost_usd=5.02)
    with mock.patch.object(exploration_rounds, "_due_at", autospec=True, return_value=None):
        assert start_due(ctx) == []
    assert spawned == []
    stands = [present(explorations.get(ctx.conn, e.id)) for e in (by_rounds, by_dollars)]
    assert [e.status for e in stands] == [ExplorationStatus.SPENT, ExplorationStatus.SPENT]
    assert stands[1].status_reason == "its rounds cost $5.02 of the $5.00 its budget allows"


def test_an_exploration_no_source_of_which_can_be_read_is_stuck(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    ctx = allowed(scenario)
    exploration = opened(ctx.conn, QUESTION, explorations.Source("gone", str(tmp_path / "gone")))
    assert start_due(ctx) == []
    assert spawned == []
    now = present(explorations.get(ctx.conn, exploration.id))
    assert (now.status, now.status_reason) == (ExplorationStatus.STUCK, "no source could be read: gone: it is missing")
    assert chore_runs.get_chore_run(ctx.conn, 1) is None


def test_an_override_missing_the_answered_question_spends_no_round(
    scenario: Scenario,
    tmp_path: Path,
    spawned: Sequence[list[str]],
) -> None:
    overrides = scenario.env.user_file.parent / "prompts"
    overrides.mkdir()
    template = overrides / "exploration.md"
    required = " ".join("{{" + name + "}}" for name in prompts.REQUIRED_EXPLORATION)
    template.write_text(required)
    ctx = allowed(scenario)
    exploration = explored(ctx, tmp_path, max_rounds=3)
    asked = run_round(ctx, exploration.id, report("stuck", question="Which log?"))
    reply = advised(ctx.conn, exploration.id, "The latest.", question_id=asked.id)
    before = exploration_budget.spent(ctx.conn, exploration.id)
    for _ in range(2):
        assert not start_due(ctx)
    assert not spawned
    assert exploration_budget.spent(ctx.conn, exploration.id) == before
    assert chore_runs.get_chore_run(ctx.conn, asked.run_id + 1) is None
    assert [m.id for m in explorations.pending_advice(ctx.conn, exploration.id)] == [reply]
    found = present(explorations.get(ctx.conn, exploration.id))
    assert found.status is ExplorationStatus.STUCK
    assert "{{ROUNDS}}" in present(found.status_reason)
    assert not sources.copied(ctx.state_dir)
    template.write_text(required + " {{ROUNDS}}")
    advised(ctx.conn, exploration.id, "Use the revised template.")
    [due] = start.due(ctx.conn)
    ready = start.prepare(ctx, due, tick_id=None)
    assert ready.round.n == 2
    assert "Which log?" in ready.prompt
    assert "The latest." in ready.prompt


def test_a_round_that_cannot_be_spawned_is_closed_failed(scenario: Scenario, tmp_path: Path) -> None:
    ctx = allowed(scenario)
    exploration = explored(ctx, tmp_path)
    refusing = mock.patch.object(procs.SubprocessRunner, "spawn", autospec=True, side_effect=procs.ProcError("no"))
    with refusing:
        assert start_due(ctx) == []
    [failed] = explorations.rounds_of(ctx.conn, exploration.id)
    assert failed.summary == "could not start the round: no"
    assert present(chore_runs.get_chore_run(ctx.conn, failed.run_id)).status == ChoreRunStatus.CRASHED


def the_brief() -> Brief:
    return brief(candidates=[candidate("cache", supports=[evidence(path="a.md")])], leading="cache")


def test_the_exploration_prompt(ctx: Context, tmp_path: Path, markdown_snapshot: SnapshotAssertion) -> None:
    """A second round's prompt: a brief in force, a file read, a file not yet read, and advice waiting."""
    source = sourced(tmp_path, FILES)
    exploration = explorations.open_(ctx.conn, QUESTION, sources=[source], until="When one fix is costed.")
    accept_sources(ctx.conn)
    run_round(ctx, exploration.id, revised(the_brief(), reads=reads("a.md")))
    advised(ctx.conn, exploration.id, "Look at the disk before anything else.")
    explorations.edit(ctx.conn, exploration.id, question="Which fix would halve build time?", until="Two fixes costed.")
    prepared = start.prepare(ctx, exploration, tick_id=None, now=datetime(2026, 12, 27, tzinfo=UTC))
    assert prepared.prompt_path.read_text(encoding="utf-8") == prepared.prompt + start.NOT_KEPT
    assert prepared.prompt.replace(source.path, "/srv/docs") == markdown_snapshot


def test_a_desk_inside_a_git_checkout_leaves_it_stuck_and_copies_nothing(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    """The runtime would take the checkout as the round's project, so no round starts there, as no joint run does."""
    ctx = allowed(scenario)
    exploration = explored(ctx, tmp_path)
    (ctx.state_dir.parent / ".git").mkdir()
    assert start_due(ctx) == []
    assert spawned == []
    now = present(explorations.get(ctx.conn, exploration.id))
    assert now.status is ExplorationStatus.STUCK
    assert present(now.status_reason).startswith("canopy does not start an exploration's round here: ")
    assert explorations.rounds_of(ctx.conn, exploration.id) == []
    assert not sources.desk_of(ctx.state_dir, exploration.id).exists()


def test_sources_that_cannot_be_copied_leave_it_stuck_and_the_others_still_start(
    scenario: Scenario,
    tmp_path: Path,
    spawned: Collection[list[str]],
) -> None:
    """A failed copy is told in the error's own words, never a file's name, and holds up no other exploration."""
    ctx = allowed(scenario, rounds=3, chores=3)
    full, broken, fine = (explored(ctx, tmp_path, name) for name in ("one", "two", "three"))
    real = sources.snapshot

    def snapshot(proposals: Sequence[records.ExplorationSource], desk: Path, *, version: Version) -> sources.Snapshot:
        if proposals[0].exploration_id == full.id:
            raise OSError(errno.ENOSPC, "No space left on device", "/a/file/named/by/anyone")
        if proposals[0].exploration_id == broken.id:
            raise RuntimeError("unexpected")
        return real(proposals, desk, version=version)

    with mock.patch.object(sources, "snapshot", autospec=True, side_effect=snapshot):
        started = start_due(ctx)
    assert [s.exploration_id for s in started] == [fine.id]
    assert len(spawned) == 1
    now = present(explorations.get(ctx.conn, full.id))
    assert (now.status, now.status_reason) == (
        ExplorationStatus.STUCK,
        "its sources could not be copied: No space left on device",
    )
    assert present(explorations.get(ctx.conn, broken.id)).status is ExplorationStatus.OPEN


def test_no_round_starts_while_the_chores_command_runs_another_agent(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    """A round takes `canopy-chore`'s place in it: an operator's own agent may come with a setup of its own."""
    cmd = context(scenario.env).config.runtime.chore_cmd
    scenario.configures(runtime={"chore_cmd": cmd.replace("canopy-chore", "my-agent")})
    ctx = allowed(scenario)
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, FILES))
    assert start_due(ctx) == []
    assert (spawned, explorations.rounds_of(ctx.conn, exploration.id)) == ([], [])
    found = present(explorations.get(ctx.conn, exploration.id))
    assert (found.status, found.status_reason) == (ExplorationStatus.STUCK, start.OTHER_AGENT)


@pytest.mark.parametrize("inner", ["{cmd}", "sh -c '{cmd}'"])
def test_no_round_starts_while_the_chores_command_names_two_agents(ctx: Context, inner: str) -> None:
    """Only the first would be the round's own: the other, a wrapper's or a shell's, keeps the chores' reach."""
    cmd = ctx.config.runtime.chore_cmd
    wrapped = f"mybox --agent canopy-chore --format json -- {inner.format(cmd=cmd)}"
    runtime = ctx.config.runtime.model_copy(update={"chore_cmd": wrapped})
    with pytest.raises(start.NotStarted) as refused:
        start.command(ctx.config.model_copy(update={"runtime": runtime}))
    assert str(refused.value) == start.TWO_AGENTS


def test_no_round_starts_while_the_chores_command_passes_the_prompt_as_an_argument(
    scenario: Scenario,
    tmp_path: Path,
    spawned: list[list[str]],
) -> None:
    """Every process on the machine reads an argument, and one is too short for the sources' text (D023)."""
    scenario.configures(runtime={"chore_cmd": f"{context(scenario.env).config.runtime.chore_cmd} {{prompt}}"})
    ctx = allowed(scenario)
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, FILES))
    assert start_due(ctx) == []
    assert spawned == []
    found = present(explorations.get(ctx.conn, exploration.id))
    assert (found.status, found.status_reason) == (ExplorationStatus.STUCK, start.PROMPT_ARGUMENT)


def shown_sources(prompt: str) -> list[dict[str, Any]]:
    """The sources a round's prompt lists, from the last block of JSON in it."""
    found: list[dict[str, Any]] = json.loads(prompt.rsplit("```json\n", 1)[1].split("\n```", 1)[0])
    return found


def unchanged() -> Report:
    return report("unchanged")


def given_to(ctx: Context, exploration: records.Exploration, said: Report | None) -> list[str]:
    """The paths the next round of `exploration` is given, once it has ended with what its agent `said`."""
    prepared = start.prepare(ctx, exploration, tick_id=None)
    exploration_round.settle(ctx, prepared.round.id, said)
    return sorted(path for held in prepared.standing.sources.values() for path in held)


def test_a_file_past_the_bound_is_named_and_the_rest_comes_round(ctx: Context, tmp_path: Path) -> None:
    """Every file a round was not given is in its prompt by name, and the next round is given what waited."""
    files = {"a.md": "a" * 60, "b.md": "b" * 60, "whole.md": "w" * 400}
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, files))
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        one = start.prepare(ctx, exploration, tick_id=None)
        exploration_round.settle(ctx, one.round.id, None)
        two = start.prepare(ctx, exploration, tick_id=None)
    [shown] = shown_sources(one.prompt)
    assert {k: shown[k] for k in ("files", "given", "fresh", "waiting", "too_large")} == {
        "files": 3,
        "given": 1,
        "fresh": ["a.md"],
        "waiting": ["b.md"],
        "too_large": ["whole.md"],
    }
    # A read or a piece of evidence of a file it was not given is refused: canopy gave it no text of that file.
    assert {path for held in one.standing.sources.values() for path in held} == {"a.md"}
    [shown] = shown_sources(two.prompt)
    assert (shown["fresh"], shown["waiting"], shown["too_large"]) == (["b.md"], ["a.md"], ["whole.md"])


def test_files_past_what_the_prompt_names_are_counted(ctx: Context, tmp_path: Path) -> None:
    files = {f"{n:03}.md": "x" * 60 for n in range(start.MAX_NOT_GIVEN + 8)}
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, files))
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        [shown] = shown_sources(start.prepare(ctx, exploration, tick_id=None).prompt)
    assert (len(shown["waiting"]), shown["waiting_more"]) == (start.MAX_NOT_GIVEN, 7)


def test_files_too_large_past_what_the_prompt_names_are_counted(ctx: Context, tmp_path: Path) -> None:
    files = {f"{n:03}.md": "x" * 400 for n in range(start.MAX_NOT_GIVEN + 3)} | {"z.md": "z"}
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, files))
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        [shown] = shown_sources(start.prepare(ctx, exploration, tick_id=None).prompt)
    assert (len(shown["too_large"]), shown["too_large_more"]) == (start.MAX_NOT_GIVEN, 3)


def test_a_file_that_changes_every_day_holds_back_no_other(ctx: Context, tmp_path: Path) -> None:
    """Nor does a new one every day: what never changed has waited longer."""
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, {"daily.log": "x" * 60, "z-design.md": "y" * 60}))
    given: list[set[str]] = []
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        for day in range(3):
            (tmp_path / "docs" / "daily.log").write_text(f"{day}" * 60)
            (tmp_path / "docs" / f"daily-{day}.log").write_text(f"{day}" * 60)
            given.append(set(given_to(ctx, exploration, unchanged())))
    assert set().union(*given) >= {"daily.log", "daily-0.log", "z-design.md"}


def test_what_only_a_failed_round_was_given_comes_back_before_what_a_round_used(ctx: Context, tmp_path: Path) -> None:
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, {f"{c}.md": c * 60 for c in "ab"}))
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        given = [given_to(ctx, exploration, said) for said in (unchanged(), None, None)]
    assert given == [["a.md"], ["b.md"], ["b.md"]]


def test_the_file_the_advice_names_is_in_the_round_that_answers_it(ctx: Context, tmp_path: Path) -> None:
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, {f"{c}.md": c * 60 for c in "abc"}))
    advised(ctx.conn, exploration.id, "Read c.md first.")
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 120):
        assert given_to(ctx, exploration, None) == ["c.md"]


def test_an_exploration_whose_every_file_is_past_the_bound_is_stuck(ctx: Context, tmp_path: Path) -> None:
    exploration = opened(ctx.conn, QUESTION, sourced(tmp_path, FILES))
    with mock.patch.object(sources, "MAX_TEXT_BYTES", 10), pytest.raises(start.NotStarted):
        start.prepare(ctx, exploration, tick_id=None)
    found = present(explorations.get(ctx.conn, exploration.id))
    assert (found.status, found.status_reason) == (
        ExplorationStatus.STUCK,
        "no file canopy could read of its sources fits the 256 KiB of text a round is given",
    )
    assert explorations.rounds_of(ctx.conn, exploration.id) == []
    assert not (sources.desk_of(ctx.state_dir, exploration.id) / sources.SOURCES_DIR).exists()
