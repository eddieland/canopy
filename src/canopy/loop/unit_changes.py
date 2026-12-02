"""What a ticket's branch changed in each repository as its PR ended, counted once it merged or closed (DESIGN §45).

A run's own change (`run_changes`) runs from its start to its end, so summing a ticket's runs counts a rebase or a
revert twice. This counts the branch whole: from where the PR's last head left its base to that head, as `git diff
--numstat` counts it in the repository's primary clone, with the lines written by hand apart (`file_kinds`, read as a
run's change reads them), a row per unit's PR in `unit_changes`. A live tick records a
few a tick (`fill`), each the first tick after the PR is seen merged or closed, while its commits are still in the
clone: a squash, a deleted branch, or a pruned clone loses them later. A PR seen closed and then merged, or ended
again at another head, is counted again; nothing else is.

The merge base is with the PR's base branch as the clone last fetched it, so a merged PR waits, up to `FETCH_WAIT`, for
a fetch of its base since the merge: a base fetched before may lack what the branch was rebased onto, and count it as
the branch's. That is read from the dates of the base's commits, as the host's merge dates the commit it makes: a
fast-forward made outside the host leaves none newer, and waits out `FETCH_WAIT`. A PR merged with a merge commit is
already in that branch, so its merge base is where it left the branch at the merge that took it; one the base holds with
no such merge, as a fast-forward leaves it, falls back on where the newest of the ticket's runs there left the base. A
unit is skipped, for a later tick, while its repository has no primary clone or the map no longer names it, and while
git cannot start or times out. Anything else that keeps the branch from being counted, such as a head the clone never
fetched, is recorded as why, so it is not tried again.

Every read is of commits the clone already holds, by the harness's git with hooks, drivers, and textconv off (D107):
nothing here fetches, pushes, or moves a ref. The counts and paths are the branch's, untrusted; only the totals are
kept.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import db, records, review_diff, run_changes, sql
from canopy.core.vocab import PrState
from canopy.runs import changes, checkpoint

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.context import Context
    from canopy.core.workspace import Repo

#: How many units one live tick counts at most, so a journal of many ended PRs fills over a few ticks, not in one.
FILL_LIMIT: Final = 10
#: The states of a PR whose branch is counted: it will not move again.
ENDED: Final = (PrState.MERGED, PrState.CLOSED)
#: How far before a PR's merge its base's newest commit may be and still be taken as fetched since: GitHub dates the
#: commit it makes as it merges to the second it merges.
MERGE_SLACK: Final = timedelta(minutes=1)
#: How long a merged PR waits for a fetch of its base after the merge before its branch is recorded as not counted.
FETCH_WAIT: Final = timedelta(days=7)
#: How much of what git said a reason the branch was not counted holds.
_MAX_REASON: Final = 300


@dataclass(frozen=True)
class Counted:
    """A unit's branch as counted: the range, and its totals or why there are none."""

    #: Where the branch left its base; None when canopy found no merge base.
    merge_base: str | None
    #: The totals; None when `missing` says why there are none.
    counted: run_changes.Counted | None
    #: Why the branch was not counted; None when it was.
    missing: str | None


def fill(ctx: Context, *, limit: int = FILL_LIMIT, now: datetime | None = None) -> int:
    """Count up to `limit` units whose PR ended with no row for how it ended, the newest observed first, and keep them.

    A git that could not start or timed out ends this tick's count, every unit counted so far kept: a later tick tries
    that unit again, and one tick waits on at most one git that hangs.

    Returns:
        How many it recorded, those that could not be counted included.

    Raises:
        SetupError: git could not start, or timed out.
    """
    at = now or datetime.now(UTC)
    recorded = 0
    for unit in _due(ctx.conn):
        if recorded >= limit:
            break
        repo = ctx.workspace.repo(unit.repo)
        if repo is None or not repo.cloned:
            continue
        found = _count(ctx, repo, unit, at)
        if found is None:
            continue
        with db.transaction(ctx.conn):
            records.insert(
                records.UnitChange,
                ticket_key=unit.ticket_key,
                repo=unit.repo,
                pr_url=unit.pr_url,
                state=unit.state,
                base_ref=unit.base_ref,
                merge_base_sha=found.merge_base,
                head_sha=unit.head_sha,
                files_changed=None if found.counted is None else found.counted.files_changed,
                lines_added=None if found.counted is None else found.counted.lines_added,
                lines_removed=None if found.counted is None else found.counted.lines_removed,
                hand_added=None if found.counted is None else found.counted.hand_added,
                hand_removed=None if found.counted is None else found.counted.hand_removed,
                missing=found.missing,
                recorded_at=db.now(),
            ).or_replace().run(ctx.conn)
        recorded += 1
    return recorded


