"""The attention list rendered to `attention.md`, and its diff piped to `notify.cmd` (DESIGN §6, §14)."""

import json
import os
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import starmap
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import cards, db, overseer_runs, records, review_runs
from canopy.core.config import ConfigError, load
from canopy.core.vocab import Decider, ReviewRunStatus
from canopy.infra import logs
from canopy.loop import attention
from canopy.runs import follow_ups
from tests.canopy.helpers import KEY, Called, context, in_tick, messages, operator, plan_run, raises, seen, waits
from tests.canopy.scenario_helpers import Scenario
from tests.conftest import CanopyEnv

NOW: Final = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)


def item(key: str, reason: str, detail: str, age: timedelta) -> attention.Item:
    return attention.Item(key, reason, detail, db.format_time(NOW - age))


def test_render_groups_by_ticket() -> None:
    """Each ticket's items together, the ticket with the worst first, and a chore's findings last (#2769)."""
    items = [
        item("PROJ-1", "needs_author", "https://example.test/pr/2\nsecond line", timedelta(days=1, hours=3)),
        replace(item("PROJ-4", "ready_to_merge", "is approved", timedelta(hours=2)), repo="api"),
        item("PROJ-4", "crashed", "run 5 ended crashed", timedelta(seconds=40)),
        replace(item("chore:deps", "CVE-1", "an advisory", timedelta(days=3)), finding=True),
        item("chore:deps", "chore_failed", "timed out", timedelta(minutes=5)),
        attention.Item(None, "connector_failed", "jira", db.format_time(NOW)),
    ]
    assert attention.render(items, NOW) == (
        "# canopy attention\n"
        "\n"
        "6 items, updated 2026-09-24 12:00 UTC. An item leaves this list when its cause is gone.\n"
        "\n"
        "## chore:deps\n"
        "\n"
        "- chore_failed, 5m: timed out\n"
        "\n"
        "## PROJ-4\n"
        "\n"
        "- crashed, 40s: run 5 ended crashed\n"
        "- ready_to_merge (api), 2h: is approved\n"
        "\n"
        "## PROJ-1\n"
        "\n"
        "- needs_author, 1d: https://example.test/pr/2 second line\n"
        "\n"
        "## workspace\n"
        "\n"
        "- connector_failed, 0s: jira\n"
        "\n"
        "## chore:deps findings\n"
        "\n"
        "- an advisory, 3d (CVE-1)\n"
    )


def test_render_empty() -> None:
    assert attention.render([], NOW) == "# canopy attention\n\nNothing needs you. Updated 2026-09-24 12:00 UTC.\n"


def test_a_tickets_items_come_with_the_one_that_holds_the_others_up_first() -> None:
    """The approved PR of #2769, whose failed check waited on the operator, buried under what waited behind it."""
    stuck = [
        item("PROJ-1", "ready_to_merge", "", timedelta(days=9)),
        item("PROJ-1", "work_remains", "", timedelta(days=3)),
        item("PROJ-1", "drafts_waiting", "", timedelta(days=5)),
        item("PROJ-1", "flaky_rerun", "", timedelta(days=2)),
    ]
    parked = [item(f"PROJ-{n}", "needs_reviewer", "", timedelta(days=20 + n)) for n in range(2, 5)]
    first, *rest = attention.grouped([*parked, *stuck])
    assert first.about == "PROJ-1"
    assert [i.reason for i in first.items] == ["flaky_rerun", "drafts_waiting", "work_remains", "ready_to_merge"]
    assert [g.about for g in rest] == ["PROJ-4", "PROJ-3", "PROJ-2"]


def test_a_high_impact_ticket_comes_first_among_those_as_severe() -> None:
    high = replace(item("PROJ-3", "needs_reviewer", "", timedelta(hours=1)), high=True)
    older = item("PROJ-2", "needs_reviewer", "", timedelta(days=2))
    broken = item("PROJ-1", "crashed", "", timedelta(minutes=1))
    assert [g.about for g in attention.grouped([high, older, broken])] == ["PROJ-1", "PROJ-3", "PROJ-2"]


def recorded(*items: tuple[str, str]) -> list[Called]:
    """The overseer records each (key, reason) as needing attention, its detail `<key> detail`."""
    return list(starmap(raises, items))


def test_every_tick_rewrites_attention_md(scenario: Scenario, canopy_env: CanopyEnv) -> None:
    path = canopy_env.state_dir / "attention.md"
    scenario.tick(*recorded(("PROJ-3", "needs_author")), dry_run=True)
    text = path.read_text()
    assert "## PROJ-3\n\n- needs_author, " in text
    assert text.endswith(": PROJ-3 detail\n")
    assert path.stat().st_mode & 0o777 == 0o600

    scenario.tick(*waits("PROJ-3"), dry_run=True)
    assert "Nothing needs you." in path.read_text()


