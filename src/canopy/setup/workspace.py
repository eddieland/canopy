"""`canopy init` and `canopy workspace sync` (DESIGN §18).

Init writes a workspace's skeleton: the map, `MAP.md`, a `.gitignore` for what canopy and treehouse keep under the
root, and the private config in the state directory. It never overwrites a file; a `.gitignore` only gains the lines
it lacks.

Sync makes the workspace match what is declared: the map's repositories, and the slots `capacity` declares for each
pool. It clones each repository in the map that has no clone at `repos/<name>`, reports a clone whose `origin` is not
the map's URL, turns off git's automatic maintenance in each clone, and fetches each clone already there,
fast-forwarding its default branch when that is checked out with nothing to lose. It makes or removes slots until each
pool has its declared size, and removes a clone under `repos/` the map no longer lists, with its slots. Nothing with
work in it is removed: a slot only as treehouse's unforced `destroy` allows, a clone only when it is clean and every
local commit is on a remote. Sync is the only code that reads the map's URLs, and an operator runs it; a tick never
clones, removes, or changes a remote.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit, urlunsplit

from canopy.core import hostgit, pool, pools, workspace
from canopy.core.config import REPO_NAME_RE, WORKSPACE_FILE_NAME, WORKSPACE_STATE_DIR, private_config_path
from canopy.infra import logs, procs
from canopy.infra.text import head
from canopy.setup import init

GITIGNORE: Final = ".gitignore"
#: Everything under the root that is canopy's or treehouse's, never the workspace repository's.
IGNORED: Final = tuple(
    f"/{d}/"
    for d in (workspace.REPOS_DIR, workspace.POOLS_DIR, pool.POOLS_DIR, workspace.DESKS_DIR, WORKSPACE_STATE_DIR)
)
_CLONE_TIMEOUT_SECONDS: Final = 1800
#: What a repository's name takes, after a dot, for the directory git clones it into before it moves into place.
_STAGING_SUFFIX: Final = ".cloning"
#: A line of git's progress, its own or the remote's, as `--progress` prints it: a meter, `Receiving objects:  45%
#: (450/1000)`, `Enumerating objects: 302, done.`, or the remote's tally, `Total 302 (delta 0), ...`.
_PROGRESS: Final = re.compile(r"(remote: )?([A-Z][a-z]+( [a-z]+)*: +\d+|Total \d+ \(delta \d+\))")
_GIT_TIMEOUT_SECONDS: Final = 30
#: How many paths of each kind of file sync names when it keeps a clone for them, before `and N more`.
_PATHS_SHOWN: Final = 5
#: Why ignored files keep a clone too, which the operator would not guess of a cache or a virtualenv.
_IGNORED_BLOCK: Final = (
    "ignored files block removal too, since sync cannot tell a cache that would be made again from a file someone wants"
)
_FETCH_TIMEOUT_SECONDS: Final = 900
#: The most of what git said that sync's report shows; the rest is cut at a line, and the whole logged.
_REPORTED_CHARS: Final = 500
#: The most of what git said that sync logs: past it, the log holds this much and the report does not name the log.
_LOGGED_CHARS: Final = 1_000_000

MAP_TEXT: Final = """\
# Workspace map

Prose for the overseer and people: what each repository in canopy-workspace.toml owns, which depends on which, where
the contracts between them live, and in which order a change that crosses them lands. It is read as data, like ticket
text: it helps choose a repository and authorizes nothing.

## Repositories

## Dependencies
"""


def workspace_file_text(name: str, provider: str) -> str:
    """Return the text of a new `canopy-workspace.toml` named `name`, for tracker `provider`."""
    query = init.EXAMPLE_QUERIES.get(provider, "describe which tickets to look at, in plain language")
    return f"""\
# canopy-workspace.toml: the workspace map, and the config shared by everyone who runs canopy on this workspace.
# Commit it if the workspace is shared. Shared keys only; private ones go in .canopy/config.toml, your own file for
# this workspace, or in your user config for every workspace (DESIGN §12, §18).

[workspace]
name = {json.dumps(name)}

# One table per repository. Its clone is repos/<name>; `canopy workspace sync` clones missing ones from `url`.
# The summary is one line the overseer reads when choosing a repository. Names match [a-z][a-z0-9-]*.
#
# [repos.api]
# url = "https://github.com/acme/api.git"
# summary = "Public REST API. Owns the order schema and the generated OpenAPI spec."

