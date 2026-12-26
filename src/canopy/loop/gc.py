"""What canopy keeps of its own history and caches, measured for `canopy gc --dry-run` (DESIGN §26, ROADMAP M47).

`measure` reports each kind of §26's table that M47 changes: how many there are, their bytes, and what a pass with
the configured `[retention]` would remove of them, then the remote branches canopy made that nothing names any more
(`gc_branches.py`), which no pass removes. It removes nothing, and runs nothing but `git count-objects` and
`git for-each-ref`.
`file_kinds` finds the files a pass removes, `row_kinds` the journal's rows, and `memory_text` the memory's text, for
the pass (`gc_pass.py`) and the dry run alike, so the two agree.
"""

from __future__ import annotations

import os
import sqlite3
import stat
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

import canopy_sandbox

from canopy.chores import start as chore_start
from canopy.core import checklist_answers, db, hostgit, memory_manage, records, run_changes, session_index, sql
from canopy.core.context import db_path
from canopy.core.vocab import Decider, PrState, TickStatus
from canopy.explorations import sources as exploration_sources
from canopy.explorations import start as exploration_start
from canopy.infra import lock, logs, procs
from canopy.loop import attention, gc_branches
from canopy.reviews import start as review_start
from canopy.runs import dispatch

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import datetime

    from canopy.core.config import Retention
    from canopy.core.context import Context

TICKS_DIR: Final = "ticks"
#: A file under the run directories that no journal row names goes only once it is this old: a review run writes its
#: prompt before its row (DESIGN §26).
UNRECORDED_AGE: Final = timedelta(hours=1)
KIB: Final = 1024
MIB: Final = KIB * KIB
_COUNT_OBJECTS_TIMEOUT_SECONDS: Final = 60
#: A table of the journal a pass removes rows of (DESIGN §26, The journal).
type RowTable = Literal[
    "decisions",
    "connector_runs",
    "connector_holds",
    "derivations",
    "request_derivations",
    "build_derivations",
    "observed_check_runs",
    "observed_status_runs",
]
#: The bytes of each row's text, in each table a pass removes rows of: what it holds, not the pages it fills.
_DECISION_BYTES: Final = sql.frag(
    "length(CAST(action AS BLOB)) + length(CAST(rationale AS BLOB)) + length(CAST(created_at AS BLOB)) + "
    "coalesce(length(CAST(ticket_key AS BLOB)), 0) + coalesce(length(CAST(repo AS BLOB)), 0) + "
    "coalesce(length(CAST(chore AS BLOB)), 0) + coalesce(length(CAST(pr AS BLOB)), 0)",
)
_RUN_BYTES: Final = sql.frag(
    "length(CAST(request AS BLOB)) + length(CAST(recorded AS BLOB)) + length(CAST(refused AS BLOB)) + "
    "length(CAST(stderr AS BLOB)) + coalesce(length(CAST(missed AS BLOB)), 0) + "
    "coalesce(length(CAST(query_result AS BLOB)), 0) + coalesce(length(CAST(review_query_result AS BLOB)), 0)",
)
_DERIVED_BYTES: Final = sql.frag(
    "length(CAST(ticket_key AS BLOB)) + coalesce(length(CAST(repo AS BLOB)), 0) + length(CAST(phases AS BLOB)) + "
    "coalesce(length(CAST(stale AS BLOB)), 0) + coalesce(length(CAST(overseer_phase AS BLOB)), 0)",
)
_REQUEST_DERIVED_BYTES: Final = sql.frag(
    "length(CAST(pr_url AS BLOB)) + length(CAST(action AS BLOB)) + coalesce(length(CAST(reason AS BLOB)), 0) + "
    "coalesce(length(CAST(head_sha AS BLOB)), 0) + coalesce(length(CAST(stale AS BLOB)), 0)",
)
_BUILD_DERIVED_BYTES: Final = sql.frag(
    "length(CAST(ticket_key AS BLOB)) + length(CAST(repo AS BLOB)) + length(CAST(action AS BLOB)) + "
    "length(CAST(reason AS BLOB)) + coalesce(length(CAST(held_by AS BLOB)), 0)",
)
_CHECK_RUN_BYTES: Final = sql.frag(
    "length(CAST(pr_url AS BLOB)) + length(CAST(name AS BLOB)) + length(CAST(head_sha AS BLOB)) + "
    "length(CAST(conclusion AS BLOB)) + length(CAST(observed_at AS BLOB))",
)
_STATUS_RUN_BYTES: Final = sql.frag(
    "length(CAST(pr_url AS BLOB)) + length(CAST(name AS BLOB)) + length(CAST(head_sha AS BLOB)) + "
    "coalesce(length(CAST(conclusion AS BLOB)), 0) + length(CAST(observed_at AS BLOB))",
)