def test_notify_gets_new_and_resolved_items_once(scenario: Scenario, canopy_env: CanopyEnv, notified: Path) -> None:
    listing = f"Full list: {canopy_env.state_dir / 'attention.md'}\n"
    # PROJ-3's is an item the overseer records every tick its cause holds; PROJ-4's one it keeps (DESIGN §37).
    both = recorded(("PROJ-3", "needs_human"), ("PROJ-4", "multi_repo"))
    scenario.tick(*both)
    assert messages(notified) == [
        "canopy attention: 2 new, 0 resolved\n"
        "+ PROJ-3 needs_human: PROJ-3 detail\n"
        "+ PROJ-4 multi_repo: PROJ-4 detail\n" + listing,
    ]

    # Still open, even with a reworded detail: nothing new to say.
    scenario.tick(raises("PROJ-3", "needs_human", "reworded"), *waits("PROJ-4"))
    assert len(messages(notified)) == 1

    scenario.tick(*waits("PROJ-3", "PROJ-4"))
    assert messages(notified)[1] == "canopy attention: 0 new, 1 resolved\n- PROJ-3 needs_human\n" + listing

    # An item that comes back after going away is new again.
    scenario.tick(*recorded(("PROJ-3", "needs_human")), *waits("PROJ-4"))
    assert messages(notified)[2].startswith("canopy attention: 1 new, 0 resolved\n+ PROJ-3 needs_human")
    rows = scenario.conn.execute("SELECT ticket_key FROM notifications")
    assert sorted(str(r[0]) for r in rows) == ["PROJ-3", "PROJ-4"]


def reviewed(conn: sqlite3.Connection, logs: Path, key: str, impact: str, sha: str) -> None:
    """A `done` review of `key`'s PR at `sha`, the reviewer, or the harness, judging its impact `impact`."""
    with in_tick(conn, ends_ok=True) as tick_id:
        run_id = review_runs.insert_review_run(
            conn,
            tick_id=tick_id,
            pr_url=f"https://example.test/acme/repo/pull/{key}",
            sha=sha,
            ticket=key,
            repo=None,
            purpose="own",
            logs_dir=logs,
        )
        assert db.claim_run(conn, "review_runs", run_id, os.getpid())
        report = {"status": "done", "verdict": "clean", "impact": impact}
        assert db.finish_run(conn, "review_runs", run_id, ReviewRunStatus.DONE, json.dumps(report))


def test_an_item_whose_pr_has_a_high_impact_review_reaches_the_operator_first(
    scenario: Scenario,
    canopy_env: CanopyEnv,
    notified: Path,
    tmp_path: Path,
) -> None:
    """The latest commit reviewed decides: PROJ-5's `high` was of a commit a later review read again (DESIGN §21)."""
    reviewed(scenario.conn, tmp_path, "PROJ-3", "normal", "a" * 40)
    reviewed(scenario.conn, tmp_path, "PROJ-4", "high", "b" * 40)
    reviewed(scenario.conn, tmp_path, "PROJ-5", "high", "c" * 40)
    reviewed(scenario.conn, tmp_path, "PROJ-5", "normal", "d" * 40)
    scenario.tick(*recorded(("PROJ-3", "needs_author"), ("PROJ-4", "multi_repo"), ("PROJ-5", "needs_author")))
    [message] = messages(notified)
    assert message.splitlines()[1:4] == [
        "+ PROJ-4 multi_repo: PROJ-4 detail",
        "+ PROJ-3 needs_author: PROJ-3 detail",
        "+ PROJ-5 needs_author: PROJ-5 detail",
    ]
    assert [i.ticket_key for i in attention.listed(context(canopy_env))] == ["PROJ-4", "PROJ-3", "PROJ-5"]


