"""The models OpenCode lists to run an agent on, read from `opencode models` as OpenCode 1.19.3 prints it."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest

from canopy.infra import procs
from canopy.runtime.opencode import models
from canopy.runtime.report import ModelList

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence


@dataclass
class Models:
    """Plays `opencode models`, answering with `result`, and records what it was run with."""

    result: Callable[[Sequence[str]], procs.Result]
    ran: list[tuple[tuple[str, ...], Path | None, float | None, bool]] = field(default_factory=list)

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,  # noqa: ARG002
        stdin: str | None = None,  # noqa: ARG002
        timeout: float | None = None,
        idle_timeout: float | None = None,  # noqa: ARG002
        on_start: Callable[[int], None] | None = None,  # noqa: ARG002
        on_line: Callable[[str], None] | None = None,  # noqa: ARG002
        on_err_line: Callable[[str], None] | None = None,  # noqa: ARG002
        stdout_to_file: bool = False,
        max_stdout: int | None = None,  # noqa: ARG002
        unset: Iterable[str] = (),  # noqa: ARG002
    ) -> procs.Result:
        self.ran.append((tuple(args), cwd, timeout, stdout_to_file))
        return self.result(args)

    def spawn(self, args: Sequence[str], *, cwd: Path, log_path: Path) -> int:  # noqa: ARG002
        raise AssertionError(args)


def printing(stdout: str = "", *, code: int = 0, timed_out: bool = False, stderr: str = "") -> Models:
    return Models(lambda args: procs.Result(tuple(args), code, stdout, stderr, timed_out=timed_out))


def test_each_model_listed_is_read_and_any_other_line_passed_over() -> None:
    runner = printing(
        "[corp-plugin] loaded\nanthropic/claude-x\nopenrouter/vendor/model-y:free\n\n  local/qwen@2b  \nnot a model\n",
    )
    assert models.listed(runner, cwd=Path("/ws")) == ModelList(
        frozenset({"anthropic/claude-x", "openrouter/vendor/model-y:free", "local/qwen@2b"}),
    )
    # Started where the caller says, bounded in time, and its stdout read from a file, as OpenCode cuts what it prints
    # to a pipe short.
    assert runner.ran == [(("opencode", "models"), Path("/ws"), models.TIMEOUT_SECONDS, True)]


#: What `opencode models --verbose` prints: each model's line, then its JSON over several lines, indented by two.
VERBOSE: Final = """[corp-plugin] loaded
anthropic/claude-x
{
  "id": "claude-x",
  "name": "Claude X",
  "options": {
    "note": "acme/not-a-model-line"
  },
  "variants": {
    "high": {
      "thinking": {
        "budgetTokens": 16000
      }
    },
    "max": {}
  }
}
local/qwen@2b
{
  "id": "qwen@2b",
  "variants": {}
}
openai/gpt-y
{
  "id": "gpt-y"
}
broken/model
{ "id": "not json
"""


def test_with_variants_each_models_json_is_read_for_them_in_its_order() -> None:
    runner = printing(VERBOSE)
    assert models.listed(runner, cwd=Path("/ws"), variants=True) == ModelList(
        frozenset({"anthropic/claude-x", "local/qwen@2b", "openai/gpt-y", "broken/model"}),
        {
            "anthropic/claude-x": ("high", "max"),
            "local/qwen@2b": (),
            "openai/gpt-y": (),
            # JSON canopy cannot read lists none, and is no model's line.
            "broken/model": (),
        },
    )
    assert runner.ran == [(("opencode", "models", "--verbose"), Path("/ws"), models.TIMEOUT_SECONDS, True)]
    assert models.listed(printing(code=1), cwd=Path("/ws"), variants=True) == ModelList(
        error="`opencode models --verbose` exited 1",
        transient=True,
    )


def test_an_opencode_with_no_provider_lists_no_model() -> None:
    assert models.listed(printing(""), cwd=Path("/ws")) == ModelList()


@pytest.mark.parametrize(
    ("runner", "error"),
    [
        (printing(code=1), "`opencode models` exited 1"),
        (printing("anthropic/claude-x\n", timed_out=True, code=-9), "`opencode models` took over 30 seconds"),
    ],
)
def test_a_list_that_cannot_be_read_says_why_in_canopy_s_words(runner: Models, error: str) -> None:
    """A command that exits non-zero or times out is one that asking again may read (DESIGN §13)."""
    assert models.listed(runner, cwd=Path("/ws")) == ModelList(error=error, transient=True)


def test_a_list_that_fails_keeps_the_end_of_what_opencode_printed_on_stderr() -> None:
    """Its last lines, its control characters dropped, so the operator sees why without reading the whole of it."""
    stderr = "".join(f"line {n}\n" for n in range(1, 31)) + "Error: \x1b[31mprovider timed out\x1b[0m\n"
    found = models.listed(printing(code=1, stderr=stderr), cwd=Path("/ws"))
    assert found.stderr == "\n".join([*(f"line {n}" for n in range(12, 31)), "Error:  [31mprovider timed out [0m"])


def test_opencode_missing_from_path_fails() -> None:
    def missing(args: Sequence[str]) -> procs.Result:
        raise procs.CommandNotFoundError(args[0])

    assert models.listed(Models(missing), cwd=Path("/ws")) == ModelList(error="opencode is not on PATH")