@dataclass(frozen=True)
class Kind:
    """One kind canopy keeps: how many there are, their bytes, what a pass would remove of them, and by what rule.

    `unit` says what `count` counts: files, rows, pages, objects, packs, or directories. Sizes are in bytes.
    """

    name: str
    unit: str
    count: int
    size: int
    removable: int
    removable_size: int
    rule: str


@dataclass(frozen=True)
class Found:
    """A file of one kind: where it is, its bytes, and whether a pass removes it."""

    path: Path
    size: int
    removable: bool


@dataclass(frozen=True)
class FileKind:
    """A kind of file a pass removes, as the dry run names it, with the rule that removes it and each file found."""

    name: str
    rule: str
    files: Sequence[Found]

    def kind(self) -> Kind:
        """Tally the files as the dry run reports them.

        Returns:
            The kind, its count the files found.
        """
        tally = _Tally()
        for found in self.files:
            tally.add(found.size, removable=found.removable)
        return tally.kind(self.name, "files", self.rule)


@dataclass(frozen=True)
class RowKind:
    """A kind of row in the journal, as the dry run names it, with the conditions that pick its rows.

    The dry run counts the rows `removable` picks, and the pass deletes those same rows, so the two agree.
    """

    name: str
    table: RowTable
    #: Which of the table's rows are of this kind.
    rows: sql.Fragment
    #: A row's bytes: what it holds, not the pages it fills.
    size: sql.Fragment
    #: Which of the kind's rows a pass removes.
    removable: sql.Fragment
    rule: str

    def kind(self, conn: sqlite3.Connection) -> Kind:
        """Tally the rows as the dry run reports them.

        Returns:
            The kind, its count the rows of it.
        """
        tallied = (
            records.view(
                _RowTally,
                "count(*) AS rows, sum({}) AS size, sum(coalesce({}, 0)) AS removable,"
                " sum(CASE WHEN {} THEN {} END) AS removable_size",
                self.size,
                self.removable,
                self.removable,
                self.size,
            )
            .from_(self.table)
            .where("{}", self.rows)
        )
        [found] = tallied.all(conn)
        return found.kind(self.name, self.rule)

    def delete(self) -> records.Delete[records.Row]:
        """The statement that deletes the rows the dry run counts as removable.

        Returns:
            The DELETE.
        """
        return records.delete(records.of_table(self.table)).where("{}", self.rows).where("{}", self.removable)


@dataclass(frozen=True)
class Report:
    """What `canopy gc --dry-run` reports: each kind, the journal's size in bytes, and what could not be read."""

    at: str
    kinds: Sequence[Kind]
    journal_size: int
    notes: Sequence[str]
    #: The remote branches canopy made that nothing names any more, for the operator to delete: canopy deletes none.
    branches: Sequence[gc_branches.Branch] = ()


def measure(ctx: Context, now: datetime) -> Report:
    """Count what canopy keeps in the workspace, and what a pass at `now` would remove, changing nothing.

    Returns:
        The report, each kind in the order of §26's table.
    """
    retention = ctx.config.retention
    journal = db_path(ctx.ws)
    notes: list[str] = []
    kinds = [
        *(k.kind() for k in file_kinds(ctx, now)),
        _log_files(ctx.state_dir, retention),
        *(k.kind(ctx.conn) for k in row_kinds(ctx.conn, now, retention)),
        _overseer_attention(ctx.conn),
        *_journal_space(ctx.conn, journal),
        *_git_objects(ctx, notes),
        _sandbox_caches(),
        memory_text(ctx.conn, now, retention),
        _sessions_index(ctx.state_dir),
    ]
    branches = gc_branches.unnamed(ctx, notes)
    size = _regular_size(journal) or 0
    return Report(at=db.format_time(now), kinds=kinds, journal_size=size, notes=notes, branches=branches)