def test_a_running_runs_question_is_the_web_uis_alone(
    scenario: Scenario,
    canopy_env: CanopyEnv,
    notified: Path,
    tmp_path: Path,
) -> None:
    """The operator answers it by letter: neither the overseer, `attention.md`, nor a sink hears of it (DESIGN §41)."""
    scenario.tick(*recorded(("PROJ-3", "needs_author")))
    run_id = plan_run(scenario.conn, tmp_path)
    question = {"ask": "Keep the old endpoint?", "options": ["keep it", "remove it"], "recommend": "A"}
    card = cards.Card.model_validate({"summary": "Fixing it.", "now": "testing", "question": question})
    cards.record_call(scenario.conn, "runs", run_id, card)
    ctx = context(canopy_env)
    assert [(i.ticket_key, i.reason) for i in attention.shown(ctx)] == [
        ("PROJ-3", "needs_author"),
        (f"run:{run_id}", "run_question"),
    ]
    assert [i.reason for i in attention.listed(ctx)] == ["needs_author"]
    assert [i["reason"] for i in attention.for_overseer(ctx.conn)] == ["needs_author"]
    attention.publish(ctx, logs.for_tick(None))
    assert len(messages(notified)) == 1
    assert f"run:{run_id}" not in (canopy_env.state_dir / "attention.md").read_text()


def test_failed_notify_is_retried_next_tick(scenario: Scenario, canopy_env: CanopyEnv, notified: Path) -> None:
    needs_author = recorded(("PROJ-3", "needs_author"))
    with mock.patch.dict(os.environ, {"NOTIFY_EXIT": "1"}):
        scenario.tick(*needs_author)  # a failed notification does not fail the tick
    assert scenario.conn.execute("SELECT count(*) FROM notifications").fetchone()[0] == 0
    assert "notify command failed" in (canopy_env.state_dir / "canopy.log").read_text()

    scenario.tick(*needs_author)
    assert [m.splitlines()[1] for m in messages(notified)] == ["+ PROJ-3 needs_author: PROJ-3 detail"] * 2
    assert scenario.conn.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1


def test_a_failed_tick_leaves_the_list_and_notifies_nothing_new(
    scenario: Scenario,
    canopy_env: CanopyEnv,
    notified: Path,
) -> None:
    scenario.tick(*recorded(("PROJ-3", "needs_author")))
    scenario.tick(result="gave up", code=1)
    assert "- needs_author, " in (canopy_env.state_dir / "attention.md").read_text()
    assert len(messages(notified)) == 1


def ok_tick(conn: sqlite3.Connection, *decided: tuple[str | None, str], by: Decider = Decider.OVERSEER) -> int:
    """An `ok` tick that records each `(key, action)` in `decided`, by `by`, an attention item as `attention:<reason>`.

    Returns:
        Its id.
    """
    with in_tick(conn, ends_ok=True) as tick_id:
        for key, action in decided:
            db.record_decision(conn, tick_id, key, action, f"{key} detail", decider=by)
    return tick_id


def open_items(conn: sqlite3.Connection) -> list[tuple[str | None, str]]:
    return [(i.ticket_key, i.reason) for i in attention.current(conn)]


def test_an_overseer_item_stands_through_a_tick_not_given_its_ticket_and_goes_when_one_leaves_it_out(
    conn: sqlite3.Connection,
) -> None:
    ok_tick(conn, (KEY, "attention:needs_author"))
    since = attention.current(conn)[0].since
    # The harness decided it, so the overseer was not shown it: its refusal `decided` does not give it the ticket.
    ok_tick(conn, (KEY, "wait"), by=Decider.HARNESS)
    ok_tick(conn, (KEY, "refused:decided"), ("PROJ-2", "wait"))
    [item] = attention.current(conn)
    assert (item.ticket_key, item.reason, item.since) == (KEY, "needs_author", since)
    assert attention.for_overseer(conn, decided={KEY}) == []
    ok_tick(conn, (KEY, "wait"))
    assert open_items(conn) == []


def test_an_overseer_item_recorded_again_keeps_its_age_and_takes_its_new_detail(conn: sqlite3.Connection) -> None:
    ok_tick(conn, (KEY, "attention:needs_author"))
    since = attention.current(conn)[0].since
    ok_tick(conn, ("PROJ-2", "wait"))
    with in_tick(conn, ends_ok=True) as tick_id:
        db.record_decision(conn, tick_id, KEY, "attention:needs_author", "reworded")
    [item] = attention.current(conn)
    assert (item.detail, item.since) == ("reworded", since)


@pytest.mark.parametrize("how", ["done", "stopped"])
def test_an_overseer_item_goes_once_its_ticket_is_done_or_stopped(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
    how: str,
) -> None:
    seen(conn, canopy_env, KEY, "PROJ-2")
    ok_tick(conn, (KEY, "attention:needs_author"), ("PROJ-2", "attention:needs_author"))
    if how == "done":
        db.change_ticket(conn, KEY, "done", 1)
        conn.commit()
    else:
        assert operator("start", KEY) == 0
        assert open_items(conn) == [(KEY, "needs_author"), ("PROJ-2", "needs_author")]
        assert operator("stop", KEY) == 0
    assert open_items(conn) == [("PROJ-2", "needs_author")]


