"""The checkpoint in a run's slot (DESIGN §8): its branch checked out detached, and its push verified after the agent.

A worker's run (`worker.py`) and a task's (`task_run.py`) share them. Every git step runs through the runner with the
harness's flags (D107), and no step makes a local branch (D109): the pushed branch is the checkpoint.
"""

from __future__ import annotations

import itertools
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.core import commit_hooks, hostgit
from canopy.core.config import AUTOSQUASH
from canopy.infra import procs

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from canopy.infra import logs

_GIT_TIMEOUT_SECONDS: Final = 300
#: The most commits a note names that lack one of canopy's marks; it counts the rest.
_MAX_NAMED: Final = 5
#: The most of origin's commits since the start that `_held` merges a commit left behind into.
_MAX_FOLDS: Final = 20
#: Origin's other name, for a push that must move no remote-tracking ref: under it, git has none to move.
_UNTRACKED: Final = "canopy-untracked"
#: How the HEAD reflog's subject starts for a commit made by `git commit --amend`.
_AMEND: Final = "commit (amend)"


class SetupError(Exception):
    """A git step before or after the agent failed, or something else the run needed before its agent started."""


class TimedOutError(SetupError):
    """A git step was ended at its timeout, so whatever it asked of origin may still be done."""


@dataclass(frozen=True)
class Start:
    """Where a run's slot started: HEAD's commit, how many entries HEAD's reflog then had, and origin's branch.

    `pushed` is the commit the branch held on origin when the run started, or "" if origin did not have it.
    """

    commit: str
    moves: int
    pushed: str


@dataclass(frozen=True)
class Pushed:
    """What the push check (`ensure_pushed`) found of a slot's work on origin."""

    #: The commit origin's branch was at as the check last read it, after its own push if it made one: the run's head
    #: there, never read again later, when someone else may have moved it. "" when origin has no such branch.
    head: str
    #: Why the work is not on origin; "" when it is, or when the agent committed nothing.
    unpushed: str = ""
    #: Where origin's branch was before the check's own push put the slot's HEAD there, "" when origin had no branch;
    #: None when the check pushed nothing, or its push failed. The commits past it are the harness's push, not the
    #: worker's (DESIGN §45).
    harness_from: str | None = None


class Git:
    """git in one slot, through the runner. `name` is the slot's repository, for errors, or "" to leave it unnamed."""

    def __init__(self, runner: procs.Runner, slot: Path, name: str = "", env: Mapping[str, str] = hostgit.ENV) -> None:
        """Run git in `slot` through `runner`, with `env`, naming the repository `name` in what it raises."""
        self.runner = runner
        self.slot = slot
        self.name = name
        self.where = f"{name}: " if name else ""
        self.env = env
        # Whether git here reads the run's object directory, and so must write no shared ref (DESIGN §8).
        self.reads_run = "GIT_OBJECT_DIRECTORY" in env

    def result(self, *args: str, stdin: str | None = None, max_stdout: int | None = None) -> procs.Result:
        """Run `git <args>` and return how it went, whatever its exit code.

        Args:
            *args: git's arguments.
            stdin: Text written to git's stdin; None gives it none.
            max_stdout: Keep at most this many characters of what git prints, for output that may be large.

        Returns:
            git's result.

        Raises:
            SetupError: git could not start.
            TimedOutError: git timed out.
        """
        try:
            result = self.runner.run(
                hostgit.argv(*args),
                cwd=self.slot,
                env=self.env,
                stdin=stdin,
                timeout=_GIT_TIMEOUT_SECONDS,
                max_stdout=max_stdout,
            )
        except procs.ProcError as e:
            raise SetupError(f"{self.where}git {_step(args)}: {e}") from e
        if result.timed_out:
            raise TimedOutError(f"{self.where}git {_step(args)} timed out")
        return result

    def ok(self, *args: str) -> bool:
        """Run `git <args>`.

        Returns:
            Whether it exited 0.
        """
        return self.result(*args).ok

    def run(self, *args: str) -> str:
        """Run `git <args>`, which must succeed.

        Returns:
            Its stdout, stripped.

        Raises:
            SetupError: git exited non-zero.
        """
        result = self.result(*args)
        if not result.ok:
            detail = (result.stderr.strip() or result.stdout.strip())[:500]
            raise SetupError(f"{self.where}git {_step(args)} exited {result.returncode}: {detail}")
        return result.stdout.strip()


