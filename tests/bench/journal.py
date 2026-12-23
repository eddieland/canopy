"""Write a large synthetic journal: about three years of a busy loop, the same for the same seed and scale.

`python -m tests.bench.journal DIRECTORY` makes a workspace there, which `reads` times the web UI's reads on: 25,000
tickets over 6 repositories, their runs, plans, questions, PRs, checks, and reviews (`lives`), and 400,000 ticks with
what each decided and the sources it read. The rows go through canopy's own row types, so each value is one its column
takes. No file a row names is written: no log, plan, or prompt. `run_tools` holds what each run called, and what the
runs were offered is recorded for the last `OFFERED_DAYS` days alone, as is what the ticks called: older rows of those
tables are reached by a run's id only, so they would cost a report nothing.
"""

from __future__ import annotations

import bisect
import json
import operator
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, LiteralString

import click

from canopy.core import config, db, effective_config, plan_metrics, records, sql, workspace
from canopy.core.context import db_path
from canopy.core.vocab import (
    ChoreRunStatus,
    ConnectorRunStatus,
    Decider,
    ItemAnswer,
    OverseerRunStatus,
    Phase,
    PlanStatus,
    PrState,
    ResumeReason,
    ReviewRunStatus,
    RunKind,
    RunStatus,
    SourceKind,
    TickStatus,
)
from canopy.infra import resources
from canopy.runtime import agents
from tests.bench import lives
from tests.bench.lives import DAY, HOUR, MINUTE

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Iterator, Mapping, Sequence

    from canopy.core.config import Config

#: The journal's last moment, fixed so its rows and a report of its last days are the same whenever it is made.
END: Final = datetime(2026, 12, 22, 12, tzinfo=UTC)
DAYS: Final = 1095
TICKETS: Final = 25_000
TICKS: Final = 400_000
#: The days up to the end whose runs' offers, and whose ticks' tool calls, are recorded: a report's longest window.
OFFERED_DAYS: Final = 366
#: How many of the last runs have each tool call recorded, and how many calls each.
CALLED_RUNS: Final = 6_000
CALLS_EACH: Final = 50

#: What puts rows that open with their time in order.
_AT: Final = operator.itemgetter(0)
_START: Final = END - timedelta(days=DAYS)
_LENGTH: Final = DAYS * DAY
#: The model the workers ask for, from each share of the journal on: it moved twice.
_MODELS: Final = (
    (0.0, "anthropic/claude-sonnet-4"),
    (0.42, "anthropic/claude-sonnet-4-5"),
    (0.8, "anthropic/claude-opus-4-5"),
)
_OTHER_MODEL: Final = "openai/gpt-5"
_REVIEW_MODEL: Final = "openai/gpt-5"
_CHEAP_MODEL: Final = "anthropic/claude-haiku-4-5"
#: How often the agents' definitions changed.
_DEFINITIONS_EVERY: Final = 45 * DAY
#: What each config the ticks ran under set, one after another, each for as long.
_CONFIGS: Final[Sequence[Mapping[str, Mapping[str, int]]]] = (
    {},
    {"policy": {"max_resume_attempts": 5}},
    {"policy": {"max_resume_attempts": 5}, "capacity": {"max_workers": 6}},
    {"policy": {"max_resume_attempts": 6}, "capacity": {"max_workers": 6}},
    {"policy": {"max_resume_attempts": 6}, "capacity": {"max_workers": 8}},
    {"policy": {"max_resume_attempts": 6}, "capacity": {"max_workers": 8, "max_reviews": 3}},
    {"policy": {"max_resume_attempts": 6, "max_reviews_per_pr": 4}, "capacity": {"max_workers": 8, "max_reviews": 3}},
)
_GUARDS: Final = ("running", "capacity", "attempts", "cooldown", "plan", "phase")
_ATTENTION: Final = ("worker_failed", "needs_reviewer", "awaiting_reply", "plan_review", "needs_human")
_ITEMS: Final = ("tests-cover-it", "no-fixed-sleeps", "docs-updated")
_CHORES: Final = ("deps", "build-health", "flaky-tests")
_TOOLS: Final = ("bash", "edit", "glob", "grep", "read", "skill", "write")
_SERVERS: Final = ("github", "jira", "sentry")
_SKILLS: Final = ("tracker-jira", "vcs-github", "write-tests", "release-notes")
_WORDS: Final = (
    "moved the client to the new endpoint and removed the old one; the retry now waits twice as long each time, and "
    "the tests cover a slow answer, a refused one, and none at all. "
)
_SPENT: Final = (
    "cost_usd",
    "tokens_input",
    "tokens_output",
    "tokens_reasoning",
    "tokens_cache_read",
    "tokens_cache_write",
    "tokens_peak_context",
    "tokens_first_call",
    "tokens_first_cache_write",
    "tokens_first_cache_read",
)

