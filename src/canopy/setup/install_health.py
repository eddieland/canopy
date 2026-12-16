"""Whether canopy, installed from git, is at the commit its install source's branch is at now, for `canopy health`.

An install from a git URL (`uv tool install git+https://...`) records the URL and the commit in its metadata's
`direct_url.json` (PEP 610), with the revision it was asked for, if any. `standing` asks the source, with `git
ls-remote`, which commit that branch is at, or its default branch when none was asked for, and says whether the
installed commit is another. Whether it is an older one would need a fetch, so it says only that they differ. An
install pinned to a tag or a commit follows no branch, so it is not compared; one from PyPI, a path, or an editable
checkout has nothing to say.

The query runs in an empty directory outside any repository, so a repository's own config, one that rewrites URLs or
names an SSH command, has no say in it: only the operator's global and system config apply. It runs no credential
helper and follows no HTTP redirect, so it carries no credential and reaches no host but the source's.
"""

from __future__ import annotations

import dataclasses
import json
import re
import shlex
import tempfile
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict, ValidationError

from canopy.core import hostgit
from canopy.infra import distribution, procs, text

if TYPE_CHECKING:
    from collections.abc import Iterable

    from canopy.infra.procs import Runner

#: The file PEP 610 has an installer write in the dist-info of a distribution installed from a URL.
DIRECT_URL: Final = "direct_url.json"
#: The ref a repository's default branch is read by, when the install asked for no revision.
DEFAULT_REF: Final = "HEAD"
#: The prefix of a branch's full ref name.
BRANCHES: Final = "refs/heads/"
#: The prefix of a tag's full ref name.
TAGS: Final = "refs/tags/"
#: Flags before `ls-remote`, beside `hostgit.argv`'s: an empty `credential.helper` clears the operator's helpers, so
#: none runs and the request carries no credential, and an HTTP redirect, which could point at another host, is not
#: followed.
QUERY_FLAGS: Final = ("-c", "credential.helper=", "-c", "http.followRedirects=false")
#: Variables that point git at a repository of the caller's, whose config would then apply: unset for the query.
REPOSITORY_ENV: Final = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")
#: How long the source is given to answer. It is asked only when the operator runs `canopy health`, who waits on it.
TIMEOUT_SECONDS: Final = 15
#: A revision asked for that is a commit, whole or abbreviated, which follows no branch.
_COMMIT_RE: Final = re.compile(r"[0-9a-f]{7,64}")
#: A commit id as the source gives one: SHA-1's or SHA-256's.
_COMMIT_ID_RE: Final = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


@dataclass(frozen=True)
class Standing:
    """Where a git install of canopy stands against its source."""

    #: The repository it was installed from, as its metadata records it.
    url: str
    #: The revision the install asked for, a branch, a tag, or a commit, or None for the source's default branch.
    revision: str | None
    #: The commit installed.
    installed: str
    #: The directory in the repository the package was built from, or None for its root.
    subdirectory: str | None = None
    #: Whether the revision is a tag or a commit, which follows no branch, so the source is not compared.
    pinned: bool = False
    #: The commit the branch is at on the source now, or None when the source did not say or was not asked.
    remote: str | None = None
    #: Why the source did not say, when it did not.
    problem: str | None = None

    @property
    def branch(self) -> str | None:
        """The branch the install follows, without `refs/heads/`, or None for the default branch or a pin."""
        if self.pinned or self.revision is None:
            return None
        return self.revision.removeprefix(BRANCHES)

    @property
    def behind(self) -> bool:
        """Whether the source's branch is at a commit other than the one installed."""
        return self.remote is not None and self.remote != self.installed

    @property
    def reinstall(self) -> str:
        """The command that installs the revision's commit, as the README installs from git, quoted for a shell."""
        revision = f"@{self.revision}" if self.revision else ""
        subdirectory = f"#subdirectory={self.subdirectory}" if self.subdirectory else ""
        return f"uv tool install --reinstall {shlex.quote(f'git+{self.url}{revision}{subdirectory}')}"


def standing(runner: Runner) -> Standing | None:
    """Ask the source canopy was installed from which commit its branch is at, if canopy was installed from git.

    Returns:
        Where the install stands, its `remote` None and `problem` saying why when the source did not answer, or
        `pinned` when it follows no branch; None when canopy was not installed from a git URL.
    """
    source = installed(_distribution())
    if source is None:
        return None
    return _compared(runner, source)


def installed(dist: metadata.Distribution) -> Standing | None:
    """Read where `dist` was installed from, out of its `direct_url.json`, when that names a git repository.

    Returns:
        The URL, the revision asked for, the subdirectory, and the commit installed, the source not yet asked; None
        when the file is missing, unreadable, or names no git repository.
    """
    found_text = dist.read_text(DIRECT_URL)
    if found_text is None:
        return None
    try:
        found = _DirectUrl.model_validate(json.loads(found_text))
    except (ValueError, ValidationError):
        return None
    vcs = found.vcs_info
    if vcs is None or vcs.vcs != hostgit.PROGRAM or not vcs.commit_id:  # PEP 610 names git as its program is
        return None
    return Standing(found.url, vcs.requested_revision or None, vcs.commit_id, found.subdirectory or None)


