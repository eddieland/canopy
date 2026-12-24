"""Helpers the tests share: ticks and the journal, scripting the fake agents, and running canopy in this process.

A helper more than one test module uses lives here, or in `web_helpers.py` or `review_helpers.py`, never in a test
module: a test module imports from no other (`test_layers.py`). Fixtures live in the conftest files.
"""

import io
import itertools
import json
import os
import re
import shlex
import sqlite3
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, Literal, NamedTuple, TypedDict, Unpack, cast
from unittest import mock

from rich.console import Console

from canopy.cli.main import main
from canopy.core import (
    agent_env,
    checklist_answers,
    config,
    connector_runs,
    db,
    epics,
    git_tools,
    observe,
    plans,
    prompts,
    recorded_runs,
    records,
    replies,
    runtime_sessions,
    sql,
    workspace,
)
from canopy.core.checklist_answers import Answer
from canopy.core.context import Context
from canopy.core.vocab import (
    CheckConclusion,
    ConnectorRunStatus,
    ItemAnswer,
    PrState,
    ResumeReason,
    ReviewItem,
    ReviewState,
    RunKind,
    RunStatus,
    SourceKind,
    TicketState,
    TickStatus,
)
from canopy.infra import logs, procs, resources
from canopy.loop import connectors, mcp, spawns
from canopy.runs import drafted, epic_starts
from canopy.runtime.implementation import Version
from canopy.runtime.report import SessionPage, SessionSpend
from tests.conftest import FAKES_DIR, TRACKER_CMD, TRACKER_SOURCE, CanopyEnv, GitPool, Journals, git

KEY: Final = "PROJ-1"
#: A plan as a planner writes one, for a test that needs any.
PLAN: Final = "# Plan\n\n## api\n\nAdd the endpoint.\n"
#: The prompt `prompted` gives its plan's planner.
PLAN_PROMPT: Final = "You are planning PROJ-1.\n\nThe operator said: keep it small.\n"
#: The branch an `implement` of KEY with slug `work` pushes.
BRANCH: Final = f"agent/{KEY}-work"
#: The label the test operator's tickets carry (`user_toml`).
LABEL: Final = "agent-ready-tester"
#: How long each attempt at a model list took, as a refusal of the model says it (`untimed`).
_TOOK_RE: Final = re.compile(r"which took ([\d, and]+) seconds")
#: The PR WORKER_DONE reports, as a URL that names no PR, so no source reads it.
WORKER_PR: Final = "https://example.test/pr/1"
#: A `done` worker's result in the tests' workspace of one repository, `repo`, as its `result` call reports it.
WORKER_DONE: Final = json.dumps({"status": "done", "branch": BRANCH, "prs": {"repo": WORKER_PR}, "summary": "did it"})
#: The PR a worker that sends drafts opens (`sends_drafts`).
DRAFTS_PR: Final = "https://github.com/acme/api/pull/7"
#: A PR the tests' `vcs` source reads, open with nothing on it, unless a test's GitHub state says otherwise. A ticket
#: with a unit at it reaches the overseer; one at WORKER_PR is the harness's `wait` instead (DESIGN §39).
READ_PR: Final = "https://github.com/acme/repo/pull/1"
#: Why the harness waits on a candidate with a unit at WORKER_PR.
UNOBSERVED: Final = (
    f"unobserved: {WORKER_PR} is not a PR's URL, so it is not observed; no source reads it, so it waits until the "
    "operator forgets the ticket's work"
)
#: What the harness's `unobserved_pr` item says of KEY's unit in `repo` at WORKER_PR.
UNOBSERVED_ITEM: Final = (
    f"{KEY} in repo names {WORKER_PR} as its PR, which is not a PR's URL, so no source reads it and the ticket waits; "
    f"`canopy forget {KEY}` drops its work, and its next implement starts over"
)
#: The `trust` keys of the private file that hold a worker's drafts for the operator to approve:
#: `scenario.configures("private", trust=APPROVE)`.
APPROVE: Final = {"review_replies": "approve"}
#: The tests' `tracker` source, as the user file names it (`tests.conftest.TRACKER_TOML`).
TRACKER: Final = {"kind": "tracker", "cmd": TRACKER_CMD}
#: The `connect` keys of a source that posts to the tracker, for drafts on a ticket.
#: The private file's sources replace the user file's whole, so they name the tests' tracker source again.
TRACKER_POSTS: Final = {"sources": {TRACKER_SOURCE: {**TRACKER, "post_cmd": "canopy-post-github"}}}
#: An epic's plan as its planner writes one: a requirement, a contract, and the one entry that covers and provides them.
EPIC_PLAN: Final = """\
# Epic: sessions

## Goal

Sessions survive a restart.

## Requirements

- **R1.** Sessions survive a restart of the API.

## Contracts

- **C1.** The store's read interface. Provided by B1.

## Breakdown

### B1. Move the store

- Covers: R1
- Provides: C1
- Uses: none
- Repositories: repo
- After: none
- Trivial: no

## Decisions

## Out of scope
"""
#: What a blocked worker asks (`blocked_result`).
QUESTION: Final = "Should the button be red or blue?"
#: The last line an overseer prints when it has finished its tick.
TICK_DONE: Final = "CANOPY_TICK_DONE"
#: Above Linux's largest pid_max, so never a live process.
DEAD_PID: Final = 4_194_305
#: A value for every placeholder the worker prompts take.
PROMPT_VALUES: Final = {
    "KEY": "PROJ-1",
    "SLOT": "/pool/1/repo",
    "BRANCH": "agent/PROJ-1-work",
    "BASE": "main",
    "STACKING": "This ticket is not stacked on another ticket's branch.",
    "TRACKER_PROVIDER": "jira",
    "NEEDS_HUMAN_LABEL": "needs-human",
    "TIMEOUT_MINUTES": "45",
    "ATTEMPT": "1",
    "MAX_ATTEMPTS": "2",
    "PR_URL": "https://example.test/pr/1",
    "REPOSITORIES": "This run works in one repository:\n- `repo` at `/pool/1/repo`: branch `agent/PROJ-1-work`",
    "PRS": '{"repo":"<url or null>"}',
    "PR_TITLES": '{"repo":"<its title or null>"}',
    "CONTEXT": None,
    "AUTHORIZED_REPLIERS": "`alice`",
    "LABELS": "`agent-ready-alice`",
    "REQUEST": "10234",
    "MAP": "/ws/MAP.md",
    "WORKER_COMMENT": "starts with `CANOPY:` outside any quote",
    "MARK_COMMENTS": "In every comment and reply you post, start it with `CANOPY:` and a space.",
    "OPEN_PR": "Open each PR through the GitHub MCP.",
    "TRUSTED_REVIEWERS": "`octocat`",
    "OPERATOR_MESSAGES": None,
    "PREVIOUS_RUNS": None,
    "REVIEW_FINDINGS": None,
    "REVIEW_ANSWERS": "",
    "CHECKLIST": "",
    "PLAN": None,
    "REASONS": "- `review`: review comments to address.",
    "FOLLOW_UPS": prompts.follow_ups(5, ["repo"], needs_human="needs-human", labels=["agent-ready-alice"]),
    "SPLIT": prompts.SPLIT_ADVICE,
    # How comments reach GitHub under `trust.review_replies = "post"`, the text the prompts held before (DESIGN §29).
    **replies.posted_values("In every comment and reply you post, start it with `CANOPY:` and a space.", "needs-human"),
}
#: A private ticket's worker prompts take the same, but for how they file follow-ups (DESIGN §18, §22).
PRIVATE_PROMPT_VALUES: Final = {
    **PROMPT_VALUES,
    "FOLLOW_UPS": prompts.follow_ups(
        5,
        ["repo"],
        needs_human="needs-human",
        labels=["agent-ready-alice"],
        private=True,
    ),
}


# Ticks and the journal


#: The operator's home, where `permission_rules` expands a pattern's `~/`.
OPERATOR_HOME: Final = "/home/op"


def permission_rules(definition: str) -> list[tuple[str, str, str]]:
    """The definition's permission rules as OpenCode's `Permission.fromConfig` makes them, in order.

    Each is (permission, path pattern, action): a scalar is its permission's rule for `*`, and a table one rule per
    pattern, with a leading `~/` expanded to `OPERATOR_HOME`, as OpenCode expands it to the operator's home. Only the
    frontmatter's two levels canopy writes are read, not YAML in general.
    """
    frontmatter = definition.split("---")[1]
    rules: list[tuple[str, str, str]] = []
    section = ""
    inside = False
    for line in frontmatter.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line.startswith("permission:"):
            inside = True
            continue
        if not inside or not line.startswith("  "):
            inside = inside and line.startswith("  ")
            continue
        key, _, value = stripped.rpartition(":") if stripped.startswith('"') else stripped.partition(":")
        key, value = key.strip().strip('"'), value.strip()
        if line.startswith("    "):
            rules.append((section, OPERATOR_HOME + key.removeprefix("~") if key.startswith("~/") else key, value))
        elif value:
            rules.append((key, "*", value))
        else:
            section = key
    return rules


def present[T](value: T | None) -> T:
    """`value`, failing the test if it is None: what a lookup returns when the test knows the row is there."""
    assert value is not None
    return value


@contextmanager
def in_tick(conn: sqlite3.Connection, *, dry_run: bool = False, ends_ok: bool = False) -> Iterator[int]:
    """Start a tick and act inside it, as the overseer does: CANOPY_TICK_ID names it until the block ends.

    The tick has read the journal as it stands, as a real one has before its overseer runs, so every message sent before
    the block was shown to it. With `ends_ok`, it ends ok as the block does, as one whose overseer finished; without it,
    it is still running.
    """
    tick_id = db.start_tick(conn, dry_run=dry_run)
    db.set_tick_read(conn, tick_id)
    with mock.patch.dict(os.environ, {"CANOPY_TICK_ID": str(tick_id)}):
        yield tick_id
        if ends_ok:
            db.finish_tick(conn, tick_id, TickStatus.OK, "test")


def sources(**more: Mapping[str, object]) -> dict[str, object]:
    """The `connect` keys of the tests' `tracker` source and the sources `more` names, for the private file.

    Its `connect.sources` replaces the user file's whole, so a test's sources there name the tracker source again:
    config requires one (DESIGN §30).

    Returns:
        `{"sources": ...}`, for `configures("private", connect=...)`.
    """
    return {"sources": {TRACKER_SOURCE: TRACKER, **more}}


def tracker_holds(conn: sqlite3.Connection, *keys: str) -> None:
    """The tests' tracker holds `keys`, KEY if none, and the sources read them now, as a tick's do (DESIGN §6).

    Config requires a `tracker` source (DESIGN §30), and a dispatch rests on its fresh read of the ticket and, the
    `vcs` source running beside it, of the repositories' branches (§35, §39). The tests' workspaces run the fake
    connector as theirs, `connector --labeled`, which holds every ticket it is asked open and labeled. Each key is
    touched into the journal first, as the query's record would, so the source is asked for it. The `vcs` source reads
    too unless a run of it read whole within `connect.max_age_minutes`, so a test that scripts GitHub to hang or fail
    from a run on reads it once before it does. A test that configures a tracker of its own reads nothing here: its
    world is what it scripts.
    """
    root = Path.cwd()
    cfg = config.load(root)
    source = cfg.connect.tracker()
    if "--labeled" not in config.notify_words(source.cmd):
        return
    ctx = Context(config=cfg, conn=conn, runner=procs.SubprocessRunner(), ws=workspace.load(root))
    with db.transaction(conn):
        for key in keys or (KEY,):
            db.touch_ticket(conn, key, ctx.repo)
    log = logs.for_tick(None)
    # The fakes first on PATH, as `fakes_on_path` puts them, for a test that runs no fake itself.
    with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([str(FAKES_DIR), os.environ.get("PATH", "")])}):
        observe.observe(conn, cfg, ctx.runner, source, connectors.tracker_request(ctx), log=log)
        if not _vcs_read_lately(conn, cfg.connect.max_age_minutes):
            vcs, request = cfg.connect.vcs(), connectors.vcs_request(ctx)
            observed = observe.observe(conn, cfg, ctx.runner, vcs, request, log=log)
            name = config.DEFAULT_SOURCE
            connector_runs.record(conn, None, name=name, source=vcs, request=request, observed=observed)


