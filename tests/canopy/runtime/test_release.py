"""Which release of the runtime is installed, as `canopy doctor` asks it: read, too old, or not read and why."""

import contextlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from canopy.infra.procs import SubprocessRunner
from canopy.runtime import release
from canopy.runtime.implementation import Version
from tests.conftest import executable


def test_a_release_is_read_and_compared_with_the_oldest_canopy_runs(tmp_path: Path) -> None:
    with on_path(tmp_path, "print('opencode 2.1.3')"):
        found = release.installed(SubprocessRunner(), version=Version.TWO)
    assert (found.found, found.least, found.problem, found.too_old) == ("2.1.3", "2.1.4", None, True)
    with on_path(tmp_path, "print('2.10.0')"):
        assert not release.installed(SubprocessRunner(), version=Version.TWO).too_old


def test_a_release_printed_after_a_v_is_read(tmp_path: Path) -> None:
    """OpenCode 2.5.1 prints its release as `opencode v2.5.1`, the `v` against the major number."""
    with on_path(tmp_path, "print('opencode v2.5.1')"):
        found = release.installed(SubprocessRunner(), version=Version.TWO)
    assert (found.found, found.problem, found.too_old) == ("2.5.1", None, False)
    with on_path(tmp_path, "print('opencode v1.19.3')"):
        assert release.installed(SubprocessRunner(), version=Version.ONE).found == "1.19.3"


def test_version_one_runs_any_release(tmp_path: Path) -> None:
    with on_path(tmp_path, "print('1.0.0')"):
        found = release.installed(SubprocessRunner(), version=Version.ONE)
    assert (found.found, found.least, found.too_old) == ("1.0.0", None, False)


def test_a_runtime_that_says_no_release_or_is_missing_is_a_problem_not_a_pass(tmp_path: Path) -> None:
    with on_path(tmp_path, "print('hello')"):
        assert release.installed(SubprocessRunner(), version=Version.TWO).problem is not None
    (tmp_path / "empty").mkdir()
    with mock.patch.dict(os.environ, {"PATH": str(tmp_path / "empty")}):
        found = release.installed(SubprocessRunner(), version=Version.TWO)
    assert found.problem is not None
    assert "not on PATH" in found.problem
    assert not found.too_old


@contextlib.contextmanager
def on_path(tmp_path: Path, body: str) -> Iterator[None]:
    """Put a runtime on PATH alone, for the block, whose `--version` runs `body`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    executable(bin_dir / "opencode", f"#!{sys.executable}\n{body}\n")
    with mock.patch.dict(os.environ, {"PATH": str(bin_dir)}):
        yield
