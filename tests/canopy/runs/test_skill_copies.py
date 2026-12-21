"""A run's own copies of the skills it is offered from outside where it starts (DESIGN §13).

Each skill the runtime says the run is offered from a directory outside the ones it reaches is copied whole into the
run's directory of copies, which canopy's plugin points the runtime at; one inside them, or past the limits, is not.
"""

import logging
from pathlib import Path
from unittest import mock

import pytest

from canopy.core.vocab import RunStatus
from canopy.infra import logs
from canopy.runs import skill_copies
from canopy.runtime import offerings
from canopy.runtime.agents import AgentOffer
from tests.canopy.helpers import BRANCH, agent_runs, commands_run, commit_and_push, worker_does
from tests.canopy.scenario_helpers import Scenario
from tests.conftest import GitPool


def skill(home: Path, name: str, *files: str) -> Path:
    """Write skill `name` in `home` with a `SKILL.md` and each of `files`, a script among them.

    Returns:
        Its directory.
    """
    directory = home / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(f"---\nname: {name}\n---\nRun scripts/go.sh.\n")
    for file in files:
        (directory / file).parent.mkdir(parents=True, exist_ok=True)
        (directory / file).write_text("echo go\n")
    return directory


def place(copies: Path, within: Path, **dirs: Path) -> list[str]:
    """Copy the skills `dirs` names into `copies` for a run that reaches `within`.

    Returns:
        The names copied.
    """
    offer = AgentOffer("canopy-worker", skills=tuple(dirs), skill_dirs={k: str(v) for k, v in dirs.items()})
    return skill_copies.place(copies, offer, within=[within], log=logs.for_tick(None))


def test_a_skill_from_outside_is_copied_whole_and_one_inside_is_left(tmp_path: Path) -> None:
    home, slot = tmp_path / "home", tmp_path / "slot"
    pr = skill(home, "open-pr", "scripts/go.sh")
    (pr / "scripts" / "go.sh").chmod(0o755)
    inside = skill(slot / ".agents" / "skills", "lint")
    copies = slot / skill_copies.RUN_DIR

    assert place(copies, slot, **{"open-pr": pr, "lint": inside}) == ["open-pr"]
    assert (copies / "open-pr" / "SKILL.md").read_text() == (pr / "SKILL.md").read_text()
    # A script is copied as it is, runnable.
    assert (copies / "open-pr" / "scripts" / "go.sh").stat().st_mode & 0o100
    assert not (copies / "lint").exists()
    assert copies.stat().st_mode & 0o777 == 0o700
    # The original is never touched by the run's copy.
    (copies / "open-pr" / "SKILL.md").write_text("changed")
    assert "Run scripts/go.sh." in (pr / "SKILL.md").read_text()


def test_a_copy_of_a_read_only_skill_is_the_run_s_to_write_and_the_next_run_s_to_remove(tmp_path: Path) -> None:
    """A copy of canopy's own skills, from its read-only snapshot, kept its mode, and the next run crashed (#2770)."""
    snapshot, slot = tmp_path / "snapshot" / "skills", tmp_path / "slot"
    slot.mkdir()
    jira = skill(snapshot, "tracker-jira", "scripts/go.sh")
    (jira / "scripts" / "go.sh").chmod(0o555)
    for read_only in [jira / "SKILL.md", jira / "scripts", jira]:
        read_only.chmod(0o444 if read_only.is_file() else 0o555)
    copies = slot / skill_copies.RUN_DIR

    try:
        assert place(copies, slot, **{"tracker-jira": jira}) == ["tracker-jira"]
        copy = copies / "tracker-jira"
        assert (copy / "SKILL.md").stat().st_mode & 0o200
        assert (copy / "scripts").stat().st_mode & 0o700 == 0o700
        # A script stays runnable, and the run may change its copy.
        assert (copy / "scripts" / "go.sh").stat().st_mode & 0o100
        (copy / "SKILL.md").write_text("changed")
        skill_copies.clear(copies)
        assert not copies.exists()
    finally:
        for made in [jira, jira / "scripts"]:
            made.chmod(0o755)


def test_clearing_recovers_a_slot_a_read_only_copy_left_stuck(tmp_path: Path) -> None:
    """A slot an earlier build left with a read-only copy is cleared by the next run, not crashed on (#2770)."""
    stuck = tmp_path / "slot" / skill_copies.RUN_DIR / "tracker-jira"
    (stuck / "scripts").mkdir(parents=True)
    (stuck / "SKILL.md").write_text("x")
    (stuck / "SKILL.md").chmod(0o444)
    (stuck / "scripts").chmod(0o555)
    stuck.chmod(0o555)
    skill_copies.clear(stuck.parent)
    assert not stuck.parent.exists()