def _vcs_read_lately(conn: sqlite3.Connection, minutes: int) -> bool:
    since = db.format_time(datetime.now(UTC) - timedelta(minutes=minutes))
    query = records.select(records.ConnectorRun).where(
        "kind = ? AND status = ? AND ended_at >= ?",
        SourceKind.VCS,
        ConnectorRunStatus.OK,
        since,
    )
    return bool(query.all(conn))


def tracker_unlabels(state: Path, *keys: str) -> None:
    """The tests' tracker holds `keys` open with no label from its next read on, as a follow-up is filed (DESIGN §18).

    `state` is the `connector_state` fixture's file, which this replaces: the `tracker` source answers for `keys` so,
    and holds every other ticket labeled, as before.
    """
    none: list[dict[str, str]] = []
    lines = [{"kind": "ticket", "key": key, "title": key, "state": "open", "labels": none} for key in keys]
    state.write_text(json.dumps({TRACKER_SOURCE: {"lines": lines}}))


def check_fails(github_state: Path, *urls: str) -> None:
    """Make the fake GitHub hold each PR of `urls`, READ_PR if none, with a failed check at its head.

    That is work for the overseer, so it is listed the PR's ticket: one whose PR is green is the harness's (DESIGN §37).
    """
    failed = {"name": "unit-tests", "status": "completed", "conclusion": "failure", "run_id": 77}
    github_state.write_text(json.dumps({"prs": {url: {"checks": [failed]} for url in urls or (READ_PR,)}}))


def tick_starts(runner: procs.Runner | None = None, *, tick_id: int | None = None) -> None:
    """Start the runs a tick recorded, as the tick does once its overseer's run has ended (DESIGN §40).

    The tick is `tick_id`, or the one `in_tick` holds open if None. Only the overseer's runs: the harness's own
    dispatches are the tick's to make. `runner` starts them, a real one if None.
    """
    if tick_id is None:
        tick_id = int(os.environ["CANOPY_TICK_ID"])
    with mcp.opened(runner or procs.SubprocessRunner(), Path.cwd()) as ctx:
        for recorded in recorded_runs.of_tick(ctx.conn, tick_id):
            spawns.start(ctx, recorded)


@contextmanager
def in_run(run_id: int | str) -> Iterator[None]:
    """Act inside run `run_id`, as its agent does: CANOPY_RUN_ID names it until the block ends."""
    with mock.patch.dict(os.environ, {"CANOPY_RUN_ID": str(run_id)}):
        yield


def seen(conn: sqlite3.Connection, env: CanopyEnv, *keys: str) -> None:
    """Record `keys`, KEY if none, as tickets an earlier tick saw: canopy knows them, and the state block shows them."""
    with db.transaction(conn):
        for key in keys or (KEY,):
            db.touch_ticket(conn, key, str(env.root))


@contextmanager
def granted_meanwhile(
    conn: sqlite3.Connection,
    owner: object,
    reads: str,
    insert: str,
    *params: object,
) -> Iterator[list[str]]:
    """Patch `owner.reads`, a read of a grant's limit on `conn`, to try `insert`, another grant, just before it reads.

    The other grant's connection waits for no lock, so it is `locked` out when the read is inside the write transaction
    of the grant under test, as it must be (#341), and `committed` between that grant and its limit when it is not.
    Yields what each try did.
    """
    [(path,)] = conn.execute("SELECT file FROM pragma_database_list WHERE name = 'main'").fetchall()
    real = getattr(owner, reads)
    tried: list[str] = []

    def meanwhile(*args: object, **kwargs: object) -> object:
        other = sqlite3.connect(path, autocommit=True, timeout=0)
        try:
            other.execute(insert, params)
            tried.append("committed")
        except sqlite3.OperationalError as e:
            tried.append("locked" if "locked" in str(e) else str(e))
        finally:
            other.close()
        return real(*args, **kwargs)

    with mock.patch.object(owner, reads, autospec=True, side_effect=meanwhile):
        yield tried


def decisions(conn: sqlite3.Connection, tick_id: int) -> list[tuple[str, str]]:
    """Each decision the tick recorded, as (action, rationale)."""
    return [(d.action, d.rationale) for d in db.decisions_for_tick(conn, tick_id)]


def context(env: CanopyEnv, runner: procs.Runner | None = None) -> Context:
    """The context `canopy` builds in `env`'s workspace, over its journal, unmigrated."""
    cfg = config.load(env.root, env.user_file)
    ws = workspace.load(env.root)
    workspace.ensure_state_dir(ws.state_dir)
    logs.configure(ws.state_dir)
    conn = env.journal(migrate=False)
    return Context(config=cfg, conn=conn, runner=runner or procs.SubprocessRunner(), ws=ws)


def operator(*args: str) -> int:
    """Run one of the operator's commands, from the operator's shell: outside any tick or run."""
    with mock.patch.dict(os.environ):
        os.environ.pop("CANOPY_TICK_ID", None)
        return main(list(args))


def epic_planning(env: CanopyEnv) -> int:
    """Submit an epic and start its plan run, left running, as the tick starts one: return the run's id.

    The run is claimed by this process, so it reads as running, and holds a slot of `repo`, until the test ends.
    """
    assert operator("epic", "submit", "Move sessions to the new store.") == 0
    ctx = inline_context(env)
    with in_tick(ctx.conn) as tick_id:
        [started] = epic_starts.start_due(ctx, tick_id, logs.for_tick(tick_id))
    return started.run_id


def epic_planned(env: CanopyEnv, plan: str, epic_id: int = 1) -> int:
    """Have epic `epic_id`'s next plan run, as a live tick starts one, write `plan`: return the run's id.

    The epic is already submitted, and due a plan run: just submitted, or replied to since its last.
    """
    ctx = inline_context(env)
    with in_tick(ctx.conn) as tick_id:
        started = epic_starts.start_due(ctx, tick_id, logs.for_tick(tick_id))
    [run_id] = [s.run_id for s in started if s.epic_id == epic_id]
    with planner_does(plan=plan):
        assert main(["_epic", str(run_id)], runner=InlineRunner()) == 0
    return run_id


def epic_approved(env: CanopyEnv, plan: str = EPIC_PLAN) -> int:
    """Submit epic:1, record `plan` as its plan as its planner's run would, and approve it: return the plan's id.

    No planner runs, so the test needs no pool: `epic_planned` is for a test that needs the run itself.
    """
    assert operator("epic", "submit", "Move sessions to the new store.") == 0
    epic_proposed(env, plan)
    assert operator("plan", "epic:1", "--approve") == 0
    return present(epics.approved_plan(inline_context(env).conn, 1)).id


def epic_proposed(env: CanopyEnv, plan: str, epic_id: int = 1) -> None:
    """Record `plan` as epic `epic_id`'s newest, `proposed`, as its planner's run would, with no planner run."""
    ctx = inline_context(env)
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    run = records.insert(
        records.EpicRun,
        epic_id=epic_id,
        tick_id=tick_id,
        desk_path=str(env.root / "desks" / f"epic-{epic_id}"),
        started_at=db.now(),
        status=RunStatus.DONE,
        log_path=str(env.root / f"epic-{epic_id}.log"),
    )
    run_id = db.rowid(run.run(ctx.conn))
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")
    epics.record_plan(ctx.conn, epic_id, run_id, epics.write_plan(ctx.state_dir, epic_id, run_id, plan))


def running_run(ctx: Context, key: str, *, private: bool = True) -> int:
    """Record a run of `key` that is still running, in a tick of its own, and return its id."""
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    db.touch_ticket(ctx.conn, key, ctx.repo)
    run_id = db.insert_run(
        ctx.conn,
        tick_id=tick_id,
        key=key,
        kind="implement",
        branch=f"agent/{key}-work",
        slots=[],
        runs_dir=ctx.state_dir / "runs",
        private=private,
    )
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")
    return run_id


def live_run(env: CanopyEnv, ctx: Context, key: str) -> int:
    """Record a running run of `key` whose own process is alive: this one, holding no lifelock.

    Returns:
        The run's id.
    """
    env.journal()  # migrated, as the loop would, so the run can be recorded before it starts
    run_id = running_run(ctx, key)
    assert db.claim_run(ctx.conn, "runs", run_id, os.getpid())
    return run_id


def minute(stamp: str) -> str:
    """`stamp`, a time the journal wrote, as the overseer's state block shows it: to the minute, its seconds dropped."""
    return f"{db.parse_time(stamp):%Y-%m-%dT%H:%M}Z"


def earlier(now: datetime, days: float, hours: float = 0) -> str:
    """The time `days` and `hours` before `now`, as the journal writes it."""
    return db.format_time(now - timedelta(days=days, hours=hours))


def answered(conn: sqlite3.Connection, started: str, repo: str, *, key: str = "PROJ-1", **answers: ItemAnswer) -> int:
    """A worker run of `key` that started at `started` and answered `repo`'s items as `answers` says, `_` for `-`."""
    db.touch_ticket(conn, key, "/ws")
    tick_id = db.start_tick(conn, dry_run=False)
    run_id = db.insert_run(conn, tick_id=tick_id, key=key, kind="implement", branch="", slots=[], runs_dir=Path())
    records.update(records.Run).set(started_at=started).where("id = ?", run_id).run(conn)
    given = [
        Answer(repo, item.replace("_", "-"), a, "Its reason." if a is ItemAnswer.HELD else None)
        for item, a in answers.items()
    ]
    checklist_answers.record(conn, run_id, checklist_answers.Checked(answers=tuple(given)))
    return run_id


def journal_of_answers(conn: sqlite3.Connection, now: datetime) -> None:
    """Three runs in `api` and one in `web` over the last days, and one in `api` before a week's window."""
    a = ItemAnswer
    answered(conn, earlier(now, 9), "api", general_types=a.HELD, newspaper=a.HELD, doc_comments=a.HELD)
    answered(conn, earlier(now, 2), "api", general_types=a.PASSED, newspaper=a.HELD, doc_comments=a.UNANSWERED)
    answered(conn, earlier(now, 1), "api", general_types=a.FIXED, newspaper=a.NOT_APPLICABLE, doc_comments=a.PASSED)
    answered(conn, earlier(now, 0), "web", no_any=a.HELD)
    answered(conn, earlier(now, 0), "api", general_types=a.PASSED, newspaper=a.FIXED, doc_comments=a.UNASKED)


def check_ran(conn: sqlite3.Connection, pr: str, head: str, name: str, conclusion: CheckConclusion, at: str) -> None:
    """A check run of `pr` at `head` a source observed completed at `at`, its id the next on its host."""
    [(count,)] = sql.execute(conn, sql.select("count(*)").from_("observed_check_runs")).fetchall()
    records.insert(
        records.ObservedCheckRun,
        pr_url=pr,
        run_id=1000 + int(count),
        name=name,
        head_sha=head,
        conclusion=conclusion,
        observed_at=at,
    ).run(conn)


