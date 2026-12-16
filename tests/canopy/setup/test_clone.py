"""`canopy workspace sync` clones a missing repository beside its place, from a seed if named, then moves it in."""

from collections.abc import Callable, Sequence
from pathlib import Path
from unittest import mock

import click
import pytest

from canopy.cli import sync_view
from canopy.cli import workspace as cli_workspace
from canopy.cli.main import main
from canopy.core import config, workspace
from canopy.core.context import Context
from canopy.infra import procs
from canopy.setup import workspace as setup_workspace
from tests.canopy.conftest import Ws, map_text
from tests.conftest import git


def git_leaves_a_clone_behind(result: procs.Result | BaseException) -> procs.Runner:
    """A runner whose clone writes a `.git` into its target, as git killed part way does, then ends with `result`.

    An exception is raised in place of a result, as an interrupt reaches the clone.
    """

    def run(args: Sequence[str], **_: object) -> procs.Result:
        (Path(args[-1]) / ".git" / "objects").mkdir(parents=True)
        if isinstance(result, BaseException):
            raise result
        return result

    runner = mock.create_autospec(procs.SubprocessRunner, instance=True)
    runner.run.side_effect = run
    return runner


def staging(repo: workspace.Repo) -> Path:
    """Where git clones `repo` before the clone moves into place."""
    return repo.path.with_name(f".{repo.name}.cloning")


def docs_repo(ws: Ws) -> workspace.Repo:
    """Map a third repository, `docs`, with no clone, and return it."""
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", "https://x.test/docs.git")),
    )
    found = workspace.find(ws.root)
    [docs] = setup_workspace.missing(found)
    return docs


@pytest.mark.parametrize(
    ("result", "said"),
    [
        (procs.Result(("git",), -9, "", "", timed_out=True), "git clone timed out"),
        (
            procs.Result(("git",), 128, "", "fatal: early EOF", timed_out=False),
            "git clone exited 128: fatal: early EOF",
        ),
    ],
)
def test_a_clone_that_does_not_finish_leaves_nothing_for_the_next_sync_to_take_as_cloned(
    ws: Ws,
    result: procs.Result,
    said: str,
) -> None:
    docs = docs_repo(ws)
    checked = setup_workspace.clone(git_leaves_a_clone_behind(result), workspace.find(ws.root), docs)
    assert (checked.outcome, checked.detail) == ("failed", said)
    assert not docs.path.exists()
    assert not staging(docs).exists()
    assert [r.name for r in setup_workspace.missing(workspace.find(ws.root))] == ["docs"]


def test_a_clone_interrupted_leaves_nothing_behind(ws: Ws) -> None:
    docs = docs_repo(ws)
    runner = git_leaves_a_clone_behind(KeyboardInterrupt())
    docs.path.mkdir(parents=True)  # an empty directory where the clone goes, which sync takes as no clone
    with pytest.raises(KeyboardInterrupt):
        setup_workspace.clone(runner, workspace.find(ws.root), docs)
    assert not any(docs.path.iterdir())  # the directory that was there, as it was
    assert not staging(docs).exists()


def test_what_a_killed_clone_left_is_never_a_clone_and_the_next_clone_clears_it(ws: Ws) -> None:
    docs = docs_repo(ws)
    # A clone killed outright, as by SIGKILL, runs no cleanup: what it wrote is beside the clone, not in its place.
    (staging(docs) / ".git" / "objects").mkdir(parents=True)
    assert [r.name for r in setup_workspace.missing(workspace.find(ws.root))] == ["docs"]
    assert setup_workspace.undeclared(workspace.find(ws.root)) == []
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", str(ws.origins["api"]))),
    )
    [docs] = setup_workspace.missing(workspace.find(ws.root))
    checked = setup_workspace.clone(procs.SubprocessRunner(), workspace.find(ws.root), docs)
    assert checked.outcome == "cloned"
    assert git("log", "--format=%s", cwd=docs.path) == "initial api"
    assert not staging(docs).exists()


def test_a_clone_is_not_moved_over_what_was_written_to_its_place_meanwhile(ws: Ws) -> None:
    docs = docs_repo(ws)

    def run(args: Sequence[str], **_: object) -> procs.Result:
        (Path(args[-1]) / ".git").mkdir(parents=True)
        docs.path.mkdir(parents=True)
        (docs.path / "notes.txt").write_text("the operator's")
        return procs.Result(tuple(args), 0, "", "")

    runner = mock.create_autospec(procs.SubprocessRunner, instance=True)
    runner.run.side_effect = run
    checked = setup_workspace.clone(runner, workspace.find(ws.root), docs)
    assert checked.outcome == "failed"
    assert checked.detail.startswith(f"the clone could not be moved to {docs.path}: ")
    assert sorted(p.name for p in docs.path.iterdir()) == ["notes.txt"]
    assert not staging(docs).exists()


