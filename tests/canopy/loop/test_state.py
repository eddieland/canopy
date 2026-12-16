"""The overseer's state block, whole, rendered from journals written by hand, against snapshots (DESIGN §6 step 4).

Other tests assert on the one part of the block their feature adds. These hold the whole of it, so a change to its
shape is a diff in review, and a regression in a part no other test names still fails. The snapshots are syrupy's,
in `__snapshots__/test_state/`; `make snapshots` records the ones that differ.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final
from unittest import mock

from canopy.core import config, conversation, db, item_numbers, pools, records, review_runs, workspace
from canopy.core.context import Context
from canopy.core.vocab import NumberedItem, Phase, ResumeReason, ReviewRunStatus, RunStatus, StartStatus, TickStatus
from canopy.infra import procs
from canopy.loop import duties, harness, harness_dispatches, phases, tick
from canopy.runs import policy, reconcile
from tests.canopy.helpers import chore_toml, in_tick

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterator

    from syrupy.assertion import SnapshotAssertion

    from tests.canopy.scenario_helpers import Scenario
    from tests.conftest import CanopyEnv

DAY: Final = "2026-10-16"
NOW: Final = datetime(2026, 10, 16, 10, 0, tzinfo=UTC)
#: What a snapshot shows in place of the workspace root, which is in a temporary directory.
WORKSPACE: Final = "/workspace"
PR: Final = "https://example.test/acme/repo/pull/7"
#: The reviewer's command: the fake agent as `canopy-reviewer`.
REVIEW_CMD: Final = "env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent canopy-reviewer --format json {prompt}"
#: The head of PR, as it was reviewed.
HEAD: Final = "c0ffee" * 6 + "c0ff"
#: A row the harness dispatches for, enabled here as a measurement would enable it (DESIGN §37).
CONFLICTED: Final = harness_dispatches.Row(ResumeReason.CONFLICT, "The PR conflicts with its base: bring it in.")


def test_the_state_block_of_a_new_workspace(canopy_env: CanopyEnv, markdown_snapshot: SnapshotAssertion) -> None:
    ctx = context(canopy_env)
    with clock("10:00"):
        tick_id = db.start_tick(ctx.conn, dry_run=False)
    assert rendered(canopy_env, ctx, tick_id, dry_run=False, running=0, leased=[]) == markdown_snapshot


def test_the_state_block_of_a_busy_workspace(canopy_env: CanopyEnv, markdown_snapshot: SnapshotAssertion) -> None:
    ctx, tick_id, leased = busy(canopy_env)
    with mock.patch.object(harness_dispatches, "ROWS", {Phase.CONFLICTED: CONFLICTED}):
        assert rendered(canopy_env, ctx, tick_id, dry_run=True, running=1, leased=leased) == markdown_snapshot


def test_the_messages_of_a_busy_workspace_run_once_per_subject(
    canopy_env: CanopyEnv,
    markdown_snapshot: SnapshotAssertion,
) -> None:
    """Each run's message, in the order the runs go: the shared part, the same in each, then its subject (§40)."""
    ctx, tick_id, leased = busy(canopy_env)
    capacity = reconcile.Capacity(max_workers=ctx.config.capacity.max_workers, running=1)
    with mock.patch.object(harness_dispatches, "ROWS", {Phase.CONFLICTED: CONFLICTED}):
        said = tick.subject_messages(
            ctx,
            tick_id=tick_id,
            dry_run=True,
            now=NOW,
            reconciled=reconcile.Reconciled(capacity, {"repo": leased}),
        )
    [shared] = {message.split("## Subject\n", 1)[0] for _, message in said}
    assert "lease_holder" not in shared, "a slot's holder names a ticket, which may be another subject's"
    shown = [f"# {subject.name}\n\n{indented(message.removeprefix(shared))}" for subject, message in said]
    whole = "\n".join([f"# Shared by every run\n\n{indented(shared)}", *shown])
    assert whole.replace(str(canopy_env.root), WORKSPACE) == markdown_snapshot


