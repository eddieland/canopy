"""The commands `canopy config commands` prints: each agent's, rendered from the operator's templates as a run would."""

import json
import os
import shlex
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.cli import agent_commands
from canopy.cli.main import main
from canopy.core import config, conversation, definitions, sandboxing
from tests.conftest import CanopyEnv

PLAN_CMD: Final = (
    "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-planner --format json "
    "--log-level 'some level' --title={title} {prompt}"
)


def test_each_agents_command_is_rendered_with_its_keys_and_their_files(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    canopy_env.configure(
        canopy_env.private_file,
        {
            "runtime": {
                "plan_cmd": PLAN_CMD,
                "worker_cmd_prefix": "wrap --net off",
                "worker_cmd_suffix": "--log-level DEBUG",
                "setup_cmd": "make setup",
            },
            "chores": {"build-health": {"prompt": "~/b.md", "every_minutes": 60, "cmd": "mytool --ask {prompt}"}},
        },
    )
    assert main(["config", "commands", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    found = {c["role"]: c for c in data["commands"]}
    assert list(found) == [
        "overseer",
        "worker",
        "private worker",
        "planner",
        "reviewer",
        "chore",
        "chore build-health",
        "setup",
    ]
    planner = found["planner"]
    assert planner["keys"] == [
        {"key": "runtime.worker_cmd_prefix", "set_in": "private"},
        {"key": "runtime.plan_cmd", "set_in": "private"},
        {"key": "runtime.worker_cmd_suffix", "set_in": "private"},
    ]
    # A quoted word stays one word, and the title, the definitions, and the prompt land where the template put them.
    assert planner["argv"] == [
        "wrap",
        "--net",
        "off",
        "env",
        f"OPENCODE_CONFIG_DIR={data['definitions_dir']}",
        "opencode",
        "run",
        "--agent",
        "canopy-planner",
        "--format",
        "json",
        "--log-level",
        "some level",
        "--title=PROJ-1 plan: Example ticket",
        "<prompt>",
        "--log-level",
        "DEBUG",
    ]
    # The definitions are the workspace's own snapshot, the one a run would start with.
    definitions_dir = Path(data["definitions_dir"])
    assert definitions_dir.parent == canopy_env.root / config.WORKSPACE_STATE_DIR / definitions.RUNTIME_DIR
    assert definitions_dir.is_dir()
    for role in ("worker", "private worker"):
        argv = found[role]["argv"]
        assert (argv[:3], argv[-3:]) == (["wrap", "--net", "off"], ["<prompt>", "--log-level", "DEBUG"]), role
    overseer = found["overseer"]
    assert overseer["keys"] == [{"key": "runtime.overseer_cmd", "set_in": "user"}]
    assert f"OPENCODE_CONFIG_DIR={data['definitions_dir']}" in overseer["argv"]
    assert found["reviewer"]["keys"] == [{"key": "runtime.review_cmd", "set_in": None}]
    # Only a worker run's commands are wrapped.
    assert found["reviewer"]["argv"][0] == "env"
    assert found["chore build-health"]["argv"] == ["mytool", "--ask", "<prompt>"]
    assert found["setup"]["argv"] == ["make", "setup"]


def test_the_commands_a_sandboxed_repositorys_runs_start_follow_wrapped(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    canopy_env.configure(canopy_env.private_file, {"runtime": {"sandbox_repos": ["api", "web"], "setup_cmd": "make"}})
    assert main(["config", "commands", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    found = {c["role"]: c for c in data["commands"]}
    wrapper = str(sandboxing.WRAPPER)
    read = ["--read", data["definitions_dir"], "--"]

    # Neither the overseer nor a chore is wrapped.
    assert [role.removesuffix(" in api, web") for role in found if role.endswith(" in api, web")] == [
        "worker",
        "private worker",
        "planner",
        "reviewer",
        "setup",
    ]
    for role, as_role in (("worker", "worker"), ("planner", "worker"), ("reviewer", "review")):
        sandboxed = found[f"{role} in api, web"]
        assert sandboxed["argv"] == [wrapper, as_role, *read, *found[role]["argv"]], role
        assert sandboxed["keys"] == [{"key": "runtime.sandbox_repos", "set_in": "private"}, *found[role]["keys"]]
    # Setup runs no agent, so the wrapper is given no definitions to read.
    assert found["setup in api, web"]["argv"] == [wrapper, "setup", "--", "make"]


def test_under_runtime_sandbox_every_command_shows_wrapped_in_its_role(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    canopy_env.configure(canopy_env.private_file, {"runtime": {"sandbox": True, "setup_cmd": "make"}})
    assert main(["config", "commands", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    found = {c["role"]: c for c in data["commands"]}
    wrapper = str(sandboxing.WRAPPER)
    read = ["--read", data["definitions_dir"], "--"]

    # Each command once, as canopy starts it: no copy left outside the sandbox to read past.
    assert list(found) == ["overseer", "worker", "private worker", "planner", "reviewer", "chore", "setup"]
    roles = {"overseer": "overseer", "private worker": "worker", "reviewer": "review", "chore": "chore"}
    for role, as_role in roles.items():
        assert found[role]["argv"][:5] == [wrapper, as_role, *read], role
        assert found[role]["keys"][0] == {"key": "runtime.sandbox", "set_in": "private"}
    assert found["setup"]["argv"] == [wrapper, "setup", "--", "make"]


def test_the_text_quotes_each_command_for_a_shell(canopy_env: CanopyEnv, capsys: pytest.CaptureFixture[str]) -> None:
    canopy_env.configure(canopy_env.private_file, {"runtime": {"plan_cmd": PLAN_CMD}})
    assert main(["config", "commands"]) == 0
    out = capsys.readouterr().out
    [definitions_dir] = {w.partition("=")[2] for w in shlex.split(out) if w.startswith("OPENCODE_CONFIG_DIR=")}
    assert Path(definitions_dir).parent == canopy_env.root / config.WORKSPACE_STATE_DIR / definitions.RUNTIME_DIR
    assert "\nplanner: runtime.plan_cmd (private file)\n" in out
    assert "\noverseer: runtime.overseer_cmd (user file)\n" in out
    assert "\nreviewer: runtime.review_cmd (default)\n" in out
    line = shlex.join(
        [
            "env",
            f"OPENCODE_CONFIG_DIR={definitions_dir}",
            *shlex.split("opencode run --agent canopy-planner --format json --log-level"),
            "some level",
            "--title=PROJ-1 plan: Example ticket",
            "<prompt>",
        ],
    )
    assert f"\n  {line}\n" in out
    # The default templates place no prompt: canopy writes it on stdin.
    assert f"'--title=review {agent_commands.EXAMPLE_PR}' < <prompt>\n" in out
    assert "setup:" not in out


def test_it_is_refused_inside_a_tick(canopy_env: CanopyEnv, capsys: pytest.CaptureFixture[str]) -> None:
    canopy_env.configure(canopy_env.private_file, {"runtime": {"setup_cmd": "make setup TOKEN=s3cret"}})
    with mock.patch.dict(os.environ, {conversation.TICK_ID_ENV: "1"}):
        assert main(["config", "commands"]) == 1
    captured = capsys.readouterr()
    assert "config commands refused (inside_run)" in captured.err
    assert "s3cret" not in captured.out + captured.err


@pytest.mark.usefixtures("canopy_env")
def test_a_snapshot_it_cannot_write_is_an_error_not_a_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    with mock.patch.object(definitions, "ensure", autospec=True, side_effect=PermissionError("read-only state")):
        assert main(["config", "commands"]) == 1
    assert "config commands: read-only state" in capsys.readouterr().err