def check_out(git: Git, base: str, branch: str = "", *, fetched: bool = False) -> Start:
    """Check out `base` from origin, detached, or `branch` from origin if it is given and there.

    Origin is fetched first unless the slot's lease just did (`fetched`), as a lease of canopy's own pool does: the
    slot shares the remote-tracking refs that fetch moved, so a second would ask origin the same again.

    A plan reads its base and creates no branch. A worker run passes its branch, which it continues if it was pushed,
    and so does a task's. No run makes a local branch: every slot of a pool shares the repository's branch refs, so one
    would be state other slots see. The agent pushes `HEAD` to the branch by refspec (DESIGN §8, D109).

    Returns:
        HEAD's commit after the checkout, and how many entries HEAD's reflog then had.

    Raises:
        SetupError: a git step failed, or the base branch is not on origin.
    """
    if not fetched:
        # --prune: a slot keeps remote-tracking refs from earlier runs, which would hide a branch since deleted on
        # origin.
        git.run("fetch", "--quiet", "--prune", "origin")
    # Checked even when the branch is continued: the worker's prompt targets the PR at the base. A stacked run's base
    # is another ticket's branch, deleted when its PR merged (DESIGN §10).
    if not git.ok("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{base}"):
        hint = "; if it was stacked on, its PR may have merged" if branch else ""
        raise SetupError(f"{git.where}the base branch {base} is not on origin{hint}")
    target = base
    if branch and git.ok("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"):
        target = branch
    git.run("checkout", "--quiet", "--detach", f"refs/remotes/origin/{target}")
    if branch:
        _drop_local_branch(git, branch, target)
    commit = git.run("rev-parse", "HEAD")
    return Start(commit, len(_head_log(git)), commit if target == branch else "")


def ensure_pushed(git: Git, branch: str, start: Start, log: logs.TickAdapter, *, rebase: bool) -> Pushed:
    """Check the checkpoint invariant: the branch on origin is the slot's HEAD. Push HEAD to it once if it is not.

    Detached, HEAD is the only thing holding the agent's commits, so an agent that moved it off them leaves them
    behind: that is unpushed too, unless a commit on origin holds their work, as a squash or rebase it pushed does
    (`_left_behind`). With `rebase` (`trust.rebase`), the push may replace the branch, but only if origin
    still has it where the run started: a worker that rebased and did not push loses nothing anyone else pushed. A
    task's run passes it False whatever `trust.rebase` says (DESIGN §36): its push only ever adds commits.

    Returns:
        Where origin's branch is as the check read it, and why the work is not pushed, "" if it is, or if the agent
        committed nothing.
    """
    local = git.run("rev-parse", "HEAD")
    remote = remote_head(git, branch)
    harness_from: str | None = None
    # A HEAD that holds nothing past the start is no work of the agent's; whatever is on origin is its doing.
    if remote != local and not git.ok("merge-base", "--is-ancestor", local, start.commit):
        log.warning("worker left commits unpushed; pushing once", extra={"branch": branch, "repo": git.name})
        pushed = _push(git, branch, start.pushed if rebase else None)
        before, remote = remote, remote_head(git, branch)
        if not pushed.ok or remote != local:
            detail = (pushed.stderr.strip() or pushed.stdout.strip())[:500]
            return Pushed(remote, f"{git.where}commits on {branch} are not on origin; the push failed: {detail}")
        harness_from = before
    left = _left_behind(git, branch, start, remote)
    if left:
        return Pushed(
            remote,
            f"{git.where}the worker moved HEAD off {len(left)} commit(s) not on origin, such as {left[0][:12]}; "
            "nothing was pushed for them",
            harness_from,
        )
    return Pushed(remote, harness_from=harness_from)


