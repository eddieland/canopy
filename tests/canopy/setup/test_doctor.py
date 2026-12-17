"""`canopy doctor`: a line for each check a first tick depends on, played against the fakes on PATH."""

import json
import os
import shutil
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.cli import doctor as cli_doctor
from canopy.cli.main import main
from canopy.core import config, conversation
from canopy.runtime.implementation import Version
from canopy.setup import doctor
from tests.conftest import FAKES_DIR, SCRIPTS_DIR, CanopyEnv, git

#: The tracker's MCP server the tests' Jira tracker names by default.
TRACKER_SERVER: Final = "atlassian"
#: The runtime config the fake `opencode` serves: the tracker's server, out of code mode.
SERVERS: Final = {TRACKER_SERVER: {"type": "remote", "url": "https://mcp.example.test/", "codemode": False}}
#: Every check, as `canopy doctor` names them in the test workspace, in order.
CHECKS: Final = ("config", "git", "pools", "runtime", "agents", "repo repo", "sinks", "sources", "sandbox")
#: The README, whose step 1 names the pinned treehouse.
README: Final = Path(__file__).parents[3] / "README.md"


@pytest.fixture
def opencode(canopy_env: CanopyEnv, opencode_state: Path) -> Path:
    """The fakes on PATH, with the fake `opencode` serving the tracker's server out of code mode. Yields its state."""
    del canopy_env  # only for its order: the workspace first
    opencode_state.write_text(json.dumps({"config": {"mcp": SERVERS}}))
    return opencode_state


@pytest.mark.usefixtures("opencode", "treehouse_state", "agent_log")
def test_the_test_workspace_has_what_a_first_tick_needs(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["doctor"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines] == [
        "warn" if check == "runtime" and canopy_env.runtime == Version.ONE else "ok" for check in CHECKS
    ]
    assert [line[6:20].strip() for line in lines] == list(CHECKS)
    assert main(["doctor", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)["checks"]
    assert [e["check"] for e in entries] == list(CHECKS)
    assert all(set(e) == {"check", "status", "found", "fix"} for e in entries)


@pytest.mark.usefixtures("opencode", "treehouse_state", "agent_log")
def test_without_treehouse_the_pools_fail_with_the_pinned_install(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    # Every fake but treehouse, and no directory of PATH that holds one.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for fake in FAKES_DIR.iterdir():
        if fake.name != "treehouse" and fake.is_file() and os.access(fake, os.X_OK):
            (bin_dir / fake.name).symlink_to(fake)
    rest = [d for d in os.environ["PATH"].split(os.pathsep) if d and not (Path(d) / "treehouse").exists()]
    with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([str(bin_dir), str(SCRIPTS_DIR), *rest])}):
        assert main(["doctor"]) == 1
        capsys.readouterr()
        found = checks(capsys)
    assert found["pools"]["status"] == "fail"
    assert found["pools"]["fix"] == doctor.TREEHOUSE_INSTALL
    assert list(found) == list(CHECKS)
    assert found["agents"]["status"] == "ok"


@pytest.mark.usefixtures("treehouse_state", "agent_log")
def test_a_runtime_older_than_canopy_runs_fails_naming_both_releases(
    canopy_env: CanopyEnv,
    opencode: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"version": 2}})
    opencode.write_text(json.dumps({"config": {"mcp": SERVERS}, "release": "2.1.3"}))
    assert main(["doctor"]) == 1
    capsys.readouterr()
    runtime = checks(capsys)["runtime"]
    assert runtime["status"] == "fail"
    assert "2.1.3" in str(runtime["found"])
    assert "2.1.4" in str(runtime["found"])


@pytest.mark.usefixtures("opencode", "treehouse_state", "agent_log")
def test_env_unsetting_a_variable_names_no_program(canopy_env: CanopyEnv, capsys: pytest.CaptureFixture[str]) -> None:
    """`env -u NAME` takes NAME as its own word, and the program comes after it."""
    default = config.Runtime().review_cmd
    unset = default.replace("env ", "env -u VIRTUAL_ENV -C . ", 1)
    canopy_env.configure(canopy_env.user_file, {"runtime": {"version": 2, "review_cmd": unset}})
    assert main(["doctor"]) == 0
    capsys.readouterr()
    assert checks(capsys)["runtime"]["status"] == "ok"