def file_kinds(ctx: Context, now: datetime) -> list[FileKind]:
    """The files of runs, ticks, chore runs, and reviews, then the unrecorded, each removable as a pass at `now` would.

    The diffs a worker or task run kept (DESIGN §45, §42) are a kind of their own, apart from its log and prompt.

    A file is removable only when it is a regular file inside the state directory, through no link, and its row ended
    before its retention while its run, if it has one, holds no lifelock; a file no row names, once an hour old.

    Returns:
        The kinds, in the order of §26's table.
    """
    retention = ctx.config.retention
    files = _Files(ctx.state_dir.absolute())
    runs = retention_cutoff(now, retention.run_files_days)
    by_runs = f"run_files_days = {retention.run_files_days}"
    worker = _run_files(ctx.conn, runs)
    task = _task_run_files(ctx.conn, runs)
    return [
        files.kind("run files", worker.files, by_runs),
        files.kind("task run files", task.files, by_runs),
        files.kind("kept diffs", [*worker.diffs, *task.diffs], by_runs),
        files.kind(
            "tick files",
            _tick_files(ctx.conn, files.root, retention_cutoff(now, retention.tick_files_days), runs),
            f"tick_files_days = {retention.tick_files_days}, not ok: run_files_days",
        ),
        files.kind(
            "chore run files",
            _logged(ctx.conn, "chore_runs", runs, ".prompt", exploration_start.STANDING_SUFFIX),
            by_runs,
        ),
        files.kind("review files", _logged(ctx.conn, "review_runs", runs, ".prompt", ".diff"), by_runs),
        # Last: a file is unrecorded only once every row's files have been read.
        files.unrecorded(now),
    ]


def retention_cutoff(now: datetime, days: int) -> str:
    """The journal time before which a kind kept `days` is past its retention.

    Returns:
        The time as the journal stores it; for `days` 0, which keeps the kind forever, "", which no time is before.
    """
    return db.format_time(now - timedelta(days=days)) if days else ""


def row_kinds(conn: sqlite3.Connection, now: datetime, retention: Retention) -> list[RowKind]:
    """The rows a pass removes from the journal: the harness's attention items, connector runs, derivations, check runs.

    A row goes once it is older than `journal_days` and outside the attention list's window, the newest
    `attention.HISTORY_TICKS` ticks that closed `ok`, so the list, each item's open-since, and what the sinks are told
    stay as they were; a journal with fewer `ok` ticks than the window has none outside it. A poll's connector run,
    made between ticks, is outside once it started before the window's oldest tick. Each source's newest run and its
    newest that recorded the query's result stay whatever their age (DESIGN §26, §30). A kept check run is read only at
    its PR's head (DESIGN §35), so one goes once older than `journal_days` and its PR is seen at another head, merged,
    or closed; one of a PR no read recorded, or recorded with no head, stays, since nothing says its head moved.

    Returns:
        The kinds, in the order of §26's table.
    """
    cutoff = retention_cutoff(now, retention.journal_days)
    window = _window(conn)
    rule = f"journal_days = {retention.journal_days}, outside {attention.HISTORY_TICKS} ok ticks"
    return [
        RowKind(
            "harness attention",
            "decisions",
            _harness(),
            _DECISION_BYTES,
            sql.frag("tick_id < ? AND created_at < ?", window.tick_id, cutoff),
            rule,
        ),
        RowKind(
            "connector runs",
            "connector_runs",
            sql.frag("1"),
            _RUN_BYTES,
            sql.all_of(
                sql.frag("coalesce(tick_id < ?, started_at < ?)", window.tick_id, window.started_at),
                sql.frag("started_at < ?", cutoff),
                sql.not_in("id", _newest_runs(conn)),
            ),
            f"{rule}, newest kept",
        ),
        RowKind(
            "connector holds",
            "connector_holds",
            sql.frag("1"),
            sql.frag(
                "length(CAST(source AS BLOB)) + length(CAST(kind AS BLOB)) + "
                "length(CAST(limited_until AS BLOB)) + length(CAST(stderr AS BLOB)) + "
                "coalesce(length(CAST(other_failure AS BLOB)), 0)",
            ),
            sql.frag("limited_until < ?", cutoff),
            f"journal_days = {retention.journal_days} since lift",
        ),
        RowKind(
            "derivations",
            "derivations",
            sql.frag("1"),
            _DERIVED_BYTES,
            sql.frag("tick_id < ? AND tick_id IN (SELECT id FROM ticks WHERE started_at < ?)", window.tick_id, cutoff),
            rule,
        ),
        RowKind(
            "request derivations",
            "request_derivations",
            sql.frag("1"),
            _REQUEST_DERIVED_BYTES,
            sql.frag("tick_id < ? AND tick_id IN (SELECT id FROM ticks WHERE started_at < ?)", window.tick_id, cutoff),
            rule,
        ),
        RowKind(
            "build derivations",
            "build_derivations",
            sql.frag("1"),
            _BUILD_DERIVED_BYTES,
            sql.frag("tick_id < ? AND tick_id IN (SELECT id FROM ticks WHERE started_at < ?)", window.tick_id, cutoff),
            rule,
        ),
        RowKind(
            "check runs",
            "observed_check_runs",
            sql.frag("1"),
            _CHECK_RUN_BYTES,
            sql.all_of(
                sql.frag("observed_at < ?", cutoff),
                sql.frag(
                    "EXISTS (SELECT 1 FROM observed_prs p WHERE p.url = observed_check_runs.pr_url AND "
                    "(p.state IN (?, ?) OR (p.head_sha IS NOT NULL AND p.head_sha != observed_check_runs.head_sha)))",
                    PrState.MERGED,
                    PrState.CLOSED,
                ),
            ),
            f"journal_days = {retention.journal_days}, not at its PR's head",
        ),
        RowKind(
            "status runs",
            "observed_status_runs",
            sql.frag("1"),
            _STATUS_RUN_BYTES,
            sql.all_of(
                sql.frag("observed_at < ?", cutoff),
                sql.frag(
                    "EXISTS (SELECT 1 FROM observed_prs p WHERE p.url = observed_status_runs.pr_url AND "
                    "(p.state IN (?, ?) OR (p.head_sha IS NOT NULL AND p.head_sha != observed_status_runs.head_sha)))",
                    PrState.MERGED,
                    PrState.CLOSED,
                ),
            ),
            f"journal_days = {retention.journal_days}, not at its PR's head",
        ),
    ]