def left_work(git: Git, branch: str, start: Start, pushed: Pushed) -> str | None:
    """Return the last commit of the run's that `ensure_pushed` found not on origin: what a slot left unpushed holds.

    That is HEAD, when it holds work past the start that origin's `branch` is not at, or else the newest of the commits
    HEAD was moved off that neither HEAD nor origin holds, found as `ensure_pushed` finds them (DESIGN §45), against
    origin's branch where the check read it, `pushed`.

    Returns:
        The commit's full hash, or None when the slot holds no such commit.

    Raises:
        SetupError: a git step failed.
    """
    local = git.run("rev-parse", "HEAD")
    remote = pushed.head
    if remote != local and not git.ok("merge-base", "--is-ancestor", local, start.commit):
        return local
    left = _left_behind(git, branch, start, remote)
    # Newest first by date, which a commit made in its parent's second may not be: the first that no other builds on.
    return next(
        (c for c in left if not any(o != c and git.ok("merge-base", "--is-ancestor", c, o) for o in left)),
        None,
    )


def rebase_for_kick(git: Git, branch: str, base: str, head: str) -> str:
    """Rebase `head`, where origin has `branch`, onto origin's `base`, making every commit again (DESIGN §23).

    The branch gets a new head even when the base has not moved, so its checks run on it. The base is the one the run
    fetched as it started. The rebase must change nothing a merge of `head` into the base would not: one that drops
    what a merge commit of the branch's own added is refused, as is one that stops, which is aborted, a timeout's too.

    Returns:
        The commit to push in `head`'s place, which the slot's HEAD is at.

    Raises:
        SetupError: the slot could not be put at `head`, the rebase stopped or would change the branch's content, or it
            made `head` again.
    """
    checked_out = git.result("checkout", "--quiet", "--detach", head)
    if not checked_out.ok:
        raise SetupError(f"{git.where}could not check out {branch}: {_detail(checked_out)}")
    onto = f"refs/remotes/origin/{base}"
    try:
        rebased = git.result(*hostgit.UNSIGNED, "rebase", "--quiet", "--no-autostash", "--force-rebase", onto)
    except SetupError:
        git.result("rebase", "--abort")
        raise
    if not rebased.ok:
        git.result("rebase", "--abort")
        raise SetupError(f"{git.where}{branch} does not rebase onto {base}: {_detail(rebased)}")
    made = git.run("rev-parse", "HEAD")
    if made == head:
        raise SetupError(f"{git.where}rebasing {branch} onto {base} made the same commit")
    # A rebase replays commits and drops merges, with whatever a merge's resolution added: what merging the branch into
    # the base gives is what the branch holds, so a rebase that differs from it would lose some of it.
    merged = git.result("merge-tree", "--write-tree", onto, head)
    if not merged.ok or merged.stdout.split()[:1] != [git.run("rev-parse", "HEAD^{tree}")]:
        git.result("checkout", "--quiet", "--detach", head)
        raise SetupError(f"{git.where}rebasing {branch} onto {base} would drop changes it holds, such as a merge's own")
    return made


def push_kick(git: Git, branch: str, head: str) -> None:
    """Push the slot's HEAD, a kick's rebased commit, to `branch` with a lease on `head`, where origin had it.

    Raises:
        SetupError: the push failed, as when origin's branch moved since.
        TimedOutError: the push timed out, and origin may still take it.
    """
    pushed = _push(git, branch, head)
    if not pushed.ok:
        raise SetupError(f"{git.where}the push failed: {_detail(pushed)}")


def remote_head(git: Git, branch: str) -> str:
    """Return the commit `branch` is at on origin, as origin says now.

    Returns:
        The commit's full hash, or "" when origin has no such branch.
    """
    listed = git.run("ls-remote", "origin", f"refs/heads/{branch}")
    return listed.split()[0] if listed else ""