#: The row type of each table this writes.
_WRITTEN: Final[Sequence[type[records.Row]]] = (
    records.ChecklistAnswer,
    records.ChoreRun,
    records.ConnectorRun,
    records.Decision,
    records.Derivation,
    records.EffectiveConfig,
    records.FeedbackPlan,
    records.FeedbackPlanPr,
    records.Message,
    records.ObservedCheckRun,
    records.ObservedPr,
    records.ObservedReview,
    records.OverseerRun,
    records.Plan,
    records.PlanMetric,
    records.ReviewRun,
    records.Run,
    records.RunModel,
    records.RunModelRead,
    records.RunOffer,
    records.RunOfferedServer,
    records.RunOfferedSkill,
    records.RunOfferedTool,
    records.RunReason,
    records.RunSlot,
    records.RunTool,
    records.RunToolCall,
    records.RuntimeSession,
    records.Tick,
    records.Ticket,
    records.TicketUnit,
)

_MAP_TOML: Final = "\n".join(
    [
        '[workspace]\nname = "large"\n',
        *(f'[repos.{name}]\nurl = "https://github.com/acme/{name}"\nsummary = "{name}."\n' for name in lives.REPOS),
        '[tracker]\nprovider = "jira"\nquery = "project = BIG"\nticket_url = "https://jira.example/browse/{key}"\n',
    ],
)
_USER_TOML: Final = """\
[tracker]
labels = ["agent-ready-bench"]

[connect.sources.jira]
kind = "tracker"
cmd = "canopy-connect-jira --site jira.example"

[connect.sources.github]
kind = "vcs"
cmd = "canopy-connect-github"

[spend]
monthly_budget_usd = 9000
"""