@dataclass(frozen=True)
class _Due(records.View):
    """A unit whose PR ended, as canopy's reader last saw the PR."""

    ticket_key: str
    repo: str
    pr_url: str
    state: PrState
    head_sha: str | None
    base_ref: str | None
    #: When the PR merged, as its host said; None for one closed unmerged, or read before canopy read the time.
    merged_at: str | None


def _due(conn: sqlite3.Connection) -> list[_Due]:
    """The units whose PR ended and has no row for how it ended at its head, the PR observed most recently first.

    Returns:
        Each such unit, with its PR's state, head, base, and when it merged.
    """
    recorded = (
        sql.select("1")
        .from_("unit_changes c")
        .where(
            "c.ticket_key = u.ticket_key AND c.repo = u.repo AND c.pr_url = u.pr_url AND c.state = o.state "
            "AND c.head_sha IS o.head_sha",
        )
    )
    return (
        records.view(_Due, "u.ticket_key, u.repo, u.pr_url, o.state, o.head_sha, o.base_ref, o.merged_at")
        .from_("ticket_units u")
        .join("observed_prs o ON o.url = u.pr_url")
        .where("u.repo IS NOT NULL")
        .where_in("o.state", ENDED)
        .where("NOT EXISTS ({})", recorded)
        .order_by("o.observed_at DESC, u.ticket_key, u.repo")
        .all(conn)
    )


def _count(ctx: Context, repo: Repo, unit: _Due, now: datetime) -> Counted | None:
    """Count `unit`'s branch in `repo`'s primary clone, from where its head left its base to that head.

    Returns:
        The merge base and the totals, or why the branch was not counted; None to wait for a later tick, while the
        clone's base was last fetched before the PR merged.

    Raises:
        SetupError: git could not start, or timed out: a later tick tries again.
    """
    head, base = unit.head_sha, unit.base_ref
    if head is None or base is None:
        return Counted(None, None, "canopy's reader saw no head or no base branch for the PR")
    git = checkpoint.Git(ctx.runner, repo.path, repo.name)
    fork = _start(ctx.conn, git, unit, head, base, now=now)
    if not isinstance(fork, str):
        return fork
    found = git.result(*review_diff.numstat_args(fork, head), max_stdout=review_diff.KEPT_CHARS)
    if not found.ok:
        return Counted(fork, None, _cut(f"git diff --numstat exited {found.returncode}: {found.stderr.strip()}"))
    if len(found.stdout) >= review_diff.KEPT_CHARS:
        return Counted(fork, None, "git's count ran past what canopy reads")
    files = review_diff.counts(found.stdout)
    kinds = changes.file_kinds_of(git, head, [f.path for f in files], ctx.workspace.generated_paths(repo.name))
    return Counted(fork, run_changes.counted(files, None if isinstance(kinds, str) else kinds), None)


def _start(
    conn: sqlite3.Connection,
    git: checkpoint.Git,
    unit: _Due,
    head: str,
    base: str,
    *,
    now: datetime,
) -> str | Counted | None:
    """Where `unit`'s branch at `head` left `base`, once the clone holds the head and its base is fetched since.

    Returns:
        The merge base's full hash; or why the branch was not counted; or None to wait for a later tick.

    Raises:
        SetupError: git could not look.
    """
    if not git.ok("cat-file", "-e", f"{head}^{{commit}}"):
        return Counted(None, None, f"its head {head[:12]} is not in the primary clone")
    merged = _fetched_before(git, base, unit.merged_at)
    if merged is not None:
        return _waited(merged, now, base)
    fork = _fork(git, base, head) or _run_fork(conn, git, unit, head)
    if fork is None:
        return Counted(None, None, f"no merge base of {head[:12]} with {base} in the primary clone")
    return fork


