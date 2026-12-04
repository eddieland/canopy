"""Whether a git install of canopy is at its source's branch, as `canopy health` says it.

The source is a repository in the test's temp directory, which git reads by its `file://` URL as it would a remote one,
and canopy's metadata a dist-info holding the `direct_url.json` an install from that URL writes (PEP 610).
"""

import contextlib
import json
import os
import shlex
import shutil
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from unittest import mock

import pytest

from canopy.cli.main import main
from canopy.setup import install_health
from tests.conftest import HERMETIC_GIT, CanopyEnv, executable, git


@dataclass(frozen=True)
class Source:
    """The repository canopy was installed from, and the dist-info that says so."""

    repo: Path
    dist_info: Path

    @property
    def url(self) -> str:
        """The repository's URL, as an install from it records it."""
        return self.repo.as_uri()

    def commit(self, subject: str) -> str:
        """Commit on the repository's branch, and return the commit."""
        git("commit", "--quiet", "--allow-empty", "-m", subject, cwd=self.repo)
        return git("rev-parse", "HEAD", cwd=self.repo)

    def installs(self, direct_url: Mapping[str, object] | None) -> None:
        """Record `direct_url` as the install's `direct_url.json`, or none for an install that writes none."""
        path = self.dist_info / install_health.DIRECT_URL
        path.unlink(missing_ok=True)
        if direct_url is not None:
            path.write_text(json.dumps(direct_url))

    def installs_from_git(self, commit: str, *, revision: str | None = None, subdirectory: str | None = None) -> None:
        """Record an install of `commit` from the repository's URL, at `revision` and of `subdirectory` if given."""
        vcs: dict[str, object] = {"vcs": "git", "commit_id": commit}
        if revision is not None:
            vcs["requested_revision"] = revision
        direct_url: dict[str, object] = {"url": self.url, "vcs_info": vcs}
        if subdirectory is not None:
            direct_url["subdirectory"] = subdirectory
        self.installs(direct_url)


@pytest.fixture
def source(canopy_env: CanopyEnv, tmp_path: Path) -> Iterator[Source]:
    """A repository on `main` with one commit, and canopy's dist-info with no `direct_url.json`, in a workspace."""
    repo = tmp_path / "source"
    repo.mkdir()
    dist_info = tmp_path / "eddieland_canopy-0.1.0.dist-info"
    dist_info.mkdir()
    distribution = metadata.PathDistribution(dist_info)
    with (
        mock.patch.dict(os.environ, HERMETIC_GIT),
        mock.patch.object(install_health, "_distribution", autospec=True, return_value=distribution),
    ):
        git("init", "--quiet", "--initial-branch=main", cwd=repo)
        found = Source(repo, dist_info)
        found.commit("first")
        yield found


@contextlib.contextmanager
def git_seen(tmp_path: Path, *, ls_remote_says: str | None = None) -> Iterator[Path]:
    """Put a `git` first on PATH that records each `ls-remote` it runs, and where, before it runs the real one.

    With `ls_remote_says`, its `ls-remote` prints that on stderr and fails, as a source that refuses would have it.

    Yields:
        The file each `ls-remote`'s arguments, one a line, and then its working directory, are written to.
    """
    real = shutil.which("git")
    assert real is not None
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    seen = tmp_path / "ls-remote.seen"
    refuse = "" if ls_remote_says is None else f"printf '%s\\n' {shlex.quote(ls_remote_says)} >&2; exit 128"
    executable(
        bin_dir / "git",
        f"""#!/bin/sh
case " $* " in
  *" ls-remote "*) printf '%s\\n' "$@" "$(pwd)" > {shlex.quote(str(seen))}; {refuse} ;;
esac
exec {shlex.quote(real)} "$@"
""",
    )
    with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}):
        yield seen


