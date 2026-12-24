"""Tests for how the derivation agreed with the overseer over a window, per row (`canopy agreement`, §30, §37)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.cli import agreement as agreement_cli
from canopy.cli.main import main
from canopy.core import db
from canopy.core.vocab import Decider, Phase, RunKind, TickStatus
from canopy.loop import agreement, phases, rulings
from tests.canopy.helpers import in_tick, in_zone

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence

    import pytest
    from syrupy.assertion import SnapshotAssertion

    from tests.conftest import CanopyEnv

#: Who decided what about each ticket in one tick: the action, its rationale, and who recorded it.
type Decided = Mapping[str, Sequence[tuple[str, str, Decider]]]

#: Where the rulings' sections are.
MEASUREMENTS: Final = Path(__file__).parents[3] / "docs" / "MEASUREMENTS.md"


def ticked(
    env: CanopyEnv,
    conn: sqlite3.Connection,
    derived: Sequence[phases.Derived],
    decided: Decided,
    *,
    left: Mapping[str, Phase] | None = None,
    status: TickStatus = TickStatus.OK,
    dry_run: bool = False,
    ran: bool = True,
    refused: Mapping[str, Sequence[tuple[str, RunKind | None]]] | None = None,
) -> int:
    """A tick that derived `derived`, recorded `decided`, and closed `status` with each ticket at its phase in `left`.

    `refused` is the guards' refusals of what the overseer asked for each ticket: the guard, and the run's kind.

    Returns:
        The tick's id.
    """
    with in_tick(conn, dry_run=dry_run) as tick_id:
        phases.record(conn, tick_id, derived)
        db.set_tick_overseer(conn, tick_id, runs=int(ran))
        for key, decisions in decided.items():
            for action, rationale, by in decisions:
                db.record_decision(conn, tick_id, key, action, rationale, decider=by)
        for key, refusals in (refused or {}).items():
            for guard, kind in refusals:
                db.record_decision(conn, tick_id, key, f"refused:{guard}", f"{guard} it", kind=kind)
        for key, phase in (left or {}).items():
            db.set_ticket(conn, key, str(env.root), phase=phase)
        phases.record_overseer(conn, tick_id)
        db.finish_tick(conn, tick_id, status, "test")
    return tick_id


def ran_source(conn: sqlite3.Connection, tick_id: int | None, source: str, seconds: int, status: str = "ok") -> None:
    """A run of `source`, in tick `tick_id` or a poll, that took `seconds` and ended `status`, just now."""
    start = datetime.now(UTC) - timedelta(seconds=seconds)
    missed = None if status == "ok" else "it read nothing"
    conn.execute(
        "INSERT INTO connector_runs (tick_id, source, kind, started_at, ended_at, status, request, recorded, refused, "
        "stderr, missed) VALUES (?, ?, 'tracker', ?, ?, ?, '{}', '{}', '{}', '', ?)",
        (tick_id, source, db.format_time(start), db.format_time(start + timedelta(seconds=seconds)), status, missed),
    )
    conn.commit()


def journal(env: CanopyEnv, conn: sqlite3.Connection) -> tuple[int, int, int]:
    """A window's ticks: PROJ-1's `ready` dispatched twice and waited once, PROJ-2's `ci_red` waited on twice.

    PROJ-3 is closed and marked done, and PROJ-4 is stale. Then three ticks the report reads nothing of: a dry run, one
    whose overseer failed, and one that ran no overseer, each of which would disagree.

    Returns:
        The three ticks read, oldest first.
    """
    ready = phases.Derived("PROJ-1", None, (Phase.READY,), candidate=True, closed=False)
    red = phases.Derived("PROJ-2", None, (), candidate=True, closed=False)
    red_unit = phases.Derived("PROJ-2", "repo", (Phase.CI_RED,))
    closed = phases.Derived("PROJ-3", None, candidate=False, closed=True)
    stale = phases.Derived("PROJ-4", None, stale="PROJ-4 never observed")
    db.set_unit(conn, "PROJ-2", str(env.root), "repo", phase=Phase.CI_RED)
    overseer = Decider.OVERSEER
    first = ticked(
        env,
        conn,
        [ready, red, red_unit, closed, stale],
        {
            "PROJ-1": [("dispatch:implement", "ready", overseer)],
            "PROJ-2": [("wait", "the build is down", overseer)],
            "PROJ-3": [("done", "closed", overseer)],
            "PROJ-4": [("wait", "stale", overseer)],
        },
        left={"PROJ-1": Phase.RUNNING},
    )
    second = ticked(
        env,
        conn,
        [ready, red, red_unit],
        {"PROJ-1": [("dispatch:implement", "ready", overseer)], "PROJ-2": [("wait", "still down", overseer)]},
        left={"PROJ-1": Phase.RUNNING},
    )
    third = ticked(
        env,
        conn,
        [ready],
        {"PROJ-1": [("wait", "no capacity", overseer), ("attention:repo_missing", "gone", Decider.HARNESS)]},
        left={"PROJ-1": Phase.READY},
    )
    wrong = {"PROJ-1": [("wait", "ignored", overseer)]}
    ticked(env, conn, [ready], wrong, left={"PROJ-1": Phase.READY}, dry_run=True)
    ticked(env, conn, [ready], wrong, left={"PROJ-1": Phase.READY}, status=TickStatus.OVERSEER_FAILED)
    ticked(env, conn, [ready], {}, left={"PROJ-1": Phase.READY}, ran=False)
    return first, second, third


def test_each_row_counts_its_decisions_and_its_distinct_tickets(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """Only live ticks that closed ok and ran their overseer are read; a stale ticket is counted apart, not in a row."""
    journal(canopy_env, conn)
    found = agreement.agreement(conn, datetime.now(UTC), 1)
    assert (found.ticks, found.decisions, found.stale, found.stale_tickets) == (3, 7, 1, 1)
    assert [(r.row, r.decisions, r.agrees, r.disagrees, r.situations, r.disagreeing) for r in found.rows] == [
        ("ready", 3, 2, 1, 1, 1),
        ("ci_red", 2, 2, 0, 1, 0),
        ("closed", 1, 1, 0, 1, 0),
    ]


def test_a_disagreement_is_listed_once_per_ticket_and_reason_with_the_overseers_rationale(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """The harness's own rationale is not the overseer's, so it is left out."""
    _, _, third = journal(canopy_env, conn)
    [found] = agreement.agreement(conn, datetime.now(UTC), 1).disagreements
    assert (found.ticket_key, found.rows, found.ticks, found.first_tick, found.last_tick) == (
        "PROJ-1",
        ("ready",),
        1,
        third,
        third,
    )
    assert found.why.startswith("decided wait, allowed ")
    assert (found.decided, found.allowed) == (("wait",), tuple(sorted(phases.ALLOWS[Phase.READY])))
    assert found.rationale == "no capacity"


def test_a_row_is_counted_again_over_the_tickets_it_alone_held_for(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """A ticket under two rows counts against each, and under neither alone; one phase-only is counted apart."""
    db.set_unit(conn, "PROJ-1", str(canopy_env.root), "repo", phase=Phase.CI_RUNNING)
    db.set_unit(conn, "PROJ-2", str(canopy_env.root), "repo", phase=Phase.CI_RUNNING)
    both = [
        phases.Derived("PROJ-1", None, (), candidate=True, closed=False),
        phases.Derived("PROJ-1", "repo", (Phase.CI_RED, Phase.CHANGES_REQUESTED)),
    ]
    red = [
        phases.Derived("PROJ-2", None, (), candidate=True, closed=False),
        phases.Derived("PROJ-2", "repo", (Phase.CI_RED,)),
    ]
    # Each unit is left at `ci_running`, which no row held: PROJ-1's `done` is allowed by neither row, PROJ-2's `wait`
    # by `ci_red`, so only its phase is wrong.
    decided = {"PROJ-1": [("done", "shelved", Decider.OVERSEER)], "PROJ-2": [("wait", "rerun", Decider.OVERSEER)]}
    ticked(canopy_env, conn, [*both, *red], decided)
    found = agreement.agreement(conn, datetime.now(UTC), 1)

    def counts(rows: Sequence[agreement.RowCounts]) -> list[tuple[str, int, int, int, int, int]]:
        return [(r.row, r.decisions, r.disagrees, r.phase_only, r.disagreeing, r.disagreeing_phase_only) for r in rows]

    assert counts(found.rows) == [("ci_red", 2, 2, 1, 2, 1), ("changes_requested", 1, 1, 0, 1, 0)]
    assert counts(found.alone) == [("ci_red", 1, 1, 1, 1, 1)]
    as_json = found.as_json()
    assert as_json["alone"] == [vars(r) for r in found.alone]
    assert as_json["alone"] != as_json["rows"]
    assert sorted((d.ticket_key, d.mismatch) for d in found.disagreements) == [("PROJ-1", "both"), ("PROJ-2", "phase")]


def test_the_same_disagreement_across_ticks_is_one_entry_with_its_span(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """A PR decided again each tick is one situation, with the ticks it held across and the latest rationale."""
    ready = phases.Derived("PROJ-1", None, (Phase.READY,), candidate=True, closed=False)
    ticks = [
        ticked(canopy_env, conn, [ready], {"PROJ-1": [("wait", said, Decider.OVERSEER)]}, left={"PROJ-1": Phase.READY})
        for said in ("busy", "busier")
    ]
    [found] = agreement.agreement(conn, datetime.now(UTC), 1).disagreements
    assert (found.ticks, found.first_tick, found.last_tick, found.rationale) == (2, *ticks, "busier")


def test_a_rows_disagreements_are_grouped_by_what_they_share(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """One pattern per decision the row did not allow and phase left, with its count, tickets, and a few rationales.

    Those about the decision come first, the most frequent first; a phase's pattern leaves out the decision, which the
    row allowed. The examples are each a different ticket's latest, newest first, those with a rationale before.
    """
    waiting = ("PROJ-1", "PROJ-2", "PROJ-3", "PROJ-4", "PROJ-7", "PROJ-8")
    keys = (*waiting, "PROJ-5", "PROJ-6")
    derived = [phases.Derived(key, None, (Phase.READY,), candidate=True, closed=False) for key in keys]
    overseer = Decider.OVERSEER
    said = {"PROJ-1": "busy", "PROJ-2": "", "PROJ-3": "full", "PROJ-4": "later", "PROJ-7": "x7", "PROJ-8": "x8"}
    first = ticked(
        canopy_env,
        conn,
        derived[: len(waiting)],
        {key: [("wait", said[key], overseer)] for key in waiting},
        left=dict.fromkeys(waiting, Phase.READY),
    )
    # PROJ-5's dispatch is one `ready` allows, but it is left `blocked`, which no row held: the phase alone is wrong.
    second = ticked(
        canopy_env,
        conn,
        [derived[0], *derived[-2:]],
        {
            "PROJ-1": [("wait", "busier", overseer)],
            "PROJ-5": [("dispatch:implement", "go", overseer)],
            "PROJ-6": [("done", "shipped", overseer)],
        },
        left={"PROJ-1": Phase.READY, "PROJ-5": Phase.BLOCKED, "PROJ-6": Phase.READY},
    )
    found = agreement.agreement(conn, datetime.now(UTC), 1)
    assert [(p.row, p.mismatch, p.decided, p.left, p.decisions, p.tickets) for p in found.patterns] == [
        ("ready", "action", ("wait",), (), 7, tuple(sorted(waiting))),
        ("ready", "action", ("done",), (), 1, ("PROJ-6",)),
        ("ready", "phase", (), ("blocked",), 1, ("PROJ-5",)),
    ]
    assert [(e.ticket_key, e.tick, e.rationale) for e in found.patterns[0].examples] == [
        ("PROJ-1", second, "busier"),
        ("PROJ-3", first, "full"),
        ("PROJ-4", first, "later"),
    ]
    [ready] = found.rows
    assert ready.disagrees == sum(p.decisions for p in found.patterns)
    assert (ready.phase_only, ready.to_rule) == (1, 8)
    patterns = agreement_cli.render(found)
    start = patterns.index(next(line for line in patterns if line.startswith("Disagreements to rule on")))
    waited = "PROJ-1, PROJ-2, PROJ-3, PROJ-4, PROJ-7 and 1 more"
    assert patterns[start + 1 : start + 9] == [
        f"  ready  [action]  decided wait: 7 decisions, 6 situations ({waited})",
        f"      PROJ-1, tick {second}: busier",
        f"      PROJ-3, tick {first}: full",
        f"      PROJ-4, tick {first}: later",
        "  ready  [action]  decided done: 1 decision, 1 situation (PROJ-6)",
        f"      PROJ-6, tick {second}: shipped",
        "About the phase alone, never counted against a row: 1 pattern, 1 decision; --json lists them.",
        "",
    ]
    as_json = found.as_json()["patterns"]
    assert isinstance(as_json, list)
    assert as_json[2] == {
        "row": "ready",
        "mismatch": "phase",
        "decided": [],
        "left": ["blocked"],
        "refused": [],
        "ruling": None,
        "decisions": 1,
        "tickets": ["PROJ-5"],
        "examples": [{"ticket_key": "PROJ-5", "tick": second, "rationale": "go"}],
    }


def test_a_pattern_ruled_on_is_not_asked_about_again(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """Only the refusal ruled on: a ticket left out, or one refused something else too, is still asked about.

    The pattern ruled on is one line, with the day of the ruling and no rationale. A refusal beside a decision the row
    does not allow is no part of its pattern.
    """
    held = Phase.GREEN_UNREVIEWED
    keys = ("PROJ-1", "PROJ-2", "PROJ-3", "PROJ-4")
    derived = [phases.Derived(key, None, (held,), candidate=True, closed=False) for key in keys]
    left = dict.fromkeys(keys, held)
    reviewed = ("reviewed", None)
    refused = {"PROJ-1": [reviewed], "PROJ-3": [reviewed, ("stale", RunKind.RESUME)], "PROJ-4": [reviewed]}
    done = {"PROJ-4": [("done", "shipped", Decider.OVERSEER)]}
    ticked(canopy_env, conn, derived, done, left=left, refused=refused)
    ticked(canopy_env, conn, derived[:1], {}, left=left, refused={"PROJ-1": [reviewed]})
    found = agreement.agreement(conn, datetime.now(UTC), 1)
    [ruled] = rulings.RULINGS
    assert [(p.tickets, p.decided, p.refused, p.ruling, p.decisions) for p in found.patterns] == [
        (("PROJ-1",), (), ("reviewed",), ruled, 2),
        (("PROJ-2",), (), (), None, 1),
        (("PROJ-3",), (), ("resume:stale", "reviewed"), None, 1),
        (("PROJ-4",), ("done",), (), None, 1),
    ]
    [row] = found.alone
    assert (row.disagrees, row.phase_only, row.to_rule) == (5, 0, 3)
    lines = agreement_cli.render(found)
    start = next(i for i, line in enumerate(lines) if line.startswith("Disagreements to rule on"))
    end = lines.index("", start)
    assert [line for line in lines[start + 1 : end] if not line.startswith("      ")] == [
        f"  {held}  [action]  decided nothing: 1 decision, 1 situation (PROJ-2)",
        f"  {held}  [action]  decided nothing, refused resume:stale, reviewed: 1 decision, 1 situation (PROJ-3)",
        f"  {held}  [action]  decided done: 1 decision, 1 situation (PROJ-4)",
        "Already ruled the overseer's mistake, so not counted against the row:",
        f"  {held}  [action]  decided nothing, refused reviewed: 2 decisions, 1 situation, ruled 2026-12-16",
    ]
    as_json = found.as_json()["patterns"]
    assert isinstance(as_json, list)
    assert as_json[0]["ruling"] == {"ruled": ruled.ruled, "section": ruled.section}


def test_a_ruling_is_no_wider_than_its_pattern() -> None:
    """The same refusal on another row, with a decision, beside another, or with a phase left is not ruled on."""
    [ruled] = rulings.RULINGS
    row, refused = ruled.row, ruled.refused
    assert rulings.ruling(row, decided=(), refused=refused, left=()) is ruled
    assert rulings.ruling(Phase.CI_RED, decided=(), refused=refused, left=()) is None
    assert rulings.ruling(row, decided=("wait",), refused=refused, left=()) is None
    assert rulings.ruling(row, decided=(), refused=("resume:stale", *refused), left=()) is None
    assert rulings.ruling(row, decided=(), refused=refused, left=("approved",)) is None


def test_every_ruling_cites_a_section_of_the_measurements() -> None:
    """A ruling is kept on record beside its measurement, so its section is one the file has."""
    titles = {line.removeprefix("## ") for line in MEASUREMENTS.read_text(encoding="utf-8").splitlines()}
    assert {r.section for r in rulings.RULINGS} <= titles


def test_a_ticket_under_two_rows_shares_a_pattern_in_each(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A disagreement counts against each row that held, so it is in a pattern of each; no decision is `nothing`."""
    db.set_unit(conn, "PROJ-1", str(canopy_env.root), "repo", phase=Phase.CI_RUNNING)
    derived = [
        phases.Derived("PROJ-1", None, (), candidate=True, closed=False),
        phases.Derived("PROJ-1", "repo", (Phase.CI_RED, Phase.CHANGES_REQUESTED)),
    ]
    ticked(canopy_env, conn, derived, {})
    found = agreement.agreement(conn, datetime.now(UTC), 1)
    assert [(p.row, p.mismatch, p.decided, p.left, p.tickets) for p in found.patterns] == [
        ("ci_red", "both", (), ("ci_running",), ("PROJ-1",)),
        ("changes_requested", "both", (), ("ci_running",), ("PROJ-1",)),
    ]
    assert "  ci_red  [both]  decided nothing, left ci_running: 1 decision, 1 situation (PROJ-1)" in (
        agreement_cli.render(found)
    )