def memory_text(conn: sqlite3.Connection, now: datetime, retention: Retention) -> Kind:
    """The text of notes and proposals no longer in force (DESIGN §28), removable `memory_days` after they left it.

    A memory leaves force when it is invalidated, or when a newer one supersedes it. A lesson's text is never removed.
    The pass removes what this counts as removable, by the same condition (`memory_manage.expire`).

    Returns:
        The kind, counting rows that still hold text.
    """
    expired = memory_manage.retired_before(retention_cutoff(now, retention.memory_days))
    tallied = (
        records.view(
            _RowTally,
            "count(*) AS rows, sum(length(CAST(body AS BLOB))) AS size, sum({}) AS removable,"
            " sum(CASE WHEN {} THEN length(CAST(body AS BLOB)) END) AS removable_size",
            expired,
            expired,
        )
        .from_("memories")
        .where("{}", memory_manage.RETIRED)
        .where("body IS NOT NULL")
    )
    [found] = tallied.all(conn)
    return found.kind("memory text", f"memory_days = {retention.memory_days}")


@dataclass(frozen=True)
class _RowTally(records.View):
    """One kind's rows as a query tallies them: a sum is None where it adds no row up."""

    rows: int
    #: The bytes the rows hold.
    size: int | None
    #: How many of the rows a pass removes, and their bytes.
    removable: int | None
    removable_size: int | None

    def kind(self, name: str, rule: str) -> Kind:
        """The kind `name`, kept by `rule`, with this tally: a sum of no row counts as 0.

        Returns:
            The kind, its count the rows of it.
        """
        return Kind(name, "rows", self.rows, self.size or 0, self.removable or 0, self.removable_size or 0, rule)


@dataclass(frozen=True)
class _Log(records.View):
    """A run as its files are found: its id, when it ended, None while it has not, and its log's path."""

    id: int
    ended_at: str | None
    log_path: str


@dataclass(frozen=True)
class _Leased(records.View):
    """A repository a worker run leased a worktree of."""

    run_id: int
    repo: str


@dataclass(frozen=True)
class _Ended(records.View):
    """A tick as its files are found: how it closed, and when, None while it has not."""

    id: int
    status: TickStatus
    ended_at: str | None