def unmarked(git: Git, branch: str, start: Start, base: str, marks: commit_hooks.Marks) -> list[str]:
    """Return a harness note for each of `marks` that a run's commit on origin's `branch` lacks, naming those commits.

    The run's commits are those the branch holds that neither HEAD at the start nor origin's `base` does. canopy's
    hooks put the marks on them (`commit_hooks`, TRUST_MODEL T5); a commit made around them is reported, never
    rewritten. A fixup, which keeps its subject for `--autosquash`, needs no prefix. Best effort: a git step that fails
    reports nothing.

    Returns:
        A note for the trailers and one for the prefix, each only when a commit lacks it.

    Raises:
        SetupError: git could not start, or timed out.
    """
    remote = remote_head(git, branch) if marks.trailers or marks.prefix else ""
    if not remote:
        return []
    # Unfolded and joined, each commit's subject and trailers fit on its line.
    listed = git.result(
        "log",
        "--format=%h%x1f%s%x1f%(trailers:only,unfold,separator=%x1e)",
        remote,
        f"^{start.commit}",
        f"^refs/remotes/origin/{base}",
        "--",
    )
    if not listed.ok:
        return []
    untrailed: list[str] = []
    unprefixed: list[str] = []
    # Split on newlines alone: `splitlines` also splits on the separator between a commit's trailers.
    for line in filter(None, listed.stdout.split("\n")):
        commit, subject, found = [*line.split("\x1f"), "", ""][:3]
        if not set(marks.trailers) <= set(found.split("\x1e")):
            untrailed.append(commit)
        if marks.prefix and not subject.startswith((marks.prefix, *AUTOSQUASH)):
            unprefixed.append(commit)
    notes = [(untrailed, "canopy's trailer"), (unprefixed, f"the prefix `{marks.prefix}`")]
    return [f"{git.where}{_lacking(commits, branch, what)}" for commits, what in notes if commits]


def _lacking(commits: Sequence[str], branch: str, what: str) -> str:
    named = ", ".join(commits[:_MAX_NAMED])
    more = f" and {len(commits) - _MAX_NAMED} more" if len(commits) > _MAX_NAMED else ""
    pushed = (
        f"1 commit pushed to {branch} lacks" if len(commits) == 1 else f"{len(commits)} commits pushed to {branch} lack"
    )
    return f"{pushed} {what}: {named}{more}"


def ignore(git: Git, name: str) -> None:
    """Have git ignore `name` at a worktree's root in every slot of the repository, so `git add -A` leaves it out.

    The line goes in the repository's exclude file, which every slot shares, once. A file canopy writes into a slot
    for one run, a plan's copy (DESIGN §25) or a task's report (§36), is ignored so.

    Raises:
        SetupError: git could not name the repository's git directory, or the exclude file could not be written.
    """
    common = Path(git.run("rev-parse", "--path-format=absolute", "--git-common-dir"))
    exclude = common / "info" / "exclude"
    line = f"/{name}"
    try:
        held = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
        if line not in held.splitlines():
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as f:
                f.write(f"{'' if not held or held.endswith(chr(10)) else chr(10)}{line}\n")
    except OSError as e:
        raise SetupError(f"{git.where}could not have git ignore {name}: {e}") from e


def _detail(result: procs.Result) -> str:
    """Return the first line a git step that failed said, cut for a note: the rest is hints."""
    said = result.stderr.strip() or result.stdout.strip()
    return said.splitlines()[0][:500] if said else f"exit {result.returncode}"


def _step(args: Sequence[str]) -> str:
    """Return the subcommand git's `args` run, after any options before it, such as `hostgit.UNSIGNED`, for an error."""
    return procs.named((hostgit.PROGRAM, *args))[1] or args[0]


def _drop_local_branch(git: Git, branch: str, target: str) -> None:
    """Delete a local `branch` an earlier canopy's `checkout -B` left in the pool's repository, if origin has it all.

    A worker that made the branch again would fail, or fall back to the stale one. One with commits origin lacks is
    kept: they may be the only copy.
    """
    ref = f"refs/heads/{branch}"
    if git.ok("rev-parse", "--verify", "--quiet", ref) and git.ok(
        "merge-base",
        "--is-ancestor",
        ref,
        f"refs/remotes/origin/{target}",
    ):
        git.result("branch", "--quiet", "--delete", "--force", branch)  # refused if a worktree has it checked out


