"""Whether canopy, installed from git, is at the commit its install source's branch is at now, for `canopy health`.

An install from a git URL (`uv tool install git+https://...`) records the URL and the commit in its metadata's
`direct_url.json` (PEP 610), with the revision it was asked for, if any. `standing` asks the source, with `git
ls-remote`, which commit that branch is at, or its default branch when none was asked for, and says whether the
installed commit is another. Whether it is an older one would need a fetch, so it says only that they differ. An
install from PyPI, a path, or an editable checkout follows no branch, so it has nothing to say.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import metadata
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict, ValidationError

from canopy.core import hostgit
from canopy.infra import distribution, procs

if TYPE_CHECKING:
    from canopy.infra.procs import Runner

#: The file PEP 610 has an installer write in the dist-info of a distribution installed from a URL.
DIRECT_URL: Final = "direct_url.json"
#: The ref a repository's default branch is read by, when the install asked for no revision.
DEFAULT_REF: Final = "HEAD"
#: How long the source is given to answer. It is asked only when the operator runs `canopy health`, who waits on it.
TIMEOUT_SECONDS: Final = 15


@dataclass(frozen=True)
class Standing:
    """Where a git install of canopy stands against its source."""

    #: The repository it was installed from, as its metadata records it.
    url: str
    #: The branch it was installed from, or None for the source's default branch.
    branch: str | None
    #: The commit installed.
    installed: str
    #: The commit the branch is at on the source now, or None when the source did not say.
    remote: str | None = None
    #: Why the source did not say, when it did not.
    problem: str | None = None

    @property
    def behind(self) -> bool:
        """Whether the source's branch is at a commit other than the one installed."""
        return self.remote is not None and self.remote != self.installed

    @property
    def reinstall(self) -> str:
        """The command that installs the branch's commit, as the README installs from git."""
        revision = f"@{self.branch}" if self.branch else ""
        return f"uv tool install --reinstall git+{self.url}{revision}"


def standing(runner: Runner) -> Standing | None:
    """Ask the source canopy was installed from which commit its branch is at, if canopy was installed from git.

    Returns:
        Where the install stands, its `remote` None and `problem` saying why when the source did not answer; None when
        canopy was not installed from a git URL.
    """
    source = installed(_distribution())
    if source is None:
        return None
    remote, problem = _remote_commit(runner, source)
    return Standing(source.url, source.branch, source.installed, remote, problem)


def installed(dist: metadata.Distribution) -> Standing | None:
    """Read where `dist` was installed from, out of its `direct_url.json`, when that names a git repository.

    Returns:
        The URL, the revision asked for, and the commit installed, the source not yet asked; None when the file is
        missing, unreadable, or names no git repository.
    """
    text = dist.read_text(DIRECT_URL)
    if text is None:
        return None
    try:
        found = _DirectUrl.model_validate(json.loads(text))
    except (ValueError, ValidationError):
        return None
    vcs = found.vcs_info
    if vcs is None or vcs.vcs != hostgit.PROGRAM or not vcs.commit_id:  # PEP 610 names git as its program is
        return None
    return Standing(found.url, vcs.requested_revision, vcs.commit_id)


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
    #: What a version control install records; None for any other.
    vcs_info: _VcsInfo | None = None


def _distribution() -> metadata.Distribution:
    """Return canopy's installed distribution, whose metadata says where it came from."""
    return metadata.distribution(distribution.NAME)


def _remote_commit(runner: Runner, source: Standing) -> tuple[str | None, str | None]:
    """Ask `source.url` which commit its branch is at: `source.branch`, or its default branch.

    Returns:
        The commit, or None with why the source did not say.
    """
    if source.url.startswith("-"):
        return None, f"{source.url} is not a URL git takes"
    ref = DEFAULT_REF if source.branch is None else f"refs/heads/{source.branch}"
    try:
        result = runner.run(
            hostgit.argv("ls-remote", source.url, ref),
            env=hostgit.ENV,
            timeout=TIMEOUT_SECONDS,
            max_stdout=4096,
        )
    except procs.ProcError as e:
        return None, f"git did not start: {e}"
    if result.timed_out:
        return None, f"it did not answer in {TIMEOUT_SECONDS} seconds"
    if not result.ok:
        said = result.stderr.strip().splitlines()
        return None, said[-1] if said else f"git ls-remote exited {result.returncode}"
    for line in result.stdout.splitlines():
        commit, _, name = line.partition("\t")
        if name == ref:
            return commit, None
    # A tag or a commit asked for is no branch: such an install follows nothing.
    return None, "there is no such branch" if source.branch else "it names no default branch"