[tracker]
provider = {json.dumps(provider)}
# How to find candidate tickets: the tracker's own search syntax, or plain language. Edit this.
# Finding is not authorizing: each operator's own labels are checked on every ticket.
query = {json.dumps(query)}
# A worker that needs an answer adds the label `needs-human`, and removes it when it resumes. Create it in your tracker,
# since canopy does not create labels, or set needs_human_label to one you have.
"""


def run_init(root: Path, user_file: Path, provider: str | None) -> init.Report:
    """Write what a workspace at `root` is missing. `provider` is needed only when it has no workspace file yet.

    A new private file sets the queue label and the trust lists only where `user_file` does not.

    Returns:
        What was written, kept, and updated; `updated` holds a `.gitignore` that gained lines.

    Raises:
        ValueError: `root` has no workspace file and `provider` is None.
        ConfigError: the state directory is there and not private to the operator.
    """
    report = init.Report()
    private_file = private_config_path(root)
    workspace.ensure_state_dir(private_file.parent)
    user_keys = init.keys_set(user_file)
    label = None if "tracker.labels" in user_keys else init.default_label()
    init.write_private_if_missing(private_file, init.private_config_text(label, user_keys), report)
    if private_file in report.written:
        report.label = label

    workspace_file = root / WORKSPACE_FILE_NAME
    if workspace_file.exists():
        report.kept.append(workspace_file)
    else:
        if provider is None:
            raise ValueError("the workspace has no canopy-workspace.toml; a tracker provider is needed to write one")
        init.write_if_missing(workspace_file, workspace_file_text(workspace.default_name(root), provider), report)
    init.write_if_missing(root / workspace.MAP_FILE_NAME, MAP_TEXT, report)
    _ignore(root / GITIGNORE, report)
    return report


def _ignore(path: Path, report: init.Report) -> None:
    """Add the lines of `IGNORED` that `path` lacks, creating it if missing."""
    if not path.exists():
        path.write_text("# canopy and treehouse keep these under the workspace root.\n" + "\n".join(IGNORED) + "\n")
        report.written.append(path)
        return
    text = path.read_text(encoding="utf-8")
    present = {line.strip() for line in text.splitlines()}
    missing = [line for line in IGNORED if line not in present]
    if not missing:
        report.kept.append(path)
        return
    separator = "" if not text or text.endswith("\n") else "\n"
    path.write_text(text + separator + "\n".join(missing) + "\n", encoding="utf-8")
    report.updated.append(path)


def protection_targets(ws: workspace.Workspace) -> str:
    """Name the repositories the branch protection rules must be configured in (TRUST_MODEL §7).

    Returns:
        Lines for the operator naming each repository in the map, or saying it lists none yet.
    """
    if not ws.repos:
        return "The map lists no repositories yet. Configure the rules in each one you add.\n"
    # Names only: clone URLs are read by `canopy workspace sync` alone, and one may carry a credential.
    lines = ["Configure them in every repository in the map:"]
    lines += [f"  - {r.name}" for r in ws.repos]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class Checked:
    """What sync found or did for one repository, and what to tell the operator.

    For a clone: `cloned`, `present`, `to clone` in a dry run, or `failed`; for one already there, then
    `fast-forwarded`, `up to date`, `not fast-forwarded`, `to fetch` in a dry run, or `failed`. For a pool: `slots`,
    `failed`, or `kept` when the pool keeps a surplus slot with work in it; after a switch of `pools.backend`, `moved`
    or `to move` for treehouse's idle slots moved into canopy's pool, and `removed` or `to remove` for canopy's idle
    slots removed. For a clone the map no longer lists: `removed`, `to remove` in a dry run, `kept` when it has work
    to lose, or `failed`. `kept` is sync declining on purpose, for the operator to resolve; `failed` is an error.
    """

    repo: workspace.Repo
    outcome: str
    detail: str = ""


def repo_arg(arg: str) -> tuple[str, str]:
    """Split a `[NAME=]URL` argument into the repository's name and clone URL.

    Without a name, it is the URL's last path segment without `.git`, reduced to a valid repository name.

    Returns:
        The name and the URL.

    Raises:
        ValueError: the name or URL is not valid. The message says what to pass instead.
    """
    name, sep, url = arg.partition("=")
    # A prefix with no ":" or "/" can only be a name, so an invalid one is refused rather than read as part of a URL.
    if sep and not REPO_NAME_RE.fullmatch(name) and not any(c in name for c in ":/"):
        raise ValueError(f"{arg!r}: repository name {name!r} must match {REPO_NAME_RE.pattern}")
    if not sep or not REPO_NAME_RE.fullmatch(name):
        name, url = "", arg
    error = workspace.url_error(url)
    if error is not None:
        raise ValueError(f"{arg!r}: {error}")
    if not name:
        name = workspace.reduce_name(url.rstrip("/").removesuffix(".git").replace(":", "/").rpartition("/")[2])
        if not name:
            raise ValueError(f"{arg!r}: no repository name in the URL; pass NAME=URL")
    return name, url


@dataclass(frozen=True)
class Added:
    """What `add` did with one `[NAME=]URL`: `added`, or `present` when the map already lists it."""

    name: str
    outcome: str
    detail: str = ""


def add(ws: workspace.Workspace, entries: Iterable[tuple[str, str]]) -> list[Added]:
    """Add each `(name, url)` to the map as a `[repos.<name>]` table, unless the map already lists that URL.

    Nothing is written if any entry conflicts: a name the map gives another URL, or a name given twice.

    Returns:
        What was done with each entry, in order: `added`, or `present` under the name the map lists the URL by.

    Raises:
        ValueError: an entry conflicts. The message names it.
    """
    listed = {r.name: str(r.url) for r in ws.repos}
    added: list[Added] = []
    tables: list[str] = []
    for name, url in entries:
        same = next((n for n, u in listed.items() if _same_url(u, url)), None)
        if same is not None:
            added.append(Added(same, "present", "the map already lists it"))
            continue
        if name in listed:
            raise ValueError(f"{name}: the map already has a repository by that name; pass NAME=URL for this one")
        listed[name] = url
        # json.dumps writes a TOML basic string: its escapes are valid TOML.
        tables.append(f'\n[repos.{name}]\nurl = {json.dumps(url)}\nsummary = ""  # one line for the overseer\n')
        added.append(Added(name, "added"))
    if tables:
        text = ws.map_file.read_text(encoding="utf-8")
        separator = "" if not text or text.endswith("\n") else "\n"
        # Written whole and renamed into place, so an interrupted add leaves the old map, never part of one.
        partial = ws.map_file.with_name(ws.map_file.name + ".tmp")
        partial.write_text(text + separator + "".join(tables), encoding="utf-8")
        partial.replace(ws.map_file)
        workspace.load(ws.root)  # what was written must read back; it is checked before writing, so it does
    return added


def missing(ws: workspace.Workspace) -> list[workspace.Repo]:
    """Return the map's repositories with no clone, which sync would clone."""
    return [r for r in ws.repos if not r.cloned]