def observed_pr(
    conn: sqlite3.Connection,
    url: str,
    *,
    ready_at: str | None = None,
    review_requested_at: str | None = None,
    merged_at: str | None = None,
) -> None:
    """The reader's read of `url`, authored by `op`, with GitHub's times where given: none, as one read before."""
    records.insert(
        records.ObservedPr,
        url=url,
        repository="acme/web",
        number=int(url.rsplit("/", 1)[-1]),
        state=PrState.OPEN if merged_at is None else PrState.MERGED,
        draft=False,
        author="op",
        observed_at=db.format_time(datetime.now(UTC)),
        created_at=ready_at,
        ready_at=ready_at,
        review_requested_at=review_requested_at,
        merged_at=merged_at,
    ).run(conn)


def feedback_left(
    conn: sqlite3.Connection,
    url: str,
    author: str,
    at: str,
    state: ReviewState | None = None,
    *,
    bot: bool = False,
    body: str = "b",
    thread: str | None = None,
) -> None:
    """A review of `url` in `state` by `author` at `at`, or a comment without a state, on `thread` or one of its own."""
    [(count,)] = sql.execute(conn, sql.select("count(*)").from_("observed_reviews")).fetchall()
    records.insert(
        records.ObservedReview,
        pr_url=url,
        item=ReviewItem.COMMENT if state is None else ReviewItem.REVIEW,
        id=100 + int(count),
        author=author,
        bot=bot,
        state=state,
        created_at=at,
        body=body,
        thread_id=None if state is not None else thread or f"t{count}",
        observed_at=at,
    ).run(conn)


def worker_ran(
    conn: sqlite3.Connection,
    kind: RunKind,
    started: str,
    *,
    key: str = "PROJ-1",
    status: RunStatus = RunStatus.DONE,
    prs: Mapping[str, str] | None = None,
    reasons: Iterable[ResumeReason] = (),
    cost: float | None = None,
    plan_id: int | None = None,
) -> int:
    """A worker run on `key` that started at `started`, whose result named `prs`, for `reasons`; its id.

    `plan_id` is the approved plan it follows.
    """
    db.touch_ticket(conn, key, "/ws")
    tick = records.insert(records.Tick, started_at=started, dry_run=0).run(conn).lastrowid
    result = None if prs is None else json.dumps({"summary": "s", "prs": dict(prs)})
    run = records.insert(
        records.Run,
        tick_id=present(tick),
        ticket_key=key,
        kind=kind,
        branch=f"agent/{key}",
        started_at=started,
        status=status,
        result_json=result,
        log_path="l",
        cost_usd=cost,
        plan_id=plan_id,
    ).run(conn)
    run_id = present(run.lastrowid)
    for reason in reasons:
        records.insert(records.RunReason, run_id=run_id, reason=reason).run(conn)
    return run_id


def kicked(conn: sqlite3.Connection, run_id: int, from_head: str, to_head: str, at: str) -> None:
    """A flaky kick of web's `agent/PROJ-1` from `from_head` to `to_head` that run `run_id` made at `at`."""
    records.insert(
        records.FlakyKick,
        run_id=run_id,
        repo="web",
        branch="agent/PROJ-1",
        from_head=from_head,
        to_head=to_head,
        kicked_at=at,
    ).run(conn)


@contextmanager
def in_zone(zone: str) -> Iterator[None]:
    """This machine's local time is `zone`, an IANA name, while the block runs, and UTC again after it."""
    try:
        with mock.patch.dict(os.environ, {"TZ": zone}):
            time.tzset()
            yield
    finally:
        time.tzset()


def spans(path: Path) -> list[dict[str, Any]]:
    """Each span in a traces file, in the order written, with its attributes and its events' as plain dicts of values.

    A span with no events has an empty list of them.
    """
    return [
        {
            **span,
            "attributes": _attribute_values(span["attributes"]),
            "events": [{**e, "attributes": _attribute_values(e["attributes"])} for e in span.get("events", [])],
        }
        for line in path.read_text().splitlines()
        for resource in json.loads(line)["resourceSpans"]
        for scope in resource["scopeSpans"]
        for span in scope["spans"]
    ]


def points(path: Path) -> list[tuple[str, dict[str, object], dict[str, Any]]]:
    """Each point in a metrics file, in the order written: its metric's name, its labels, and the point."""
    found: list[tuple[str, dict[str, object], dict[str, Any]]] = []
    if not path.exists():
        return found
    for line in path.read_text().splitlines():
        for resource in json.loads(line)["resourceMetrics"]:
            for scope in resource["scopeMetrics"]:
                for metric in scope["metrics"]:
                    data = metric.get("sum") or metric.get("gauge") or metric.get("histogram") or {}
                    for point in data["dataPoints"]:
                        labels = {a["key"]: next(iter(a["value"].values())) for a in point["attributes"]}
                        found.append((metric["name"], labels, point))
    return found