def test_the_harnesss_item_goes_the_first_ok_tick_that_does_not_record_it(conn: sqlite3.Connection) -> None:
    # Its cause is read again every tick, whatever reason it names: one it raises from its cause, such as an
    # `attempt_limit`, too (DESIGN §37).
    ok_tick(conn, (KEY, "attention:crashed"), ("PROJ-2", "attention:attempt_limit"), by=Decider.HARNESS)
    assert open_items(conn) == [(KEY, "crashed"), ("PROJ-2", "attempt_limit")]
    ok_tick(conn)
    assert open_items(conn) == []


def test_a_guards_item_is_held_as_the_overseers_is(conn: sqlite3.Connection) -> None:
    # A refused dispatch records its `attempt_limit` in the overseer's call: held through a tick that did not give the
    # overseer the ticket, as its own items are, and gone at the first that did and recorded none.
    ok_tick(conn, ("PROJ-2", "attention:attempt_limit"))
    ok_tick(conn, ("PROJ-2", "wait"), by=Decider.HARNESS)
    assert open_items(conn) == [("PROJ-2", "attempt_limit")]
    ok_tick(conn, ("PROJ-2", "wait"))
    assert open_items(conn) == []


def test_an_overseer_item_about_a_pr_goes_the_next_tick_the_overseer_ran_without_it(conn: sqlite3.Connection) -> None:
    with in_tick(conn, ends_ok=True) as tick_id:
        db.record_decision(conn, tick_id, None, "attention:needs_author", "run 3", pr="https://example.test/pr/3")
    assert open_items(conn) == [("pr:https://example.test/pr/3", "needs_author")]
    ok_tick(conn)
    assert open_items(conn) == []


def test_a_pr_item_is_held_through_a_tick_whose_runs_were_given_other_subjects(conn: sqlite3.Connection) -> None:
    pr = "https://example.test/pr/3"
    with in_tick(conn, ends_ok=True) as tick_id:
        db.record_decision(conn, tick_id, None, "attention:needs_author", "run 3", pr=pr)
    # Run once per subject, a tick no run of which was given the PR could not record it again (DESIGN §40).
    with in_tick(conn, ends_ok=True) as tick_id:
        overseer_runs.end(conn, overseer_runs.start(conn, tick_id, subject=KEY), None)
    assert open_items(conn) == [(f"pr:{pr}", "needs_author")]
    with in_tick(conn, ends_ok=True) as tick_id:
        overseer_runs.end(conn, overseer_runs.start(conn, tick_id, subject=f"pr:{pr}"), None)
    assert open_items(conn) == []


def raised_again(conn: sqlite3.Connection) -> int:
    """An `ok` tick in which the harness raises KEY's `worker_failed` and `follow_up_unrecorded` again.

    Returns:
        Its id.
    """
    return ok_tick(conn, (KEY, "attention:worker_failed"), (KEY, f"attention:{follow_ups.REASON}"), by=Decider.HARNESS)


def derived_own(conn: sqlite3.Connection, tick_id: int, *, candidate: bool | None, phases: str = "[]") -> None:
    """Record KEY's own row as tick `tick_id` derived it: read fresh and open, a candidate or not, or stale (None)."""
    stale = "tracker read failed" if candidate is None else None
    closed = None if candidate is None else False
    row = {"ticket_key": KEY, "repo": None, "candidate": candidate, "closed": closed, "phases": phases, "stale": stale}
    records.insert(records.Derivation, tick_id=tick_id, **row).run(conn)
    conn.commit()


def test_a_ticket_taken_out_of_the_queue_lists_only_what_asks_something_of_its_own(
    canopy_env: CanopyEnv,
    conn: sqlite3.Connection,
) -> None:
    """Its next step's items are left out, and listed again once it is back while they hold (#2752)."""
    seen(conn, canopy_env, KEY)
    ok_tick(conn, (KEY, "attention:needs_author"))
    queued = raised_again(conn)
    derived_own(conn, queued, candidate=True)
    every = [(KEY, follow_ups.REASON), (KEY, "needs_author"), (KEY, "worker_failed")]
    ctx = context(canopy_env)
    assert sorted((i.ticket_key, i.reason) for i in attention.listed(ctx)) == every

    # Its label removed: the run's ending and the overseer's item go; a follow-up canopy did not file stays.
    out = raised_again(conn)
    derived_own(conn, out, candidate=False)
    assert [(i.ticket_key, i.reason) for i in attention.listed(ctx)] == [(KEY, follow_ups.REASON)]
    # Kept in the journal: the overseer's item still stands there, so its next run is shown it.
    assert (KEY, "needs_author") in open_items(conn)

    # A tracker read that failed tells nothing: every item is listed.
    unread = raised_again(conn)
    derived_own(conn, unread, candidate=None)
    assert sorted((i.ticket_key, i.reason) for i in attention.listed(ctx)) == every

    # Nor while a worker of it still runs.
    running = raised_again(conn)
    derived_own(conn, running, candidate=False, phases='["running"]')
    assert sorted((i.ticket_key, i.reason) for i in attention.listed(ctx)) == every

    # Labeled again, it is back, and so are its items that still hold.
    back = raised_again(conn)
    derived_own(conn, back, candidate=True)
    assert sorted((i.ticket_key, i.reason) for i in attention.listed(ctx)) == every