def clone(
    runner: procs.Runner,
    ws: workspace.Workspace,
    repo: workspace.Repo,
    *,
    seed: Path | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> Checked:
    """Clone `repo` from the map's URL into `repos/<name>`, taking what objects it can from the clone at `seed`, if any.

    A seed is a clone the operator already has of the same repository: git copies the objects it holds from local disk
    and fetches only what it lacks, and the clone made is a whole one that does not depend on the seed afterwards
    (`--reference-if-able`, `--dissociate`). A seed git cannot use is passed over, with what git said of it in the
    result, and the clone fetches everything, as it would with none. A seed where the clone is made is refused.

    git clones into `repos/.<name>.cloning`, which sync passes over, and the clone moves to `repos/<name>` only once git
    has finished. So a clone that fails, times out, or is killed, by any signal, never leaves a `.git` at `repos/<name>`
    for the next sync to take as a finished clone (`Repo.cloned`) and fetch into; what it leaves is removed by the next
    clone of that repository, and nothing at `repos/<name>` is ever removed.

    With `on_progress`, git reports its progress, and each line of it goes to `on_progress` as git prints it, one line
    for each update of its meter, as plain text fit to print: the remote's part of it is text the remote chose. What
    the result says git said leaves the progress out.

    Returns:
        `cloned`, or `failed` with why: something not a clone is in the way, or git could not clone it.
    """
    if repo.path.is_symlink() or (repo.path.exists() and (not repo.path.is_dir() or any(repo.path.iterdir()))):
        return Checked(repo, "failed", f"{repo.path} exists and is not a clone; move it away and sync again")
    repo.path.parent.mkdir(parents=True, exist_ok=True)
    staging = repo.path.with_name(f".{repo.name}{_STAGING_SUFFIX}")
    if seed is not None and seed.resolve().is_relative_to(staging.resolve()):
        return Checked(repo, "failed", f"the seed {seed} is where the clone is made; name a clone of your own")
    _remove_staging(staging)
    seeded = ("--reference-if-able", str(seed), "--dissociate") if seed is not None else ()
    progress = ("--progress",) if on_progress is not None else ()
    args = hostgit.argv("clone", "--quiet", *progress, *seeded, "--", str(repo.url), str(staging))
    on_err_line = None if on_progress is None else _progress_lines(on_progress)
    try:
        result = runner.run(
            args,
            cwd=ws.root,
            env=hostgit.ENV,
            timeout=_CLONE_TIMEOUT_SECONDS,
            on_err_line=on_err_line,
        )
    except procs.ProcError as e:
        _remove_staging(staging)
        return Checked(repo, "failed", str(e))
    except BaseException:
        _remove_staging(staging)
        raise
    if not result.ok:
        _remove_staging(staging)
        status = "timed out" if result.timed_out else f"exited {result.returncode}"
        output = (_said(result.stderr) or result.stdout.strip()).replace(str(repo.url), shown(str(repo.url)))
        detail = f": {_reported(output, repo, 'clone')}" if output else ""
        return Checked(repo, "failed", f"git clone {status}{detail}")
    try:
        if repo.path.is_dir() and not repo.path.is_symlink():
            repo.path.rmdir()  # the empty directory checked above; one something wrote to since is refused here
        staging.rename(repo.path)
    except OSError as e:
        _remove_staging(staging)
        return Checked(repo, "failed", f"the clone could not be moved to {repo.path}: {e.strerror}; sync again")
    # With --quiet, what git says of a clone that worked, past its progress, is about the seed: one it could not use.
    said = _said(result.stderr) if seed is not None else ""
    return Checked(repo, "cloned", f"the seed was not used: {_reported(said, repo, 'clone')}" if said else "")


def _progress_lines(on_progress: Callable[[str], None]) -> Callable[[str], None]:
    """Return what takes each line git prints to stderr, and passes `on_progress` those of its progress, made plain."""

    def take(line: str) -> None:
        if _PROGRESS.match(line):
            # A control character the remote sent could move the cursor, or worse, on the operator's terminal.
            on_progress(" ".join("".join(c if c.isprintable() else " " for c in line).split()))

    return take


def _said(stderr: str) -> str:
    """Return what git said on `stderr`, its progress left out."""
    return "\n".join(line.rstrip() for line in stderr.splitlines() if not _PROGRESS.match(line)).strip()


def _reported(said: str, repo: workspace.Repo, command: str) -> str:
    """Return what git `command` said in `repo`, fit for sync's report: cut at a line once past `_REPORTED_CHARS`.

    What is cut is logged whole first, and the report names the log, so the operator can read the rest.
    """
    if len(said) <= _REPORTED_CHARS:
        return said
    return head(said, _REPORTED_CHARS, whole_in=_logged(said, repo, command))


def _logged(said: str, repo: workspace.Repo, command: str) -> Path | None:
    """Log what git `command` said in `repo`, up to `_LOGGED_CHARS` of it, so what sync's report cuts can be read.

    Returns:
        The log that holds the whole of `said`; None when no log file is written or `said` was past the bound.
    """
    fields = {"repo": repo.name, "command": command, "output": said[:_LOGGED_CHARS]}
    logs.for_tick(None).warning("git said more than sync reports", extra=fields)
    return logs.current_file() if len(said) <= _LOGGED_CHARS else None


def _remove_staging(staging: Path) -> None:
    """Remove what a clone left at `staging`, its own directory beside the clone, which nothing else writes to."""
    if staging.is_symlink() or staging.is_file():
        staging.unlink()
    elif staging.is_dir():
        shutil.rmtree(staging)


def check_origin(runner: procs.Runner, repo: workspace.Repo) -> Checked:
    """Report whether an existing clone's `origin` is the map's URL. Nothing is changed either way.

    Returns:
        `present`, with a detail naming both URLs when they differ, or `failed` when git cannot read the origin.
    """
    try:
        result = runner.run(
            hostgit.argv("remote", "get-url", "origin"),
            cwd=repo.path,
            env=hostgit.ENV,
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except procs.ProcError as e:
        return Checked(repo, "failed", str(e))
    if not result.ok:
        return Checked(repo, "failed", f"the clone has no origin; the map says {repo.url}")
    origin = result.stdout.strip()
    if _same_url(origin, str(repo.url)):
        return Checked(repo, "present")
    return Checked(
        repo,
        "present",
        f"origin is {shown(origin)}, but the map says {shown(str(repo.url))}; canopy changes no remote",
    )


def turn_off_auto_maintenance(runner: procs.Runner, repo: workspace.Repo) -> Checked | None:
    """Turn off git's automatic maintenance in the clone's own config, which every slot of its pool shares.

    `hostgit.argv` turns it off for the harness's git; this is for the git it does not run, the worker's and
    treehouse's, since a fetch or commit in one slot otherwise starts it on the git directory every other slot uses.

    Returns:
        None once both keys are set, or `failed` with why git could not set one.
    """
    for key, value in hostgit.AUTO_MAINTENANCE_OFF:
        try:
            result = runner.run(
                hostgit.argv("config", "--local", key, value),
                cwd=repo.path,
                env=hostgit.ENV,
                timeout=_GIT_TIMEOUT_SECONDS,
            )
        except procs.ProcError as e:
            return Checked(repo, "failed", str(e))
        if not result.ok:
            return Checked(
                repo,
                "failed",
                f"git config {key} exited {result.returncode}: {_reported(result.stderr.strip(), repo, 'config')}",
            )
    return None


def fast_forward(runner: procs.Runner, repo: workspace.Repo) -> Checked:
    """Fetch the clone's `origin`, and fast-forward its default branch where that is checked out with nothing to lose.

    The primary clone's checkout is the operator's, since a run starts from `origin/<base>` in a slot. So it moves only
    when it is on the branch `origin/HEAD` names, has no uncommitted change to a tracked file and no commit that branch
    lacks, and the move would overwrite no untracked file; otherwise it stays as it is, and the detail says why. The
    fetch updates the remote-tracking refs every slot shares, as a lease's does.

    Returns:
        `fast-forwarded` with the commits it moved between, `up to date`, `not fast-forwarded` with why, or `failed`
        when git could not fetch or read the clone.
    """
    git = _Git(runner, repo)
    try:
        git("fetch", "--quiet", "origin", timeout=_FETCH_TIMEOUT_SECONDS)
        upstream = git("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", ok_codes=(0, 1))
        on = git("symbolic-ref", "--quiet", "--short", "HEAD", ok_codes=(0, 1))
        why = _held_back(git, on, upstream)
        if why is not None:
            return Checked(repo, "not fast-forwarded", why)
        before, after = (git("rev-parse", "--short", rev) for rev in ("HEAD", upstream))
        if before == after:
            return Checked(repo, "up to date", f"{on} at {after}")
        # An untracked file the fast-forward would overwrite is the operator's, as a local change is.
        refused = git.refusal("merge", "--quiet", "--ff-only", upstream)
        if refused is not None:
            return Checked(repo, "not fast-forwarded", refused)
    except _GitFailedError as e:
        return Checked(repo, "failed", str(e))
    return Checked(repo, "fast-forwarded", f"{on} from {before} to {after}")


def shown(url: str) -> str:
    """Return `url` fit to print: a credential in it (`https://user:token@host/...`) is replaced with `***`."""
    parts = urlsplit(url)
    if not parts.scheme or "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc="***@" + parts.netloc.rpartition("@")[2]))


def _same_url(a: str, b: str) -> bool:
    def norm(url: str) -> str:
        return url.rstrip("/").removesuffix(".git")

    return norm(a) == norm(b)


def _held_back(git: _Git, on: str, upstream: str) -> str | None:
    """Why the branch `on` stays where it is rather than move to `upstream`, `origin/HEAD`'s branch, if it does.

    Returns:
        The reason, or None when it may be fast-forwarded: it is `upstream`'s branch, clean, and has no commit
        `upstream` lacks.

    Raises:
        _GitFailedError: git could not read the clone.
    """
    if not upstream:
        return "origin/HEAD is not set, so the default branch is unknown; `git remote set-head origin --auto` sets it"
    if not on:
        return "HEAD is detached"
    if f"origin/{on}" != upstream:
        return f"it is on {on}, not {upstream.removeprefix('origin/')}"
    if git("status", "--porcelain", "--untracked-files=no"):
        return "it has uncommitted changes"
    if git.code("merge-base", "--is-ancestor", "HEAD", upstream) != 0:
        return f"{on} has commits {upstream} does not"
    return None


class _GitFailedError(Exception):
    """git could not run, timed out, or exited with a code its caller does not expect; the message says which."""


@dataclass(frozen=True)
class _Git:
    """git in one repository's clone, run as the harness runs git."""

    runner: procs.Runner
    repo: workspace.Repo

    def __call__(self, *args: str, timeout: int = _GIT_TIMEOUT_SECONDS, ok_codes: Collection[int] = (0,)) -> str:
        """Run `git <args>`.

        Returns:
            What it printed, stripped.

        Raises:
            _GitFailedError: it exited with a code not in `ok_codes`.
        """
        return self._run(args, timeout, ok_codes).stdout.strip()

    def code(self, *args: str) -> int:
        """Run `git <args>`, which answers by exiting 0 or 1.

        Returns:
            The exit code.

        Raises:
            _GitFailedError: it exited with any other.
        """
        return self._run(args, _GIT_TIMEOUT_SECONDS, (0, 1)).returncode

    def refusal(self, *args: str) -> str | None:
        """Run `git <args>`, which exits 1 when it refuses and changes nothing, as `merge --ff-only` does.

        Returns:
            None when it did what it was asked, else why it refused, as git says it on one line.

        Raises:
            _GitFailedError: it exited with any code but 0 or 1.
        """
        result = self._run(args, _GIT_TIMEOUT_SECONDS, (0, 1))
        if result.returncode == 0:
            return None
        said = " ".join((result.stderr.strip() or result.stdout.strip()).split()).removeprefix("error: ")
        if len(said) > _REPORTED_CHARS:
            # One line, so cut within it; the whole, line breaks and all, goes to the log the report names.
            whole_in = _logged(result.stderr.strip() or result.stdout.strip(), self.repo, args[0])
            said = said[: _REPORTED_CHARS - 3] + "..." + (f" [the whole is in {whole_in}]" if whole_in else "")
        return f"git {args[0]} refused: {said}"

    def _run(self, args: Sequence[str], timeout: int, ok_codes: Collection[int]) -> procs.Result:
        try:
            result = self.runner.run(hostgit.argv(*args), cwd=self.repo.path, env=hostgit.ENV, timeout=timeout)
        except procs.ProcError as e:
            raise _GitFailedError(str(e)) from e
        if result.timed_out or result.returncode not in ok_codes:
            status = "timed out" if result.timed_out else f"exited {result.returncode}"
            output = _reported(result.stderr.strip() or result.stdout.strip(), self.repo, args[0])
            raise _GitFailedError(f"git {args[0]} {status}: {output}")
        return result


@dataclass(frozen=True)
class Incoming:
    """The slots of treehouse's pool that a switch to canopy's brings over, as sync makes canopy's pool (DESIGN §18)."""

    #: Idle slots a dry run's move would bring in now; a real sync has moved them before it counts.
    moving: int = 0
    #: Slots left in treehouse's pool after the move, busy for now, which a later sync moves once idle.
    waiting: int = 0


def converge_pool(pool: pools.Pool, repo: workspace.Repo, want: int, *, dry_run: bool, incoming: Incoming) -> Checked:
    """Make or remove slots until `repo`'s pool, `pool`, has `want`, counting the slots a switch brings in.

    Slots are made by leasing as `canopy-sync` until the pool is big enough, then returning every one of those leases;
    one a crashed sync left is returned first. A slot still in treehouse's pool after a switch, `incoming.waiting`,
    counts toward `want`, so none is made in its place and a later sync can move it in without passing the size.
    Surplus slots are removed highest name first, and only available ones, with treehouse's unforced `destroy`: a busy
    one stays until a later sync finds it idle. A new slot is seeded from the pool's include file, as a run's lease
    would seed it, before its `post_create` hooks run.

    Returns:
        `slots` with the pool's size, `kept` when treehouse keeps a surplus slot with work in it, or `failed` when the
        pool could not be read or grown.
    """
    try:
        slots = pool.status()
        if not dry_run and _return_sync_leases(slots, pool):
            slots = pool.status()
        # A dry run counts the slots its move would bring in, as the real sync counts them once moved; a move stops
        # at the declared size.
        moving = max(0, min(incoming.moving, want - len(slots)))
        have = len(slots) + moving
        waiting = f"; {incoming.waiting} left in treehouse's pool, moved in by a later sync" if incoming.waiting else ""
        target = max(have, want - incoming.waiting)
        if have < target:
            return _fill(repo, pool, slots, have=have, target=target, want=want, waiting=waiting, dry_run=dry_run)
        if have > want:
            return _trim(repo, pool, slots, want, dry_run=dry_run)
    except pools.PoolError as e:
        return Checked(repo, "failed", f"its pool: {e}")
    return Checked(repo, "slots", f"{have} of {want}" + (waiting if have < want else ""))


def _return_sync_leases(slots: Sequence[pools.Slot], pool: pools.Pool) -> bool:
    """Return the slots a sync that died left leased. Returns whether there were any.

    Raises:
        pools.PoolError: one could not be returned.
    """
    left = [s for s in slots if s.lease_holder == pools.SYNC_HOLDER and s.lease_id]
    for slot in left:
        outcome = pool.return_slot(slot.path, lease_id=slot.lease_id, lease_holder=slot.lease_holder)
        if outcome is not pools.ReturnOutcome.RETURNED:
            raise pools.PoolError(f"returning {slot.path}, left leased by a sync, said {outcome.value}")
    return bool(left)


def _fill(
    repo: workspace.Repo,
    pool: pools.Pool,
    slots: Sequence[pools.Slot],
    *,
    have: int,
    target: int,
    want: int,
    waiting: str,
    dry_run: bool,
) -> Checked:
    """Lease until the pool has `target` slots, then return every lease. treehouse makes a slot when none is available.

    `target` is below the declared size, `want`, by the slots waiting in treehouse's pool, which `waiting` names, if
    any. `have` is the pool's size, counting the slots a dry run's move would bring in.

    Returns:
        `slots` with how many were made, or `failed` when a lease failed or one could not be returned.
    """
    if dry_run:
        return Checked(repo, "slots", f"{have} of {want}, would make {target - have}{waiting}")
    known = {s.path for s in slots}
    held: list[pools.Lease] = []
    error: pools.PoolError | None = None
    try:
        # Each lease holds a different slot, so `target` leases are always enough to reach `target` slots.
        while len(known) < target and len(held) < target:
            leased = pool.lease_as(pools.SYNC_HOLDER, fetch=False)
            held.append(leased)
            known.add(leased.path)
    except pools.PoolError as e:
        error = e
    finally:
        unreturned = _return_leases(held, pool)
    made = len(known) - len(slots)
    detail = f"{len(known)} of {want}, made {made}"
    if error is not None:
        hint = "if treehouse makes the pool, its max_trees (treehouse.toml or ~/.config/treehouse/) may be lower"
        detail += f": {error} ({hint})"
    if unreturned:
        detail += f"; {unreturned} still leased as {pools.SYNC_HOLDER}, returned by the next sync"
    return Checked(repo, "failed" if error is not None or unreturned else "slots", detail + waiting)


def _return_leases(held: Iterable[pools.Lease], pool: pools.Pool) -> int:
    """Return sync's leases. Returns how many could not be returned."""
    unreturned = 0
    for leased in held:
        outcome: pools.ReturnOutcome | None = None
        with contextlib.suppress(pools.PoolError):
            outcome = pool.return_slot(leased.path, lease_id=leased.lease_id, lease_holder=leased.lease_holder)
        unreturned += outcome is not pools.ReturnOutcome.RETURNED
    return unreturned


def _slot_order(slot: pools.Slot) -> tuple[int, str]:
    # treehouse names slots 1, 2, ...; the highest are removed first, so the pool keeps its lowest names.
    return (int(slot.name) if slot.name.isdigit() else -1, slot.name)


def _trim(
    repo: workspace.Repo,
    pool: pools.Pool,
    slots: Sequence[pools.Slot],
    want: int,
    *,
    dry_run: bool,
) -> Checked:
    """Remove available slots, highest name first, until the pool has `want`. Busy slots stay.

    A slot treehouse keeps, because it has work in it, is passed over for the next available one.

    Returns:
        `slots` with what was removed and any busy surplus left, or `kept` when treehouse kept a slot with work in it
        and the pool is still over `want`.
    """
    surplus = len(slots) - want
    idle = sorted((s for s in slots if s.status == pools.AVAILABLE), key=_slot_order, reverse=True)
    if dry_run:
        names = ", ".join(s.name for s in idle[:surplus]) or "none"
        return Checked(repo, "slots", f"{len(slots)} of {want}, would remove {names}")
    removed: list[str] = []
    kept: list[str] = []
    for slot in idle:
        if len(removed) == surplus:
            break
        why = pool.destroy(slot.path)
        if why is None:
            removed.append(slot.name)
        else:
            kept.append(f"slot {slot.name} kept: {why}")
    left = len(slots) - len(removed)
    detail = f"{left} of {want}, removed {', '.join(removed) or 'none'}"
    if left == want:
        return Checked(repo, "slots", detail)
    if kept:
        # treehouse keeps a slot with work in it, which only the operator can resolve.
        return Checked(repo, "kept", "; ".join((detail, *kept)))
    return Checked(repo, "slots", f"{detail}; {left - want} over, busy; a later sync removes them once idle")


def move_slots(source: pools.Pool, into: pool.CanopyPool, repo: workspace.Repo, *, dry_run: bool) -> Checked | None:
    """Move each idle slot of treehouse's pool, `source`, into canopy's, `into`, keeping its ignored files.

    What a switch to `pools.backend = "canopy"` asks of sync (DESIGN §18, ROADMAP M45): the slots and their build
    caches carry over. A slot that is not idle stays where it is, its lease goes back to treehouse when its run ends,
    and a later sync moves it.

    Returns:
        None when treehouse's pool has no idle slot; else `moved`, `to move` in a dry run, `kept` with each slot
        canopy's pool refused, or `failed` when treehouse's pool cannot be read or a move went wrong.
    """
    try:
        idle = sorted((s for s in source.status() if s.status == pools.AVAILABLE), key=_slot_order)
    except pools.PoolError as e:
        hint = "remove .treehouse/ once it holds nothing you need"
        return Checked(repo, "failed", f"treehouse's pool cannot be read, so its idle slots stay ({hint}): {e}")
    if not idle:
        return None
    if dry_run:
        return Checked(repo, "to move", f"{len(idle)} idle treehouse slots into {pool.POOLS_DIR}/")
    moved: list[str] = []
    kept: list[str] = []
    failed: list[str] = []
    for slot in idle:
        try:
            into.move_in(slot.path)
        except pools.RefusedError as e:
            kept.append(f"slot {slot.name} stays in treehouse's pool: {e}")
        except pools.PoolError as e:
            failed.append(f"slot {slot.name} could not be moved, and stays in treehouse's pool: {e}")
        else:
            moved.append(slot.name)
    detail = f"moved {len(moved)} of {len(idle)} idle treehouse slots into {pool.POOLS_DIR}/"
    # A move that went wrong fails the step, whatever else was kept: only a refusal is sync keeping a slot on purpose.
    outcome = "failed" if failed else "kept" if kept else "moved"
    return Checked(repo, outcome, "; ".join((detail, *failed, *kept)))


def incoming(source: pools.Pool, *, dry_run: bool) -> Incoming:
    """Count what treehouse's pool, `source`, holds for canopy's after a switch: its idle slots and the rest.

    Read after `move_slots`. Only a busy slot waits for a later sync: an idle one a real sync left behind is one its
    move refused, which no later sync moves either, so canopy's pool makes up for it. A dry run moved nothing, so its
    idle slots are the ones its move would bring in.

    Returns:
        The slots moving now and waiting; none when treehouse's pool cannot be read, which `move_slots` reports.
    """
    try:
        slots = source.status()
    except pools.PoolError:
        return Incoming()
    idle = sum(s.status == pools.AVAILABLE for s in slots)
    return Incoming(moving=idle if dry_run else 0, waiting=len(slots) - idle)


def drop_idle(source: pools.Pool, repo: workspace.Repo, *, dry_run: bool) -> Checked | None:
    """Remove each idle slot of canopy's pool, `source`, after a switch back to treehouse.

    Switching back costs only warm caches (ROADMAP M45): treehouse makes fresh slots, and canopy's are removed as
    sync's trim removes a slot, so one with anything to lose is kept.

    Returns:
        None when canopy's pool has no idle slot; else `removed`, `to remove` in a dry run, `kept` with each slot
        the pool kept, or `failed` when the pool cannot be read.
    """
    try:
        idle = sorted((s for s in source.status() if s.status == pools.AVAILABLE), key=_slot_order)
    except pools.PoolError as e:
        return Checked(repo, "failed", f"canopy's pool cannot be read, so its idle slots stay: {e}")
    if not idle:
        return None
    if dry_run:
        return Checked(repo, "to remove", f"{len(idle)} idle slots of canopy's pool")
    kept = [f"slot {s.name} kept: {why}" for s in idle if (why := source.destroy(s.path)) is not None]
    detail = f"removed {len(idle) - len(kept)} of {len(idle)} idle slots of canopy's pool"
    return Checked(repo, "kept", "; ".join((detail, *kept))) if kept else Checked(repo, "removed", detail)


def undeclared(ws: workspace.Workspace) -> list[workspace.Repo]:
    """Return what is under `repos/` that the map does not list, which sync removes. Dot entries are left alone."""
    repos_dir = ws.root / workspace.REPOS_DIR
    if repos_dir.is_symlink() or not repos_dir.is_dir():
        return []
    names = {r.name for r in ws.repos}
    found = (p for p in repos_dir.iterdir() if p.name not in names and not p.name.startswith("."))
    return [workspace.Repo(name=p.name, path=p) for p in sorted(found)]


def remove(runner: procs.Runner, pool: pools.Pool, repo: workspace.Repo, *, dry_run: bool) -> Checked:
    """Remove a clone the map no longer lists, and its slots in `pool`, unless anything in them could be lost.

    Returns:
        `removed`, `to remove` in a dry run, `kept` with what could be lost or the slot the pool kept, or `failed` when
        git or the pool could not say.
    """
    refused, slots = _removable(runner, repo, pool)
    if refused is not None:
        return refused
    if dry_run:
        return Checked(repo, "to remove", f"{repo.path} and its {len(slots)} slots")
    for slot in slots:
        try:
            why = pool.destroy(slot.path)
        except pools.PoolError as e:
            return Checked(repo, "failed", f"slot {slot.name} could not be removed: {e}")
        if why is not None:
            return Checked(repo, "kept", f"slot {slot.name} kept: {why}")
    shutil.rmtree(repo.path)
    return Checked(repo, "removed", f"{repo.path} and its {len(slots)} slots")


def _removable(
    runner: procs.Runner,
    repo: workspace.Repo,
    pool: pools.Pool,
) -> tuple[Checked | None, Sequence[pools.Slot]]:
    """Say why the clone cannot be removed, as what sync reports for it, or None, and return its pool's slots.

    Returns:
        `kept` or `failed` with why, or None, and the pool's slots, which are empty when there is a reason before the
        pool is read.
    """
    if repo.path.is_symlink() or not repo.path.is_dir() or not repo.cloned:
        return Checked(repo, "kept", f"{repo.path} is not a clone; canopy removes only clones"), []
    unsaved = _unsaved(runner, repo)
    if unsaved is not None:
        return unsaved, []
    try:
        slots = pool.status()
    except pools.PoolError as e:
        return Checked(repo, "failed", f"its pool cannot be read: {e}"), []
    busy = [f"slot {s.name} is {s.status}" for s in slots if s.status != pools.AVAILABLE]
    return (Checked(repo, "kept", "; ".join(busy)) if busy else None), slots


def _unsaved(runner: procs.Runner, repo: workspace.Repo) -> Checked | None:
    """Say what in `repo`'s clone would be lost by removing it, or None if nothing would.

    Returns:
        `kept` with the first thing found and what to do about it, `failed` with why git could not check, or None.
    """
    checks: Sequence[tuple[Sequence[str], Callable[[str], str | None]]] = (
        # Ignored files too: a primary clone holds local config that `.worktreeinclude` seeds into slots (DESIGN §9).
        (("status", "--porcelain=v1", "-z", "--ignored"), _files_to_lose),
        (("stash", "list"), _if_any("it has stashed changes")),
        # Commits that no remote-tracking ref has, on a branch, a tag, or a detached HEAD: never pushed, as far as this
        # clone knows.
        (
            ("rev-list", "--max-count=1", "HEAD", "--branches", "--tags", "--not", "--remotes"),
            _if_any("it has commits no remote has"),
        ),
    )
    for args, read in checks:
        try:
            result = runner.run(hostgit.argv(*args), cwd=repo.path, env=hostgit.ENV, timeout=_GIT_TIMEOUT_SECONDS)
        except procs.ProcError as e:
            return Checked(repo, "failed", f"git {args[0]} failed: {e}")
        if not result.ok:
            return Checked(repo, "failed", f"git {args[0]} exited {result.returncode}")
        if (reason := read(result.stdout)) is not None:
            return Checked(repo, "kept", reason)
    return None


def _files_to_lose(status: str) -> str | None:
    """Say which kinds of file `git status --porcelain=v1 -z --ignored` printed, a few paths of each, and what to do.

    Returns:
        Which of uncommitted changes, untracked files, and ignored files the clone has, with up to `_PATHS_SHOWN` paths
        of each, and what to do about them; None when it has none.
    """
    uncommitted = _Paths()
    untracked = _Paths()
    ignored = _Paths()
    fields = iter(status.split("\0"))
    for entry in fields:
        if not entry:
            continue
        code, path = entry[:2], entry[3:]
        match code:
            case "??":
                untracked.add(path)
            case "!!":
                ignored.add(path)
            case _:
                uncommitted.add(path)
                if "R" in code or "C" in code:
                    next(fields, None)  # the path it was renamed or copied from, which `-z` prints after it
    if not uncommitted and not untracked:
        if not ignored:
            return None
        return (
            f"it has only ignored files ({_some(ignored)}); {_IGNORED_BLOCK}: delete them, or the whole clone, by "
            "hand once nothing in them is needed, then sync again"
        )
    kinds = [
        f"{kind} ({_some(paths)})"
        for kind, paths in (
            ("uncommitted changes", uncommitted),
            ("untracked files", untracked),
            ("ignored files", ignored),
        )
        if paths
    ]
    *rest, last = kinds
    listed = f"{', '.join(rest)}{',' * (len(rest) > 1)} and {last}" if rest else last
    also = f"; {_IGNORED_BLOCK}" if ignored else ""
    return f"it has {listed}; push or discard them, then sync again{also}"


class _Paths:
    """The paths of one kind `git status` printed: the first `_PATHS_SHOWN`, kept, and how many there are in all.

    Only the paths shown are kept, so a clone with a great many files costs a count, not a list of them.
    """

    def __init__(self) -> None:
        #: The first `_PATHS_SHOWN` paths, each with any character a terminal would act on escaped.
        self.shown: list[str] = []
        #: How many paths of this kind there are, the shown ones included.
        self.count = 0

    def __bool__(self) -> bool:
        return self.count > 0

    def add(self, path: str) -> None:
        """Count `path`, and keep it, made safe to print, while fewer than `_PATHS_SHOWN` are kept."""
        self.count += 1
        if len(self.shown) < _PATHS_SHOWN:
            # A file's name may hold a newline or a terminal's control sequence; print it as Python would spell it.
            self.shown.append("".join(c if c.isprintable() else repr(c)[1:-1] for c in path))


def _some(paths: _Paths) -> str:
    """Return the paths `paths` keeps, joined, and how many more there are."""
    more = paths.count - len(paths.shown)
    shown = ", ".join(paths.shown)
    return f"{shown}, and {more} more" if more > 0 else shown


def _if_any(reason: str) -> Callable[[str], str | None]:
    """Return a reading of git's output that is `reason`, with what to do, when git printed anything.

    Returns:
        The reading: `reason` and what to do when the output is not blank, else None.
    """

    def read(out: str) -> str | None:
        return f"{reason}; push or discard it, then sync again" if out.strip() else None

    return read