def _attribute_values(listed: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """OTLP JSON's list of attributes, as a plain dict of their values."""
    return {a["key"]: next(iter(a["value"].values()), None) for a in listed}


def only_tick(conn: sqlite3.Connection) -> records.Tick:
    """The one tick in the journal."""
    [tick] = records.fetch_all(conn, records.Tick, sql.frag("SELECT * FROM ticks"))
    return tick


def last_tick(conn: sqlite3.Connection) -> records.Tick:
    """The tick started last."""
    return present(db.last_tick(conn))


def last_run(conn: sqlite3.Connection) -> sqlite3.Row:
    """The run recorded last."""
    return present(conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone())


type ToolRow = tuple[str, int, int, int]


def tools_of(conn: sqlite3.Connection, table: db.RunTable | Literal["ticks"], run_id: int) -> list[ToolRow]:
    """A run's tool rollup, as (tool, calls, errors, result characters), the most characters first."""
    return [(t.tool, t.calls, t.errors, t.result_chars) for t in db.run_tools(conn, table, run_id)]


def calls_of(
    conn: sqlite3.Connection,
    table: db.RunTable | Literal["ticks"],
    run_id: int,
) -> list[tuple[str, bool, str | None]]:
    """Return a run's tool calls in the order they ended, as (tool, failed, the permission that refused it)."""
    called = (
        records.select(records.RunToolCall)
        .where("run_table = ? AND run_id = ?", table, run_id)
        .order_by("position")
        .all(conn)
    )
    return [(c.tool, c.failed, c.refused) for c in called]


def tools_printed(agent_log: Path, agent: str) -> list[ToolRow]:
    """The rollup of what the fake `agent` (`canopy-worker`, ...) ran: each command a `bash` call returning its stdout.

    Its one run in `agent_log`; empty when it ran no command.
    """
    [run] = [r for r in agent_runs(agent_log) if agent in cast("list[str]", r["argv"])]
    ran = cast("list[dict[str, str]]", run["commands"])
    return [("bash", len(ran), 0, sum(len(c["stdout"]) for c in ran))] if ran else []


def slot_of(conn: sqlite3.Connection, run_id: int) -> records.RunSlot:
    """The one slot a run in one repository leased."""
    [row] = db.run_slots(conn, run_id)
    return row


def unit_of(conn: sqlite3.Connection, key: str) -> records.TicketUnit:
    """The one unit of a ticket in one repository."""
    [row] = db.units(conn, key)
    return row


def plan_file(env: CanopyEnv, run_id: int, key: str = KEY) -> Path:
    """Where the plan run `run_id` of `key` wrote its plan, in the workspace's state directory."""
    return env.state_dir / "plans" / key / f"{run_id}.md"


def plan_run(conn: sqlite3.Connection, state_dir: Path, key: str = KEY) -> int:
    """A finished run of `key` for a plan to belong to. Its kind is a placeholder: no guard reads it here."""
    db.touch_ticket(conn, key, "/ws")
    tick_id = db.start_tick(conn, dry_run=False)
    return db.insert_run(conn, tick_id=tick_id, key=key, kind="implement", branch="", slots=[], runs_dir=state_dir)


def proposed(conn: sqlite3.Connection, state_dir: Path, text: str = PLAN, key: str = KEY) -> int:
    """Write and record a plan for `key`, as `_run` does once a plan run ends `done`. Returns its run's id."""
    run_id = plan_run(conn, state_dir, key)
    plans.record(conn, key, run_id, plans.write(state_dir, key, run_id, text))
    return run_id


def plan_prompt(conn: sqlite3.Connection, run_id: int) -> Path:
    """Where a plan run's prompt is: beside its log, as dispatch writes it."""
    return Path(present(db.get_run(conn, run_id)).log_path).with_suffix(".prompt")


def prompted(conn: sqlite3.Connection, state_dir: Path, prompt: str = PLAN_PROMPT, key: str = KEY) -> int:
    """Write and record a plan for `key`, its planner's prompt beside its run's log. Returns its run's id."""
    run_id = proposed(conn, state_dir, key=key)
    plan_prompt(conn, run_id).write_text(prompt)
    return run_id


def prompt_of(env: CanopyEnv, run_id: int) -> str:
    """The prompt the run's worker was given."""
    return (env.state_dir / "runs" / f"{run_id}.prompt").read_text()


def wait_for_run(conn: sqlite3.Connection, run_id: int, timeout: float = 30) -> db.ShownRun:
    """Wait for a detached run to close its row."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = present(db.get_run(conn, run_id))
        if row.status is not RunStatus.RUNNING:
            return row
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} still running after {timeout}s")


def lifelock_left(row: records.Row, timeout: float = 30) -> bool:
    """Whether the lifelock file of a closed run is still there once its process has exited.

    The process closes its row, then removes the file, then exits, so the file is looked for only after the exit.
    """
    deadline = time.monotonic() + timeout
    values = records.columns(row)
    while procs.alive(int(values["pid"])) and time.monotonic() < deadline:
        time.sleep(0.05)
    return procs.lifelock(Path(values["log_path"])).exists()


def pool(treehouse_state: Path) -> list[dict[str, object]]:
    """Every slot the fake treehouse holds: the pool it uses without TREEHOUSE_ROOT, then each repository's."""
    state = json.loads(treehouse_state.read_text())
    slots: list[dict[str, object]] = [
        *state.get("slots", []),
        *(s for p in state.get("pools", {}).values() for s in p.get("slots", [])),
    ]
    return slots


def listed(
    state: Path,
    *lines: str,
    variants: Mapping[str, Sequence[str]] | None = None,
    fails: int = 0,
    stderr: str = "",
) -> None:
    """Have the fake `opencode models`, whose state file is `state`, print `lines`, and with `--verbose` `variants`.

    With `fails`, the list first fails that many times, printing `stderr` and exiting 1 each time.
    """
    failing = {"list_fails": fails, "stderr": stderr} if fails else {}
    state.write_text(json.dumps({"models": list(lines), "variants": dict(variants or {}), **failing}))


def lists_asked(state: Path) -> list[tuple[list[str], str]]:
    """Each list of models the fake `opencode`, whose state file is `state`, was asked for, and where it ran.

    That is 1's `models` and 2's `model.list`, each by its argv, whether it answered or failed.
    """
    log = state.with_name("opencode.jsonl")
    if not log.exists():
        return []
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    return [(e["argv"], e["cwd"]) for e in entries if e["argv"][0] == "models" or e["argv"][-1] == "model.list"]


#: Where the fake `opencode serve` says it listens.
FAKE_SERVER: Final = "http://127.0.0.1:41234"


def model_list(runtime: Version, *, variants: bool = False) -> tuple[list[str], str]:
    """How canopy asks runtime `runtime` for its models: the fake `opencode`'s argv, and what canopy says when it fails.

    OpenCode 1 lists a model's variants only with `--verbose`, which canopy asks for when a run is at one; OpenCode 2's
    one list holds them, and is asked of a server canopy starts, which is what a failing fake fails to start.
    """
    if runtime == Version.TWO:
        return ["api", "--server", FAKE_SERVER, "model.list"], "`opencode serve` exited 1; run it to see why"
    argv = ["models", "--verbose"] if variants else ["models"]
    return argv, f"`opencode {' '.join(argv)}` exited 1"


def untimed(text: str) -> str:
    """`text`, a refusal of a model whose list was asked for more than once, each attempt's seconds made `N`.

    How long each attempt took is the fake's own time, which a test cannot know.
    """
    return _TOOK_RE.sub(lambda m: f"which took {re.sub(r'\d+', 'N', m[1])} seconds", text)


def pool_statuses(treehouse_state: Path) -> list[str]:
    """The status of every slot the fake treehouse holds, in `pool`'s order."""
    return [str(s["status"]) for s in pool(treehouse_state)]


# Calling the overseer's tools, and dispatching, in this process


class Said(NamedTuple):
    """What a tool call came back with: its text, and whether it is a tool error."""

    text: str
    error: bool


class Called(NamedTuple):
    """A call an agent makes of one of canopy's tools (DESIGN §27), through the server its inline config names."""

    #: The tool, as the runtime names it: `canopy_decide`, `canopy_chore_history`, `canopy_git_diff`.
    name: str
    #: Its arguments, the fields of its request.
    arguments: Mapping[str, object]

    def __str__(self) -> str:
        """The call as a story tells it: the tool, then its arguments as JSON."""
        return f"{self.name} {json.dumps(self.arguments, default=str)}"


def calls(name: str, /, **arguments: object) -> Called:
    """The call an agent makes of canopy's tool `name`, as the runtime names it, with `arguments`."""
    return Called(name, arguments)


def overseer_calls(move: Called, *, runner: procs.Runner | None = None) -> Said:
    """Make the overseer's call `move` of one of its tools here, in this process, as `canopy _mcp` answers it.

    The server answers it as it would the overseer's: its arguments validated, the workspace the test is in opened
    afresh, and the tick CANOPY_TICK_ID names checked. `runner` runs what the call runs, such as the runtime asked for
    its models, the real one if None.

    Returns:
        What the call came back with: its text, and whether it is a tool error.
    """
    name = move.name.removeprefix(f"{mcp.SERVER}_")
    assert name in {t.name for t in mcp.TOOLS}, f"{move.name} is not one of the overseer's tools"
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": move.arguments}}
    found = runner or procs.SubprocessRunner()
    response = mcp.answer(json.dumps(request, default=str).encode(), lambda: mcp.opened(found, Path.cwd()))
    assert response is not None, move
    result = response.get("result")
    assert isinstance(result, dict), response
    [content] = cast("list[dict[str, str]]", result["content"])
    return Said(content["text"], bool(result["isError"]))


class Dispatched(NamedTuple):
    """What the overseer's `dispatch` tool did: what it said, and the decisions of the tick it ran in."""

    #: What the call came back with.
    said: Said
    #: The tick's decisions, as (action, rationale).
    decisions: list[tuple[str, str]]


def dispatch_in_tick(conn: sqlite3.Connection, move: Called, *, runner: procs.Runner | None = None) -> Dispatched:
    """In a tick of its own, make the overseer's dispatch `move` and start what it recorded; the run does not run.

    `move` is a `dispatches(...)` from `scenario_helpers.py`, or any call of `canopy_dispatch`.
    """
    runner = runner or InlineRunner()
    key = str(move.arguments["key"])
    tracker_holds(conn, key)
    with in_tick(conn) as tick_id:
        said = overseer_calls(move, runner=runner)
        tick_starts(runner, tick_id=tick_id)
        db.finish_tick(conn, tick_id, TickStatus.OK, "test")
        return Dispatched(said, decisions(conn, tick_id))


def dispatch_and_run(conn: sqlite3.Connection, move: Called, *, runner: procs.Runner | None = None) -> db.ShownRun:
    """Dispatch as `dispatch_in_tick` does, then do the run in this process, as the detached one would.

    Returns:
        The run, closed.
    """
    runner = runner or InlineRunner()
    tracker_holds(conn, str(move.arguments["key"]))
    with in_tick(conn) as tick_id:
        said = overseer_calls(move, runner=runner)
        assert not said.error, (said.text, decisions(conn, tick_id))
        tick_starts(runner, tick_id=tick_id)
        db.finish_tick(conn, tick_id, TickStatus.OK, "test")
        run_id = int(last_run(conn)["id"])
        assert main(["_run", str(run_id)], runner=runner) == 0
    return present(db.get_run(conn, run_id))


def dispatch_refused(conn: sqlite3.Connection, move: Called) -> list[tuple[str, str]]:
    """Dispatch as `dispatch_in_tick` does, expecting a refusal, at the call or as the tick starts the run (DESIGN §40).

    Returns:
        The tick's decisions, as (action, rationale).
    """
    said, made = dispatch_in_tick(conn, move)
    assert said.error or any(action.startswith("refused:") for action, _ in made), made
    return made


@dataclass
class InlineRunner:
    """Runs processes for real, but `spawn` starts nothing and returns this process's pid.

    A test then runs `canopy _run <id>` in-process with `main`, which claims the run with that same pid. `timeout_agent`
    makes the worker's run come back timed out, having printed `timeout_stdout`. `idle_scale` scales the idle timeout
    a run is given, so a test's `runtime.stall_minutes` of 1 can end a silent agent in a fraction of a second.
    """

    spawned: list[tuple[str, ...]] = field(default_factory=list)
    spawn_error: procs.ProcError | None = None
    timeout_agent: bool = False
    timeout_stdout: str = "fake agent: starting\n"
    idle_scale: float = 1.0

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
        timeout: float | None = None,
        idle_timeout: float | None = None,
        on_start: Callable[[int], None] | None = None,
        on_line: Callable[[str], None] | None = None,
        on_err_line: Callable[[str], None] | None = None,
        stdout_to_file: bool = False,
        max_stdout: int | None = None,
        unset: Iterable[str] = (),
    ) -> procs.Result:
        if self.timeout_agent and "agent" in args[:3]:
            # As the real runner does, each line goes to `on_line` as it is printed.
            if on_line is not None:
                for line in self.timeout_stdout.splitlines(keepends=True):
                    on_line(line)
            return procs.Result(tuple(args), -9, self.timeout_stdout, "", timed_out=True)
        return procs.SubprocessRunner().run(
            args,
            cwd=cwd,
            env=env,
            stdin=stdin,
            timeout=timeout,
            idle_timeout=None if idle_timeout is None else idle_timeout * self.idle_scale,
            on_start=on_start,
            on_line=on_line,
            on_err_line=on_err_line,
            stdout_to_file=stdout_to_file,
            max_stdout=max_stdout,
            unset=unset,
        )

    def spawn(self, args: Sequence[str], *, cwd: Path, log_path: Path) -> int:  # noqa: ARG002  (starts nothing)
        if self.spawn_error is not None:
            raise self.spawn_error
        self.spawned.append(tuple(args))
        return os.getpid()


def inline_context(env: CanopyEnv, runner: InlineRunner | None = None) -> Context:
    """The workspace's context as its config now stands, migrated, whose runner starts no detached process."""
    found = context(env, runner or InlineRunner())
    db.migrate(found.conn, resources.migrations_dir())
    return found


# Scripting the fake agents (tests/fakes/agent)
#
# A `*_does` helper scripts what an agent does from start to end: its commands, none if not given, then its result
# line. A `*_reports` helper sets the result line, and commands only if given, so it can sit inside a block that set
# them. `Behavior` covers the rest; `scripted` is the one they all go through.


def canopy(*args: str) -> list[str]:
    """The command an agent runs to call `canopy` with `args`."""
    return ["canopy", *args]


def decides(key: str, action: str = "wait", rationale: str = "nothing to do yet") -> Called:
    """The overseer decides `action` for `key`, a wait by default, with `rationale`."""
    return calls("canopy_decide", decisions=[{"key": key, "action": action, "rationale": rationale}])


def raises(key: str | None, reason: str, detail: str | None = None, **more: object) -> Called:
    """The overseer raises `reason` about `key` on the attention list, with `detail`, `<key> detail` by default.

    `more` names the item's other fields: `pr` for a PR with no ticket, with `key` None, and `repo` or `item`.
    """
    shown = detail if detail is not None else f"{key} detail"
    return calls("canopy_attention", **({"key": key} if key is not None else {}), reason=reason, detail=shown, **more)


def ticket_sets(*keys: str, **fields: object) -> Called:
    """The overseer sets `fields` on each of `keys`, as the `ticket-set` tool names them: `phase`, `cursors`, `repo`."""
    return calls("canopy_ticket-set", tickets=[{"key": key, **fields} for key in keys])


def reads_items(key: str, *numbers: int, repo: str = "repo") -> Called:
    """The overseer's call for the text of `numbers`, review items of `key`'s unit in `repo` (`canopy_review-items`)."""
    return calls("canopy_review-items", key=key, repo=repo, numbers=list(numbers))


def chore_runs(name: str, context: str | None = None) -> Called:
    """The overseer starts a run of chore `name`, with `context` for it if given."""
    return calls("canopy_chore-run", name=name, **({"context": context} if context is not None else {}))


def chore_waits(name: str, rationale: str = "not now") -> Called:
    """The overseer records that chore `name`, due, should not run now, and why."""
    return calls("canopy_chore-wait", name=name, rationale=rationale)


#: The overseer's tools whose call names a ticket the state block lists to it: a dispatch, a decision, an attention
#: item, and a ticket's settings.
_LISTED: Final = ("canopy_dispatch", "canopy_decide", "canopy_attention", "canopy_ticket-set")
#: A ticket's key, as the tests name them.
_TICKET_KEY: Final = re.compile(r"[A-Z][A-Z0-9]*-[0-9]+")


def named_tickets(moves: Iterable[list[str] | Called]) -> list[str]:
    """The ticket each move names that the overseer must be listed to make it, in order: the tracker holds each."""
    found: list[str] = []
    for move in moves:
        if not isinstance(move, Called) or move.name not in _LISTED:
            continue
        nested = move.arguments.get("decisions", move.arguments.get("tickets"))
        items = cast("list[Mapping[str, object]]", nested) if isinstance(nested, list) else [move.arguments]
        found += [key for item in items if isinstance(key := item.get("key"), str) and _TICKET_KEY.fullmatch(key)]
    return found


def holds_listed(moves: Iterable[list[str] | Called]) -> None:
    """The tests' tracker holds each ticket `moves` name that the journal does not know yet (`tracker_holds`).

    Outside a workspace, or with no such ticket, it does nothing.
    """
    found = workspace.load(Path.cwd()) if (Path.cwd() / config.WORKSPACE_FILE_NAME).exists() else None
    if found is None or not (keys := named_tickets(moves)):
        return
    with closing(db.connect(found.state_dir / db.DB_FILE_NAME)) as conn:
        db.migrate(conn, resources.migrations_dir())
        if unknown := [key for key in dict.fromkeys(keys) if db.get_ticket(conn, key) is None]:
            tracker_holds(conn, *unknown)


class Behavior(TypedDict, total=False):
    """What a fake agent does besides run its commands and print its result line, as tests/fakes/agent reads it."""

    says: str  # a line it says before the commands run
    exit_code: int
    sleep: float  # seconds it waits before the result line, to run into a timeout
    session: str  # the `sessionID` on each event, with `--format json`
    step_cost: str  # each model call's cost, verbatim JSON, so a test can make it invalid
    errors: str  # a JSON list, each the `error` of an `error` event it prints at the end, with `--format json`
    resent: str  # the result it reports when canopy continues its session to ask for one again
    thinks: float  # seconds into its run before its first tool call
    pace: float  # seconds from the start of one tool call to the start of the next, at the soonest