def _fetched_before(git: checkpoint.Git, base: str, merged_at: str | None) -> datetime | None:
    """When the PR merged, if the clone's `base` was last fetched before then; None when it was fetched since.

    A merge puts a commit on the base made as it merges, the merge's or the squash's, so a base whose newest commit is
    older than the merge was fetched before it, and may lack commits the branch was rebased onto. A PR closed unmerged,
    or one whose merge time canopy never read, has nothing to wait for.

    Returns:
        When the PR merged, while the clone's base is older; else None.
    """
    if merged_at is None:
        return None
    merged = db.parse_time(merged_at)
    tip = _one_line(git, "log", "-1", "--format=%ct", f"refs/remotes/origin/{base}")
    if tip is None or datetime.fromtimestamp(int(tip), UTC) >= merged - MERGE_SLACK:
        return None
    return merged


def _waited(merged: datetime, now: datetime, base: str) -> Counted | None:
    """Wait for a fetch of the base after the merge, up to `FETCH_WAIT`, then record why the branch was not counted.

    Returns:
        None to wait; or the record that the base was never fetched since the PR merged.
    """
    if now - merged < FETCH_WAIT:
        return None
    return Counted(None, None, f"{base} was not fetched in the primary clone since the PR merged")


def _fork(git: checkpoint.Git, base: str, head: str) -> str | None:
    """Where `head` left `base`, as the clone last fetched it: at the merge that took it, when `base` holds it.

    Returns:
        The merge base's full hash; None when git found none, or `base` holds `head` with no merge that took it.
    """
    tracking = f"refs/remotes/origin/{base}"
    fork = _one_line(git, "merge-base", tracking, head)
    if fork != head:
        return fork
    # `base` already holds `head`, as a merge commit leaves it: the merge base is with the mainline just before the
    # merge that took it, its first parent.
    # Only the mainline's merges since `head`, so the search is as long as the base's history since the merge.
    merges = git.result("rev-list", "--first-parent", "--merges", "--parents", "--ancestry-path", f"{head}..{tracking}")
    if not merges.ok:
        return None
    for line in merges.stdout.splitlines():
        _merge, mainline, *others = line.split()
        if head in others:
            return _one_line(git, "merge-base", mainline, head)
    return None


def _run_fork(conn: sqlite3.Connection, git: checkpoint.Git, unit: _Due, head: str) -> str | None:
    """Where the newest of the ticket's runs in the repository left the base, when `head` holds it and moved on.

    For a base that holds `head` with no merge that took it, as a fast-forward leaves it.

    Returns:
        That merge base, or None when no run recorded one, or `head` does not hold it.
    """
    query = (
        sql.select("c.merge_base_sha")
        .from_("run_changes c")
        .join("runs r ON r.id = c.run_id")
        .where("r.ticket_key = ? AND c.repo = ? AND c.merge_base_sha IS NOT NULL", unit.ticket_key, unit.repo)
        .order_by("r.id DESC")
        .limit(1)
    )
    fork = records.fetch_value(conn, str, query)
    if fork is None or fork == head or not git.ok("merge-base", "--is-ancestor", fork, head):
        return None
    return fork


def _one_line(git: checkpoint.Git, *args: str) -> str | None:
    """Run `git <args>` and return what it printed, one line.

    Returns:
        The line, or None when git failed or printed nothing.
    """
    found = git.result(*args)
    line = found.stdout.strip()
    return line if found.ok and line else None


def _cut(text: str) -> str:
    """Return `text` on one line, cut to `_MAX_REASON`."""
    line = " ".join(text.split())
    return line if len(line) <= _MAX_REASON else line[: _MAX_REASON - 3] + "..."