def _head_log(git: Git) -> list[str]:
    """The commits in the slot's HEAD reflog, newest first, or none if it has no reflog.

    Returns:
        The commits' full hashes, one per reflog entry.
    """
    found = git.result("log", "--walk-reflogs", "--format=%H", "HEAD")
    return found.stdout.split() if found.ok else []


def _push(git: Git, branch: str, lease: str | None) -> procs.Result:
    """Push HEAD to `branch` on origin, moving no shared ref if git reads the run's objects.

    With a `lease`, the push may replace the branch, if origin has it at that commit, or does not have it when the
    lease is "". Without one, it only adds commits.

    A push to a remote also moves its remote-tracking ref, which every slot of the pool shares. Pointed at a commit only
    the run's object directory holds, it would break git in every slot, and in the primary clone, once that directory
    goes (DESIGN §8). So that push goes to origin by another name, under which it tracks nothing, and one that is killed
    or times out leaves no such ref either. The next fetch moves origin's, from origin's own objects.

    Returns:
        The push's result, whether or not it succeeded.
    """
    force = () if lease is None else (f"--force-with-lease=refs/heads/{branch}:{lease}",)
    remote = "origin"
    if git.reads_run:
        git, remote = Git(git.runner, git.slot, git.name, {**git.env, **_untracked_origin(git)}), _UNTRACKED
    return git.result("push", "--quiet", *force, remote, f"HEAD:refs/heads/{branch}")


def _untracked_origin(git: Git) -> dict[str, str]:
    """What names origin `_UNTRACKED` too, for one git: each of origin's settings but the refs it tracks, as variables.

    They are git's own variables, not `-c` flags, since a URL may hold a credential, and any process can read a command
    line.

    Returns:
        The variables, after any config entry the environment gives git already.
    """
    listed = git.result("config", "--null", "--get-regexp", r"^remote\.origin\.").stdout.split("\0")
    settings = [entry.removeprefix("remote.origin.").partition("\n") for entry in listed if entry]
    copied = [(name, value) for name, _, value in settings if name != "fetch"]
    given = {**os.environ, **git.env}.get("GIT_CONFIG_COUNT", "")
    first = int(given) if given.isdecimal() else 0
    variables = {"GIT_CONFIG_COUNT": str(first + len(copied))}
    for index, (name, value) in enumerate(copied, start=first):
        variables[f"GIT_CONFIG_KEY_{index}"] = f"remote.{_UNTRACKED}.{name}"
        variables[f"GIT_CONFIG_VALUE_{index}"] = value
    return variables