#: The fake's name for each of Behavior's keys, after its FAKE_<ROLE>_ prefix.
BEHAVIOR_SETTINGS: Final = {
    "says": "SAYS",
    "exit_code": "EXIT",
    "sleep": "SLEEP",
    "session": "SESSION",
    "step_cost": "STEP_COST",
    "errors": "ERRORS",
    "resent": "RESENT",
    "thinks": "THINKS",
    "pace": "PACE",
}


@dataclass
class Script(AbstractContextManager[None]):
    """What the fake agent in one role does, as tests/fakes/agent reads it: until a block on it ends, the fake does it.

    A script is data as well as a block, so a scenario can hand it to one ticket's runs (FAKE_<ROLE>_FOR in the fake),
    and it can be entered again, by one block after another.
    """

    #: The role, as the fake names it: WORKER, OVERSEER, ...
    role: str
    #: What it does, each setting named as the fake names it without the FAKE_<ROLE>_ prefix: COMMANDS, RESULT, EXIT.
    settings: Mapping[str, str]
    #: How a run of another ticket plays it, given that ticket's key, when that differs: `pushes` pushes the ticket's
    #: own branch. None for a script every ticket's run plays the same.
    per_ticket: Callable[[str], "Script"] | None = field(default=None, compare=False, repr=False)
    #: The blocks open on it, innermost last.
    _open: list[ExitStack] = field(default_factory=list, init=False, compare=False, repr=False)

    def for_ticket(self, key: str) -> "Script":
        """The script as a run of `key` plays it.

        Returns:
            The script, made for `key` if it is made for a ticket at all.
        """
        return self if self.per_ticket is None else self.per_ticket(key)

    def __enter__(self) -> None:
        """Have the fake in its role read the script's settings, until the block ends."""
        stack = ExitStack()
        env = {f"FAKE_{self.role}_{name}": value for name, value in self.settings.items()}
        stack.enter_context(mock.patch.dict(os.environ, env))
        self._open.append(stack)

    def __exit__(self, *exc: object) -> None:
        """Put the environment back as the block found it."""
        self._open.pop().close()


@contextmanager
def overseer_does(
    *moves: Called | list[str],
    result: str = TICK_DONE,
    **behavior: Unpack[Behavior],
) -> Iterator[None]:
    """Until the block ends, the fake overseer makes each move and prints `result`.

    A move is a call of one of canopy's tools, `calls(...)` or a helper that makes one, such as `decides`; or a command
    it runs through its shell, `canopy(...)`, where a test plays one the overseer has no shell for. It makes the calls
    first, in order, then runs the commands. `result` by default ends its tick. A ticket the calls name that the
    journal does not know yet, the tests' tracker holds and reads first (`holds_listed`), so the overseer is listed it.
    """
    holds_listed(moves)
    with overseer_script(*moves, result=result, **behavior):
        yield


def overseer_script(
    *moves: Called | list[str],
    result: str = TICK_DONE,
    **behavior: Unpack[Behavior],
) -> Script:
    """The fake overseer's script that makes each move and prints `result`, as `overseer_does` plays it.

    As data, a scenario hands it to the run of one subject alone, when the tick runs the overseer once per subject
    (FAKE_OVERSEER_FOR in the fake, DESIGN §40).

    Returns:
        The script, a block.
    """
    commands = [move for move in moves if not isinstance(move, Called)]
    tools = [[move.name, move.arguments] for move in moves if isinstance(move, Called)]
    settings = {"COMMANDS": json.dumps(commands), "RESULT": result, "TOOLS": json.dumps(tools, default=str)}
    return scripted("OVERSEER", settings, behavior)


def overseer_answers(
    listed: Mapping[str, Sequence[Called]],
    *,
    result: str = TICK_DONE,
    **behavior: Unpack[Behavior],
) -> Script:
    """The fake overseer's script that makes the calls `listed` gives each ticket its state block lists, and no other.

    It makes them in `listed`'s order and prints `result`: an overseer that decides whichever tickets the harness left
    it, where a test does not say which those are (FAKE_OVERSEER_LISTED in the fake). With `thinks` and `pace`, each
    call is made at a known moment of its run, which goes on `sleep` seconds after the last.

    Returns:
        The script, a block.
    """
    calls = {key: [[call.name, call.arguments] for call in made] for key, made in listed.items()}
    return scripted("OVERSEER", {"LISTED": json.dumps(calls, default=str), "RESULT": result}, behavior)


@contextmanager
def overseer_records(*items: tuple[str, str], waiting: Iterable[str] = ()) -> Iterator[None]:
    """Until the block ends, the fake overseer records each (key, reason) as needing attention and ends the tick.

    Each key in `waiting` it decides to wait on instead, as it must for a ticket in the journal it records nothing for.
    """
    with overseer_does(*itertools.starmap(raises, items), *waits(*waiting)):
        yield


def waits(*keys: str, rationale: str = "nothing to do yet") -> list[Called]:
    """The calls an overseer makes to wait on each of `keys`, as it must on a ticket it has nothing to do for."""
    return [decides(key, "wait", rationale) for key in keys]


def with_events(env: CanopyEnv, agent: str) -> None:
    """Have the command that runs `agent` (`canopy-overseer`, ...) ask for OpenCode's JSON events, as defaults do."""
    text = env.user_file.read_text()
    if f"--agent {agent} --format json" not in text:
        env.write_user(text.replace(f"--agent {agent} ", f"--agent {agent} --format json ", 1))


@contextmanager
def report_events(env: CanopyEnv) -> Iterator[None]:
    """Have the worker's template ask for OpenCode's JSON events, as the default does, with session `ses_w1`."""
    with_events(env, "canopy-worker")
    with scripted("WORKER", {}, {"session": "ses_w1"}):
        yield


def with_rebase(env: CanopyEnv) -> None:
    """Let workers rebase and push with a lease, never merging a base in (`[trust] rebase`)."""
    env.append_user("\n[trust]\nrebase = true\n")


def personas_dir(env: CanopyEnv) -> Path:
    """The operator's personas directory (DESIGN §31), made, and set as `paths.personas` in the user file.

    Returns:
        The directory, where a test writes the operator's persona files.
    """
    path = env.user_file.parent / "personas"
    path.mkdir(parents=True, exist_ok=True)
    env.configure(env.user_file, {"paths": {"personas": str(path)}})
    return path


def checklists_dir(env: CanopyEnv) -> Path:
    """The operator's checklists directory (DESIGN §42), made, and set as `paths.checklists` in the user file.

    Returns:
        The directory, where a test writes a repository's list, `<repo>.md`.
    """
    path = env.user_file.parent / "checklists"
    path.mkdir(parents=True, exist_ok=True)
    env.configure(env.user_file, {"paths": {"checklists": str(path)}})
    return path


def approve_policy(env: CanopyEnv) -> None:
    """Have the workspace's policy ask for a plan the operator approves before any `implement` (DESIGN §25)."""
    env.append_shared('\n[policy]\nplan = "approve"\n')


def with_memory(canopy_env: CanopyEnv, ticket_notes: str = "off", proposals: str = "off") -> None:
    """Set agent memory's tiers (DESIGN §28) in the workspace's private file, which holds nothing else in the tests."""
    canopy_env.write_private(f'[memory]\nticket_notes = "{ticket_notes}"\nproposals = "{proposals}"\n')


def approving(canopy_env: CanopyEnv, extra: str = "") -> None:
    """Set `trust.review_replies = "approve"` (DESIGN §29) in the private file, with `extra` after it."""
    canopy_env.write_private(f'[trust]\nreview_replies = "approve"\n{extra}')


def posting(canopy_env: CanopyEnv) -> None:
    """Set `trust.review_replies = "post"` in the private file: workers post their own comments, marked, as before."""
    canopy_env.write_private('[trust]\nreview_replies = "post"\n')


def all_drafts(conn: sqlite3.Connection) -> list[records.Draft]:
    """Every draft in the journal, in the order they were written."""
    return records.fetch_all(conn, records.Draft, sql.frag("SELECT * FROM drafts ORDER BY id"))


def comment(n: int, thread: str = "PRRT_1", author: str = "alice", body: str = "Rename this.") -> dict[str, Any]:
    """A review comment line, as the reader prints it without `kind` and `pr`."""
    where = {"id": thread, "path": "src/app.py", "line": 12, "side": "right", "outdated": False, "resolved": False}
    return {"item": "comment", "id": n, "author": author, "bot": False, "time": "2026-10-18T10:00:00Z", "body": body,
            "url": f"{DRAFTS_PR}#discussion_r{n}", "review": 101, "thread": where}  # fmt: skip


def github_has(state: Path, *reviews: dict[str, Any], **more: object) -> None:
    """Make the fake GitHub hold `DRAFTS_PR` with `reviews`, and the other state keys given."""
    state.write_text(json.dumps({"prs": {DRAFTS_PR: {"reviews": list(reviews)}}, **more}))


def review_comment(ident: int, author: str, body: str) -> dict[str, object]:
    """A person's review comment on a thread of its own, as the fake GitHub holds it."""
    where = {"id": f"PRRT_{ident}", "path": "src/app.py", "line": 3, "side": "right"}
    return {"item": "comment", "id": ident, "author": author, "time": "2026-10-18T11:00:00Z", "body": body,
            "thread": where}  # fmt: skip


def thread(n: int, did: str = "changed", text: str = "Renamed.") -> dict[str, object]:
    """A worker's draft replying on the thread of review comment `n` of `DRAFTS_PR`."""
    return {"on": "thread", "pr": DRAFTS_PR, "comment": n, "did": did, "text": text}


def tick_reads(ctx: Context) -> int:
    """Run the connectors as a tick's reconcile does, in a tick of their own, and check the drafts they read.

    Returns:
        The tick's id.
    """
    log = logs.for_tick(None)
    with in_tick(ctx.conn) as tick_id:
        drafted.reconcile(ctx, connectors.run(ctx, tick_id, log, dry_run=False).read, log)
    return tick_id


def reads(state: Path, program: str = "connect") -> list[dict[str, Any]]:
    """What the fake GitHub's `program` was asked, each run in order."""
    log = state.parent / "github.jsonl"
    lines: list[str] = log.read_text().splitlines() if log.exists() else []
    return [json.loads(line)["request"] for line in lines if json.loads(line)["program"] == program]


def memories(conn: sqlite3.Connection) -> list[records.Memory]:
    """Every memory in the journal, in the order they were written."""
    return records.fetch_all(conn, records.Memory, sql.frag("SELECT * FROM memories ORDER BY id"))


def run_with(conn: sqlite3.Connection, move: Called, **fields: object) -> db.ShownRun:
    """Dispatch and run the dispatch `move`, its worker committing, pushing, and sending `fields`."""
    branch = f"agent/{move.arguments['key']}-work"
    line = worker_result(**fields).replace(BRANCH, branch)
    with worker_does(*commit_and_push(branch), result=line):
        return dispatch_and_run(conn, move, runner=InlineRunner())


def worker_result(**memory: object) -> str:
    """A worker's result line: done on KEY's `work` branch in `repo`, carrying the memory fields given."""
    return json.dumps({"status": "done", "branch": BRANCH, "prs": {"repo": None}, "summary": "did it", **memory})