@dataclass(frozen=True)
class _Owned:
    """The files a journal row names, when its run or tick ended, and the time before which that is past retention.

    `ended_at` is None while it has not ended. `lifelock`, when set, is the lock its run holds while it lives.
    """

    paths: tuple[Path, ...]
    ended_at: str | None
    cutoff: str
    lifelock: Path | None = None

    @property
    def expired(self) -> bool:
        """Whether the row ended before its cutoff, and its run, if it has one, holds no lifelock."""
        if self.ended_at is None or not self.ended_at < self.cutoff:
            return False
        return self.lifelock is None or not lock.held(self.lifelock)


@dataclass(frozen=True)
class _RunOwned:
    """What the runs of one table own: their logs and prompts, and apart from them, the diffs they kept."""

    files: Sequence[_Owned]
    diffs: Sequence[_Owned]


@dataclass
class _Tally:
    count: int = 0
    size: int = 0
    removable: int = 0
    removable_size: int = 0

    def add(self, size: int, *, removable: bool) -> None:
        self.count += 1
        self.size += size
        if removable:
            self.removable += 1
            self.removable_size += size

    def kind(self, name: str, unit: str, rule: str) -> Kind:
        return Kind(name, unit, self.count, self.size, self.removable, self.removable_size, rule)


@dataclass
class _Files:
    """The files of every journal row read so far, in the state directory `root`, for the unrecorded ones after."""

    root: Path
    recorded: set[Path] = field(default_factory=set[Path])

    def kind(self, name: str, owned: Iterable[_Owned], rule: str) -> FileKind:
        """Find the files `owned` names, each removable once its row is past its retention.

        Returns:
            The kind, holding the files that are there.
        """
        files: list[Found] = []
        for row in owned:
            sizes = [(p, _regular_size(p) if self._inside(p) else None) for p in row.paths]
            self.recorded.update(p.with_suffix("").absolute() for p in row.paths)
            present = [(p, size) for p, size in sizes if size is not None]
            expired = bool(present) and row.expired
            files.extend(Found(p, size, removable=expired) for p, size in present)
        return FileKind(name, rule, files)

    def unrecorded(self, now: datetime) -> FileKind:
        """Find the files under the run directories that no row read so far names: removable once an hour old.

        Lifelocks are left out: reconcile removes them (DESIGN §26's table, unchanged).

        Returns:
            The kind.
        """
        files: list[Found] = []
        before = (now - UNRECORDED_AGE).timestamp()
        for directory in self._run_dirs():
            for path in sorted(directory.iterdir()):
                if path.suffix == ".lock" or path.with_suffix("").absolute() in self.recorded:
                    continue
                found = _regular_stat(path)
                if found is not None:
                    files.append(Found(path, found.st_size, removable=found.st_mtime < before))
        return FileKind("unrecorded files", "an hour old", files)

    def _run_dirs(self) -> list[Path]:
        dirs = [self.root / d for d in (dispatch.RUNS_DIR, TICKS_DIR, review_start.REVIEWS_DIR)]
        chores = self.root / chore_start.RUNS_DIR
        if _is_dir(chores):
            dirs.extend(sorted(chores.iterdir()))
        explorations = self.root / exploration_sources.EXPLORATIONS_DIR
        if _is_dir(explorations):
            dirs.extend(d / exploration_sources.RUNS_DIR for d in sorted(explorations.iterdir()))
        return [d for d in dirs if _is_dir(d)]

    def _inside(self, path: Path) -> bool:
        # Only a file the state directory holds, through no link: a row's path is the journal's word for it.
        return Path(os.path.realpath(path.parent)).is_relative_to(os.path.realpath(self.root))


def _logged(conn: sqlite3.Connection, table: db.RunTable, cutoff: str, *suffixes: str) -> list[_Owned]:
    """Each run's log in `table`, the files beside it named by `suffixes`, and the lifelock it holds while it lives.

    Returns:
        What each row owns, oldest first.
    """
    owned: list[_Owned] = []
    for r in records.view(_Log).from_(table).order_by("id").all(conn):
        log = Path(r.log_path)
        paths = (log, *(log.with_suffix(s) for s in suffixes))
        owned.append(_Owned(paths, r.ended_at, cutoff, lifelock=procs.lifelock(log)))
    return owned