def _left_behind(git: Git, branch: str, start: Start, remote: str) -> list[str]:
    """Commits HEAD held during the run whose changes neither HEAD nor origin holds.

    That is commits that neither HEAD, origin's `branch` now or when the run started, nor any of origin's branches
    holds, less those whose own change origin's `branch` already has (`_on_origin`), and those a later commit left
    behind builds on whose whole work it has (`_holds_all`). A worker that rebased, could not push the copies, and
    pushed the same work another way left nothing behind; one that rebased and pushed with a lease (`trust.rebase`)
    replaced the commits origin had, which were pushed before the run; one that aborted a rebase and made it again left
    the first attempt's copies of commits the second one pushed; and one that squashed its commits left each one's
    copy, whose change a later commit may have changed again, under the last one, whose work the squash holds. A
    commit the worker amended, as it does after canopy's `pre-push` showed it the checklist (§42), was replaced, not
    lost, once what replaced it is on origin (`_amended_onto`). Last, a commit whose work one of origin's commits since
    the start holds, though a later one changed it again, was pushed too (`_folded`).

    Read from HEAD's reflog, the slot's own, so a worker that cleared it hides what it left; this catches a worker that
    checked something else out, not one that tried to hide its work.

    Returns:
        The commits left behind, none if HEAD did not move during the run.
    """
    entries = _head_log(git)
    held = list(dict.fromkeys(entries[: max(0, len(entries) - start.moves)]))
    if not held:
        return []
    keep = ["HEAD", start.pushed] if start.pushed else ["HEAD"]
    if remote and not git.ok("cat-file", "-e", f"{remote}^{{commit}}"):
        # --refmap=: no remote-tracking ref moves, only the slot's own FETCH_HEAD, which tidying drops.
        git.result("fetch", "--quiet", "--refmap=", "origin", f"refs/heads/{branch}")
    if not (remote and git.ok("cat-file", "-e", f"{remote}^{{commit}}")):
        return git.run("rev-list", *held, "--not", *keep, "--remotes=origin").split()
    left = git.run("rev-list", *held, "--not", *keep, remote, "--remotes=origin").split()
    if left:
        replaced = _amended(git)
        left = [commit for commit in left if not _amended_onto(git, commit, replaced, remote)]
    if not left:
        return []
    tree = git.run("rev-parse", f"{remote}^{{tree}}")
    lost = [commit for commit in left if not _on_origin(git, commit, remote, tree)]
    if not lost:
        return []
    whole = [commit for commit in left if _holds_all(git, commit, remote, tree)]
    lost = [c for c in lost if not any(git.ok("merge-base", "--is-ancestor", c, later) for later in whole)]
    return _folded(git, branch, start, remote, left=left, lost=lost) if lost else []


def _amended(git: Git) -> dict[str, str]:
    """The commits the slot's HEAD reflog shows amended, each with the commit that replaced it.

    An entry `commit (amend)` is at the new commit, and the entry under it at the one it replaced, which HEAD was at.

    Returns:
        Each replaced commit's full hash, mapped to its replacement's; none if HEAD has no reflog.
    """
    found = git.result("log", "--walk-reflogs", "--format=%H %gs", "HEAD")
    if not found.ok:
        return {}
    entries = [line.partition(" ") for line in found.stdout.splitlines()]
    return {
        older[0]: newer[0]
        for newer, older in itertools.pairwise(entries)
        if newer[2].startswith(_AMEND) and older[0] != newer[0]
    }


def _amended_onto(git: Git, commit: str, replaced: Mapping[str, str], remote: str) -> bool:
    """Whether `commit` was amended, perhaps more than once, into a commit `remote` holds, alone or under its own.

    Returns:
        True if a commit that replaced it, by the amends in `replaced`, is `remote` or one of its ancestors.
    """
    seen = {commit}
    while (commit := replaced.get(commit, "")) and commit not in seen:
        if git.ok("merge-base", "--is-ancestor", commit, remote):
            return True
        seen.add(commit)
    return False


def _holds_all(git: Git, commit: str, remote: str, tree: str) -> bool:
    """Whether `remote`, with tree `tree`, already has all of `commit`'s work since their merge base.

    That covers `commit`'s ancestors too: what they made that `commit` no longer holds, `commit`'s own changes replaced.

    Returns:
        True if merging `commit` into `remote` is clean and leaves `remote`'s tree as it is.
    """
    merged = git.result("merge-tree", "--write-tree", remote, commit)
    return merged.ok and merged.stdout.split()[:1] == [tree]


def _on_origin(git: Git, commit: str, remote: str, tree: str) -> bool:
    """Whether `remote`, with tree `tree`, already has `commit`'s own change: applying it there changes nothing.

    A rebased copy of a commit origin has, or a commit whose change went up in another one, is not lost. It is a
    three-way merge of `commit` into `remote` on `commit`'s first parent, so a change made again by hand counts too, and
    a change origin has only in part does not. A commit with the same patch as one of `remote`'s counts too, though a
    later commit there changed the same lines again, so the merge conflicts. A root commit counts as not on origin, and
    so does every commit under git older than 2.40, which lacks `--merge-base`.

    Returns:
        True if the merge is clean and leaves `remote`'s tree as it is, or `remote` holds a commit of the same patch.
    """
    if not git.ok("rev-parse", "--verify", "--quiet", f"{commit}^"):
        return False
    merged = git.result("merge-tree", "--write-tree", f"--merge-base={commit}^", remote, commit)
    if merged.ok and merged.stdout.split()[:1] == [tree]:
        return True
    # `-` marks a commit of `commit^..commit` whose patch one of `remote`'s commits that `commit` lacks has too.
    cherry = git.result("cherry", remote, commit, f"{commit}^")
    return cherry.ok and cherry.stdout.split()[:1] == ["-"]