def worker_does(
    *commands: list[str],
    result: str = WORKER_DONE,
    tools: Sequence[Called] = (),
    then_tools: Sequence[Called] = (),
    **behavior: Unpack[Behavior],
) -> Script:
    """Until the block ends, the fake worker makes the calls `tools` names, runs `commands`, and then prints `result`.

    It makes the calls `then_tools` names after `commands`, so after the gate a held run waits at: a call of
    `canopy_run_messages` once the test has sent the run a message, say.

    Returns:
        The worker's script, a block.
    """
    settings = {"COMMANDS": json.dumps(commands), "RESULT": result, **reported_tools(tools, then_tools)}
    return scripted("WORKER", settings, behavior)


def reported_tools(tools: Sequence[Called], then_tools: Sequence[Called] = ()) -> dict[str, str]:
    """The fake's settings for the calls an agent makes: `tools` before its commands, `then_tools` after them.

    Returns:
        The settings, none for no call.
    """
    settings: dict[str, str] = {}
    if tools:
        settings["TOOLS"] = json.dumps([[call.name, call.arguments] for call in tools])
    if then_tools:
        settings["THEN_TOOLS"] = json.dumps([[call.name, call.arguments] for call in then_tools])
    return settings


@contextmanager
def private_worker_does(
    *commands: list[str],
    result: dict[str, object],
    tools: Sequence[Called] = (),
    **behavior: Unpack[Behavior],
) -> Iterator[None]:
    """Until the block ends, the fake private worker makes the calls `tools` names, runs `commands`, prints `result`."""
    with scripted("WORKER_PRIVATE", {**reported(result, commands, tools), "COMMANDS": json.dumps(commands)}, behavior):
        yield


@contextmanager
def chore_reports(
    report: object,
    *commands: list[str],
    tools: Sequence[Called] = (),
    then_tools: Sequence[Called] = (),
    **behavior: Unpack[Behavior],
) -> Iterator[None]:
    """Until the block ends, the fake chore reports `report`, or prints it if it is a string, which reports nothing.

    It does so after making the calls `tools` names, running `commands`, and making the calls `then_tools` names, if
    given.
    """
    with scripted("CHORE", reported(report, commands, tools, then_tools), behavior):
        yield


def reported(
    report: object,
    commands: Sequence[list[str]],
    tools: Sequence[Called] = (),
    then_tools: Sequence[Called] = (),
) -> dict[str, str]:
    """A `*_reports` helper's settings.

    `report` as the result line, verbatim if a string, and `commands` and the calls `tools` and `then_tools` name, if
    any (`reported_tools`).
    """
    settings = {"RESULT": report if isinstance(report, str) else json.dumps(report)}
    if commands:
        settings["COMMANDS"] = json.dumps(commands)
    return {**settings, **reported_tools(tools, then_tools)}


@contextmanager
def planner_does(
    *commands: list[str],
    plan: str | None,
    result: Mapping[str, object] | None = None,
    tools: Sequence[Called] = (),
    then_tools: Sequence[Called] = (),
    **behavior: Unpack[Behavior],
) -> Iterator[None]:
    """Until the block ends, the fake planner makes the calls `tools` names, writes `plan`, and reports.

    It writes `plan` to its desk's plan file and runs `commands` before it reports, then makes the calls `then_tools`
    names. It writes as the planner's edit tool would, before `commands`; with `plan` None it writes no file.
    `result`, its result line, defaults to a `done` one (DESIGN §25).
    """
    script = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])"
    write = [["python3", "-c", script, plans.WRITTEN, plan]] if plan is not None else []
    line = json.dumps(result if result is not None else {"status": "done", "summary": "planned it"})
    with scripted("PLANNER", reported(line, [*write, *commands], tools, then_tools), behavior):
        yield


def edits_plan(old: str, new: str) -> list[str]:
    """A command for `planner_does` that edits the planner's plan file in place, as its edit tool does.

    Returns:
        The command: `old` replaced by `new`, the rest of the file untouched.
    """
    script = "import pathlib, sys; p = pathlib.Path(sys.argv[1]); p.write_text(p.read_text().replace(*sys.argv[2:]))"
    return ["python3", "-c", script, plans.WRITTEN, old, new]


def scripted(role: str, settings: Mapping[str, str], behavior: Behavior | None = None) -> Script:
    """Until the block ends, the fake agent in `role` (OVERSEER, WORKER, ...) reads `settings` and `behavior`.

    `settings` are named as the fake names them without the prefix (COMMANDS, RESULT); what neither gives, the fake does
    as it would have. The helpers above are this for one role; use it directly for a role none of them script.

    Returns:
        The script, a block.
    """
    named = {BEHAVIOR_SETTINGS[name]: str(value) for name, value in (behavior or {}).items()}
    return Script(role, {**settings, **named})


def blocked_result() -> dict[str, object]:
    """A worker's result: blocked on KEY's `work` branch in `repo`, with no PR, asking QUESTION."""
    return {
        "status": "blocked",
        "branch": BRANCH,
        "prs": {"repo": None},
        "summary": "half done",
        "question": QUESTION,
    }


def branch_behind_main(git_pool: GitPool, branch: str = "agent/PROJ-1-work") -> None:
    """Put `branch` on origin with two commits of its own, and then a commit on `main` it lacks."""
    seed = git_pool.slots[1]
    git("checkout", "--quiet", "-b", branch, "origin/main", cwd=seed)
    for name in ("a", "b"):
        (seed / f"{name}.txt").write_text(f"{name}\n")
        git("add", f"{name}.txt", cwd=seed)
        git("commit", "--quiet", "-m", f"PROJ-1: {name}", cwd=seed)
    git("push", "--quiet", "origin", branch, cwd=seed)
    git("checkout", "--quiet", "--detach", "origin/main", cwd=seed)
    (seed / "m.txt").write_text("m\n")
    git("add", "m.txt", cwd=seed)
    git("commit", "--quiet", "-m", "main moves on", cwd=seed)
    git("push", "--quiet", "origin", "HEAD:refs/heads/main", cwd=seed)
    git("checkout", "--quiet", "--detach", cwd=seed)


def commit_file(name: str) -> list[str]:
    """The worker's commit that adds `NAME.txt`, holding its name, as `PROJ-1: NAME`."""
    return ["sh", "-c", f"echo {name} > {name}.txt && git add {name}.txt && git commit --quiet -m 'PROJ-1: {name}'"]


def commit_and_push(branch: str, message: str = "PROJ-1: the change") -> list[list[str]]:
    """The commands a worker runs to commit and push `branch`."""
    return [
        ["git", "commit", "--quiet", "--allow-empty", "-m", message],
        ["git", "push", "--quiet", "origin", f"HEAD:refs/heads/{branch}"],
    ]


def trailers_on(origin: Path, branch: str, base: str = "main") -> list[list[str]]:
    """The trailers of each commit `branch` holds and `base` does not in the repository `origin`, newest first."""
    listed = git("log", "--format=%H %(trailers:only,unfold,separator=%x1f)", branch, f"^{base}", "--", cwd=origin)
    found = [line.partition(" ")[2] for line in listed.splitlines()]
    return [line.split("\x1f") if line else [] for line in found]


def agent_runs(agent_log: Path) -> list[dict[str, Any]]:
    """Each fake agent run, in order, as the fake logged it; none if no agent ran."""
    if not agent_log.exists():
        return []
    return [json.loads(line) for line in agent_log.read_text().splitlines()]


#: A fake overseer's command, run with the journal's path and a condition: once the condition holds, or 30 seconds have
#: passed, it prints how many runs of each kind the journal holds, then how many are recorded and not yet started. The
#: condition is `now`, `settled` (none is recorded and not yet started), or `logged:` and a text canopy's log holds.
JOURNAL_COUNTS: Final = """
import sqlite3, sys, time
from pathlib import Path
journal, condition = sys.argv[1], sys.argv[2]
c = sqlite3.connect(journal)
log = Path(journal).with_name("canopy.log")
def recorded():
    return c.execute("SELECT count(*) FROM recorded_runs WHERE status = 'recorded'").fetchone()[0]
def holds():
    if condition == "settled":
        return recorded() == 0
    if condition.startswith("logged:"):
        return log.exists() and condition.removeprefix("logged:") in log.read_text()
    return True
deadline = time.monotonic() + 30
while not holds() and time.monotonic() < deadline:
    time.sleep(0.05)
tables = ("runs", "review_runs", "chore_runs")
print(*(c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables), recorded())
"""


def journal_counts(env: CanopyEnv, *, settled: bool = False, logged: str | None = None) -> list[str]:
    """The command a fake overseer runs to print `JOURNAL_COUNTS` of `env`'s journal, at once or once a condition holds.

    With `settled`, once every run it asked for has started or been refused; with `logged`, once canopy's log holds
    that text. Each waits with a deadline, never a fixed time, and prints the counts whether it held or not.
    """
    condition = "settled" if settled else f"logged:{logged}" if logged is not None else "now"
    return [sys.executable, "-c", JOURNAL_COUNTS, str(env.state_dir / db.DB_FILE_NAME), condition]


def overseer_said(agent_log: Path) -> str:
    """What the latest fake overseer's last command printed, stripped."""
    overseers = [run for run in agent_runs(agent_log) if run["argv"][:3] == ["run", "--agent", "canopy-overseer"]]
    return str(overseers[-1]["commands"][-1]["stdout"]).strip()


def ran_on(agent_log: Path, agent: str = "canopy-worker") -> str | None:
    """The model the definition of the latest run of `agent` names, as it loaded it; None when it names none.

    A variant it names follows the model's id after an `@`, as config spells it.
    """
    run = [r for r in agent_runs(agent_log) if f"--agent {agent}" in " ".join(r["argv"])][-1]
    text = (Path(run["env"]["OPENCODE_CONFIG_DIR"]) / "agents" / f"{agent}.md").read_text()
    found = [line for line in text.splitlines() if line.startswith("model: ")]
    variant = [line for line in text.splitlines() if line.startswith("variant: ")]
    if not found:
        return None
    model = json.loads(found[0].removeprefix("model: "))
    return f"{model}@{json.loads(variant[0].removeprefix('variant: '))}" if variant else model


def told(run: Mapping[str, Any]) -> str:
    """What fake agent run `run`, as the fake logged it, was told: its definition's body, then its message.

    The tests' templates pass the prompt last, and the snapshot as OpenCode's config directory, whose definition of the
    agent holds the prompt's fixed instructions as its body (DESIGN §13).
    """
    argv = run["argv"]
    agent = argv[argv.index("--agent") + 1]
    definition = Path(run["env"]["OPENCODE_CONFIG_DIR"]) / "agents" / f"{agent}.md"
    body = definition.read_text().rpartition("\n---\n")[2].lstrip("\n")
    return f"{body}\n{argv[-1]}"


def has_deadline(run: Mapping[str, Any], minutes: int, *, before: float, after: float) -> bool:
    """Whether agent run `run`, as the fake agent logged it, had a deadline `minutes` after its start.

    The start is between `before` and `after`; the deadline is the moment the clock canopy kills it by fires, in
    `CANOPY_DEADLINE` (DESIGN §33).
    """
    deadline = int(run["env"][procs.DEADLINE_ENV])
    return int(before) + minutes * 60 <= deadline <= after + minutes * 60


def titled_overseer(env: CanopyEnv) -> None:
    """Have the test config's overseer template pass `--title={title}`, as the default templates do."""
    template = "agent run --agent canopy-overseer {prompt}"
    text = env.user_file.read_text()
    assert template in text
    env.write_user(text.replace(template, template.replace(" {prompt}", " --title={title} {prompt}")))


def titled_workers(env: CanopyEnv) -> None:
    """Have the test config's worker template pass `--title={title}`, as the default templates do.

    So the fake worker knows the ticket each run is of (FAKE_WORKER_FOR in the fake).
    """
    template = "agent run --agent canopy-worker --format json {prompt}"
    text = env.user_file.read_text()
    assert template in text
    env.write_user(text.replace(template, template.replace(" {prompt}", " --title={title} {prompt}")))