def _run_files(conn: sqlite3.Connection, cutoff: str) -> _RunOwned:
    """Each worker run's log, its prompt, and the diffs it kept, with the lifelock it holds while it lives.

    A run keeps, for each repository it leased, its own change and its branch against its base, with that diff's head
    (DESIGN §29, §45), and the diff of each stretch it pushed after a checklist (§42). A run that wrote a plan keeps its
    prompt as long as the plan, forever, so the plan's archive can say what its planner was given (§25).

    Returns:
        What each run owns, oldest first, its kept diffs apart.
    """
    repos: dict[int, list[str]] = {}
    slots = sql.select("run_id, repo").from_("run_slots").where("repo IS NOT NULL").order_by("run_id, repo")
    for slot in records.fetch_all(conn, _Leased, slots):
        repos.setdefault(slot.run_id, []).append(slot.repo)
    stretches = _stretches(conn, "run_id")
    planned = sql.union(sql.select("run_id").from_("plans"), sql.select("run_id").from_("feedback_plans"))
    planned_ids = set(records.fetch_values(conn, int, planned))
    owned: list[_Owned] = []
    diffs: list[_Owned] = []
    for r in records.view(_Log).from_("runs").order_by("id").all(conn):
        log = Path(r.log_path)
        run_id = r.id
        kept = (
            *run_changes.files(log, repos.get(run_id, [])),
            *(checklist_answers.diff_path(log, repo, shown) for repo, shown in stretches.get(run_id, [])),
        )
        prompt = log.with_suffix(".prompt")
        lifelock = procs.lifelock(log)
        if run_id in planned_ids:
            # A cutoff of "" is one no time is before: kept forever.
            owned.append(_Owned((prompt,), r.ended_at, "", lifelock=lifelock))
            paths = (log,)
        else:
            paths = (log, prompt)
        owned.append(_Owned(paths, r.ended_at, cutoff, lifelock=lifelock))
        diffs.append(_Owned(kept, r.ended_at, cutoff, lifelock=lifelock))
    return _RunOwned(owned, diffs)


def _task_run_files(conn: sqlite3.Connection, cutoff: str) -> _RunOwned:
    """Each task run's log, its prompt, and the diffs it kept, as a worker run's (DESIGN §36, §45), with its lifelock.

    Its report is the task's, kept in the state directory's `tasks/`, and never removed here.

    Returns:
        What each task run owns, oldest first, its kept diffs apart.
    """
    stretches = _stretches(conn, "task_run_id")
    owned: list[_Owned] = []
    diffs: list[_Owned] = []
    for run in records.select(records.TaskRun).order_by("id").all(conn):
        log = Path(run.log_path)
        kept = (
            *run_changes.files(log, [run.repo]),
            *(checklist_answers.diff_path(log, repo, shown) for repo, shown in stretches.get(run.id, [])),
        )
        lifelock = procs.lifelock(log)
        owned.append(_Owned((log, log.with_suffix(".prompt")), run.ended_at, cutoff, lifelock))
        diffs.append(_Owned(kept, run.ended_at, cutoff, lifelock))
    return _RunOwned(owned, diffs)


def _stretches(conn: sqlite3.Connection, column: Literal["run_id", "task_run_id"]) -> dict[int, list[tuple[str, str]]]:
    """Return each run's checklist stretches (DESIGN §42), as its repository and the commit it was shown its list at.

    Returns:
        The stretches by the run's id in `column`.
    """
    found: dict[int, list[tuple[str, str]]] = {}
    for push in records.select(records.ChecklistPush).order_by("rowid").all(conn):
        run_id = push.run_id if column == "run_id" else push.task_run_id
        if run_id is not None:
            found.setdefault(run_id, []).append((push.repo, push.shown_sha))
    return found


def _tick_files(conn: sqlite3.Connection, state_dir: Path, ok_cutoff: str, other_cutoff: str) -> list[_Owned]:
    # A tick that did not close `ok` is one the operator debugs, so it keeps its files as long as a run's.
    return [
        _Owned(
            tuple(state_dir / TICKS_DIR / f"{tick.id}{suffix}" for suffix in (".log", ".prompt")),
            tick.ended_at,
            cutoff=ok_cutoff if tick.status is TickStatus.OK else other_cutoff,
        )
        for tick in records.view(_Ended).from_("ticks").order_by("id").all(conn)
    ]