def busy(canopy_env: CanopyEnv) -> tuple[Context, int, list[pools.Slot]]:
    """A busy workspace's journal, and a dry-run tick in it with the slots leased then.

    Every section the block can have: a chore, reviews, a notice, tickets in each state the block tells apart, and the
    harness's dispatches to come.

    Returns:
        Its context, the tick's id, and the slots leased.
    """
    prompts(canopy_env, "build-health", "deps")
    user = canopy_env.user_file.read_text().replace("[runtime]\n", f"[runtime]\nreview_cmd = '{REVIEW_CMD}'\n", 1)
    # build-health is the overseer's to decide; deps, with no `when`, is the harness's to run (DESIGN §37).
    canopy_env.write_user(
        user + "\n[review]\nagent_prs = true\n" + chore_toml(extra='when = "Weekdays only."\n') + chore_toml("deps"),
    )
    ctx = context(canopy_env)
    conn = ctx.conn
    root = str(canopy_env.root)
    runs_dir = canopy_env.state_dir / "runs"

    with clock("09:00"):
        earlier = db.start_tick(conn, dry_run=False)
        # PROJ-1: its PR is open and its CI failed; a resume for it and a review ran, so it cools down, and the
        # operator wrote to it.
        db.set_ticket(
            conn,
            "PROJ-1",
            root,
            title="Retry flaky uploads",
            phase=Phase.CI_RUNNING,
            # The tracker source numbers the comments it observes: its comment cursor is a journal number.
            cursors={"comment": "9"},
        )
        implement = db.insert_run(
            conn,
            tick_id=earlier,
            key="PROJ-1",
            kind="implement",
            branch="agent/PROJ-1-retry",
            slots=[slot(1)],
            runs_dir=runs_dir,
        )
        # PROJ-6 was split before follow-ups replaced splits (M46): its retired phase and run kind still read.
        db.set_ticket(conn, "PROJ-6", root, title="Rework the importer", phase=Phase.SPLIT)
        split = db.insert_run(
            conn,
            tick_id=earlier,
            key="PROJ-6",
            kind="split",
            branch="",
            slots=[slot(3)],
            runs_dir=runs_dir,
            works_units=False,
        )
        # PROJ-5 merged, and the tracker still shows it open: the query found it.
        db.set_ticket(conn, "PROJ-5", root, title="Bump the SDK", phase=Phase.MERGED, done=True)
        decide(conn, earlier, "PROJ-5", "done", "merged")
        db.record_decision(conn, earlier, None, duties.QUERIED_ACTION, duties.queried_rationale(["PROJ-1", "PROJ-5"]))
        # PROJ-3 was started privately and stopped; PROJ-4 is private and its worker asked a question; PROJ-7 is
        # private, and its PR conflicts with its base.
        with db.transaction(conn):
            for key in ("PROJ-3", "PROJ-4", "PROJ-7"):
                db.touch_ticket(conn, key, root)
                db.set_start(conn, conversation.TICKET, key, status=StartStatus.STARTED, channel="cli")
            db.set_start(conn, conversation.TICKET, "PROJ-3", status=StartStatus.STOPPED, channel="cli")
        db.set_ticket(conn, "PROJ-4", root, title="Tidy the CLI help")
        # The earlier notice lapsed, and is left out: PROJ-1's PR is not observed fresh, so it shows no check to hold.
        conn.executemany(
            "INSERT INTO notices (body, set_at, channel, lapses_at) VALUES (?, ?, 'cli', ?)",
            [
                ("The registry is down.", stamp("08:00"), stamp("08:30")),
                ("CI is down for maintenance until noon.", stamp("09:00"), stamp("12:00")),
            ],
        )
    with clock("09:20"):
        db.finish_run(conn, "runs", split, RunStatus.DONE, None)
        question = db.insert_run(
            conn,
            tick_id=earlier,
            key="PROJ-4",
            kind="implement",
            branch="agent/PROJ-4-help",
            slots=[slot(4)],
            runs_dir=runs_dir,
            private=True,
        )
    with clock("09:30"):
        db.finish_run(conn, "runs", question, RunStatus.BLOCKED, None)
        db.insert_message(
            conn,
            conversation.TICKET,
            "PROJ-4",
            source="worker",
            kind="question",
            channel="run",
            run_id=question,
            body="Should `--help` list the hidden commands?",
        )
    with clock("09:40"):
        db.finish_run(conn, "runs", implement, RunStatus.DONE, None)
        # Its ci cursor names the run a worker had, by its journal number: the block says which run that is.
        db.set_unit(
            conn,
            "PROJ-1",
            root,
            "repo",
            phase="ci_red",
            pr_url=PR,
            cursors={"ci": str(item_numbers.take(conn, NumberedItem.CHECK_RUN, PR, 5551, at=db.now()))},
        )
        # The overseer keeps it, naming the check run the notice held (DESIGN §37): the block lists it so.
        decide(
            conn,
            earlier,
            "PROJ-1",
            "attention:notice_rerun",
            "build failed during the notice; rerun it",
            repo="repo",
            item=item_numbers.take(conn, NumberedItem.CHECK_RUN, PR, 5551, at=db.now()),
        )
        # The operator sent a run's reply to a review comment through canopy: the block names it by id (DESIGN §29).
        conn.execute(
            "INSERT INTO drafts (run_id, number, ticket_key, kind, repo, pr_url, comment_id, stance, status, basis, "
            "created_at, sent_at, sent_comment_id, sent_review_id, sent_url) VALUES "
            "(?, 1, 'PROJ-1', 'thread', 'repo', ?, 501, 'changed', 'sent', 'x', 'x', 'x', 9001, 9000, 'u')",
            (implement, PR),
        )
        # Its head had a clean review: the block says no review is owed until a new head (#2448).
        reviewed_at_head(conn, earlier, canopy_env.state_dir / "reviews")
    with clock("09:45"):
        fix = db.insert_run(
            conn,
            tick_id=earlier,
            key="PROJ-1",
            kind="resume",
            branch="agent/PROJ-1-retry",
            slots=[slot(1)],
            runs_dir=runs_dir,
            reasons=("ci", "review"),
        )
    with clock("09:50"):
        db.finish_run(conn, "runs", fix, RunStatus.DONE, None)
        policy.grant(conn, ctx.config, "PROJ-1", "resume", repo="repo", runs=1)
        db.insert_message(
            conn,
            conversation.TICKET,
            "PROJ-1",
            source="operator",
            kind="reply",
            channel="cli",
            body="Keep the retry count at three.",
        )
        db.finish_tick(conn, earlier, TickStatus.OK, "")
    with clock("09:55"):
        # PROJ-2 is being implemented now.
        db.set_ticket(conn, "PROJ-2", root, title="Add a dark mode", phase=Phase.RUNNING)
        db.insert_run(
            conn,
            tick_id=earlier,
            key="PROJ-2",
            kind="implement",
            branch="agent/PROJ-2-dark",
            slots=[slot(2)],
            runs_dir=runs_dir,
        )
    with clock("10:00"):
        # The harness decided PROJ-2 before the overseer: the block names it, and lists it no more (DESIGN §37). Its
        # derivation found PROJ-7's unit conflicted, a row enabled here as a measurement would: the harness resumes it
        # after the overseer.
        tick_id = tick_deciding(conn, root, "PROJ-2")
        derive_conflicted(conn, tick_id, "PROJ-7")

    leased = [
        pools.Slot(
            name="repo-2",
            path=canopy_env.root / "slots" / "repo-2",
            status="leased",
            lease_id="lease-2",
            lease_holder=f"{pools.HOLDER_PREFIX}PROJ-2",
            leased_at=stamp("09:55"),
        ),
    ]
    return ctx, tick_id, leased