def overseer_titles(agent_log: Path) -> list[str]:
    """The session title each fake overseer run was given, in order, under `titled_overseer`."""
    return [
        str(run["argv"][3]).removeprefix("--title=")
        for run in agent_runs(agent_log)
        if run["argv"][:3] == ["run", "--agent", "canopy-overseer"]
    ]


def commands_run(agent_log: Path) -> list[list[dict[str, Any]]]:
    """The commands each fake agent run ran, in order: each one's argv, exit code, stdout, and stderr."""
    return [run["commands"] for run in agent_runs(agent_log)]


#: What a loop started from an editor's integrated terminal hands each process it starts (TRUST_MODEL T4): the editor's
#: askpass and sockets, the operator's terminal and display, and their editor and pager.
EDITORS_TERMINAL: Final = {
    "GIT_ASKPASS": "/editor/askpass.sh",
    "SSH_ASKPASS": "/editor/ssh-askpass.sh",
    "VSCODE_GIT_IPC_HANDLE": "/run/user/1000/vscode-git.sock",
    "VSCODE_IPC_HOOK_CLI": "/run/user/1000/vscode-ipc.sock",
    "TERM_PROGRAM": "vscode",
    "TERM_PROGRAM_VERSION": "1.99.0",
    "TERM": "xterm-256color",
    "COLORTERM": "truecolor",
    "GPG_TTY": "/dev/pts/3",
    "DISPLAY": ":0",
    "WAYLAND_DISPLAY": "wayland-0",
    "EDITOR": "vi",
    "PAGER": "less",
}
#: What `saw` gives for a process canopy starts, as an agent or as the operator's command in a slot, in a loop started
#: with `EDITORS_TERMINAL`: canopy's variables that keep it from prompting, paging, or starting an editor, and none of
#: the editor's, the terminal's, or the display's. The operator's `EDITOR` is answered as any other editor is.
AS_AN_AGENT: Final[Mapping[str, str | None]] = {**dict.fromkeys(EDITORS_TERMINAL), **agent_env.ENV}
#: A command that prints the whole environment it runs with, as one line of JSON, for `saw`.
PRINTS_ENV: Final = ["python3", "-c", "import json, os; print(json.dumps(dict(os.environ)))"]


def writes_env(path: Path) -> str:
    """A command line, for config, that writes the whole environment it runs with to `path`, as JSON, for `saw`."""
    script = "import json, os, pathlib, sys; pathlib.Path(sys.argv[1]).write_text(json.dumps(dict(os.environ)))"
    return shlex.join(["python3", "-c", script, str(path)])


def saw(printed: str) -> dict[str, str | None]:
    """What a process saw of the variables `AS_AN_AGENT` names, from what `PRINTS_ENV` or `writes_env` gave of it.

    Returns:
        Each variable's value, None for one it did not have.
    """
    environ: dict[str, str] = json.loads(printed.strip().splitlines()[-1])
    return {name: environ.get(name) for name in AS_AN_AGENT}


def state_block(agent_log: Path) -> dict[str, Any]:
    """The state block the last agent to run, an overseer, was given in its prompt: on stdin, or its last argument."""
    *_, overseer = agent_runs(agent_log)
    return json_block(overseer["stdin"] or overseer["argv"][-1])


def json_block(text: str) -> dict[str, Any]:
    """The first fenced JSON block in `text`, parsed."""
    block: dict[str, Any] = json.loads(text.split("```json\n", 1)[1].split("\n```", 1)[0])
    return block


# The overseer's tools over MCP (DESIGN §27)

#: How a test starts `canopy _mcp`, as the runtime starts it for the overseer: this interpreter's canopy, here.
MCP_SERVER: Final = (sys.executable, "-m", "canopy", "_mcp")
#: How a test starts `canopy mcp`, as the operator's own agent harness starts it.
OPERATOR_MCP_SERVER: Final = (sys.executable, "-m", "canopy", "mcp")
#: What a client says first, and the notification it sends once the server has answered.
MCP_OPENING: Final[tuple[Mapping[str, object], ...]] = (
    {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "tests", "version": "0"},
        },
    },
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
)
#: A `tools/list` request, for `mcp_session`.
LIST_TOOLS: Final[Mapping[str, object]] = {"method": "tools/list"}


def logged(text: str) -> git_tools.Commits:
    """The commits the text of a call to the git tool `log` holds: its JSON, after the note before it."""
    return git_tools.Commits.model_validate_json(text.removeprefix(f"{git_tools.DATA_NOTE}\n\n"))


def tool_call(name: str, /, **arguments: object) -> dict[str, object]:
    """A `tools/call` request of tool `name` with `arguments`, for `mcp_session`."""
    return {"method": "tools/call", "params": {"name": name, "arguments": arguments}}


@dataclass(frozen=True)
class Served:
    """What `canopy _mcp` answered in one session, and how it ended."""

    #: Each response, by the id of the request it answers: `initialize` is 0, the session's requests 1 on.
    responses: Mapping[object, Mapping[str, Any]]
    #: What the server wrote to stderr.
    stderr: str
    #: Its exit code, once its stdin closed.
    returncode: int

    def said(self, request_id: int = 1) -> Said:
        """What tool call `request_id` came back with; fails the test if it was answered with a protocol error."""
        response = self.responses[request_id]
        assert "result" in response, response
        [content] = response["result"]["content"]
        return Said(content["text"], response["result"]["isError"])

    def structured(self, request_id: int = 1) -> Mapping[str, Any] | None:
        """What tool call `request_id` came back with as structured content; None when it came back with none."""
        return self.responses[request_id]["result"].get("structuredContent")

    def listed(self, request_id: int = 1) -> list[str]:
        """The name of each tool `tools/list` request `request_id` was answered with."""
        return [t["name"] for t in self.responses[request_id]["result"]["tools"]]


def mcp_session(
    *requests: Mapping[str, object],
    raw: Sequence[str] = (),
    chore: bool = False,
    reports: bool = False,
    status: bool = False,
    git: Sequence[str] = (),
    operator: Sequence[str] | None = None,
) -> Served:
    """Talk to `canopy _mcp` as the runtime does, here, in this environment.

    It talks as the runtime does for the overseer, with `chore` for a chore's run, `reports` for the server of canopy's
    reports, `status` for a worker's, planner's, or reviewer's card, or with `git`, each `NAME=PATH`, for a review's or
    a plan's: open the session, send each of `requests` numbered from 1, then each line of `raw` as it is, and close
    the server's stdin. With `operator`, it talks to `canopy mcp` instead, given those arguments, as the operator's own
    agent harness does.

    The server answers one message at a time, and the session waits for it to exit, which it must on its own.
    """
    numbered = [{"jsonrpc": "2.0", "id": n, **request} for n, request in enumerate(requests, 1)]
    lines = [*(json.dumps(m) for m in (*MCP_OPENING, *numbered)), *raw]
    checkouts = [arg for checkout in git for arg in ("--git", checkout)]
    flags = [*(["--chore"] if chore else []), *(["--reports"] if reports else []), *(["--status"] if status else [])]
    server = (*OPERATOR_MCP_SERVER, *operator) if operator is not None else (*MCP_SERVER, *flags, *checkouts)
    result = procs.SubprocessRunner().run(server, stdin="".join(f"{line}\n" for line in lines), timeout=60)
    assert not result.timed_out, f"canopy _mcp did not exit when its stdin closed: {result.stderr}"
    answers = [json.loads(line) for line in result.stdout.splitlines()]
    return Served({a["id"]: a for a in answers}, result.stderr, result.returncode)


@contextmanager
def as_the_operator() -> Iterator[None]:
    """In the operator's own session, where `canopy mcp` serves: neither CANOPY_TICK_ID nor CANOPY_RUN_ID is set."""
    with mock.patch.dict(os.environ):
        for name in ("CANOPY_TICK_ID", "CANOPY_RUN_ID"):
            os.environ.pop(name, None)
        yield


def mcp_lines(*moves: Called) -> list[str]:
    """What a client sends `canopy _mcp` to make each of the overseer's `moves`: the opening, then each call from id 1.

    A test pipes them, a line each, to a server it starts itself, such as one inside a sandbox, and reads the answers
    with `answered_lines`.
    """
    numbered = [
        {**tool_call(move.name.removeprefix(f"{mcp.SERVER}_"), **move.arguments), "jsonrpc": "2.0", "id": n}
        for n, move in enumerate(moves, 1)
    ]
    return [json.dumps(message, default=str) for message in (*MCP_OPENING, *numbered)]


def answered_lines(stdout: str) -> list[Said]:
    """What each call `mcp_lines` sent came back with, in order, read from what the server printed."""
    answers = {a["id"]: a for a in map(json.loads, stdout.splitlines()) if isinstance(a.get("id"), int) and a["id"]}
    return [Served(answers, "", 0).said(n) for n in sorted(answers)]


def inline_servers(run: Mapping[str, Any]) -> dict[str, list[str]]:
    """The servers of canopy's that a fake agent run's inline config (FAKE_AGENT_LOG's `env`) gave it, with commands."""
    return {name: entry["command"] for name, entry in _inline_entries(run).items() if _is_on(entry)}


def turned_off_servers(run: Mapping[str, Any]) -> set[str]:
    """The operator's servers a fake agent run's inline config turned off, as its runtime's version turns one off."""
    return {name for name, entry in _inline_entries(run).items() if not _is_on(entry)}


def given_server(run: Mapping[str, Any], server: str, runtime: Version) -> dict[str, Any]:
    """The entry canopy gave a fake agent's `run` for its MCP server `server`, in its inline config, outside code mode.

    The config is in the shape of the runtime `runtime`, and code mode off as it turns it off: OpenCode 1's servers by
    name under `mcp`, code mode off for the whole run; OpenCode 2's under `mcp.servers`, each with it off in its entry.
    """
    inline: dict[str, Any] = json.loads(run["env"]["OPENCODE_CONFIG_CONTENT"])["mcp"]
    if runtime == Version.TWO:
        entry: dict[str, Any] = inline["servers"][server]
        assert entry["codemode"] is False, entry
        assert "OPENCODE_EXPERIMENTAL_CODE_MODE" not in run["env"]
        return entry
    assert "servers" not in inline, inline
    assert "codemode" not in inline[server], inline
    assert run["env"]["OPENCODE_EXPERIMENTAL_CODE_MODE"] == "false"
    found: dict[str, Any] = inline[server]
    return found


# The servers a run's inline config names, by name, in either runtime's shape: OpenCode 1's under `mcp`, OpenCode 2's
# under `mcp.servers`.
def _is_on(entry: Mapping[str, Any]) -> bool:
    # OpenCode 1 is given `enabled` false alone; 2 a definition of its own, `disabled`.
    return "command" in entry and not entry.get("disabled")


def inline_config(run: Mapping[str, Any]) -> dict[str, Any]:
    """The whole inline config a fake agent run (FAKE_AGENT_LOG's `env`) was given; empty with none."""
    found: dict[str, Any] = json.loads(run["env"].get("OPENCODE_CONFIG_CONTENT", "{}"))
    return found