def test_each_source_counts_its_runs_and_seconds(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A poll's run is counted apart from a tick's, and the seconds per tick are over the ticks that ran the source."""
    first, second, _ = journal(canopy_env, conn)
    ran_source(conn, first, "jira", 4)
    ran_source(conn, first, "jira", 2)
    ran_source(conn, second, "jira", 3, status="failed")
    ran_source(conn, None, "jira", 1)
    [jira] = agreement.agreement(conn, datetime.now(UTC), 1).sources
    assert (jira.source, jira.kind, jira.tick_runs, jira.poll_runs, jira.failed) == ("jira", "tracker", 3, 1, 1)
    assert (jira.median_seconds, jira.seconds_per_tick) == (2.5, 4.5)


def test_a_window_of_only_stale_tickets_prints_no_row(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """A tick whose every ticket was stale fills no row: the table is its header, and the stale count says why."""
    stale = phases.Derived("PROJ-4", None, stale="PROJ-4 never observed")
    ticked(canopy_env, conn, [stale], {"PROJ-4": [("wait", "stale", Decider.OVERSEER)]})
    found = agreement.agreement(conn, datetime.now(UTC), 1)
    assert (list(found.rows), found.stale) == ([], 1)
    assert agreement_cli.render(found)[2:4] == [
        "row  decisions  agree  disagree  phase only  to rule  situations  disagreeing  phase only",
        "Stale, counted apart: 1 decision on 1 ticket.",
    ]


def test_an_empty_window_says_so(canopy_env: CanopyEnv, conn: sqlite3.Connection) -> None:
    """With nothing compared, the report says so rather than printing empty tables."""
    del canopy_env
    with in_zone("UTC"):
        lines = agreement_cli.render(agreement.agreement(conn, datetime(2026, 10, 8, 12, tzinfo=UTC), 1))
    assert lines == [
        "The derivation against the overseer over 1 day, since 2026-10-08 UTC: 0 ticks compared, 0 ticket decisions.",
        "",
        "No live tick of the window that ran its overseer derived a ticket.",
        "",
        "No disagreement.",
        "",
        "No connector ran in the window.",
    ]


def test_the_agreement_is_printed_as_tables(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    snapshot: SnapshotAssertion,
) -> None:
    """The rows, each disagreement with the overseer's rationale under it, then the sources."""
    first, _, _ = journal(canopy_env, conn)
    ran_source(conn, first, "jira", 4)
    found = agreement.agreement(conn, datetime.now(UTC), 1)
    lines = agreement_cli.render(found)
    # The window's day and the ticks' ids differ from run to run; the rest is the snapshot.
    assert lines[0].startswith("The derivation against the overseer over 1 day, since ")
    assert (
        "\n".join(line.replace(f"tick {found.disagreements[0].last_tick}", "tick N") for line in lines[1:]) == snapshot
    )


def test_canopy_agreement_prints_the_last_days(canopy_env: CanopyEnv, capsys: pytest.CaptureFixture[str]) -> None:
    """`--json` prints it as data, and `--days` must be at least one."""
    journal(canopy_env, canopy_env.journal())
    assert main(["agreement", "--days", "1"]) == 0
    assert "ready" in capsys.readouterr().out
    assert main(["agreement", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert (found["days"], found["ticks"], found["stale"]) == (7, 3, 1)
    assert found["rows"][0] == {
        "row": "ready",
        "decisions": 3,
        "agrees": 2,
        "disagrees": 1,
        "phase_only": 0,
        "to_rule": 1,
        "situations": 1,
        "disagreeing": 1,
        "disagreeing_phase_only": 0,
    }
    assert found["alone"] == found["rows"]
    assert found["disagreements"][0]["mismatch"] == "action"
    assert found["disagreements"][0]["rows"] == ["ready"]
    assert found["disagreements"][0]["decided"] == ["wait"]
    assert found["disagreements"][0]["allowed"] == sorted(phases.ALLOWS[Phase.READY])
    [pattern] = found["patterns"]
    assert (pattern["row"], pattern["decided"], pattern["left"], pattern["tickets"]) == (
        "ready",
        ["wait"],
        [],
        ["PROJ-1"],
    )
    assert main(["agreement", "--days", "0"]) == 2