def test_the_state_block_shows_a_time_to_the_minute_and_text_as_written(canopy_env: CanopyEnv) -> None:
    """A journal time drops its seconds, never rounding up; a text that holds one keeps it as it was written."""
    ctx = context(canopy_env)
    said = "CI is down until 2026-10-16T11:59:59.999Z."
    ctx.conn.execute(
        "INSERT INTO notices (body, set_at, channel, lapses_at) VALUES (?, ?, 'cli', ?)",
        (said, f"{DAY}T09:41:59.999Z", stamp("12:00")),
    )
    with clock("10:00"):
        tick_id = db.start_tick(ctx.conn, dry_run=False)
    block = rendered(canopy_env, ctx, tick_id, dry_run=False, running=0, leased=[])
    state = json.loads(block.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert state["notices"] == [
        {"text": said, "set_at": f"{DAY}T09:41Z", "until": f"{DAY}T12:00Z", "in_force": True},
    ]
    assert state["now"] == f"{DAY}T10:00Z"


def prompts(env: CanopyEnv, *names: str) -> None:
    """Write a prompt for each chore of `names`, where `chore_toml` names it."""
    for name in names:
        prompt = env.home / "chores" / f"{name}.md"
        prompt.parent.mkdir(exist_ok=True)
        prompt.write_text(f"# {name}\n")


def test_a_review_query_not_read_fresh_keeps_no_pr_of_no_ticket(scenario: Scenario, connector_state: Path) -> None:
    """The overseer runs no query itself (DESIGN §39): nothing it might find is kept."""
    vcs = {"kind": "vcs", "cmd": "connector github", "timeout_minutes": 1}
    jira = {"kind": "tracker", "cmd": "connector jira", "timeout_minutes": 1}
    scenario.configures("private", connect={"sources": {"github": vcs, "jira": jira}})
    scenario.configures("private", review={"query": "is:pr review-requested:@me"})
    with in_tick(scenario.conn, ends_ok=True) as tick_id:
        scenario.conn.execute(
            "INSERT INTO review_runs (tick_id, pr_url, sha, started_at, ended_at, status, log_path) "
            "VALUES (?, ?, 'abc1234', ?, ?, 'done', 'x')",
            (tick_id, PR, db.now(), db.now()),
        )
    # The `vcs` source does not read the review query to its end.
    connector_state.write_text(json.dumps({"github": {"end": {"repositories": ["repo"]}}}))
    scenario.tick()
    assert scenario.state()["observations"]["review_query"]["observed"] == "stale"
    assert [pr["url"] for pr in scenario.state()["reviews"].get("prs", [])] == []


def reviewed_at_head(conn: sqlite3.Connection, tick_id: int, logs_dir: Path) -> None:
    """Give PROJ-1's PR a clean review at HEAD, and its read at HEAD, an hour old."""
    review = review_runs.insert_review_run(
        conn,
        tick_id=tick_id,
        pr_url=PR,
        sha=HEAD,
        ticket="PROJ-1",
        repo="repo",
        purpose="own",
        logs_dir=logs_dir,
    )
    clean = {"status": "done", "verdict": "clean", "impact": "normal", "summary": "Nothing found."}
    db.finish_run(conn, "review_runs", review, ReviewRunStatus.DONE, json.dumps(clean))
    records.insert(
        records.ObservedPr,
        url=PR,
        repository="acme/repo",
        number=7,
        head_sha=HEAD,
        draft=False,
        observed_at=stamp("09:00"),
        labels="[]",
    ).run(conn)


def derive_conflicted(conn: sqlite3.Connection, tick_id: int, key: str) -> None:
    """Record that tick `tick_id` derived `key` a fresh candidate holding no row, and its unit in `repo` conflicted."""
    conflicted = [
        phases.Derived(key, None, (), candidate=True, closed=False),
        phases.Derived(key, "repo", (Phase.CONFLICTED,)),
    ]
    phases.record(conn, tick_id, conflicted)


def context(env: CanopyEnv) -> Context:
    ws = workspace.load(env.root)
    return Context(
        config=config.load(env.root, env.user_file),
        conn=env.journal(),
        runner=procs.SubprocessRunner(),
        ws=ws,
    )


@contextmanager
def clock(hhmm: str) -> Iterator[None]:
    """Until the block ends, the journal records every time it writes as `hhmm` on the snapshots' day."""
    with mock.patch.object(db, "now", autospec=True, return_value=stamp(hhmm)):
        yield


def tick_deciding(conn: sqlite3.Connection, root: str, key: str) -> int:
    """Start a dry-run tick in which the harness decided `key`, a worker of which is running, and return its id."""
    tick_id = db.start_tick(conn, dry_run=True)
    why = f"{Phase.RUNNING}: {harness.ROWS[Phase.RUNNING].why}"
    harness.record(conn, tick_id, root, [harness.Decision(key, Phase.RUNNING, "wait", why)])
    return tick_id


def stamp(hhmm: str) -> str:
    return f"{DAY}T{hhmm}:00.000Z"


def decide(
    conn: sqlite3.Connection,
    tick_id: int,
    key: str,
    action: str,
    rationale: str,
    *,
    repo: str | None = None,
    chore: str | None = None,
    pr: str | None = None,
    item: int | None = None,
) -> None:
    """Record a decision at the clock's time: the schema's default is the real one; with `item`, a kept item's."""
    kept = item is not None
    decision = db.record_decision(
        conn,
        tick_id,
        key,
        action,
        rationale,
        repo=repo,
        chore=chore,
        pr=pr,
        kept=kept,
        item=item,
    )
    conn.execute("UPDATE decisions SET created_at = ? WHERE id = ?", (db.now(), decision))


def slot(n: int) -> db.RunSlot:
    return db.RunSlot(
        repo="repo",
        slot_path=Path(WORKSPACE) / "slots" / f"repo-{n}",
        lease_id=f"lease-{n}",
        lease_holder=f"{pools.HOLDER_PREFIX}PROJ-{n}",
        base_branch="main",
    )


def rendered(
    env: CanopyEnv,
    ctx: Context,
    tick_id: int,
    *,
    dry_run: bool,
    running: int,
    leased: list[pools.Slot],
) -> str:
    """The tick's state block, with its JSON indented so a change to it is a readable diff, and the root replaced."""
    capacity = reconcile.Capacity(max_workers=ctx.config.capacity.max_workers, running=running)
    block = tick.state_block(
        ctx,
        tick_id=tick_id,
        dry_run=dry_run,
        now=NOW,
        reconciled=reconcile.Reconciled(capacity, {"repo": leased}),
    )
    return indented(block).replace(str(env.root), WORKSPACE)


def indented(text: str) -> str:
    """`text` with the JSON of each fenced block in it indented, so a change to it is a readable diff."""
    head, *blocks = text.split("```json\n")
    found = [head]
    for block in blocks:
        compact, tail = block.split("\n```", 1)
        found.append(f"```json\n{json.dumps(json.loads(compact), indent=2, ensure_ascii=False)}\n```{tail}")
    return "".join(found)
