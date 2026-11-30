"""Tests of what a failed test leaves on a GitHub Actions run's page (tests/conftest.py)."""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING
from unittest import mock

import pytest

from canopy.infra import procs
from tests import conftest

if TYPE_CHECKING:
    from pathlib import Path


def test_a_failed_test_is_named_on_the_runs_page_and_in_an_annotation(tmp_path: Path) -> None:
    """A run with a failure appends the test, how to run it again, and its report, and prints an error command."""
    module = tmp_path / "test_sample.py"
    module.write_text("def test_ok():\n    pass\n\n\ndef test_broken():\n    assert 1 + 1 == 3, 'a < b'\n")
    summary = tmp_path / "summary.md"

    result = _pytest(module, summary)

    assert result.returncode == pytest.ExitCode.TESTS_FAILED
    written = summary.read_text()
    assert "### 1 failed" in written
    assert "::test_broken</code>" in written
    assert f"uv run pytest {module.name}::test_broken\n" in written
    assert "a &lt; b" in written, "the report is escaped, so it cannot end its own block"
    assert "test_ok" not in written
    [command] = [line for line in result.stdout.splitlines() if line.startswith("::error ")]
    assert ",line=5,title=test_sample.py test_broken::" in command
    assert "::AssertionError: a < b%0A" in command, "the message is one line of the log"


def test_a_run_that_passes_writes_nothing(tmp_path: Path) -> None:
    """A green job's page stays empty."""
    module = tmp_path / "test_sample.py"
    module.write_text("def test_ok():\n    pass\n")
    summary = tmp_path / "summary.md"

    result = _pytest(module, summary)

    assert result.ok, result.stdout
    assert not summary.exists()
    assert "::error" not in result.stdout


def test_a_long_report_keeps_its_end_and_extra_failures_only_their_names() -> None:
    """The page holds 1 MiB a step, so a report is cut to its end, and past a number of them only the ids are listed."""
    reports = [
        pytest.TestReport(
            f"tests/test_x.py::test_{n}",
            ("tests/test_x.py", n, f"test_{n}"),
            {},
            "failed",
            "start" + "x" * 9000 + "end",
            "call",
        )
        for n in range(conftest.SUMMARY_REPORTS + 2)
    ]

    written = conftest.failures_markdown(reports)

    assert written.count("<details>") == conftest.SUMMARY_REPORTS
    assert f"- <code>tests/test_x.py::test_{conftest.SUMMARY_REPORTS + 1}</code>" in written
    assert "The job's log has the other 2 reports." in written
    assert "start" not in written
    assert written.count("xend</pre>") == conftest.SUMMARY_REPORTS, "a report is cut from its start: its end says why"


def test_the_command_to_run_them_again_is_safe_to_paste_and_names_the_runs_options() -> None:
    """An id is quoted for the shell and escaped for the page, whatever it holds, and each test is named once."""
    node = "tests/test_x.py::test_it[it's `a`, $(b)]"
    reports = [
        pytest.TestReport(node, ("tests/test_x.py", 3, "test_it"), {}, "failed", "boom", when)
        for when in ("call", "teardown")
    ]

    written = conftest.failures_markdown(reports, options=["--runtime=1"])

    assert "### 1 failed" in written
    assert "- <code>tests/test_x.py::test_it[it&#x27;s `a`, $(b)]</code>" in written
    assert "uv run pytest --runtime=1 'tests/test_x.py::test_it[it'\"'\"'s `a`, $(b)]'\n" in written


def test_an_annotation_escapes_what_would_end_its_properties() -> None:
    """A comma in a path or an id would start another property, so each is escaped."""
    report = pytest.TestReport(
        "tests/a,b.py::test_it[1,2]",
        ("tests/a,b.py", 3, "test_it"),
        {},
        "failed",
        "boom",
        "call",
    )

    assert conftest.failure_annotation(report) == (
        "::error file=tests/a%2Cb.py,line=4,title=tests/a%2Cb.py test_it[1%2C2]::boom"
    )


def _pytest(module: Path, summary: Path) -> procs.Result:
    """Run `module` in a pytest of its own that loads the repository's conftest as a plugin, as on GitHub Actions."""
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "tests.conftest", str(module)]
    with mock.patch.dict(os.environ, {conftest.STEP_SUMMARY: str(summary)}):
        return procs.SubprocessRunner().run(command)