class _VcsInfo(BaseModel):
    """PEP 610's `vcs_info`: what an install from a version control URL records."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    #: The version control system, `git` for the only one read here.
    vcs: str
    #: The commit installed.
    commit_id: str
    #: The branch, tag, or commit the install asked for, if it asked for one.
    requested_revision: str | None = None


class _DirectUrl(BaseModel):
    """PEP 610's `direct_url.json`, of which only an install from version control is read."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    #: The URL installed from, without the `git+` prefix.
    url: str
    #: The directory in the repository the package was built from, when not its root.
    subdirectory: str | None = None
    #: What a version control install records; None for any other.
    vcs_info: _VcsInfo | None = None


def _distribution() -> metadata.Distribution:
    """Return canopy's installed distribution, whose metadata says where it came from."""
    return metadata.distribution(distribution.NAME)


def _compared(runner: Runner, source: Standing) -> Standing:
    """Ask `source.url` which commit the branch `source` follows is at, unless it is pinned to a tag or a commit.

    A bare revision may name a branch or a tag, so both are asked for in the one query; a branch of that name wins, as
    it does for git. A commit, or a full ref name that is no branch's, is a pin, and the source is not asked.

    Returns:
        `source` with the commit the branch is at, or why the source did not say, or marked pinned.
    """
    revision = source.revision
    if revision is not None and (_is_commit(revision, source.installed) or _names_no_branch(revision)):
        return dataclasses.replace(source, pinned=True)
    if revision is None:
        refs = (DEFAULT_REF,)
    elif revision.startswith(BRANCHES):
        refs = (revision,)
    else:
        refs = (BRANCHES + revision, TAGS + revision)
    found, problem = _ls_remote(runner, source.url, refs)
    if found is None:
        return dataclasses.replace(source, problem=problem)
    if (commit := found.get(refs[0])) is not None:
        if _COMMIT_ID_RE.fullmatch(commit) is None:
            return dataclasses.replace(source, problem="it answered with what is not a commit id")
        return dataclasses.replace(source, remote=commit)
    if len(refs) > 1 and refs[1] in found:
        return dataclasses.replace(source, pinned=True)
    if revision is None:
        missing = "it names no default branch"
    else:
        missing = "there is no such branch" if len(refs) == 1 else "there is no such branch or tag"
    return dataclasses.replace(source, problem=missing)


def _is_commit(revision: str, installed: str) -> bool:
    """Whether `revision` names a commit: a whole one, or the start of the one installed.

    Returns:
        True for a commit id the install asked for.
    """
    if _COMMIT_ID_RE.fullmatch(revision) is not None:
        return True
    return _COMMIT_RE.fullmatch(revision) is not None and installed.startswith(revision)


def _names_no_branch(revision: str) -> bool:
    """Whether `revision` is a full ref name, such as a tag's, that is not a branch's.

    Returns:
        True for `refs/...` outside `refs/heads/`.
    """
    return revision.startswith("refs/") and not revision.startswith(BRANCHES)


def _ls_remote(runner: Runner, url: str, refs: Iterable[str]) -> tuple[dict[str, str] | None, str | None]:
    """Ask `url` which commit each of `refs` is at, from an empty directory outside any repository.

    git looks for a repository no higher than that directory, and the variables that would point it at one are unset,
    so a repository's config applies to none of it.

    Returns:
        The commit of each ref the source has, by its name; or None with why the source did not say.
    """
    if url.startswith("-"):  # `--` ends git's options, but a URL is still never one
        return None, f"{url} is not a URL git takes"
    with tempfile.TemporaryDirectory(prefix="canopy-health-") as away:
        where = Path(away)
        try:
            result = runner.run(
                hostgit.argv(*QUERY_FLAGS, "ls-remote", "--", url, *refs),
                cwd=where,
                env={**hostgit.ENV, "GIT_CEILING_DIRECTORIES": str(where.parent)},
                unset=REPOSITORY_ENV,
                timeout=TIMEOUT_SECONDS,
                max_stdout=4096,
            )
        # procs raises an OSError it has no words of its own for, such as a full process table, as it is.
        except (procs.ProcError, OSError) as e:
            return None, text.one_line(f"git did not start: {e}")
    if result.timed_out:
        return None, f"it did not answer in {TIMEOUT_SECONDS} seconds"
    if not result.ok:
        # The source writes what git prints here, so what it says is shown without its control characters.
        said = [line for line in (text.one_line(line) for line in result.stderr.splitlines()) if line]
        return None, said[-1] if said else f"git ls-remote exited {result.returncode}"
    found: dict[str, str] = {}
    for line in result.stdout.splitlines():
        commit, _, name = line.partition("\t")
        found.setdefault(name, commit)
    return found, None