def test_a_link_inside_a_skill_stays_a_link_and_a_linked_skill_is_copied(tmp_path: Path) -> None:
    home, slot = tmp_path / "home", tmp_path / "slot"
    slot.mkdir()
    real = skill(tmp_path / "store", "open-pr")
    (real / "secrets").symlink_to(tmp_path / "elsewhere")
    home.mkdir()
    (home / "open-pr").symlink_to(real)
    copies = slot / skill_copies.RUN_DIR

    assert place(copies, slot, **{"open-pr": home / "open-pr"}) == ["open-pr"]
    assert not (copies / "open-pr").is_symlink()
    assert (copies / "open-pr" / "secrets").is_symlink()


@pytest.mark.parametrize("name", ["Open-PR", "../up", "a" * 65])
def test_a_skill_whose_name_is_no_path_component_canopy_writes_is_not_copied(tmp_path: Path, name: str) -> None:
    source = skill(tmp_path / "home", "x")
    copies = tmp_path / "slot" / skill_copies.RUN_DIR
    assert place(copies, tmp_path / "slot", **{name: source}) == []
    assert not copies.exists()


def test_a_skill_gone_since_the_runtime_read_it_is_not_copied(tmp_path: Path) -> None:
    copies = tmp_path / "slot" / skill_copies.RUN_DIR
    assert place(copies, tmp_path / "slot", gone=tmp_path / "home" / "gone") == []


def test_a_skill_past_the_limits_is_logged_and_not_copied(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    big = skill(tmp_path / "home", "big", "a.txt", "b.txt")
    copies = tmp_path / "slot" / skill_copies.RUN_DIR
    copies.parent.mkdir()
    with mock.patch.object(skill_copies, "MAX_FILES", 2), caplog.at_level(logging.WARNING):
        assert place(copies, tmp_path / "slot", big=big) == []
    assert [(r.getMessage(), getattr(r, "reason", None)) for r in caplog.records] == [
        ("skill not copied for the run", "more than 2 files"),
    ]
    with mock.patch.object(skill_copies, "MAX_BYTES", 10):
        assert place(copies, tmp_path / "slot", big=big) == []
    assert place(copies, tmp_path / "slot", big=big) == ["big"]


def test_clearing_removes_an_earlier_run_s_copies_and_never_follows_a_link(tmp_path: Path) -> None:
    kept = skill(tmp_path / "home", "open-pr")
    copies = tmp_path / "slot" / skill_copies.RUN_DIR
    copies.parent.mkdir()
    copies.symlink_to(kept.parent)
    skill_copies.clear(copies)
    assert not copies.exists()
    assert (kept / "SKILL.md").exists()
    place(copies, tmp_path / "slot", **{"open-pr": kept})
    skill_copies.clear(copies)
    assert not copies.exists()


def test_a_worker_finds_its_copies_where_it_starts_ignored_by_git_and_made_afresh(
    scenario: Scenario,
    git_pool: GitPool,
    tmp_path: Path,
) -> None:
    pr = skill(tmp_path / "home", "open-pr", "scripts/go.sh")
    offer = AgentOffer("canopy-worker", skills=("open-pr",), skill_dirs={"open-pr": str(pr)})
    looks = [
        ["cat", f"{skill_copies.RUN_DIR}/open-pr/scripts/go.sh"],
        ["git", "status", "--porcelain"],
        ["sh", "-c", f"echo changed > {skill_copies.RUN_DIR}/open-pr/SKILL.md"],
    ]
    with mock.patch.object(offerings.Probe, "result", autospec=True, return_value=offer):
        run = scenario.run(worker=worker_does(*looks, *commit_and_push(BRANCH)))
    assert run.status == RunStatus.DONE, Path(run.row.log_path).read_text()
    *_, (cat, status, _, *_) = commands_run(scenario.agent_log)
    assert cat["stdout"] == "echo go\n"
    assert status["stdout"] == ""
    worker = agent_runs(scenario.agent_log)[-1]
    slot = Path(str(worker["cwd"]))
    # canopy's plugin is told where the copies are; the operator's skill is as it was.
    assert worker["env"][skill_copies.ENV] == str(slot / skill_copies.RUN_DIR)
    assert "Run scripts/go.sh." in (pr / "SKILL.md").read_text()

    # The next run in the slot gets a fresh copy, never the one an earlier run changed.
    with mock.patch.object(offerings.Probe, "result", autospec=True, return_value=offer):
        scenario.run(worker=worker_does(["cat", f"{skill_copies.RUN_DIR}/open-pr/SKILL.md"]))
    *_, (again, *_) = commands_run(scenario.agent_log)
    assert "Run scripts/go.sh." in again["stdout"]


def test_a_worker_offered_no_skill_from_outside_gets_no_copies(scenario: Scenario, git_pool: GitPool) -> None:
    run = scenario.run(worker=worker_does(["test", "-e", skill_copies.RUN_DIR], *commit_and_push(BRANCH)))
    assert run.status == RunStatus.DONE, Path(run.row.log_path).read_text()
    *_, (exists, *_) = commands_run(scenario.agent_log)
    assert exists["returncode"] == 1
