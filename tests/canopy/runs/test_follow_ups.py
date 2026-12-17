"""Follow-up tickets (DESIGN §18, ROADMAP M46): what a worker reports filing, recorded and put to the operator."""

import dataclasses
import json
import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, cast
from unittest import mock

import pydantic
import pytest

from canopy.core import contract, conversation, db, observe, outbox, records, sql
from canopy.core.context import Context
from canopy.core.vocab import ClosedAs, FollowUpReason, RunStatus
from canopy.infra import logs
from canopy.loop import attention, connectors
from canopy.notify import message
from canopy.runs import follow_ups, worker
from tests.canopy.helpers import (
    KEY,
    LABEL,
    agent_runs,
    commit_and_push,
    in_tick,
    present,
    private_worker_does,
    ticket_sets,
    tracker_unlabels,
    waits,
    worker_does,
)
from tests.canopy.scenario_helpers import Scenario, dispatches, fails, pushes
from tests.conftest import TRACKER_SOURCE, GitPool

#: The follow-up the parent's worker files, and its repository.
FOLLOW_UP: Final = "PROJ-14"
#: A private worker's result: done, and nothing filed.
DONE: Final[dict[str, object]] = {"status": "done", "summary": "did it"}
#: What the run's note says when its `result` tool took no result.
NO_RESULT: Final = "the worker reported no result"


def recorded(conn: sqlite3.Connection) -> list[tuple[str, str, int, str | None]]:
    return [(f.key, f.parent_key, f.run_id, f.repo) for f in records_of(conn)]


def records_of(conn: sqlite3.Connection) -> list[records.FollowUp]:
    return records.fetch_all(conn, records.FollowUp, sql.frag("SELECT * FROM follow_ups ORDER BY at, key"))


def told(scenario: Scenario) -> list[dict[str, object]]:
    """The fields of each `follow_ups.filed` event in the outbox, in order."""
    rows = scenario.conn.execute("SELECT fields FROM notify_events WHERE kind = 'follow_ups.filed' ORDER BY id")
    return [json.loads(str(r["fields"])) for r in rows]


def takes_runs(scenario: Scenario) -> None:
    """Configure a sink that takes the `runs` events, so they are recorded."""
    scenario.configures(notify={"sinks": {"slack": {"cmd": "true", "events": ["runs"]}}})


def note_of(row: records.Run) -> str:
    return str(contract.stored_object(row.result_json).get("harness") or "")


def tracker_says(state: Path, *lines: dict[str, object]) -> None:
    """The tests' tracker answers with `lines` from its next read on, and holds every other ticket open and labeled."""
    state.write_text(json.dumps({TRACKER_SOURCE: {"lines": list(lines)}}))


def ticket_line(key: str, state: str = "open", *labels: str | tuple[str, str], **more: object) -> dict[str, object]:
    """A `ticket` line of `key`: each label a name, or a name and when it was added."""
    named = [{"name": x} if isinstance(x, str) else {"name": x[0], "added_at": x[1]} for x in labels]
    return {"kind": "ticket", "key": key, "title": key, "state": state, "labels": named, **more}


def asked_for(state: Path) -> list[str]:
    """The tickets the newest read of the tracker source was asked for, in order."""
    return [t["key"] for t in newest_request(state).get("tickets", [])]


def newest_request(state: Path) -> dict[str, Any]:
    """What the newest read of the tracker source was asked."""
    reads = [json.loads(line) for line in state.with_name("connector.jsonl").read_text().splitlines()]
    [*_, newest] = [r["request"] for r in reads if r["name"] == TRACKER_SOURCE]
    return newest


def ago(**passed: float) -> str:
    """The time `passed` ago, as the journal writes one."""
    return db.format_time(datetime.now(UTC) - timedelta(**passed))


def fate_of(conn: sqlite3.Connection, key: str) -> records.FollowUp:
    return present(records.select(records.FollowUp).where("key = ?", key).one(conn))