def _inline_entries(run: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    inline: dict[str, Any] = inline_config(run).get("mcp", {})
    servers = inline.get("servers")
    found: dict[str, dict[str, Any]] = servers if isinstance(servers, dict) else inline
    return found


def ancestors(pid: int) -> list[int]:
    """Each process `pid` descends from, its parent first, as /proc says now."""
    found: list[int] = []
    while pid > 1:
        # The parent is the field after the state, which follows the parenthesized command name.
        pid = int(Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[1])
        found.append(pid)
    return found


# Notifications


def messages(out: Path) -> list[str]:
    """Each message a `sink_script` or `notified` command was sent, in order; none if it was never run."""
    return out.read_text().split("--\n")[:-1] if out.exists() else []


# Chores


def chore_decisions(conn: sqlite3.Connection, tick_id: int) -> list[tuple[str | None, str, str]]:
    """Each decision the tick recorded, as (chore, action, rationale)."""
    return [(d.chore, d.action, d.rationale) for d in db.decisions_for_tick(conn, tick_id)]


def chore_toml(name: str = "build-health", *, every: int = 120, extra: str = "") -> str:
    """A `[chores.<name>]` table for the user file, its command the fake agent."""
    return (
        f"\n[chores.{name}]\nprompt = {json.dumps(str(Path.home() / 'chores' / f'{name}.md'))}\n"
        f"cmd = 'agent run --agent canopy-chore --format json {{prompt}}'\nevery_minutes = {every}\n{extra}"
    )


# The loop's clock and terminal


@dataclass
class FakeTime:
    """A monotonic clock that only `sleep` moves. `on_sleep` runs after each sleep, to act during the wait."""

    now: float = 0.0
    slept: list[float] = field(default_factory=list)
    woke: list[float] = field(default_factory=list)  # the clock after each sleep
    on_sleep: Callable[[], None] | None = None

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds
        self.woke.append(self.now)
        if self.on_sleep is not None:
            self.on_sleep()


@dataclass
class FakeKeys:
    """What the operator types: `pressed()` returns, and empties, what `type` queued, as `keys.listen`'s function."""

    queued: list[str] = field(default_factory=list)
    reads: int = 0

    def type(self, text: str) -> None:
        self.queued.append(text)

    def pressed(self) -> str:
        self.reads += 1
        text = "".join(self.queued)
        self.queued.clear()
        return text


def console(width: int = 200) -> tuple[Console, io.StringIO]:
    """A console that draws as on a terminal `width` columns wide, without colors, and what it printed."""
    out = io.StringIO()
    return Console(file=out, width=width, highlight=False, force_terminal=True, color_system=None), out


def log_file() -> tuple[Console, io.StringIO]:
    """A console writing to a file, as the daemon's does, which the loop writes logfmt lines to, and what it printed."""
    out = io.StringIO()
    return Console(file=out, width=200, highlight=False), out


# Migrations


def journal_at(journals: Journals, tmp_path: Path, version: int) -> sqlite3.Connection:
    """A journal migrated through `version`, as an older canopy left it, for a test of what later migrations do."""
    return journals.open_through(tmp_path / "canopy.db", shipped_through(tmp_path / "migrations", version))


def old_ticket(conn: sqlite3.Connection, key: str) -> None:
    """Record ticket `key` in a journal `journal_at` opened, with only the columns its first migration made."""
    conn.execute(
        "INSERT INTO tickets (key, repo, first_seen_at, last_seen_at) VALUES (?, '/r', ?, ?)",
        (key, db.now(), db.now()),
    )


def shipped_through(dest: Path, version: int) -> Path:
    """Copy the shipped migrations through `version` into `dest`, the directory an older canopy shipped."""
    dest.mkdir(parents=True, exist_ok=True)
    for m in db.discover(resources.migrations_dir())[:version]:
        (dest / m.path.name).write_text(m.path.read_text())
    return dest


def ended_tick(conn: sqlite3.Connection, ended: str | None, status: str = "ok") -> int:
    """A tick that ended at `ended` with `status`, or one still running, for what garbage collection keeps of it."""
    cursor = conn.execute(
        "INSERT INTO ticks (started_at, ended_at, status) VALUES (?, ?, ?)",
        (ended or db.now(), ended, status),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def run_with_files(conn: sqlite3.Connection, env: CanopyEnv, tick_id: int, ended: str | None) -> Path:
    """A worker run of `tick_id` that ended at `ended`, or is running, with its log and prompt written: 110 bytes."""
    db.touch_ticket(conn, KEY, str(env.root))
    cursor = conn.execute(
        "INSERT INTO runs (tick_id, ticket_key, kind, branch, started_at, ended_at, status, log_path) "
        "VALUES (?, ?, 'implement', 'agent/x', ?, ?, ?, '')",
        (tick_id, KEY, ended or db.now(), ended, "done" if ended else "running"),
    )
    log = env.state_dir / "runs" / f"{cursor.lastrowid}.log"
    conn.execute("UPDATE runs SET log_path = ? WHERE id = ?", (str(log), cursor.lastrowid))
    write_file(log, 100)
    write_file(log.with_suffix(".prompt"), 10)
    return log


def write_file(path: Path, size: int, *, hours_old: float = 0) -> Path:
    """Write `size` bytes to `path`, its parents made, its modification time `hours_old` hours ago."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if hours_old:
        moment = time.time() - hours_old * 3600
        os.utime(path, (moment, moment))
    return path


#: OpenCode 2.1.4's tables of sessions and their messages: the columns `canopy sessions` reads, and those a row must
#: fill. Its spend's reader reads other columns of the same tables, which its own tests write.
RUNTIME_RECORD: Final = """
CREATE TABLE session_v2 (
    id text PRIMARY KEY, project_id text NOT NULL, parent_id text, slug text NOT NULL, directory text NOT NULL,
    title text, version text NOT NULL, time_created integer NOT NULL, time_updated integer NOT NULL,
    time_archived integer
);
CREATE TABLE session_message (
    id text PRIMARY KEY, session_id text NOT NULL, type text NOT NULL, seq integer NOT NULL,
    time_created integer NOT NULL, time_updated integer NOT NULL, data text NOT NULL
);
"""


class Kept(NamedTuple):
    """A session a runtime record written by hand keeps: its id, where it ran, and what it holds."""

    session_id: str
    directory: str
    title: str | None = None
    parent_id: str | None = None
    archived: bool = False
    #: Its messages, each a type and its data, as JSON or as text that may not be JSON, each with the id
    #: `msg_<session>_<n>`, `n` its place among them.
    messages: Sequence[tuple[str, Mapping[str, object] | str]] = ()
    #: When the runtime last updated it, in milliseconds since the epoch.
    updated: int = 1


def runtime_database(home: Path | None = None) -> Path:
    """Where the runtime keeps its record: under `home`, a sandbox role's data directory, or the operator's own."""
    return (home or Path(os.environ["XDG_DATA_HOME"])) / "opencode" / "opencode.db"


def runtime_record(*sessions: Kept, path: Path | None = None) -> Path:
    """Write a runtime record that keeps `sessions`, at `path` or the operator's (`runtime_database`), closed after.

    A record already there keeps its sessions, and each of `sessions` replaces its own, as the runtime updates one.
    """
    at = path or runtime_database()
    at.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(at)) as conn, conn:
        conn.executescript(RUNTIME_RECORD.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS"))
        for s in sessions:
            conn.execute("DELETE FROM session_v2 WHERE id = ?", (s.session_id,))
            conn.execute("DELETE FROM session_message WHERE session_id = ?", (s.session_id,))
        conn.executemany(
            "INSERT INTO session_v2 VALUES (?, 'p', ?, 's', ?, ?, '2.1.4', 1, ?, ?)",
            [(s.session_id, s.parent_id, s.directory, s.title, s.updated, 2 if s.archived else None) for s in sessions],
        )
        conn.executemany(
            "INSERT INTO session_message VALUES (?, ?, ?, ?, 1, 1, ?)",
            [
                (f"msg_{s.session_id}_{n}", s.session_id, kind, n, data if isinstance(data, str) else json.dumps(data))
                for s in sessions
                for n, (kind, data) in enumerate(s.messages)
            ],
        )
    return at


def recorded(conn: sqlite3.Connection, *sessions: Kept, exclude: Sequence[str] = ()) -> None:
    """Record `sessions` in the journal as the loop's read that keeps titles under `exclude` records them."""
    spent = tuple(
        SessionSpend(
            s.session_id,
            s.parent_id,
            s.directory,
            s.updated,
            s.updated,
            0.0,
            0,
            0,
            0,
            0,
            0,
            title=s.title,
            archived_ms=2 if s.archived else None,
        )
        for s in sessions
    )
    last = max(spent, key=lambda s: (s.updated_ms, s.session_id))
    page = SessionPage("found", spent, cursor=(last.updated_ms, last.session_id))
    runtime_sessions.record(conn, page, titles=runtime_sessions.titles_setting(exclude), restarted=True)


def runtime_forgets(*session_ids: str, path: Path | None = None) -> None:
    """Delete `session_ids` and their messages from a record `runtime_record` wrote, as the runtime deletes one."""
    with closing(sqlite3.connect(path or runtime_database())) as conn, conn:
        for session_id in session_ids:
            conn.execute("DELETE FROM session_v2 WHERE id = ?", (session_id,))
            conn.execute("DELETE FROM session_message WHERE session_id = ?", (session_id,))


def sent(text: str) -> tuple[str, Mapping[str, object]]:
    """A prompt a session was sent, as its record keeps it."""
    return "user", {"text": text, "time": {"created": 1}}


def replied(*content: Mapping[str, object]) -> tuple[str, Mapping[str, object]]:
    """A reply its agent wrote, of `content`'s parts, as its record keeps it."""
    model = {"providerID": "anthropic", "id": "claude"}
    return "assistant", {"agent": "build", "model": model, "content": list(content), "time": {"created": 1}}


def wrote(text: str) -> Mapping[str, object]:
    """A part of a reply its agent wrote."""
    return {"type": "text", "text": text}


def called(tool: str, given: Mapping[str, object], returned: str) -> Mapping[str, object]:
    """A part of a reply: a tool call given `given` that returned `returned`."""
    state = {"status": "completed", "input": given, "content": [{"type": "text", "text": returned}]}
    return {"type": "tool", "id": "call_1", "name": tool, "state": state, "time": {"created": 1}}


def main_moves(git_pool: GitPool, name: str) -> None:
    """Push a commit to `main` on origin that the ticket's branch lacks, touching `name`.txt."""
    seed = git_pool.slots[1]
    git("fetch", "--quiet", "origin", cwd=seed)
    git("checkout", "--quiet", "--detach", "origin/main", cwd=seed)
    (seed / f"{name}.txt").write_text(f"{name}\n")
    git("add", f"{name}.txt", cwd=seed)
    git("commit", "--quiet", "-m", f"main: {name}", cwd=seed)
    git("push", "--quiet", "origin", "HEAD:refs/heads/main", cwd=seed)


def done_and_merged(conn: sqlite3.Connection, *prs: str, key: str = KEY, state: PrState = PrState.MERGED) -> None:
    """Ticket `key` is done, open in the tracker, with a unit for each of `prs`, `READ_PR` if none, read as `state`."""
    now = db.format_time(datetime.now(UTC))
    with db.transaction(conn):
        db.set_ticket(conn, key, "acme", done=True)
        records.insert(
            records.ObservedTicket,
            key=key,
            title=key,
            body="",
            state=TicketState.OPEN,
            labels="[]",
            blockers="[]",
            observed_at=now,
        ).or_replace().run(conn)
        for n, url in enumerate(prs or (READ_PR,)):
            repo = f"repo{n}"
            records.insert(records.TicketUnit, ticket_key=key, repo=repo, pr_url=url).or_replace().run(conn)
            records.insert(
                records.ObservedPr,
                url=url,
                repository="acme/repo",
                number=int(url.rsplit("/", 1)[-1]),
                state=state,
                draft=False,
                author="op",
                observed_at=now,
            ).or_replace().run(conn)