@pytest.mark.usefixtures("treehouse_state", "agent_log")
def test_a_program_missing_from_many_templates_and_an_old_release_show_in_one_run(
    canopy_env: CanopyEnv,
    opencode: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Each key that starts a missing program is counted, and the release is still read and judged."""
    default = config.Runtime()
    missing = {
        key: getattr(default, key).replace(" opencode run", " opencode-gone run")
        for key in ("overseer_cmd", "review_cmd", "chore_cmd")
    }
    canopy_env.configure(canopy_env.user_file, {"runtime": {"version": 2, **missing}})
    opencode.write_text(json.dumps({"config": {"mcp": SERVERS}, "release": "2.1.3"}))
    assert main(["doctor"]) == 1
    capsys.readouterr()
    runtime = checks(capsys)["runtime"]
    assert runtime["status"] == "fail"
    assert "`opencode-gone`, which runtime.overseer_cmd and 2 more start, is not on PATH" in str(runtime["found"])
    assert "older than 2.1.4" in str(runtime["found"])
    assert "install it, or correct the template that names it" in str(runtime["fix"])
    assert "2.1.4 or later" in str(runtime["fix"])


def test_a_long_check_name_widens_every_line_and_keeps_a_space_after_it() -> None:
    """A repository's check, `repo` and its name, may be longer than the width the short checks take."""
    found = [doctor.Finding("config", "ok", "loaded"), doctor.Finding("repo a-long-repository-name", "ok", "cloned")]
    lines = cli_doctor.render(found)
    starts = {line.index(text) for line, text in zip(lines, ("loaded", "cloned"), strict=True)}
    assert len(starts) == 1
    assert "repo a-long-repository-name cloned" in lines[1]


@pytest.mark.usefixtures("treehouse_state", "agent_log")
def test_a_tracker_server_left_in_code_mode_is_a_warning(
    canopy_env: CanopyEnv,
    opencode: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"version": 2}})
    opencode.write_text(json.dumps({"config": {"mcp": {TRACKER_SERVER: {"type": "remote", "url": "https://x.test/"}}}}))
    assert main(["doctor"]) == 0
    capsys.readouterr()
    agents = checks(capsys)["agents"]
    assert agents["status"] == "warn"
    assert TRACKER_SERVER in str(agents["found"])
    assert '"codemode": false' in str(agents["fix"])


@pytest.mark.usefixtures("opencode", "treehouse_state", "agent_log")
def test_a_repository_with_no_clone_fails_and_one_pushing_over_ssh_warns(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    shutil.rmtree(canopy_env.repo / ".git")
    git("init", "--quiet", cwd=canopy_env.repo)
    git("remote", "add", "origin", "git@example.test:acme/repo.git", cwd=canopy_env.repo)
    canopy_env.append_shared('\n[repos.web]\nurl = "https://example.test/acme/web.git"\n')
    assert main(["doctor"]) == 1
    capsys.readouterr()
    found = checks(capsys)
    assert found["repo repo"]["status"] == "warn"
    assert "git@example.test:acme/repo.git" in str(found["repo repo"]["found"])
    assert found["repo web"]["status"] == "fail"
    assert found["repo web"]["fix"] == "`canopy workspace sync`"


@pytest.mark.usefixtures("opencode", "treehouse_state", "agent_log")
def test_a_config_that_does_not_load_is_the_config_checks_failure(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    canopy_env.append_user("no_such_key = 1\n")
    assert main(["doctor"]) == 1
    printed = capsys.readouterr()
    assert printed.err == ""
    found = checks(capsys)
    assert found["config"]["status"] == "fail"
    assert "no_such_key" in str(found["config"]["found"])
    assert found["git"]["status"] == "ok"
    assert {found[c]["status"] for c in found if c not in ("config", "git")} == {"skip"}


@pytest.mark.usefixtures("canopy_env")
def test_it_is_refused_inside_a_tick_as_config_commands_is(capsys: pytest.CaptureFixture[str]) -> None:
    with mock.patch.dict(os.environ, {conversation.TICK_ID_ENV: "1"}):
        assert main(["doctor"]) == 1
        doctor_err = capsys.readouterr().err
        assert main(["config", "commands"]) == 1
        commands_err = capsys.readouterr().err
    assert doctor_err.startswith("Error: doctor refused (inside_run): ")
    assert doctor_err.removeprefix("Error: doctor") == commands_err.removeprefix("Error: config commands")


@pytest.mark.usefixtures("opencode", "treehouse_state")
def test_it_writes_nothing_and_starts_no_agent(canopy_env: CanopyEnv, agent_log: Path) -> None:
    canopy_env.journal()
    before = files(canopy_env.root, canopy_env.home)
    assert main(["doctor"]) == 0
    assert files(canopy_env.root, canopy_env.home) == before
    assert not agent_log.exists()


def test_readme_installs_the_treehouse_doctor_names() -> None:
    assert doctor.TREEHOUSE_INSTALL in README.read_text()


def files(*roots: Path) -> dict[Path, bytes]:
    """Every file under `roots`, with its bytes."""
    return {p: p.read_bytes() for root in roots for p in sorted(root.rglob("*")) if p.is_file()}


def checks(capsys: pytest.CaptureFixture[str]) -> dict[str, dict[str, str | None]]:
    """Run `canopy doctor --json`, and read each check's entry by its name.

    Returns:
        Each entry, by its check.
    """
    main(["doctor", "--json"])
    return {entry["check"]: entry for entry in json.loads(capsys.readouterr().out)["checks"]}