def _log_files(state_dir: Path, retention: Retention) -> Kind:
    """`canopy.log` and its rotated files, and the rotated ones a rotation now would shift past `log_keep`.

    Returns:
        The kind. Nothing is removable while `log_max_mib` or `log_keep` is 0, or the log is under the limit.
    """
    current = state_dir / logs.LOG_FILE_NAME
    size = _regular_size(current)
    rotates = size is not None and retention.log_max_mib > 0 and size > retention.log_max_mib * MIB
    tally = _Tally()
    if size is not None:
        tally.add(size, removable=False)
    rotated = [(int(m[1]), p) for p in _listing(state_dir) if (m := logs.ROTATED_RE.fullmatch(p.name)) is not None]
    for index, path in sorted(rotated):
        found = _regular_size(path)
        if found is not None:
            after = index + 1 if rotates else index
            tally.add(found, removable=retention.log_keep > 0 and after > retention.log_keep)
    rule = f"log_max_mib = {retention.log_max_mib}, log_keep = {retention.log_keep}"
    return tally.kind("canopy.log", "files", rule + (", due to rotate" if rotates else ""))


def _overseer_attention(conn: sqlite3.Connection) -> Kind:
    """The attention rows the overseer recorded, which a pass keeps: the evaluation corpus (DESIGN §26, Open).

    Returns:
        The kind, nothing of it removable.
    """
    recorded = sql.all_of(sql.frag("action LIKE ?", f"{attention.ACTION_PREFIX}%"), sql.frag("NOT ({})", _harness()))
    return RowKind(
        "overseer attention",
        "decisions",
        recorded,
        _DECISION_BYTES,
        sql.frag("0"),
        "kept: the evaluation corpus",
    ).kind(conn)


def _harness() -> sql.Fragment:
    """The attention rows the harness raised itself.

    An item of a reason only it records, or of one it raises from its causes and marked as its own: the overseer
    recorded those before the harness held them, and a guard records one as it refuses the overseer (DESIGN §37).

    Returns:
        The condition.
    """
    actions = [f"{attention.ACTION_PREFIX}{reason}" for reason in sorted(attention.ALWAYS_HARNESS)]
    from_causes = [f"{attention.ACTION_PREFIX}{reason}" for reason in sorted(attention.FROM_CAUSES)]
    return sql.any_of(
        sql.in_("action", actions),
        sql.all_of(sql.in_("action", from_causes), sql.frag("decider = ?", Decider.HARNESS)),
    )


@dataclass(frozen=True)
class _Window(records.View):
    """The oldest tick inside the attention list's window, and when it started; 0 and None while there is none."""

    tick_id: int
    started_at: str | None


def _window(conn: sqlite3.Connection) -> _Window:
    """The oldest tick inside the attention list's window, the newest `attention.HISTORY_TICKS` that closed `ok`.

    Returns:
        It, or tick 0, which no tick is before, when the journal has fewer `ok` ticks than the window.
    """
    oldest = (
        records.view(_Window, "id AS tick_id, started_at")
        .from_("ticks")
        .where("status = ?", TickStatus.OK)
        .order_by("id DESC")
        .limit(1, offset=attention.HISTORY_TICKS - 1)
        .one(conn)
    )
    return _Window(0, None) if oldest is None else oldest


def _newest_runs(conn: sqlite3.Connection) -> list[int]:
    """Each source's newest run, and its newest that recorded the query's result, which a pass keeps.

    `canopy status` and `connector_failed` read the first, and the derivation the second (DESIGN §30).

    Returns:
        Their ids.
    """
    newest = sql.union(
        sql.select("max(id)").from_("connector_runs").group_by("source"),
        sql.select("max(id)").from_("connector_runs").where("query_result IS NOT NULL").group_by("source"),
    )
    return records.fetch_values(conn, int, newest)


def _journal_space(conn: sqlite3.Connection, journal: Path) -> list[Kind]:
    """The journal's free pages, which only `--vacuum` gives back, and its WAL, which each pass checkpoints.

    Returns:
        The free pages' kind, then the WAL's.
    """
    [page_size] = records.fetch_values(conn, int, sql.frag("PRAGMA page_size"))
    [free] = records.fetch_values(conn, int, sql.frag("PRAGMA freelist_count"))
    wal = _regular_size(journal.with_name(f"{journal.name}-wal"))
    wal_count, wal_bytes = (1, wal) if wal is not None else (0, 0)
    return [
        Kind("journal free pages", "pages", free, free * page_size, 0, 0, "--vacuum"),
        Kind("journal WAL", "files", wal_count, wal_bytes, wal_count, wal_bytes, "checkpointed"),
    ]


