"""What a ticket's branch changed in each repository as its PR ended, counted once it merged or closed (DESIGN §45).

A run's own change (`run_changes`) runs from its start to its end, so summing a ticket's runs counts a rebase or a
revert twice. This counts the branch whole: from where the PR's last head left its base to that head, as `git diff
--numstat` counts it in the repository's primary clone, a row per unit's PR in `unit_changes`. A live tick records a
few a tick (`fill`), each the first tick after the PR is seen merged or closed, while its commits are still in the
clone: a squash, a deleted branch, or a pruned clone loses them later. A PR seen closed and then merged is counted
again; nothing else is.

The merge base is with the PR's base branch as the clone last fetched it. A PR merged with a merge commit is already in
that branch, so its merge base is where it left the branch at the merge that took it. A unit is skipped, for a later
tick, while its repository has no primary clone or the map no longer names it. Anything else that keeps the branch
from being counted, such as a head the clone never fetched, is recorded as why, so it is not tried again.

Every read is of commits the clone already holds, by the harness's git with hooks, drivers, and textconv off (D107):
nothing here fetches, pushes, or moves a ref. The counts and paths are the branch's, untrusted; only the totals are
kept.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.core import db, records, review_diff, run_changes, sql
from canopy.core.vocab import PrState
from canopy.runs import checkpoint

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.context import Context
    from canopy.core.workspace import Repo

#: How many units one live tick counts at most, so a journal of many ended PRs fills over a few ticks, not in one.
FILL_LIMIT: Final = 10
#: How many of the base's mainline merges, newest first, are searched for the one that took a merged head.
MAX_MERGES: Final = 1000
#: The states of a PR whose branch is counted: it will not move again.
ENDED: Final = (PrState.MERGED, PrState.CLOSED)
#: How much of what git said a reason the branch was not counted holds.
_MAX_REASON: Final = 300


@dataclass(frozen=True)
class Counted:
    """A unit's branch as counted: the range, and its totals or why there are none."""

    merge_base: str | None
    #: The totals; None when `missing` says why there are none.
    counted: run_changes.Counted | None
    missing: str | None


def fill(ctx: Context, *, limit: int = FILL_LIMIT) -> int:
    """Count up to `limit` units whose PR ended with no row for how it ended, the newest observed first, and keep them.

    Returns:
        How many it recorded, those that could not be counted included.
    """
    recorded = 0
    for unit in _due(ctx.conn):
        repo = ctx.workspace.repo(unit.repo)
        if repo is None or not repo.cloned:
            continue
        found = count(ctx, repo, head=unit.head_sha, base=unit.base_ref)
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
                missing=found.missing,
                recorded_at=db.now(),
            ).or_replace().run(ctx.conn)
        recorded += 1
        if recorded >= limit:
            break
    return recorded


def count(ctx: Context, repo: Repo, *, head: str | None, base: str | None) -> Counted:
    """Count the branch at `head` against `base` in `repo`'s primary clone, from where it left the base.

    Returns:
        The merge base and the totals, or why the branch was not counted.
    """
    if head is None or base is None:
        return Counted(None, None, "canopy's reader saw no head or no base branch for the PR")
    git = checkpoint.Git(ctx.runner, repo.path, repo.name)
    try:
        fork = _fork(git, base, head)
        found = git.result(*review_diff.numstat_args(fork, head), max_stdout=review_diff.KEPT_CHARS)
    except checkpoint.SetupError as e:
        return Counted(None, None, _cut(str(e)))
    if not found.ok:
        return Counted(fork, None, _cut(f"git diff --numstat exited {found.returncode}: {found.stderr.strip()}"))
    if len(found.stdout) >= review_diff.KEPT_CHARS:
        return Counted(fork, None, "git's count ran past what canopy reads")
    return Counted(fork, run_changes.counted(review_diff.counts(found.stdout)), None)


@dataclass(frozen=True)
class _Due(records.View):
    """A unit whose PR ended, as canopy's reader last saw the PR."""

    ticket_key: str
    repo: str
    pr_url: str
    state: PrState
    head_sha: str | None
    base_ref: str | None


def _due(conn: sqlite3.Connection) -> list[_Due]:
    """The units whose PR ended and has no row for how it ended, the PR observed most recently first.

    Returns:
        Each such unit, with its PR's state, head, and base.
    """
    recorded = (
        sql.select("1")
        .from_("unit_changes c")
        .where(
            "c.ticket_key = u.ticket_key AND c.repo = u.repo AND c.pr_url = u.pr_url AND c.state = o.state",
        )
    )
    return (
        records.view(_Due, "u.ticket_key, u.repo, u.pr_url, o.state, o.head_sha, o.base_ref")
        .from_("ticket_units u")
        .join("observed_prs o ON o.url = u.pr_url")
        .where("u.repo IS NOT NULL")
        .where_in("o.state", ENDED)
        .where("NOT EXISTS ({})", recorded)
        .order_by("o.observed_at DESC, u.ticket_key, u.repo")
        .all(conn)
    )


def _fork(git: checkpoint.Git, base: str, head: str) -> str:
    """Where `head` left `base`, as the clone last fetched it: at the merge that took it, when `base` holds it.

    Returns:
        The merge base's full hash.

    Raises:
        SetupError: the clone lacks `head`, git found no merge base, or git could not look: why, for the record.
    """
    if not git.ok("cat-file", "-e", f"{head}^{{commit}}"):
        raise checkpoint.SetupError(f"its head {head[:12]} is not in the primary clone")
    tracking = f"refs/remotes/origin/{base}"
    fork = _one_line(git, "merge-base", tracking, head)
    if fork == head:
        # `base` already holds `head`, as a merge commit leaves it: the merge base is with the mainline just before the
        # merge that took it, its first parent.
        fork = _at_merge(git, tracking, head)
    if fork is None:
        raise checkpoint.SetupError(f"no merge base of {head[:12]} with {base} in the primary clone")
    return fork


def _at_merge(git: checkpoint.Git, tracking: str, head: str) -> str | None:
    """Where `head` left the mainline of `tracking`, at the newest of its merges that took `head`.

    Returns:
        The merge base with that merge's first parent, or None when none of its newest `MAX_MERGES` merges took it.
    """
    merges = git.result("rev-list", "--first-parent", "--merges", "--parents", f"--max-count={MAX_MERGES}", tracking)
    if not merges.ok:
        return None
    for line in merges.stdout.splitlines():
        _merge, mainline, *others = line.split()
        if head in others:
            return _one_line(git, "merge-base", mainline, head)
    return None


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