def test_something_in_the_way_of_a_clone_is_left_as_it_was(ws: Ws) -> None:
    docs = docs_repo(ws)
    docs.path.mkdir(parents=True)
    (docs.path / "notes.txt").write_text("the operator's")
    runner = git_leaves_a_clone_behind(AssertionError("git ran"))
    checked = setup_workspace.clone(runner, workspace.find(ws.root), docs)
    assert checked.outcome == "failed"
    assert sorted(p.name for p in docs.path.iterdir()) == ["notes.txt"]


def test_a_seeded_clone_takes_the_seeds_objects_and_does_not_depend_on_it(ws: Ws) -> None:
    runner = mock.create_autospec(procs.SubprocessRunner, instance=True)
    runner.run.side_effect = procs.SubprocessRunner().run
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", str(ws.origins["api"]))),
    )
    [docs] = setup_workspace.missing(workspace.find(ws.root))
    checked = setup_workspace.clone(runner, workspace.find(ws.root), docs, seed=ws.clone("api"))
    assert (checked.outcome, checked.detail) == ("cloned", "")
    [call] = runner.run.call_args_list
    assert call.args[0][-6:-3] == ["--reference-if-able", str(ws.clone("api")), "--dissociate"]
    assert git("log", "--format=%s", cwd=docs.path) == git("log", "--format=%s", cwd=ws.clone("api"))
    assert not (docs.path / ".git" / "objects" / "info" / "alternates").exists()


def test_a_seed_git_cannot_use_is_passed_over(ws: Ws, tmp_path: Path) -> None:
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", str(ws.origins["api"]))),
    )
    [docs] = setup_workspace.missing(workspace.find(ws.root))
    empty = tmp_path / "not-a-clone"
    empty.mkdir()
    checked = setup_workspace.clone(procs.SubprocessRunner(), workspace.find(ws.root), docs, seed=empty)
    assert checked.outcome == "cloned"
    # What git said of the seed it passed over reaches the operator.
    assert checked.detail.startswith("the seed was not used: ")
    assert "is not a local repository" in checked.detail
    assert git("log", "--format=%s", cwd=docs.path) == "initial api"


def test_a_seed_where_the_clone_is_made_is_refused_and_left_as_it_was(ws: Ws) -> None:
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", str(ws.origins["api"]))),
    )
    [docs] = setup_workspace.missing(workspace.find(ws.root))
    git("clone", "--quiet", str(ws.origins["api"]), str(staging(docs)), cwd=ws.root)
    runner = git_leaves_a_clone_behind(AssertionError("git ran"))
    checked = setup_workspace.clone(runner, workspace.find(ws.root), docs, seed=staging(docs))
    assert (checked.outcome, checked.detail) == (
        "failed",
        f"the seed {staging(docs)} is where the clone is made; name a clone of your own",
    )
    assert (staging(docs) / ".git").is_dir()


def test_sync_seeds_the_clone_it_names_and_says_so(ws: Ws, capsys: pytest.CaptureFixture[str]) -> None:
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", str(ws.origins["api"]))),
    )
    seed = ws.clone("api")
    assert main(["workspace", "sync", "--dry-run", "--seed", f"docs={seed}"]) == 0
    assert (
        f"docs: to clone: {ws.origins['api']} into {ws.clone('docs')}, seeded from {seed}\n" in capsys.readouterr().out
    )
    real = setup_workspace.clone
    with mock.patch.object(setup_workspace, "clone", autospec=True, side_effect=real) as cloned:
        assert main(["workspace", "sync", "--seed", f"docs={seed}", "--seed", f"api={seed}"]) == 0
    [call] = cloned.call_args_list
    assert (call.args[2].name, call.kwargs["seed"]) == ("docs", seed)
    out = capsys.readouterr().out
    assert f"docs: cloning {ws.origins['api']} into {ws.clone('docs')}, seeded from {seed}\ndocs: cloned\n" in out
    assert "api: --seed not used: it is cloned already\n" in out


def test_sync_keeps_a_seed_the_map_does_not_list(ws: Ws, capsys: pytest.CaptureFixture[str]) -> None:
    old = ws.root / "repos" / "old-docs"
    git("clone", "--quiet", str(ws.origins["api"]), str(old), cwd=ws.root)
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", str(ws.origins["api"]))),
    )
    assert main(["workspace", "sync", "--seed", f"docs={old}"]) == 0
    assert "old-docs: kept: it is a seed this sync was given; remove it when you are done with it\n" in (
        capsys.readouterr().out
    )
    assert (old / ".git").is_dir()