def _git_objects(ctx: Context, notes: list[str]) -> list[Kind]:
    """The loose objects and the packs in each primary clone, from `git count-objects -v`, which changes nothing.

    Each clone's own numbers are a note, so a clone drifting past `pools.git_max_packs` shows before it costs a fetch;
    a clone git cannot read is left out, with a note saying so.

    Returns:
        The loose objects' kind, then the packs'.
    """
    loose, packs = _Tally(), _Tally()
    for repo in ctx.workspace.repos:
        if not _is_dir(repo.path):
            notes.append(f"{repo.name}: no primary clone at {repo.path}")
            continue
        counts = count_objects(ctx.runner, repo.path)
        if counts is None:
            notes.append(f"{repo.name}: git count-objects failed in {repo.path}")
            continue
        notes.append(_clone_note(repo.name, counts))
        loose.count += counts.get("count", 0)
        loose.size += counts.get("size", 0) * KIB
        packs.count += counts.get("packs", 0)
        packs.size += counts.get("size-pack", 0) * KIB
    return [loose.kind("git loose objects", "objects", "--git"), packs.kind("git packs", "packs", "--git")]


def _clone_note(name: str, counts: Mapping[str, int]) -> str:
    """One clone's loose objects, packs, and garbage, as `--dry-run` notes them.

    Returns:
        The note.
    """
    loose = f"{counts.get('count', 0)} loose objects ({counts.get('size', 0) / KIB:.1f} MiB)"
    packs = f"{counts.get('packs', 0)} packs ({counts.get('size-pack', 0) / KIB:.1f} MiB)"
    garbage = counts.get("garbage", 0)
    left = f", and {garbage} garbage files an interrupted fetch may have left" if garbage else ""
    return f"{name}: {loose} and {packs}{left}"


def count_objects(runner: procs.Runner, clone: Path) -> dict[str, int] | None:
    """`git count-objects -v` in `clone`, each line's number by its name; sizes are in KiB.

    Returns:
        The numbers, or None when git could not run or failed.
    """
    try:
        done = runner.run(hostgit.argv("count-objects", "-v"), cwd=clone, timeout=_COUNT_OBJECTS_TIMEOUT_SECONDS)
    except procs.ProcError:
        return None
    if done.returncode != 0 or done.timed_out:
        return None
    counts: dict[str, int] = {}
    for line in done.stdout.splitlines():
        name, _, value = line.partition(":")
        if value.strip().isdigit():
            counts[name.strip()] = int(value)
    return counts


def tree_size(root: Path) -> int:
    """The bytes of the regular files under `root`, following no link.

    Returns:
        Their sum; a file that cannot be read counts nothing.
    """
    total = 0
    for parent, _dirs, names in os.walk(root):
        for name in names:
            total += _regular_size(Path(parent) / name) or 0
    return total


def _sandbox_caches() -> Kind:
    """Each role's cache under `$XDG_CACHE_HOME/canopy/sandbox/`, which only `--caches` empties (DESIGN §24).

    Returns:
        The kind, counting role directories and the bytes of the regular files in them.
    """
    tally = _Tally()
    for role in _listing(canopy_sandbox.cache_root()):
        if _is_dir(role):
            tally.add(tree_size(role), removable=False)
    return tally.kind("sandbox caches", "directories", "--caches")


def _sessions_index(state_dir: Path) -> Kind:
    """The index of what the runtime's sessions said (ROADMAP M72), a cache the loop's wait keeps at `text`.

    Returns:
        The kind, counting the index's database: the loop's wait, not a pass, removes it below `text`.
    """
    size = session_index.size(state_dir)
    count = int(size is not None)
    return Kind("sessions index", "files", count, size or 0, 0, 0, 'kept at sessions.search = "text"')


def _regular_stat(path: Path) -> os.stat_result | None:
    try:
        found = path.lstat()
    except OSError:
        return None
    return found if stat.S_ISREG(found.st_mode) else None


def _regular_size(path: Path) -> int | None:
    found = _regular_stat(path)
    return found.st_size if found is not None else None


def _is_dir(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def _listing(directory: Path) -> list[Path]:
    try:
        return sorted(directory.iterdir())
    except OSError:
        return []