def test_notify_cmd_takes_no_prompt_placeholder(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user("\n[notify]\ncmd = 'notify-send {prompt}'\n")
    with pytest.raises(ConfigError, match=r"notify\.cmd: Value error, must not contain \{prompt\}"):
        load(canopy_env.root, canopy_env.user_file)


def test_notify_cmd_must_split_into_words(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user('\n[notify]\ncmd = "notify-send \'canopy"\n')
    with pytest.raises(ConfigError, match=r"notify\.cmd: Value error, No closing quotation"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_hidden_tickets_items_leave_the_list_until_the_hide_lapses_or_is_taken_back(
    scenario: Scenario,
    canopy_env: CanopyEnv,
    notified: Path,
) -> None:
    both = recorded(("PROJ-3", "needs_human"), ("PROJ-4", "needs_human"))
    scenario.tick(*both)
    assert len(messages(notified)) == 1

    hid = scenario.operator("hide", "PROJ-3", "--for", "2h")
    assert "PROJ-3 is hidden from the attention list until " in hid.out
    # The file is rewritten at once, and the status names the hide and what it holds back.
    assert "PROJ-3" not in (canopy_env.state_dir / "attention.md").read_text()
    status = scenario.operator("status").out
    assert "Attention (1):" in status
    assert "hidden by you (1)" in status
    assert "PROJ-3  1 item  until " in status

    # The loop goes on recording the item, and the overseer is still shown it; a sink hears the operator took it off.
    scenario.tick(*both)
    assert messages(notified)[1].startswith("canopy attention: 0 new, 1 resolved\n- PROJ-3 needs_human (dismissed)\n")
    ctx = context(canopy_env)
    assert [i.ticket_key for i in attention.listed(ctx)] == ["PROJ-4"]
    assert [i.ticket_key for i in attention.withheld(ctx)] == ["PROJ-3"]
    assert {i.get("ticket") for i in attention.for_overseer(scenario.conn)} == {"PROJ-3", "PROJ-4"}

    # Lapsed, the item is listed again, and new to the sink.
    scenario.time_passes(hours=3)
    scenario.tick(*both)
    assert messages(notified)[2].startswith("canopy attention: 1 new, 0 resolved\n+ PROJ-3 needs_human")
    assert "hidden by you" not in scenario.operator("status").out

    # With no duration it holds until taken back.
    assert "until `canopy hide PROJ-3 --undo`" in scenario.operator("hide", "PROJ-3").out
    scenario.time_passes(hours=24 * 400)
    assert [i.ticket_key for i in attention.listed(ctx)] == ["PROJ-4"]
    assert scenario.operator("hide", "PROJ-3", "--undo").out == "PROJ-3 is listed again.\n"
    assert scenario.operator("hide", "PROJ-3", "--undo").out == "PROJ-3 was not hidden.\n"
    assert [i.ticket_key for i in attention.listed(ctx)] == ["PROJ-3", "PROJ-4"]


def test_hide_refuses_what_is_no_ticket_a_bad_duration_and_an_agent(scenario: Scenario) -> None:
    assert "hide refused (unsupported)" in scenario.operator("hide", "chore:deps", code=1).err
    assert "hide refused (bad_duration)" in scenario.operator("hide", "PROJ-3", "--for", "soon", code=1).err
    assert "hide refused (bad_duration)" in scenario.operator("hide", "PROJ-3", "--for", "900d", code=1).err
    scenario.operator("hide", "PROJ-3", "--undo", "--for", "1h", code=2)
    with mock.patch.dict(os.environ, {"CANOPY_RUN_ID": "7"}):
        assert "hide refused (inside_run)" in scenario.operator("hide", "PROJ-3", code=1).err
    assert scenario.conn.execute("SELECT count(*) FROM attention_hides").fetchone()[0] == 0