@pytest.mark.parametrize(
    ("seed", "said"),
    [
        ("docs", "--seed 'docs' is not NAME=PATH"),
        ("=/tmp", "--seed '=/tmp' is not NAME=PATH"),
        ("nowhere={here}", "--seed names nowhere, which the map does not list"),
        ("api={missing}", "--seed api: {missing} is not a directory"),
        ("api=~no-such-user-of-canopy/clone", "--seed api: "),
    ],
)
def test_sync_refuses_a_seed_it_cannot_use_before_it_changes_anything(
    ws: Ws,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    seed: str,
    said: str,
) -> None:
    missing = tmp_path / "missing"
    fill = {"here": str(ws.clone("api")), "missing": str(missing)}
    assert main(["workspace", "sync", "--seed", seed.format(**fill)]) == 1
    assert f"sync: {said.format(**fill)}" in capsys.readouterr().err


def test_sync_reads_the_map_again_once_it_holds_the_lock(ws: Ws, capsys: pytest.CaptureFixture[str]) -> None:
    real = cli_workspace.open_context

    def opened_then_added(click_ctx: click.Context) -> Context:
        # A `workspace add` that writes the map after sync opened its context, before sync took the lock.
        ctx = real(click_ctx)
        (ws.root / config.WORKSPACE_FILE_NAME).write_text(
            map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", str(ws.origins["api"]))),
        )
        return ctx

    with mock.patch.object(cli_workspace, "open_context", autospec=True, side_effect=opened_then_added):
        assert main(["workspace", "sync", "--seed", f"docs={ws.clone('api')}"]) == 0
    assert "docs: cloned" in capsys.readouterr().out


def test_a_clones_progress_reaches_the_operator_plain_and_stays_out_of_what_git_said(ws: Ws) -> None:
    docs = docs_repo(ws)
    printed = (
        "remote: Counting objects:  50% (1/2)\x1b]0;owned\x07   \n",
        "Receiving objects: 100% (2/2), done.\n",
        "remote: Repository not found.        \n",
        "fatal: early EOF\n",
    )

    def run(args: Sequence[str], *, on_err_line: Callable[[str], None] | None = None, **_: object) -> procs.Result:
        assert on_err_line is not None
        for line in printed:
            on_err_line(line)
        return procs.Result(tuple(args), 128, "", "".join(printed))

    runner = mock.create_autospec(procs.SubprocessRunner, instance=True)
    runner.run.side_effect = run
    seen: list[str] = []
    checked = setup_workspace.clone(runner, workspace.find(ws.root), docs, on_progress=seen.append)
    [call] = runner.run.call_args_list
    assert "--progress" in call.args[0]
    # What makes the remote's escape sequence one is gone, as are the spaces it padded its line with.
    assert seen == ["remote: Counting objects: 50% (1/2) ]0;owned", "Receiving objects: 100% (2/2), done."]
    assert (checked.outcome, checked.detail) == (
        "failed",
        "git clone exited 128: remote: Repository not found.\nfatal: early EOF",
    )


def test_a_clone_from_a_remote_reports_git_s_progress_but_not_as_what_git_said_of_the_seed(
    ws: Ws,
    tmp_path: Path,
) -> None:
    # A file:// URL, unlike a path, is fetched as a remote is, so git has progress to report.
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", ws.origins["api"].as_uri())),
    )
    [docs] = setup_workspace.missing(workspace.find(ws.root))
    empty = tmp_path / "not-a-clone"
    empty.mkdir()
    seen: list[str] = []
    checked = setup_workspace.clone(
        procs.SubprocessRunner(),
        workspace.find(ws.root),
        docs,
        seed=empty,
        on_progress=seen.append,
    )
    assert checked.outcome == "cloned"
    assert "remote: Counting objects: 100% (2/2), done." in seen
    assert checked.detail.startswith("the seed was not used: ")
    assert "objects" not in checked.detail
    assert git("log", "--format=%s", cwd=docs.path) == "initial api"


@pytest.mark.parametrize(("seconds", "shown"), [(0, 1), (60, 0)], ids=["long", "quick"])
def test_sync_echoes_the_progress_of_a_clone_that_runs_long_and_none_of_one_that_does_not(
    ws: Ws,
    capsys: pytest.CaptureFixture[str],
    seconds: int,
    shown: int,
) -> None:
    (ws.root / config.WORKSPACE_FILE_NAME).write_text(
        map_text(*((n, str(o)) for n, o in ws.origins.items()), ("docs", ws.origins["api"].as_uri())),
    )
    with mock.patch.object(sync_view, "PROGRESS_SECONDS", seconds):
        assert main(["workspace", "sync"]) == 0
    out = capsys.readouterr().out
    assert out.count("docs: remote: Counting objects: 100% (2/2), done.\n") == shown
    assert "docs: cloned\n" in out