def health(capsys: pytest.CaptureFixture[str]) -> list[str]:
    """Run `canopy health`, and return the lines it printed about the install."""
    assert main(["health"]) == 0
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith(("Install:", "  to install"))]


def health_json(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    """Run `canopy health --json`, and return what it read."""
    assert main(["health", "--json"]) == 0
    found: dict[str, object] = json.loads(capsys.readouterr().out)
    return found


def test_an_install_its_default_branch_moved_past_is_flagged_with_the_command_to_reinstall(
    source: Source,
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    source.installs_from_git(installed)
    moved = source.commit("review.min_severity")
    assert health(capsys) == [
        f"Install: from {source.url} at {installed[:12]}, but its default branch is at {moved[:12]} now !",
        f"  to install it: uv tool install --reinstall git+{source.url}",
    ]


def test_an_install_at_its_default_branch_says_so_unflagged(
    source: Source,
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed = source.commit("second")
    source.installs_from_git(installed)
    assert health(capsys) == [f"Install: from {source.url} at {installed[:12]}, where its default branch is."]


def test_an_install_from_a_branch_is_held_to_that_branch_and_reinstalls_from_it(
    source: Source,
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    git("switch", "--quiet", "-c", "next", cwd=source.repo)
    moved = source.commit("on next")
    git("switch", "--quiet", "main", cwd=source.repo)
    source.installs_from_git(installed, revision="next")
    assert health(capsys) == [
        f"Install: from {source.url} at {installed[:12]}, but its branch next is at {moved[:12]} now !",
        f"  to install it: uv tool install --reinstall git+{source.url}@next",
    ]


def test_a_source_that_does_not_answer_is_a_note_not_a_flag(
    source: Source,
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    source.installs({"url": (source.repo.parent / "gone").as_uri(), "vcs_info": {"vcs": "git", "commit_id": installed}})
    (line,) = health(capsys)
    assert line.startswith(f"Install: from {(source.repo.parent / 'gone').as_uri()} at {installed[:12]}; ")
    assert "its default branch could not be read: " in line
    assert not line.endswith("!")


@pytest.mark.parametrize("revision", ["v1", "refs/tags/v1"], ids=["tag", "full-ref"])
def test_an_install_pinned_to_a_tag_follows_no_branch_unflagged(
    source: Source,
    capsys: pytest.CaptureFixture[str],
    revision: str,
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    git("tag", "v1", cwd=source.repo)
    source.commit("after the tag")
    source.installs_from_git(installed, revision=revision)
    assert health(capsys) == [
        f"Install: from {source.url} at {installed[:12]}, pinned to {revision}, which follows no branch.",
    ]


@pytest.mark.parametrize("length", [40, 7], ids=["whole", "abbreviated"])
def test_an_install_pinned_to_a_commit_follows_no_branch_and_the_source_is_not_asked(
    source: Source,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    length: int,
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    source.commit("after the commit")
    source.installs_from_git(installed, revision=installed[:length])
    with git_seen(tmp_path) as seen:
        assert health(capsys) == [
            f"Install: from {source.url} at {installed[:12]}, pinned to {installed[:length]}, which follows no branch.",
        ]
    assert not seen.exists()


def test_a_revision_that_is_no_branch_or_tag_is_a_note(source: Source, capsys: pytest.CaptureFixture[str]) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    source.installs_from_git(installed, revision="gone")
    at = f"Install: from {source.url} at {installed[:12]}"
    assert health(capsys) == [f"{at}; its branch gone could not be read: there is no such branch or tag"]


def test_an_install_from_a_branch_named_whole_is_held_to_that_branch(
    source: Source,
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    git("switch", "--quiet", "-c", "next", cwd=source.repo)
    moved = source.commit("on next")
    source.installs_from_git(installed, revision="refs/heads/next")
    assert health(capsys) == [
        f"Install: from {source.url} at {installed[:12]}, but its branch next is at {moved[:12]} now !",
        f"  to install it: uv tool install --reinstall git+{source.url}@refs/heads/next",
    ]


def test_the_command_to_reinstall_is_quoted_and_names_the_subdirectory(
    source: Source,
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    branch = "next;touch$IFS/tmp/owned"
    git("switch", "--quiet", "-c", branch, cwd=source.repo)
    source.commit("on the branch")
    source.installs_from_git(installed, revision=branch, subdirectory="packages/canopy")
    _, reinstall = health(capsys)
    command = reinstall.removeprefix("  to install it: ")
    assert shlex.split(command) == [
        "uv",
        "tool",
        "install",
        "--reinstall",
        f"git+{source.url}@{branch}#subdirectory=packages/canopy",
    ]


def test_the_query_ignores_the_repository_it_is_run_in_and_carries_no_credential(
    source: Source,
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """A repository's config, here one that points the source's URL elsewhere, has no say in the query."""
    installed = source.commit("second")
    source.installs_from_git(installed)
    git("init", "--quiet", cwd=canopy_env.root)
    git("config", f"url.{(tmp_path / 'elsewhere').as_uri()}.insteadOf", source.url, cwd=canopy_env.root)
    with git_seen(tmp_path) as seen:
        assert health(capsys) == [f"Install: from {source.url} at {installed[:12]}, where its default branch is."]
    *args, ran_in = seen.read_text().splitlines()
    assert args[args.index("ls-remote") :] == ["ls-remote", "--", source.url, "HEAD"]
    assert {"credential.helper=", "http.followRedirects=false"} <= set(args)
    assert not Path(ran_in).exists()  # an empty directory of its own, gone once it ran


def test_what_a_refusing_source_says_is_shown_without_control_characters(
    source: Source,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    source.installs_from_git(installed)
    with git_seen(tmp_path, ls_remote_says="fatal: \x1b[2Jwiped\x1b]0;title\x07 here"):
        (line,) = health(capsys)
    assert line.endswith("its default branch could not be read: fatal: [2Jwiped ]0;title here")


@pytest.mark.parametrize(
    "direct_url",
    [
        None,
        {"url": "https://files.example.test/eddieland_canopy-0.1.0-py3-none-any.whl", "archive_info": {}},
        {"url": "file:///home/op/canopy", "dir_info": {"editable": True}},
        {"url": "https://hg.example.test/canopy", "vcs_info": {"vcs": "hg", "commit_id": "abc"}},
        {"vcs_info": {"vcs": "git"}},
    ],
    ids=["pypi", "archive", "editable", "another-vcs", "unreadable"],
)
def test_an_install_not_from_git_says_nothing(
    source: Source,
    capsys: pytest.CaptureFixture[str],
    direct_url: Mapping[str, object] | None,
) -> None:
    source.installs(direct_url)
    assert health(capsys) == []
    assert health_json(capsys)["install"] is None


def test_health_json_gives_where_the_install_stands(source: Source, capsys: pytest.CaptureFixture[str]) -> None:
    installed = git("rev-parse", "HEAD", cwd=source.repo)
    source.installs_from_git(installed)
    moved = source.commit("second")
    assert health_json(capsys)["install"] == {
        "url": source.url,
        "revision": None,
        "installed": installed,
        "subdirectory": None,
        "pinned": False,
        "remote": moved,
        "problem": None,
        "behind": True,
        "reinstall": f"uv tool install --reinstall git+{source.url}",
    }


def test_inside_one_of_canopys_runs_health_neither_asks_the_source_nor_says_where_the_install_stands(
    source: Source,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source.installs_from_git(git("rev-parse", "HEAD", cwd=source.repo))
    source.commit("second")
    with mock.patch.object(install_health, "standing", autospec=True) as standing:
        with mock.patch.dict(os.environ, {"CANOPY_RUN_ID": "7"}):
            assert health(capsys) == []
            assert "install" not in health_json(capsys)
        standing.assert_not_called()