def test_an_implement_records_each_follow_up_it_reports_with_its_repository(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    run = scenario.run(worker=pushes(created={FOLLOW_UP: "repo", "PROJ-15": None}))
    assert run.status == "done"
    assert recorded(scenario.conn) == [(FOLLOW_UP, KEY, run.id, "repo"), ("PROJ-15", KEY, run.id, None)]
    assert note_of(run.row) == ""
    # The worker was told it may file them, how, and how to report them.
    assert "You may file follow-up tickets" in run.prompt
    assert "Name every ticket you created in your result's `created`" in run.prompt
    assert "File at most 5" in run.prompt


def test_each_follow_up_is_recorded_as_a_piece_of_its_ticket_or_as_work_found_as_its_worker_says(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    created = {FOLLOW_UP: None, "PROJ-15": None, "PROJ-16": None}
    # A key in `pieces` that is no entry is passed over, never a reason to refuse one.
    run = scenario.run(worker=pushes(created=created, pieces=[FOLLOW_UP, "PROJ-15", "PROJ-99"]))
    reasons = {f.key: f.reason for f in records_of(scenario.conn)}
    assert reasons == {
        FOLLOW_UP: FollowUpReason.PIECE,
        "PROJ-15": FollowUpReason.PIECE,
        "PROJ-16": FollowUpReason.FOUND,
    }
    assert note_of(run.row) == ""
    assert "and in its `pieces` those that are parts of this ticket's own work" in run.prompt

    shown = scenario.operator("show", KEY).out.split("Follow-ups (3)")[1].splitlines()
    assert shown[1].startswith(f"  {FOLLOW_UP}  filed as a piece of this ticket ")
    assert shown[3].startswith("  PROJ-16  filed as work found outside it ")


@pytest.mark.parametrize("pieces", ["PROJ-14", 7, {"PROJ-14": True}, [7]])
def test_behind_the_tool_a_pieces_field_of_another_shape_marks_nothing_a_piece(
    scenario: Scenario,
    pieces: object,
) -> None:
    checked = follow_ups.check(scenario.conn, {FOLLOW_UP: None}, pieces=pieces, parent=KEY, repos={"repo"}, limit=5)
    assert (dict(checked.recorded), checked.refused) == ({FOLLOW_UP: None}, [])
    assert checked.reason(FOLLOW_UP) is FollowUpReason.FOUND


def test_a_blocked_or_failed_run_records_what_it_filed_too(scenario: Scenario, git_pool: GitPool) -> None:
    result = {"status": "failed", "summary": "could not build", "created": {FOLLOW_UP: None}}
    run = scenario.run(worker=worker_does(result=json.dumps(result)))
    assert run.status == "failed"
    assert recorded(scenario.conn) == [(FOLLOW_UP, KEY, run.id, None)]


def test_each_refused_entry_is_recorded_nowhere_named_in_the_note_and_on_the_attention_list(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    scenario.seen("PROJ-9")
    created = {
        "not a key!": "repo",
        KEY: None,
        "PROJ-9": None,
        "OTHER-3": None,
        "PROJ-16": "nowhere",
        FOLLOW_UP: "repo",
    }
    run = scenario.run(worker=pushes(created=created))
    # A side output never costs the run its status, nor its PR.
    assert run.status == "done"
    assert recorded(scenario.conn) == [(FOLLOW_UP, KEY, run.id, "repo")]
    note = note_of(run.row)
    assert note.startswith("follow-ups not recorded, so each is an ordinary ticket: ")
    assert f"{KEY}: the run's own ticket" in note
    assert "PROJ-9: not a new ticket: the journal already knows it" in note
    assert "OTHER-3: not in PROJ-1's project" in note
    assert "PROJ-16: its repository is not one in this workspace" in note
    assert "1 more entry, not named" in note
    assert "not a key!" not in note
    assert contract.stored_object(run.row.result_json)[follow_ups.STORED] == {
        "keys": [KEY, "PROJ-9", "OTHER-3", "PROJ-16"],
        "others": 1,
    }

    # The harness raises it about the run's ticket, every tick, until the ticket is done or forgotten.
    scenario.tick(*waits(KEY, "PROJ-9"))
    [item] = [i for i in attention.current(scenario.conn) if i.reason == follow_ups.REASON]
    assert item.ticket_key == KEY
    assert item.detail.startswith(f"run:{run.id} reported PROJ-1, PROJ-9, OTHER-3, PROJ-16, 1 other entry, which")
    assert "worked only with a queue label" in item.detail
    scenario.overseer(ticket_sets(KEY, done=True))
    scenario.tick(*waits("PROJ-9"))
    assert (KEY, follow_ups.REASON) not in scenario.attention()


def test_a_run_records_at_most_max_follow_ups_the_first_in_its_order(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.configures("workspace", policy={"max_follow_ups": 1})
    run = scenario.run(worker=pushes(created={FOLLOW_UP: None, "PROJ-15": None}))
    assert recorded(scenario.conn) == [(FOLLOW_UP, KEY, run.id, None)]
    assert "PROJ-15: past policy.max_follow_ups, 1 from one run" in note_of(run.row)
    assert "File at most 1" in run.prompt


def test_at_zero_workers_file_none_and_nothing_is_recorded(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.configures("workspace", policy={"max_follow_ups": 0})
    # The run is asked for no follow-up, so its tool refuses a result that names one.
    run = scenario.run(worker=pushes(created={FOLLOW_UP: None}))
    assert (run.status, note_of(run.row)) == (RunStatus.UNKNOWN, NO_RESULT)
    assert recorded(scenario.conn) == []
    assert "File no tickets in the tracker: the operator set policy.max_follow_ups to 0." in run.prompt
    # Behind the tool, the check refuses it too.
    checked = follow_ups.check(scenario.conn, {FOLLOW_UP: None}, parent=KEY, repos={"repo"}, limit=0)
    assert (checked.recorded, [(r.key, r.why) for r in checked.refused]) == (
        {},
        [(FOLLOW_UP, "policy.max_follow_ups is 0")],
    )


def test_a_follow_ups_runs_file_none(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.run(worker=pushes(created={FOLLOW_UP: "repo"}))
    # The run is asked for no follow-up, so its tool refuses a result that names one.
    run = scenario.run(dispatches(FOLLOW_UP), worker=pushes(created={"PROJ-20": None}))
    assert (run.status, note_of(run.row)) == (RunStatus.UNKNOWN, NO_RESULT)
    assert [f.key for f in records_of(scenario.conn)] == [FOLLOW_UP]
    assert f"File no tickets in the tracker: {FOLLOW_UP} is itself a follow-up of {KEY}" in run.prompt
    # Behind the tool, the check refuses it too.
    checked = follow_ups.check(scenario.conn, {"PROJ-20": None}, parent=FOLLOW_UP, repos={"repo"}, limit=5)
    assert (checked.recorded, [(r.key, r.why) for r in checked.refused]) == (
        {},
        [("PROJ-20", f"{FOLLOW_UP} is itself a follow-up, and a follow-up's runs file none")],
    )


def test_a_follow_up_authorizes_nothing_and_canopy_tells_the_operator_once(
    scenario: Scenario,
    git_pool: GitPool,
    connector_state: Path,
) -> None:
    takes_runs(scenario)
    run = scenario.run(worker=pushes(created={FOLLOW_UP: "repo", "PROJ-15": None}))
    assert "A follow-up is a request, not work you start" in run.prompt
    # The run's close tells the sinks, once: filing is an event, not a state.
    [fields] = told(scenario)
    assert fields == {"ticket": KEY, "run": run.id, "follow_ups": {FOLLOW_UP: "repo", "PROJ-15": None}, "count": 2}
    assert message.event_line("follow_ups.filed", fields) == (
        f"? {KEY} run {run.id} filed follow-ups {FOLLOW_UP} (repo), PROJ-15: "
        "label or `canopy start` each one you want worked"
    )
    # The overseer owes it nothing, and nothing about it stands on the attention list: a tick that decides only the
    # parent, whose PR no source reads, ends ok, records no item about the follow-ups, and tells the sinks nothing more.
    scenario.tick(*waits(KEY))
    scenario.tick(*waits(KEY))
    assert [(i.ticket_key, i.reason) for i in attention.current(scenario.conn)] == [(KEY, "unobserved_pr")]
    assert len(told(scenario)) == 1
    # Nothing dispatches it without a label: it is a request, filed with none.
    tracker_unlabels(connector_state, FOLLOW_UP)
    [(action, reason)] = scenario.refuses(dispatches(FOLLOW_UP, label=None))
    assert action == "refused:unauthorized"
    assert reason.startswith(f"{FOLLOW_UP} carried no queue label when the tracker source last read it")


def test_a_run_that_files_nothing_tells_the_sinks_nothing(scenario: Scenario, git_pool: GitPool) -> None:
    takes_runs(scenario)
    scenario.run(worker=pushes(created={KEY: None}))
    assert told(scenario) == []


def test_with_no_sink_taking_runs_no_event_is_recorded(scenario: Scenario, git_pool: GitPool) -> None:
    scenario.run(worker=pushes(created={FOLLOW_UP: "repo"}))
    assert [f.key for f in records_of(scenario.conn)] == [FOLLOW_UP]
    assert told(scenario) == []


def test_the_event_names_at_most_its_bound_and_counts_the_rest(scenario: Scenario, git_pool: GitPool) -> None:
    takes_runs(scenario)
    more = outbox.MAX_FOLLOW_UPS + 3
    scenario.configures(policy={"max_follow_ups": more})
    scenario.run(worker=pushes(created={f"PROJ-{n}": None for n in range(100, 100 + more)}))
    [fields] = told(scenario)
    assert list(cast("dict[str, object]", fields["follow_ups"])) == [f"PROJ-{n}" for n in range(100, 120)]
    assert fields["count"] == more
    assert message.event_line("follow_ups.filed", fields).endswith(
        "PROJ-119, 3 more: label or `canopy start` each one you want worked",
    )


def test_a_private_run_records_its_follow_up_which_waits_for_the_operator(
    scenario: Scenario,
    git_pool: GitPool,
    connector_state: Path,
) -> None:
    scenario.operator("start", KEY)
    result: dict[str, object] = {"status": "done", "summary": "did it", "created": {FOLLOW_UP: "repo"}}
    run = scenario.run(
        dispatches(label=None),
        worker=private_worker_does(*commit_and_push(f"agent/{KEY}-work"), result=result),
    )
    assert run.row.private == 1
    assert recorded(scenario.conn) == [(FOLLOW_UP, KEY, run.id, "repo")]
    # Its worker was told creating it is the one thing it writes to the tracker, and that it is a request.
    assert "Creating them is the one thing you write to the tracker" in run.prompt
    assert "A follow-up is a request, not work you start" in run.prompt
    # canopy starts nothing for it: no start record, so no private dispatch without the operator's start.
    assert conversation.start_of(scenario.conn, FOLLOW_UP) is None
    scenario.tick(*waits(KEY))
    tracker_unlabels(connector_state, FOLLOW_UP)
    [(action, _)] = scenario.refuses(dispatches(FOLLOW_UP, label=None))
    assert action == "refused:unauthorized"

    # The operator's start makes it a private ticket of its own, worked by the private worker.
    scenario.operator("start", FOLLOW_UP)
    followed = scenario.run(
        dispatches(FOLLOW_UP, label=None),
        worker=private_worker_does(*commit_and_push(f"agent/{FOLLOW_UP}-work"), result=DONE),
    )
    assert (followed.status, followed.row.private) == ("done", 1)
    assert followed.prompt.startswith("# canopy private worker: implement")
    [worker] = [r for r in agent_runs(scenario.agent_log) if FOLLOW_UP in str(r["argv"])]
    assert "canopy-worker-private" in str(worker["argv"])


def test_a_ticket_no_run_recorded_still_needs_a_label(scenario: Scenario, connector_state: Path) -> None:
    tracker_unlabels(connector_state, FOLLOW_UP)
    [(action, _)] = scenario.refuses(dispatches(FOLLOW_UP, label=None))
    assert action == "refused:unauthorized"


def test_a_run_that_rewrites_its_slots_git_records_no_follow_up(
    scenario: Scenario,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
) -> None:
    del worktree_pool
    result = json.dumps({"status": "done", "summary": "did it", "created": {FOLLOW_UP: "repo"}})
    run = scenario.run(worker=worker_does(["sh", "-c", "printf 'gitdir: /somewhere/else\\n' > .git"], result=result))
    assert run.status == "crashed"
    assert recorded(scenario.conn) == []
    assert f"{FOLLOW_UP}: the run rewrote its slot's git" in note_of(run.row)
    assert contract.stored_object(run.row.result_json)[follow_ups.STORED] == {"keys": [FOLLOW_UP], "others": 0}


def test_a_key_another_run_recorded_first_is_named_as_refused(scenario: Scenario) -> None:
    # Two runs reporting one key: the second's check passed it, and the transaction found it taken.
    runs = scenario.env.state_dir / "runs"
    with in_tick(scenario.conn) as tick_id:
        with db.transaction(scenario.conn):
            db.touch_ticket(scenario.conn, KEY, "/ws")
            db.touch_ticket(scenario.conn, "PROJ-2", "/ws")
        first = db.insert_run(
            scenario.conn,
            tick_id=tick_id,
            key=KEY,
            kind="implement",
            branch="b",
            slots=(),
            runs_dir=runs,
        )
        second = db.insert_run(
            scenario.conn,
            tick_id=tick_id,
            key="PROJ-2",
            kind="implement",
            branch="c",
            slots=(),
            runs_dir=runs,
        )
        with db.transaction(scenario.conn):
            follow_ups.record_follow_up(scenario.conn, FOLLOW_UP, KEY, first, None, reason=FollowUpReason.FOUND)
        scenario.conn.execute(
            "UPDATE runs SET result_json = ? WHERE id = ?",
            (json.dumps({"summary": "did it"}), second),
        )
        checked = follow_ups.Checked(recorded={FOLLOW_UP: None, "PROJ-15": None})
        with db.transaction(scenario.conn):
            done = follow_ups.record(scenario.conn, checked, parent="PROJ-2", run_id=second)
    assert done == ["PROJ-15"]
    stored = contract.stored_object(present(db.get_run(scenario.conn, second)).result_json)
    assert stored["harness"] == f"follow-ups not recorded: {FOLLOW_UP}: another run recorded it first"
    assert stored[follow_ups.STORED] == {"keys": [FOLLOW_UP], "others": 0}


@pytest.mark.parametrize("created", ["PROJ-14", ["PROJ-14"], 7, {"PROJ-14": 7}, {"PROJ-14": ["repo"]}])
def test_the_tool_refuses_a_created_field_that_is_not_an_object_of_keys(created: object) -> None:
    """The run's tool takes an object from each key to its repository, so the worker can send it again."""
    asked = worker.WORKER.input([follow_ups.GROUP])
    asked.model_validate({"status": "done", "created": {FOLLOW_UP: "repo", "PROJ-15": None}})
    with pytest.raises(pydantic.ValidationError, match="created"):
        asked.model_validate({"status": "done", "created": created})


def test_a_worker_that_never_sends_an_object_of_keys_reported_no_result(scenario: Scenario, git_pool: GitPool) -> None:
    run = scenario.run(worker=pushes(created=[FOLLOW_UP]))
    assert (run.status, note_of(run.row)) == (RunStatus.UNKNOWN, NO_RESULT)
    assert recorded(scenario.conn) == []
    assert follow_ups.STORED not in contract.stored_object(run.row.result_json)


@pytest.mark.parametrize("created", ["PROJ-14", ["PROJ-14"], 7])
def test_behind_the_tool_a_created_field_that_is_not_an_object_is_one_refused_entry(
    scenario: Scenario,
    created: object,
) -> None:
    checked = follow_ups.check(scenario.conn, created, parent=KEY, repos={"repo"}, limit=5)
    assert checked.recorded == {}
    assert [(r.key, r.why) for r in checked.refused] == [(None, "`created` is not an object of ticket keys")]


def test_what_becomes_of_each_follow_up_is_read_from_the_tracker_and_shown_on_its_parent(
    scenario: Scenario,
    git_pool: GitPool,
    connector_state: Path,
) -> None:
    filed = scenario.run(worker=pushes(created={FOLLOW_UP: "repo", "PROJ-15": None, "PROJ-16": None}))
    labeled, closed = ago(hours=2), ago(hours=1)
    tracker_says(
        connector_state,
        ticket_line(FOLLOW_UP, "open", (LABEL, labeled), "bug"),
        ticket_line("PROJ-15", "closed", "bug", closed_at=closed, closed_as="declined"),
        ticket_line("PROJ-16"),
    )
    scenario.tick(*waits(KEY))
    # The tracker source is asked for each follow-up, after the tickets the state block lists, and the journal keeps
    # what it said: when the queue label was added, and when and how one closed.
    assert asked_for(connector_state)[0] == KEY
    assert asked_for(connector_state)[1:] == [FOLLOW_UP, "PROJ-15", "PROJ-16"]
    # Only a follow-up's state, labels, and close are wanted, so none is asked for its comment history.
    assert all("comments_since" in t for t in newest_request(connector_state)["tickets"][1:])
    assert fate_of(scenario.conn, FOLLOW_UP).labeled_at == labeled
    declined = fate_of(scenario.conn, "PROJ-15")
    assert (declined.labeled_at, declined.closed_at, declined.closed_as) == (None, closed, ClosedAs.DECLINED)
    left = fate_of(scenario.conn, "PROJ-16")
    assert (left.labeled_at, left.closed_at, left.closed_as) == (None, None, None)

    # The labeled one is worked; an hour on, the one left alone closed, by a tracker that says neither when nor how.
    worked = scenario.run(dispatches(FOLLOW_UP), worker=fails())
    scenario.time_passes(minutes=61)
    tracker_says(
        connector_state,
        ticket_line(FOLLOW_UP, "open", (LABEL, labeled)),
        ticket_line("PROJ-15", "closed", closed_at=closed, closed_as="declined"),
        ticket_line("PROJ-16", "closed"),
    )
    scenario.tick(*waits(FOLLOW_UP))
    assert "PROJ-15" not in asked_for(connector_state), "one seen closed is not asked for again"
    alone = fate_of(scenario.conn, "PROJ-16")
    assert alone.closed_at is not None
    assert (alone.closed_as, datetime.now(UTC) - db.parse_time(alone.closed_at) < timedelta(minutes=5)) == (None, True)

    shown = scenario.operator("show", KEY).out
    assert "Follow-ups (3): each is worked only once labeled or started" in shown
    [*_, worked_on, declined_on, alone_on] = shown.split("Follow-ups (3)")[1].splitlines()[:4]
    assert re.fullmatch(
        rf"  {FOLLOW_UP} \(repo\)  filed as work found outside it 1h ago by run:{filed.id}; labeled 3h ago; "
        rf"first run run:{worked.id} 1h ago; open when read \d+s ago",
        worked_on,
    )
    assert declined_on == (
        f"  PROJ-15  filed as work found outside it 1h ago by run:{filed.id}; not labeled or started; "
        "closed as declined 2h ago"
    )
    assert re.fullmatch(
        rf"  PROJ-16  filed as work found outside it 1h ago by run:{filed.id}; not labeled or started; closed \d+s ago",
        alone_on,
    )


def test_a_follow_ups_label_time_is_the_earliest_read_and_a_reopen_clears_its_close(
    scenario: Scenario,
    git_pool: GitPool,
    ctx: Context,
    connector_state: Path,
) -> None:
    scenario.run(worker=pushes(created={FOLLOW_UP: None}))

    def reads(*line: dict[str, object]) -> None:
        tracker_says(connector_state, *line)
        asked = observe.Request(tickets=[observe.AskedTicket(FOLLOW_UP)])
        observe.observe(ctx.conn, ctx.config, ctx.runner, ctx.config.connect.tracker(), asked, log=logs.for_tick(None))

    reads(ticket_line(FOLLOW_UP, "open", "bug"))
    assert fate_of(scenario.conn, FOLLOW_UP).labeled_at is None, "only a queue label counts"
    reads(ticket_line(FOLLOW_UP, "open", LABEL))
    first = fate_of(scenario.conn, FOLLOW_UP).labeled_at
    assert first is not None, "a label the tracker gives no time is the read's"
    earlier = ago(days=1)
    reads(ticket_line(FOLLOW_UP, "closed", (LABEL, earlier), closed_as="done"))
    done = fate_of(scenario.conn, FOLLOW_UP)
    assert (done.labeled_at, done.closed_as) == (earlier, ClosedAs.DONE)
    assert done.closed_at is not None
    reads(ticket_line(FOLLOW_UP, "closed", (LABEL, ago(hours=1)), closed_at=ago(minutes=1), closed_as="declined"))
    kept = fate_of(scenario.conn, FOLLOW_UP)
    assert (kept.labeled_at, kept.closed_at, kept.closed_as) == (earlier, done.closed_at, ClosedAs.DONE), (
        "the first read of a close keeps it"
    )
    reads(ticket_line(FOLLOW_UP, "open"))
    reopened = fate_of(scenario.conn, FOLLOW_UP)
    assert (reopened.labeled_at, reopened.closed_at, reopened.closed_as) == (earlier, None, None)


def test_the_parent_lists_its_splits_pieces_and_those_not_started_in_order(
    scenario: Scenario,
    git_pool: GitPool,
    ctx: Context,
    connector_state: Path,
) -> None:
    """ROADMAP M74: a piece is started once labeled, worked by a run, or started privately; one closed is not left."""
    pieces = [FOLLOW_UP, "PROJ-15", "PROJ-16", "PROJ-17"]
    scenario.run(worker=pushes(created={**dict.fromkeys(pieces), "PROJ-18": None}, pieces=pieces))
    assert pieces_line(scenario) == (
        "Pieces of its split (4): 4 not started, PROJ-14 then PROJ-15 then PROJ-16 then PROJ-17"
    )

    # One closed on the tracker, one worked by a run, one the operator started privately; the found one is no piece.
    # The tracker holds every ticket it is not told of labeled, so the others are said open with none but PROJ-15's,
    # which a run then works.
    unlabeled = [ticket_line(k) for k in (FOLLOW_UP, "PROJ-16", "PROJ-18")]
    closed = ticket_line("PROJ-17", "closed", closed_as="declined")
    tracker_says(connector_state, *unlabeled, ticket_line("PROJ-15", "open", LABEL), closed)
    asked = observe.Request(tickets=[observe.AskedTicket("PROJ-17")])
    observe.observe(ctx.conn, ctx.config, ctx.runner, ctx.config.connect.tracker(), asked, log=logs.for_tick(None))
    worked = scenario.run(dispatches("PROJ-15"), worker=fails())
    scenario.operator("start", "PROJ-16")
    found = {f.key: f for f in follow_ups.pieces(scenario.conn, KEY)}
    assert list(found) == pieces
    assert [(k, f.started, f.left) for k, f in found.items()] == [
        (FOLLOW_UP, False, True),
        ("PROJ-15", True, False),
        ("PROJ-16", True, False),
        ("PROJ-17", False, False),
    ]
    assert found["PROJ-15"].first_run_id == worked.id
    assert dataclasses.replace(found["PROJ-15"], labeled_at=None).started, "a run alone starts one"
    assert pieces_line(scenario) == "Pieces of its split (4): 1 not started, PROJ-14"
    shown = scenario.operator("show", KEY).out
    [started] = [line for line in shown.splitlines() if line.startswith("  PROJ-16  ")]
    assert "; started privately " in started
    assert "not labeled or started" not in started

    # Labeled, the last one left is started too.
    tracker_says(connector_state, ticket_line(FOLLOW_UP, "open", LABEL), closed)
    asked = observe.Request(tickets=[observe.AskedTicket(FOLLOW_UP)])
    observe.observe(ctx.conn, ctx.config, ctx.runner, ctx.config.connect.tracker(), asked, log=logs.for_tick(None))
    assert pieces_line(scenario) == "Pieces of its split (4): every one started or closed"


def pieces_line(scenario: Scenario) -> str:
    """What `canopy show` on the parent says of its split's pieces."""
    [line] = [line for line in scenario.operator("show", KEY).out.splitlines() if line.startswith("Pieces of")]
    return line


def test_start_pieces_starts_the_open_unstarted_pieces_in_the_order_filed_and_never_work_found(
    scenario: Scenario,
    git_pool: GitPool,
    ctx: Context,
    connector_state: Path,
) -> None:
    """ROADMAP M74: `canopy start KEY --pieces` starts each piece left as `canopy start` starts one, and no other."""
    pieces = [FOLLOW_UP, "PROJ-15", "PROJ-16", "PROJ-17"]
    scenario.run(worker=pushes(created={**dict.fromkeys(pieces), "PROJ-18": None}, pieces=pieces))
    # Work found outside the ticket is no piece of its split, so a parent with only that has none to start.
    assert scenario.operator("start", FOLLOW_UP, "--pieces", code=1).err.startswith(
        "Error: start refused (no_pieces): ",
    )
    unlabeled = [ticket_line(k) for k in (FOLLOW_UP, "PROJ-15", "PROJ-17", "PROJ-18")]
    tracker_says(connector_state, *unlabeled, ticket_line("PROJ-16", "closed", closed_as="declined"))
    asked = observe.Request(tickets=[observe.AskedTicket("PROJ-16")])
    observe.observe(ctx.conn, ctx.config, ctx.runner, ctx.config.connect.tracker(), asked, log=logs.for_tick(None))
    scenario.operator("start", "PROJ-15")
    # Never from inside one of canopy's own runs, where it starts none.
    with mock.patch.dict(os.environ, {conversation.RUN_ID_ENV: "7"}):
        refused = scenario.operator("start", KEY, "--pieces", code=1).err
    assert refused.startswith("Error: start refused (inside_run): ")
    assert conversation.start_of(scenario.conn, FOLLOW_UP) is None

    out = scenario.operator("start", KEY, "--pieces").out
    assert out.splitlines()[0] == f"Started 2 pieces of {KEY}'s split, in the order filed: PROJ-14 then PROJ-17."
    started = records.select(records.Start).order_by("rowid").all(scenario.conn)
    assert [s.subject_id for s in started] == ["PROJ-15", FOLLOW_UP, "PROJ-17"]
    assert conversation.start_of(scenario.conn, "PROJ-18") is None
    assert pieces_line(scenario) == "Pieces of its split (4): every one started or closed"
    refused = scenario.operator("start", KEY, "--pieces", code=1).err
    assert refused.startswith(f"Error: start refused (none_left): every piece of {KEY}'s split is started or closed")
    assert "--pieces takes no other option" in scenario.operator("start", KEY, "--pieces", "--plan", code=2).err


def test_a_follow_up_is_asked_for_hourly_oldest_attempt_first_and_left_after_a_few_misses(
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    scenario.run(worker=pushes(created={FOLLOW_UP: None, "PROJ-15": None}))
    conn, now = scenario.conn, datetime.now(UTC)

    def asks(minutes: float, *, room: int = 1, skip: frozenset[str] = frozenset()) -> list[str]:
        return follow_ups.ask(conn, now + timedelta(minutes=minutes), room=room, skip=skip)

    # Asking is recorded whether or not a read comes back, so one no read ever answers waits its hour like any other.
    assert asks(0) == [FOLLOW_UP]
    assert asks(1) == ["PROJ-15"]
    assert asks(30, room=5) == []
    # The one asked for longest ago goes first, so a newer one never starves an older one.
    assert asks(62) == [FOLLOW_UP]
    assert asks(62, room=0) == []
    assert asks(63, skip=frozenset({"PROJ-15"})) == []
    # A read that misses it counts; one that reads it clears the count; a few misses in a row and it is left alone.
    follow_ups.note_read(conn, [KEY, FOLLOW_UP, "PROJ-15"], frozenset({KEY, "PROJ-15"}))
    follow_ups.note_read(conn, [FOLLOW_UP, "PROJ-15"], frozenset())
    assert (fate_of(conn, FOLLOW_UP).misses, fate_of(conn, "PROJ-15").misses) == (2, 1)
    follow_ups.note_read(conn, [FOLLOW_UP, "PROJ-15"], frozenset({"PROJ-15"}))
    assert (fate_of(conn, FOLLOW_UP).misses, fate_of(conn, "PROJ-15").misses) == (follow_ups.MAX_MISSES, 0)
    assert asks(200, room=5) == ["PROJ-15"]


def test_a_read_that_misses_a_follow_up_counts_it_and_the_request_keeps_to_the_connectors_bound(
    scenario: Scenario,
    git_pool: GitPool,
    ctx: Context,
    connector_state: Path,
) -> None:
    scenario.run(worker=pushes(created={FOLLOW_UP: None, "PROJ-15": None}))
    # Open tickets come first; the follow-ups fill only the room they leave under the bound.
    with mock.patch.object(connectors, "MAX_TICKETS", 2):
        asked = connectors.tracker_request(ctx)
    assert [t.key for t in asked.tickets or ()] == [KEY, FOLLOW_UP]
    # A tracker that cannot read one ends its read partial, and the miss is counted on the follow-up.
    connector_state.write_text(json.dumps({TRACKER_SOURCE: {"end": {"tickets": [KEY, FOLLOW_UP]}}}))
    connectors.run(ctx, None, logs.for_tick(None), dry_run=False)
    assert asked_for(connector_state) == [KEY, "PROJ-15"]
    assert (fate_of(scenario.conn, FOLLOW_UP).misses, fate_of(scenario.conn, "PROJ-15").misses) == (0, 1)