@click.command("python -m tests.bench.journal", context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("directory", type=click.Path(file_okay=False, path_type=Path))
@click.option("--seed", type=int, default=1, show_default=True)
@click.option("--scale", type=click.FloatRange(min=0, min_open=True), default=1.0, show_default=True)
def main(directory: Path, seed: int, scale: float) -> None:
    """Write the journal to a new DIRECTORY, a workspace, and print how many rows each table holds."""
    began = time.monotonic()
    journal = write(directory, seed=seed, scale=scale)
    conn = db.connect(journal)
    try:
        for table, rows in sizes(conn).items():
            click.echo(f"{rows:>10,}  {table}")
    finally:
        conn.close()
    click.echo(f"{journal}: {journal.stat().st_size / 1e6:,.0f} MB in {time.monotonic() - began:.0f} s")


def write(directory: Path, *, seed: int = 1, scale: float = 1.0) -> Path:
    """Write the workspace, its user config, and its journal under `directory`, `scale` times the full size.

    Returns:
        The journal's path.
    """
    directory.mkdir(parents=True)
    (directory / config.WORKSPACE_FILE_NAME).write_text(_MAP_TOML)
    for repo in lives.REPOS:
        (directory / workspace.REPOS_DIR / repo / ".git").mkdir(parents=True)
    user_file = directory / "config" / "config.toml"
    user_file.parent.mkdir()
    user_file.write_text(_USER_TOML)
    ws = workspace.load(directory)
    workspace.ensure_state_dir(ws.state_dir)
    conn = db.connect(db_path(ws))
    try:
        db.migrate(conn, resources.migrations_dir())
        # Plans name their runs and runs their plans, so neither goes in first; a crash here means starting over.
        sql.execute(conn, sql.frag("PRAGMA foreign_keys = OFF"))
        sql.execute(conn, sql.frag("PRAGMA synchronous = OFF"))
        with db.transaction(conn):
            _Journal(conn, config.load(directory, user_file), ws.state_dir, seed=seed, scale=scale).write()
    finally:
        conn.close()
    return db_path(ws)


def sizes(conn: sqlite3.Connection) -> dict[str, int]:
    """How many rows each table it writes holds, the most first."""
    found = {row_type.TABLE: records.select(row_type).count(conn) for row_type in _WRITTEN}
    return dict(sorted(found.items(), key=lambda item: -item[1]))


class _Journal:
    # What each table's rows are built from, and the tables written one after another.

    def __init__(self, conn: sqlite3.Connection, cfg: Config, state_dir: Path, *, seed: int, scale: float) -> None:
        self.conn = conn
        self.config = cfg
        self.state_dir = state_dir
        self.drawn = lives.Lives(seed, _LENGTH)
        self.random = self.drawn.random
        self.ticks = max(1, round(TICKS * scale))
        self.scale = scale
        # More tickets a day as the years go by: the last months are about a quarter busier than the average.
        count = max(1, round(TICKETS * scale))
        self.tickets = [
            self.drawn.ticket(f"BIG-{n + 1}", _LENGTH * ((n + self.random.random()) / count) ** 0.8)
            for n in range(count)
        ]
        self.seen = [t.seen for t in self.tickets]
        self.runs = sorted((r for t in self.tickets for r in t.runs), key=lambda r: r.start)
        for n, run in enumerate(self.runs, start=1):
            run.id = n
        self.plans = _numbered([p for t in self.tickets for p in t.plans])
        self.feedback = _numbered([p for t in self.tickets for p in t.feedback])
        self.digests: list[str] = []
        #: The runs of each table that ended with a session, as (id, start, end, cost, directory), for the runtime's.
        self.sessions: list[tuple[str, float, float, float, str]] = []

    def write(self) -> None:
        self._configs()
        self._ticks()
        self._tickets()
        self._runs()
        self._plans()
        self._messages()
        self._prs()
        self._reviews()
        self._chores()
        self._connectors()
        self._sessions()

    def _tick(self, at: float) -> int:
        # The tick at `at`: they start evenly, whatever the scale.
        return min(self.ticks, int(at / _LENGTH * self.ticks) + 1)

    def _configs(self) -> None:
        for n, changed in enumerate(_CONFIGS):
            tree = effective_config.kept(self.config)
            for section, keys in changed.items():
                part = tree.setdefault(section, {})
                assert isinstance(part, dict)
                part.update(keys)
            text = json.dumps(tree, sort_keys=True, separators=(",", ":"))
            digest = f"{n:02x}".ljust(64, "c")
            self.digests.append(digest)
            at = _iso(n / len(_CONFIGS) * _LENGTH)
            records.insert(records.EffectiveConfig, digest=digest, settings=text, recorded_at=at).run(self.conn)

    def _spent(self, cost: float, first: int = 26_000) -> tuple[float | int, ...]:
        # A run's cost and tokens, as `_SPENT` names them.
        read = round(first * self.random.uniform(0.6, 0.95))
        return (
            round(cost, 4),
            int(cost * 40_000),
            int(cost * 6_000),
            int(cost * 2_000),
            int(cost * 900_000),
            int(cost * 60_000),
            int(30_000 + min(cost, 20) * 8_000),
            first,
            first - read,
            read,
        )

    def _ticks(self) -> None:
        dispatched = {self._tick(r.start) for r in self.runs}
        rows: list[tuple[sql.Value, ...]] = []
        overseers: list[tuple[sql.Value, ...]] = []
        served: list[tuple[str, int, str, int, float]] = []
        called: list[tuple[str, int, str, int, int, int]] = []
        offered: list[tuple[int, float, str]] = []
        every = _LENGTH / self.ticks
        for tick in range(1, self.ticks + 1):
            at = (tick - 1) * every
            busy = tick in dispatched
            ran = busy or self.random.random() < 0.35
            end = at + (self.random.uniform(0.3, 0.8) * every if ran else 5.0)
            status = TickStatus.OK
            if self.random.random() < 0.02:
                status = self.random.choice((TickStatus.OVERSEER_FAILED, TickStatus.ERROR, TickStatus.DISK_LOW))
            session = f"ses_tick{tick}" if ran else None
            cost = self.drawn.spread(0.12, 0.6) if ran else None
            spent = (None,) * len(_SPENT) if cost is None else self._spent(cost, 32_000)
            model = _model(at) if ran else None
            rows.append(
                (
                    tick,
                    _iso(at),
                    _iso(end),
                    0,
                    status,
                    "waiting on the tickets' reviews" if status is TickStatus.OK else "the overseer exited 1",
                    session,
                    int(not busy),
                    "timer",
                    _definitions(at),
                    "0.3.1" if at < 0.7 * _LENGTH else "0.4.0",
                    int(ran),
                    model,
                    self.digests[int(at / _LENGTH * len(self.digests))],
                    *spent,
                ),
            )
            if cost is None or session is None or model is None:
                continue
            ended = OverseerRunStatus.OK if status is TickStatus.OK else OverseerRunStatus.FAILED
            overseers.append((tick, None, _iso(at + 2), _iso(end - 1), ended, session, model, *spent))
            served.append(("ticks", tick, model, max(1, int(cost * 40)), round(cost, 4)))
            self.sessions.append((session, at + 2, end, cost, str(self.state_dir)))
            if at > _LENGTH - OFFERED_DAYS * DAY:
                offered.append((tick, at, agents.OVERSEER))
                called += [("ticks", tick, "github_get_pull_request", 3, 0, 9_000), ("ticks", tick, "bash", 2, 0, 700)]
        records.insert_rows(
            records.Tick,
            (
                "id",
                "started_at",
                "ended_at",
                "dry_run",
                "status",
                "summary",
                "session_id",
                "idle",
                "woken_by",
                "definitions_digest",
                "canopy_version",
                "overseer_ran",
                "model",
                "config_digest",
                *_SPENT,
            ),
        ).many(self.conn, rows)
        records.insert_rows(
            records.OverseerRun,
            ("tick_id", "subject", "started_at", "ended_at", "status", "session_id", "model", *_SPENT),
        ).many(self.conn, overseers)
        self._served(served)
        self._called(called)
        self._offered("ticks", offered)
        self._decisions()

    def _decisions(self) -> None:
        # What each tick decided: a dispatch for each run it started, the tickets it marked done, what it waited on or
        # was refused, and one derivation of a ticket's phase.
        decided: list[tuple[int, float, str | None, str, str, str | None, Decider, RunKind | None]] = []
        for run in self.runs:
            repo = run.ticket.repos[0]
            action, why = f"dispatch:{run.kind}", "it is next"
            row = (run.start, run.ticket.key, action, why, repo, Decider.OVERSEER, run.kind)
            decided.append((self._tick(run.start), *row))
        for ticket in self.tickets:
            if ticket.done is not None:
                why = db.CLOSED_RATIONALE if ticket.closed else f"merged: {ticket.prs[0].url}"
                row = (ticket.done, ticket.key, "done", why, None, Decider.HARNESS, None)
                decided.append((self._tick(ticket.done), *row))
        derived: list[tuple[int, str, str]] = []
        every = _LENGTH / self.ticks
        for tick in range(1, self.ticks + 1):
            at = (tick - 0.5) * every
            ticket = self._recent(at)
            derived.append((tick, ticket.key, json.dumps([Phase.REVIEW_PENDING])))
            decided.append((tick, at, ticket.key, "wait", "its PR waits on a review", None, Decider.HARNESS, None))
            chance = self.random.random()
            if chance < 0.04:
                other = self._recent(at)
                action = f"refused:{self.random.choice(_GUARDS)}"
                row = (at, other.key, action, "a guard said no", other.repos[0], Decider.OVERSEER, RunKind.RESUME)
                decided.append((tick, *row))
            elif chance < 0.07:
                action = f"attention:{self.random.choice(_ATTENTION)}"
                decided.append((tick, at, self._recent(at).key, action, "look at it", None, Decider.OVERSEER, None))
        decided.sort(key=operator.itemgetter(0, 1))
        records.insert_rows(
            records.Decision,
            ("tick_id", "created_at", "ticket_key", "action", "rationale", "repo", "decider", "kind"),
        ).many(self.conn, ((tick, _iso(at), *rest) for tick, at, *rest in decided))
        records.insert_rows(records.Derivation, ("tick_id", "ticket_key", "phases")).many(self.conn, derived)

    def _recent(self, at: float) -> lives.Ticket:
        # One of the last few tickets seen by `at`.
        newest = bisect.bisect_right(self.seen, at)
        return self.tickets[max(0, newest - 1 - self.random.randrange(60))]

    def _tickets(self) -> None:
        last = {t.key: max([t.seen, *(r.start for r in t.runs)]) for t in self.tickets}
        records.insert_rows(
            records.Ticket,
            ("key", "repo", "first_seen_at", "last_seen_at", "phase", "done", "title", "changed_at"),
        ).many(
            self.conn,
            (
                (
                    t.key,
                    str(self.state_dir.parent),
                    _iso(t.seen),
                    _iso(t.done or last[t.key]),
                    _phase(t),
                    int(t.done is not None),
                    f"Make {t.repos[0]} do the thing {t.key} asks for",
                    _iso(t.done or last[t.key]),
                )
                for t in self.tickets
            ),
        )
        records.insert_rows(records.TicketUnit, ("ticket_key", "repo", "branch", "pr_url", "phase")).many(
            self.conn,
            ((t.key, pr.repo, f"agent/{t.key}", pr.url, _phase(t)) for t in self.tickets for pr in t.prs),
        )

    def _runs(self) -> None:
        rows: list[tuple[sql.Value, ...]] = []
        served: list[tuple[str, int, str, int, float]] = []
        called: list[tuple[str, int, str, int, int, int]] = []
        for run in self.runs:
            cost = None if run.end is None else self.drawn.spread(_cost(run), 0.9)
            asked = _model(run.start) if self.random.random() < 0.88 else _OTHER_MODEL
            private = run.ticket.repos[0] == lives.PRIVATE
            rows.append(
                (
                    run.id,
                    self._tick(run.start),
                    run.ticket.key,
                    run.kind,
                    f"agent/{run.ticket.key}",
                    _iso(run.start),
                    None if run.end is None else _iso(run.end),
                    run.status,
                    self._result(run),
                    str(self.state_dir / "runs" / f"{run.id}.log"),
                    f"ses_run{run.id}",
                    int(private),
                    _definitions(run.start),
                    None if run.plan is None else run.plan.id,
                    None if run.feedback is None else run.feedback.id,
                    asked if self.random.random() < 0.8 else None,
                    next((p.level for p in run.ticket.plans if p.run is run), None),
                    0 if cost is None else int(20 + cost * 15),
                    *((None,) * len(_SPENT) if cost is None else self._spent(cost)),
                ),
            )
            if cost is None or run.end is None:
                continue
            if self.random.random() < 0.15:
                served.append(("runs", run.id, _CHEAP_MODEL, 4, round(cost * 0.1, 4)))
                cost *= 0.9
            served.append(("runs", run.id, asked, max(1, int(cost * 30)), round(cost, 4)))
            calls = int(10 + cost * 12)
            called += [
                ("runs", run.id, "bash", calls, calls // 12, calls * 1_900),
                ("runs", run.id, "read", calls // 2, 0, calls * 1_400),
                ("runs", run.id, "edit", calls // 3, calls // 40, calls * 90),
            ]
            if self.random.random() < 0.6:
                called.append(("runs", run.id, "jira_get_issue", 2, 0, 5_200))
            if self.random.random() < 0.3:
                called.append(("runs", run.id, f"skill:{self.random.choice(_SKILLS)}", 1, 0, 3_250))
            self.sessions.append((f"ses_run{run.id}", run.start, run.end, cost, _slot(run.ticket.repos[0], run.id)))
        records.insert_rows(
            records.Run,
            (
                "id",
                "tick_id",
                "ticket_key",
                "kind",
                "branch",
                "started_at",
                "ended_at",
                "status",
                "result_json",
                "log_path",
                "session_id",
                "private",
                "definitions_digest",
                "plan_id",
                "feedback_plan_id",
                "model",
                "plan_review",
                "tool_calls",
                *_SPENT,
            ),
        ).many(self.conn, rows)
        self._runs_beside()
        self._served(served)
        self._called(called)
        recent = [r for r in self.runs if r.start > _LENGTH - OFFERED_DAYS * DAY]
        planners = {RunKind.PLAN, RunKind.FEEDBACK_PLAN}
        self._offered(
            "runs",
            [
                (
                    r.id,
                    r.start,
                    agents.PLANNER
                    if r.kind in planners
                    else agents.PRIVATE_WORKER
                    if r.ticket.repos[0] == lives.PRIVATE
                    else agents.WORKER,
                )
                for r in recent
            ],
        )

    # What hangs off a run by its id: its slots, its reasons, its answers to the checklist, and the last runs' calls.
    def _runs_beside(self) -> None:
        records.insert_rows(records.RunSlot, ("run_id", "repo", "slot_path", "lease_id", "lease_holder")).many(
            self.conn,
            (
                (r.id, repo, _slot(repo, r.id), f"lease-{r.id}-{repo}", f"canopy:{r.ticket.key}")
                for r in self.runs
                for repo in r.ticket.repos
            ),
        )
        records.insert_rows(records.RunReason, ("run_id", "reason")).many(
            self.conn,
            ((r.id, reason) for r in self.runs for reason in r.reasons),
        )
        self._answers()
        last = self.runs[-max(1, round(CALLED_RUNS * self.scale)) :]
        records.insert_rows(records.RunToolCall, ("run_table", "run_id", "position", "tool", "failed")).many(
            self.conn,
            (("runs", r.id, n, _TOOLS[(r.id + n) % len(_TOOLS)], int(n == 7)) for r in last for n in range(CALLS_EACH)),
        )

    def _answers(self) -> None:
        answered = [
            r for r in self.runs if r.kind in {RunKind.IMPLEMENT, RunKind.RESUME} and r.status is RunStatus.DONE
        ]
        rows: list[tuple[sql.Value, ...]] = []
        for run in answered:
            if run.start < _LENGTH - OFFERED_DAYS * DAY:
                continue
            for item in _ITEMS:
                answer = self.random.choices(
                    (ItemAnswer.PASSED, ItemAnswer.FIXED, ItemAnswer.HELD, ItemAnswer.UNANSWERED),
                    (80, 10, 4, 6),
                )[0]
                why = "the page it names is gone" if answer is ItemAnswer.HELD else None
                rows.append((run.id, run.ticket.repos[0], item, answer, why))
        records.insert_rows(records.ChecklistAnswer, ("run_id", "repo", "item", "answer", "reason")).many(
            self.conn,
            rows,
        )

    def _result(self, run: lives.Run) -> str | None:
        if run.end is None:
            return None
        if run.note is not None:
            return json.dumps({"harness": run.note})
        result: dict[str, object] = {"status": run.status, "summary": _WORDS * self.random.randint(1, 7)}
        if run.prs:
            result["prs"] = {pr.repo: pr.url for pr in run.prs}
        return json.dumps(result)

    def _plans(self) -> None:
        rows: list[tuple[sql.Value, ...]] = []
        for p in self.plans:
            approval: tuple[str | None, ...] = (None, None, None, None)
            if p.approved_at is not None:
                sha = "a" * 64 if self.random.random() < 0.85 else "b" * 64
                channel, why = ("planner", "small and plain") if p.by_planner else ("web", None)
                approval = (sha, _iso(p.approved_at), channel, why)
            size = self.random.randint(1_000, 12_000)
            rows.append((p.id, p.run.ticket.key, p.run.id, _iso(p.at), p.status, "a" * 64, size, p.effort, *approval))
        records.insert_rows(
            records.Plan,
            (
                "id",
                "ticket_key",
                "run_id",
                "created_at",
                "status",
                "sha256",
                "size",
                "effort",
                "approved_sha256",
                "approved_at",
                "approved_channel",
                "approved_reason",
            ),
        ).many(self.conn, rows)
        records.insert_rows(
            records.PlanMetric,
            (
                "plan_id",
                "version",
                "measured_at",
                "words",
                "lines",
                "code_blocks",
                "tables",
                "diagrams",
                "steps",
                "decisions",
            ),
        ).many(
            self.conn,
            (
                (p.id, plan_metrics.VERSION, _iso(p.at), lines * 9, lines, 2, 0, 0, 5, 1)
                for p in self.plans
                for lines in (self.random.randint(20, 500),)
            ),
        )
        records.insert_rows(
            records.FeedbackPlan,
            (
                "id",
                "ticket_key",
                "run_id",
                "created_at",
                "status",
                "sha256",
                "size",
                "approved_sha256",
                "approved_at",
                "approved_channel",
                "spent_run_id",
            ),
        ).many(
            self.conn,
            (
                (
                    p.id,
                    p.run.ticket.key,
                    p.run.id,
                    _iso(p.at),
                    p.status,
                    "a" * 64,
                    900,
                    *((None, None, None) if p.approved_at is None else ("a" * 64, _iso(p.approved_at), "web")),
                    None if p.spent is None else p.spent.id,
                )
                for p in self.feedback
            ),
        )
        records.insert_rows(records.FeedbackPlanPr, ("plan_id", "pr_url", "head_sha")).many(
            self.conn,
            ((p.id, p.pr.url, None) for p in self.feedback),
        )

    def _messages(self) -> None:
        # The questions and the operator's answers, and the report of each run that ended well.
        said: list[tuple[float, str, str, str, str, int | None, str, float | None]] = []
        for ticket in self.tickets:
            for q in ticket.questions:
                said.append((q.at, ticket.key, "worker", "question", "run", q.run.id, "Red or blue?", None))
                if q.answered_at is not None:
                    said.append((q.answered_at, ticket.key, "operator", "reply", "web", None, "Blue.", q.at))
            said += [
                (r.end, ticket.key, "worker", "report", "run", r.id, _WORDS, None)
                for r in ticket.runs
                if r.end is not None and r.status is RunStatus.DONE
            ]
        said.sort(key=_AT)
        asked = {(key, at): n for n, (at, key, _, kind, *_) in enumerate(said, start=1) if kind == "question"}
        records.insert_rows(
            records.Message,
            ("id", "subject_kind", "subject_id", "at", "source", "kind", "channel", "run_id", "body", "answers"),
        ).many(
            self.conn,
            (
                (
                    n,
                    db.SUBJECT_TICKET,
                    key,
                    _iso(at),
                    source,
                    kind,
                    channel,
                    run_id,
                    body,
                    None if of is None else asked[key, of],
                )
                for n, (at, key, source, kind, channel, run_id, body, of) in enumerate(said, start=1)
            ),
        )

    def _prs(self) -> None:
        prs = sorted((pr for t in self.tickets for pr in t.prs), key=lambda pr: pr.created)
        records.insert_rows(
            records.ObservedPr,
            (
                "url",
                "repository",
                "number",
                "head_sha",
                "base_ref",
                "state",
                "draft",
                "author",
                "observed_at",
                "title",
                "created_at",
                "ready_at",
                "review_requested_at",
                "merged_at",
                "closed_at",
            ),
        ).many(
            self.conn,
            (
                (
                    pr.url,
                    f"acme/{pr.repo}",
                    pr.number,
                    pr.sha(pr.heads),
                    "main",
                    pr.state,
                    0,
                    "op",
                    _iso(pr.ended or _LENGTH - HOUR),
                    f"{pr.ticket.key}: Make {pr.repo} do the thing",
                    _iso(pr.created),
                    None if pr.ready is None else _iso(pr.ready),
                    None if pr.ready is None or pr.number % 3 else _iso(pr.ready + MINUTE),
                    _iso(pr.ended) if pr.ended is not None and pr.state is PrState.MERGED else None,
                    _iso(pr.ended) if pr.ended is not None else None,
                )
                for pr in prs
            ),
        )
        checks = sorted(((at, pr, head, name, end) for pr in prs for head, name, end, at in pr.checks), key=_AT)
        records.insert_rows(
            records.ObservedCheckRun,
            ("pr_url", "run_id", "name", "head_sha", "conclusion", "observed_at"),
        ).many(
            self.conn,
            ((pr.url, n, name, pr.sha(head), end, _iso(at)) for n, (at, pr, head, name, end) in enumerate(checks, 1)),
        )
        self._said(prs)

    def _said(self, prs: Iterable[lives.Pr]) -> None:
        # Each review, with an inline comment beside most that ask for something, in the order they were left.
        rows: list[tuple[sql.Value, ...]] = []
        said = sorted(((at, pr, who, state) for pr in prs for who, state, at in pr.reviews), key=_AT)
        for n, (at, pr, who, state) in enumerate(said, start=1):
            seen = _iso(at + 4 * MINUTE)
            rows.append((pr.url, "review", 2 * n, who, 0, state, _iso(at), "Read it.", None, seen))
            if state != "approved":
                rows.append((pr.url, "comment", 2 * n + 1, who, 0, None, _iso(at), "Say why.", f"PRRT_{n}", seen))
        records.insert_rows(
            records.ObservedReview,
            (
                "pr_url",
                "item",
                "id",
                "author",
                "bot",
                "state",
                "created_at",
                "body",
                "thread_id",
                "observed_at",
            ),
        ).many(self.conn, rows)

    def _reviews(self) -> None:
        # canopy's own reviews: one of most PRs' first heads.
        reviewed = sorted(
            (
                (pr.ready + 2 * MINUTE, pr)
                for t in self.tickets
                for pr in t.prs
                if pr.ready is not None and self.random.random() < 0.7
            ),
            key=_AT,
        )
        rows: list[tuple[sql.Value, ...]] = []
        served: list[tuple[str, int, str, int, float]] = []
        called: list[tuple[str, int, str, int, int, int]] = []
        offered: list[tuple[int, float, str]] = []
        for n, (at, pr) in enumerate(reviewed, start=1):
            end = at + self.drawn.spread(5 * MINUTE, 0.5)
            if end >= _LENGTH:
                continue
            cost = self.drawn.spread(0.6, 0.7)
            status = ReviewRunStatus.DONE if self.random.random() < 0.96 else ReviewRunStatus.FAILED
            rows.append(
                (
                    n,
                    self._tick(at),
                    pr.url,
                    pr.sha(1),
                    pr.ticket.key,
                    pr.repo,
                    _iso(at),
                    _iso(end),
                    status,
                    json.dumps({"summary": _WORDS} if status is ReviewRunStatus.DONE else {"harness": "exited 1"}),
                    str(self.state_dir / "reviews" / f"{n}.log"),
                    f"ses_review{n}",
                    "own",
                    _definitions(at),
                    _REVIEW_MODEL,
                    *self._spent(cost),
                ),
            )
            served.append(("review_runs", n, _REVIEW_MODEL, 9, round(cost, 4)))
            called += [("review_runs", n, "read", 9, 0, 33_000), ("review_runs", n, "bash", 5, 0, 8_800)]
            self.sessions.append((f"ses_review{n}", at, end, cost, _slot(pr.repo, n)))
            if at > _LENGTH - OFFERED_DAYS * DAY:
                offered.append((n, at, agents.REVIEWER))
        records.insert_rows(
            records.ReviewRun,
            (
                "id",
                "tick_id",
                "pr_url",
                "sha",
                "ticket_key",
                "repo",
                "started_at",
                "ended_at",
                "status",
                "result_json",
                "log_path",
                "session_id",
                "purpose",
                "definitions_digest",
                "model",
                *_SPENT,
            ),
        ).many(self.conn, rows)
        self._served(served)
        self._called(called)
        self._offered("review_runs", offered)

    def _chores(self) -> None:
        rows: list[tuple[sql.Value, ...]] = []
        served: list[tuple[str, int, str, int, float]] = []
        offered: list[tuple[int, float, str]] = []
        count = max(1, round(DAYS * 6 * self.scale))
        for n in range(1, count + 1):
            at = (n - 1) / count * _LENGTH
            cost = self.drawn.spread(0.2, 0.5)
            status = ChoreRunStatus.OK if self.random.random() < 0.96 else ChoreRunStatus.FAILED
            chore = _CHORES[n % len(_CHORES)]
            rows.append(
                (
                    n,
                    self._tick(at),
                    chore,
                    _iso(at),
                    _iso(at + 4 * MINUTE),
                    status,
                    json.dumps({"summary": "Nothing to say."}),
                    str(self.state_dir / "chore-runs" / chore / f"{n}.log"),
                    f"ses_chore{n}",
                    _definitions(at),
                    _CHEAP_MODEL,
                    *self._spent(cost, 14_000),
                ),
            )
            served.append(("chore_runs", n, _CHEAP_MODEL, 6, round(cost, 4)))
            self.sessions.append((f"ses_chore{n}", at, at + 4 * MINUTE, cost, str(self.state_dir)))
            if at > _LENGTH - OFFERED_DAYS * DAY:
                offered.append((n, at, agents.CHORE))
        records.insert_rows(
            records.ChoreRun,
            (
                "id",
                "tick_id",
                "chore",
                "started_at",
                "ended_at",
                "status",
                "result_json",
                "log_path",
                "session_id",
                "definitions_digest",
                "model",
                *_SPENT,
            ),
        ).many(self.conn, rows)
        self._served(served)
        self._offered("chore_runs", offered)

    def _connectors(self) -> None:
        # Each source read by every other tick.
        records.insert_rows(
            records.ConnectorRun,
            (
                "tick_id",
                "source",
                "kind",
                "started_at",
                "ended_at",
                "status",
                "request",
                "recorded",
                "refused",
                "missed",
                "stderr",
                "fetch_seconds",
                "record_seconds",
                "changed",
            ),
        ).many(self.conn, self._polls())

    def _polls(self) -> Iterator[tuple[sql.Value, ...]]:
        every = _LENGTH / self.ticks
        for tick in range(1, self.ticks + 1, 2):
            at = (tick - 1) * every
            for source, kind in (("jira", SourceKind.TRACKER), ("github", SourceKind.VCS)):
                took = self.drawn.spread(4.0, 0.6)
                status, missed = ConnectorRunStatus.OK, None
                if self.random.random() < 0.02:
                    status = self.random.choice((ConnectorRunStatus.PARTIAL, ConnectorRunStatus.FAILED))
                    missed = "the API answered 502"
                yield (
                    tick,
                    source,
                    kind,
                    _iso(at),
                    _iso(at + took),
                    status,
                    '{"tickets":[]}',
                    '{"ticket": 6}' if kind is SourceKind.TRACKER else '{"pr": 9}',
                    '{"comment": 1}' if tick % 97 == 1 else "{}",
                    missed,
                    "",
                    round(took * 0.8, 3),
                    round(took * 0.2, 3),
                    "{}",
                )

    def _sessions(self) -> None:
        # The runtime's sessions: one for each run, and the operator's own beside them.
        for n in range(round(15_000 * self.scale)):
            at = self.random.random() * (_LENGTH - DAY)
            directory = f"/home/op/{self.random.choice(('notes', 'dotfiles', 'site'))}"
            self.sessions.append((f"ses_own{n}", at, at + HOUR, self.drawn.spread(0.4, 1.0), directory))
        self.sessions.sort()
        read = _iso(_LENGTH)
        records.insert_rows(
            records.RuntimeSession,
            (
                "session_id",
                "directory",
                "started_at",
                "updated_at",
                "updated_ms",
                "cost_usd",
                "tokens_input",
                "tokens_output",
                "tokens_reasoning",
                "tokens_cache_read",
                "tokens_cache_write",
                "read_at",
            ),
        ).many(
            self.conn,
            (
                (
                    session,
                    directory,
                    _iso(start),
                    _iso(end),
                    int((_START.timestamp() + end) * 1000),
                    round(cost, 4),
                    *self._spent(cost)[1:6],
                    read,
                )
                for session, start, end, cost, directory in self.sessions
            ),
        )

    def _served(self, served: Sequence[tuple[str, int, str, int, float]]) -> None:
        records.insert_rows(records.RunModel, ("run_table", "run_id", "model", "replies", "cost_usd")).many(
            self.conn,
            served,
        )
        read = _iso(_LENGTH)
        found = dict.fromkeys((table, run_id) for table, run_id, *_ in served)
        records.insert_rows(
            records.RunModelRead,
            ("run_table", "run_id", "status", "attempts", "read_at", "runtime_version"),
        ).many(self.conn, ((table, run_id, "found", 1, read, "2.3.0") for table, run_id in found))

    def _called(self, called: Iterable[tuple[str, int, str, int, int, int]]) -> None:
        records.insert_rows(
            records.RunTool,
            ("run_table", "run_id", "tool", "calls", "errors", "result_chars"),
        ).many(self.conn, called)

    def _offered(self, table: LiteralString, runs: Sequence[tuple[int, float, str]]) -> None:
        records.insert_rows(records.RunOffer, ("run_table", "run_id", "agent", "asked_at")).many(
            self.conn,
            ((table, run_id, agent, _iso(at)) for run_id, at, agent in runs),
        )
        records.insert_rows(records.RunOfferedServer, ("run_table", "run_id", "server", "reach")).many(
            self.conn,
            ((table, run_id, server, "all") for run_id, *_ in runs for server in _SERVERS),
        )
        reads_only = {agents.OVERSEER, agents.PLANNER, agents.REVIEWER}
        records.insert_rows(records.RunOfferedTool, ("run_table", "run_id", "tool")).many(
            self.conn,
            (
                (table, run_id, tool)
                for run_id, _, agent in runs
                for tool in _TOOLS
                if agent not in reads_only or tool not in {"edit", "write"}
            ),
        )
        records.insert_rows(records.RunOfferedSkill, ("run_table", "run_id", "skill", "listing_chars")).many(
            self.conn,
            ((table, run_id, skill, 180) for run_id, *_ in runs for skill in _SKILLS),
        )


def _iso(at: float) -> str:
    # As `db.format_time` writes it, which is several times slower and this calls some millions of times.
    return (_START + timedelta(seconds=at)).isoformat(timespec="milliseconds")[:-6] + "Z"


def _numbered[P: (lives.Plan, lives.FeedbackPlan)](plans: list[P]) -> list[P]:
    # In the order they were written, each with its id.
    plans.sort(key=lambda p: p.at)
    for n, plan in enumerate(plans, start=1):
        plan.id = n
    return plans


def _model(at: float) -> str:
    return next(model for since, model in reversed(_MODELS) if at >= since * _LENGTH)


def _definitions(at: float) -> str:
    return f"{int(at // _DEFINITIONS_EVERY):016x}"


def _slot(repo: str, n: int) -> str:
    return f"/work/large/.treehouse/{repo}-3f9c2a1b/{n % 8 + 1}/{repo}"


def _cost(run: lives.Run) -> float:
    # What half such runs cost less than, in dollars: the model of the last months costs more.
    median = {RunKind.IMPLEMENT: 2.6, RunKind.PLAN: 0.7, RunKind.FEEDBACK_PLAN: 0.5}.get(run.kind, 1.1)
    if ResumeReason.CONFLICT in run.reasons:
        median = 0.6
    return median * (1.4 if run.start >= _MODELS[-1][0] * _LENGTH else 1.0)


def _phase(ticket: lives.Ticket) -> Phase:
    if ticket.done is not None:
        return Phase.MERGED
    if ticket.prs:
        return Phase.REVIEW_PENDING
    if ticket.plans and ticket.plans[-1].status is PlanStatus.PROPOSED:
        return Phase.PLAN_PROPOSED
    return Phase.NEEDS_HUMAN


if __name__ == "__main__":
    main()