def _folded(
    git: Git,
    branch: str,
    start: Start,
    remote: str,
    *,
    left: Sequence[str],
    lost: Sequence[str],
) -> list[str]:
    """Return the commits of `lost` whose work none of the commits origin's `branch` gained since the start holds.

    A squash or an autosquash folds several commits into one, and a later commit may change again a line it holds: no
    commit on origin then has any one folded commit's change, and origin's head lacks the line as they left it, but the
    fold holds their work (issue #2447). So a commit is pushed when one of the branch's commits since the start,
    `remote` or one under it, holds its change, or that and the changes of the commits of `left` that build on it,
    together. The change counted is the commit's own or that of a commit with the same patch origin's branch held at
    the start, since an autosquash onto a moved base copies a commit before it folds a fixup into the copy. The test is
    `_holds_all`'s, a three-way merge, on the commit's first parent: a change counts only when a commit holds it whole.

    Returns:
        The commits of `lost` whose work no such commit holds, in their order.
    """
    since = _since_start(git, branch, start, remote)
    if not since:
        return list(lost)
    tips = [c for c in left if not any(o != c and git.ok("merge-base", "--is-ancestor", c, o) for o in left)]
    return [c for c in lost if not any(_held(git, s, tips, since) for s in [c, *_copied_from(git, start, c)])]


def _since_start(git: Git, branch: str, start: Start, remote: str) -> list[tuple[str, str]]:
    """The newest commits of `remote`'s that origin's `branch` gained since the start, each with its tree.

    Commits another of origin's branches holds, such as the base's a rebase brought in, are left out, and so are all
    but the newest `_MAX_FOLDS`, to bound the merges `_held` makes: a commit held only by an older one is reported.

    Returns:
        Each commit's full hash and its tree's, newest first, none if git could not list them.
    """
    listed = git.result(
        "log",
        f"--max-count={_MAX_FOLDS}",
        "--format=%H %T",
        remote,
        f"^{start.commit}",
        "--not",
        f"--exclude=origin/{branch}",
        "--remotes=origin",
        "--",
    )
    if not listed.ok:
        return []
    return [(commit, tree) for commit, tree in (line.split() for line in listed.stdout.splitlines())]


def _copied_from(git: Git, start: Start, commit: str) -> list[str]:
    """The commits origin's branch held at the start, and `commit` does not, that have `commit`'s patch.

    Returns:
        Their full hashes, none if origin had no branch at the start or git could not compare them.
    """
    if not start.pushed:
        return []
    marked = git.result("rev-list", "--left-only", "--cherry-mark", f"{start.pushed}...{commit}", f"^{commit}^")
    return [line[1:] for line in marked.stdout.split() if line.startswith("=")] if marked.ok else []


def _held(git: Git, commit: str, tips: Iterable[str], since: Collection[tuple[str, str]]) -> bool:
    """Whether a commit of `since` holds `commit`'s change, alone or with what one of `tips` that builds on it adds.

    Returns:
        True if merging `commit`, or a tip built on it, into one of `since` on `commit`'s first parent is clean and
        leaves that commit's tree as it is.
    """
    if not git.ok("rev-parse", "--verify", "--quiet", f"{commit}^"):
        return False
    ends = [commit, *(t for t in tips if t != commit and git.ok("merge-base", "--is-ancestor", commit, t))]
    for end in ends:
        for held, tree in since:
            merged = git.result("merge-tree", "--write-tree", f"--merge-base={commit}^", held, end)
            if merged.ok and merged.stdout.split()[:1] == [tree]:
                return True
    return False
