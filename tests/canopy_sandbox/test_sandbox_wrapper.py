"""`canopy-sandbox`, the prefix a sandboxed run's command starts with (DESIGN §24).

The fake `srt` on PATH records the policy and environment the wrapper hands it, then runs the command unsandboxed.
These tests check what the wrapper asks of the sandbox, not that the sandbox holds: that is the canary's job (§6).
"""

import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from unittest import mock

import canopy_sandbox
import pytest

from canopy.cli.main import main
from canopy.core import checklists, commit_hooks, config, context, db, review_runs
from canopy.infra import lock, logs, procs
from canopy.infra.procs import SubprocessRunner
from canopy.loop import mcp
from canopy.runs import task_starts, tasks
from tests.canopy.helpers import (
    DEAD_PID,
    InlineRunner,
    answered_lines,
    chore_reports,
    chore_toml,
    chore_waits,
    decides,
    decisions,
    in_tick,
    inline_context,
    mcp_lines,
    operator,
    overseer_calls,
    overseer_does,
    pool,
    present,
    private_worker_does,
    slot_of,
    tick_starts,
    tracker_holds,
    worker_does,
)
from tests.canopy.review_helpers import CLEAN, PR, reviewer_reports, run_inline
from tests.canopy.scenario_helpers import dispatches
from tests.conftest import HERMETIC_GIT, CanopyEnv, GitPool, executable, git, user_toml

#: The command the install puts beside python, which is how canopy runs it: never `python -m`, which would put the
#: slot's own directory first on the import path.
WRAPPER: Final = Path(sys.executable).parent / "canopy-sandbox"
ROLES: Final = ("worker", "setup", "chore", "review", "overseer")
#: The private address ranges every shipped template denies an allowed name resolving to: RFC 1918, shared (CGNAT,
#: as Tailscale uses), and IPv6 unique-local.
PRIVATE_RANGES: Final = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")
FAKES: Final = Path(__file__).resolve().parents[1] / "fakes"
SRT_PACKAGE: Final = "@anthropic-ai/sandbox-runtime"
#: Quotes, a line break, and what a shell would expand: the command must receive it as it was given (§5 item 3).
PROMPT: Final = 'it\'s "quoted"\n$(touch pwned) `id` $HOME \\ ; | & *'
PRINT_ARG: Final = ["sh", "-c", 'printf %s "$1"', "sh"]
#: The operator's OpenCode logins, as OpenCode 1.19.3 writes them: a provider's OAuth login, whose `expires` is in
#: milliseconds, and a remote MCP server's, whose `expiresAt` is in seconds.
OAUTH: Final = {
    "type": "oauth",
    "refresh": "refresh-1",
    "access": "access-1",
    "expires": 1_000,
    "accountId": "mine",
    "enterpriseUrl": "https://ghe.example.com",
}
API: Final = {"type": "api", "key": "key-mine"}
MCP: Final = {
    "tokens": {"accessToken": "mcp-1", "refreshToken": "mcp-refresh-1", "expiresAt": 100.5, "scope": "read"},
    "clientInfo": {"clientId": "mine"},
    "serverUrl": "https://mcp.example.com/mcp",
}


@dataclass(frozen=True)
class Sandbox:
    """What a test of the wrapper reads and writes.

    The fake srt's log, the templates the wrapper reads, the temp directory it makes its run directories in, and the
    operator's XDG_CACHE_HOME and XDG_DATA_HOME.
    """

    log: Path
    templates: Path
    tmp: Path
    cache_home: Path
    data_home: Path

    def only_call(self) -> dict[str, Any]:
        """What srt was given, for the one run of it there was."""
        [call] = [json.loads(line) for line in self.log.read_text().splitlines()]
        return call

    def runs_root(self) -> Path:
        return self.tmp / f"canopy-sandbox-{os.getuid()}"

    def caches(self) -> Path:
        """The directory that holds each role's cache directory."""
        return self.cache_home / "canopy" / "sandbox"

    def datas(self) -> Path:
        """The directory that holds each role's data directory."""
        return self.data_home / "canopy" / "sandbox"

    def operators(self) -> Path:
        """The operator's own OpenCode data directory."""
        return self.data_home / "opencode"


@pytest.fixture
def sandbox(canopy_env: CanopyEnv, fakes_on_path: Path, tmp_path: Path) -> Iterator[Sandbox]:
    """The shipped templates where the wrapper reads them, the fake srt on PATH, and a temp directory of the test's.

    XDG_CACHE_HOME is in the test's HOME, as XDG_DATA_HOME is already. The temp directory is under /tmp, not
    tmp_path, whose path is too long for the sockets srt would make in it, which the wrapper refuses.
    """
    templates = canopy_env.home / ".config" / "canopy" / "sandbox"
    templates.mkdir(parents=True)
    for role in ROLES:
        shutil.copy(canopy_sandbox.TEMPLATES / f"{role}.json", templates)
    log = tmp_path / "srt.jsonl"
    cache_home = canopy_env.home / ".cache"
    variables = {"FAKE_SRT_LOG": str(log), "XDG_CACHE_HOME": str(cache_home), **HERMETIC_GIT}
    with (
        tempfile.TemporaryDirectory(prefix="sandbox.", dir="/tmp") as tmp,
        mock.patch.dict(os.environ, {**variables, "TMPDIR": tmp}),
    ):
        # The operator's own, which the wrapper keeps: CI's runners set one.
        for name in ("UV_PYTHON_INSTALL_DIR", "UV_TOOL_DIR"):
            os.environ.pop(name, None)
        yield Sandbox(log, templates, Path(tmp), cache_home, Path(os.environ["XDG_DATA_HOME"]))


def wrap(*args: str, cwd: Path, env: Mapping[str, str] | None = None) -> procs.Result:
    return SubprocessRunner().run([str(WRAPPER), *args], cwd=cwd, env=env, timeout=60)


def logins(sandbox: Sandbox, auth: Mapping[str, object], mcp: Mapping[str, object] | None = None) -> None:
    """Give the operator these OpenCode logins, in their own data directory, as OpenCode keeps them."""
    sandbox.operators().mkdir(parents=True, exist_ok=True)
    for name, content in (("auth.json", auth), ("mcp-auth.json", mcp)):
        if content is not None:
            (sandbox.operators() / name).write_text(json.dumps(content, indent=2))
            (sandbox.operators() / name).chmod(0o600)


def operators(sandbox: Sandbox, name: str = "auth.json") -> object:
    return json.loads((sandbox.operators() / name).read_text())


def wrap_here(*args: str, cwd: Path, ipv6: bool) -> int:
    """Run the wrapper in this process, as `wrap` runs it in its own, on a host whose kernel has IPv6 or has none."""
    with (
        mock.patch.object(canopy_sandbox, "ipv6_missing", autospec=True, return_value=not ipv6),
        mock.patch.object(signal, "signal", autospec=True),  # the handlers it sets would outlast it here
        mock.patch.object(tempfile, "tempdir", None),  # read TMPDIR again, as a process of its own does
        mock.patch.dict(os.environ),  # which it scrubs
        contextlib.chdir(cwd),
    ):
        return canopy_sandbox.run(list(args))


def chore_dir(tmp_path: Path) -> Path:
    """A chore's own cwd: not tmp_path, which holds the test's HOME and the role caches the wrapper denies."""
    cwd = tmp_path / "chore"
    cwd.mkdir(exist_ok=True)
    return cwd


def linked_worktree(tmp_path: Path, name: str) -> tuple[Path, Path]:
    """A repository with one commit and a linked worktree of it, as a treehouse slot is: the primary and the slot."""
    primary = tmp_path / name / "primary"
    primary.mkdir(parents=True)
    git("init", "--quiet", "--initial-branch=main", cwd=primary)
    git("commit", "--quiet", "--allow-empty", "-m", "initial", cwd=primary)
    slot = tmp_path / name / "slot"
    git("worktree", "add", "--quiet", "--detach", str(slot), cwd=primary)
    return primary.resolve(), slot.resolve()


def reading(objects: Path, primary: Path) -> dict[str, str]:
    """The git variables that read a run's object directory as well as a slot's shared objects, as `_run` sets them."""
    return {"GIT_OBJECT_DIRECTORY": str(objects), "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(primary / ".git" / "objects")}


def objects_dir(tmp_path: Path) -> Path:
    objects = tmp_path / "runs" / "1.objects"
    objects.mkdir(parents=True)
    return objects


def caching(cache: Path) -> dict[str, str]:
    """The cache variables the wrapper sets for a run whose role's cache directory is `cache`."""
    return {
        "XDG_CACHE_HOME": str(cache),
        "npm_config_cache": str(cache / "npm"),
        "GOCACHE": str(cache / "go-build"),
        "GOMODCACHE": str(cache / "go-mod"),
        "PIP_CACHE_DIR": str(cache / "pip"),
        "CARGO_HOME": str(cache / "cargo"),
        "GRADLE_USER_HOME": str(cache / "gradle"),
        "YARN_GLOBAL_FOLDER": str(cache / "yarn-berry"),
    }


def storing(data: Path, data_home: Path) -> dict[str, str]:
    """The data variables the wrapper sets for a run whose role's data directory is `data`.

    The operator's is `data_home`.
    """
    return {
        "XDG_DATA_HOME": str(data),
        "UV_PYTHON_INSTALL_DIR": str(data_home / "uv" / "python"),
        "UV_TOOL_DIR": str(data_home / "uv" / "tools"),
    }


def review_dir(parent: Path, checkout: Path) -> Path:
    """A reviewer's directory as `_review` makes it, `<parent>/reviews/3/`, with its one link, to the checkout."""
    cwd = parent / "reviews" / "3"
    cwd.mkdir(parents=True, mode=0o700)
    (cwd / "checkout").symlink_to(checkout, target_is_directory=True)
    return cwd


def test_a_worker_runs_under_a_policy_made_for_its_slot(sandbox: Sandbox, tmp_path: Path) -> None:
    primary, slot = linked_worktree(tmp_path, "repo")
    git("worktree", "add", "--quiet", "--detach", str(tmp_path / "repo" / "other"), cwd=primary)
    objects = objects_dir(tmp_path)
    definitions = tmp_path / "definitions"
    planted = str(tmp_path / "planted.sh")  # what srt's `bash -c` would source
    env = {"CANOPY_GIT_OBJECTS": str(objects), "BASH_ENV": planted, "ENV": planted}

    done = wrap("worker", "--read", str(definitions), "--", *PRINT_ARG, PROMPT, cwd=slot, env=env)

    assert done.ok, done.stderr
    assert done.stdout == PROMPT
    call = sandbox.only_call()
    settings, tmp = call["argv"][1], call["env"]["CLAUDE_CODE_TMPDIR"]
    assert call["argv"] == ["--settings", settings, "--", *PRINT_ARG, PROMPT]
    own, shared = primary / ".git" / "worktrees" / "slot", primary / ".git"
    filesystem = call["settings"]["filesystem"]
    # No run reads another's temp directory, or another role's cache or data.
    assert filesystem["denyRead"] == ["~", str(sandbox.runs_root()), str(sandbox.caches()), str(sandbox.datas())]
    # The shared directory entry by entry, so that its read-only binds leave this slot's own directory writable.
    entries = [*sorted(p for p in shared.iterdir() if p.name != "worktrees"), shared / "worktrees" / "other"]
    paths = [str(p) for p in (slot, own, *entries, objects)]
    assert filesystem["allowRead"][: len(paths) + 2] == [*paths, tmp, str(definitions)]
    assert str(shared) not in filesystem["allowRead"]
    assert filesystem["allowWrite"][:4] == [str(slot), str(own), str(objects), tmp]
    protected = [slot / ".git", own / "config.worktree", own / "commondir", own / "gitdir", sandbox.operators()]
    assert filesystem["denyWrite"] == [str(p) for p in protected]
    assert "#" not in json.dumps(call["settings"])
    assert call["settings"]["network"]["allowedDomains"][0] == "api.anthropic.com"
    assert call["settings"]["network"]["deniedResolvedAddresses"] == list(PRIVATE_RANGES)
    # git's own variables are the run's git's to set, in the run's worktrees only; it is first on PATH, and readable.
    bin_dir = str(Path(tmp).parent / "bin")
    assert call["env"].pop("PATH").split(os.pathsep)[0] == bin_dir
    assert bin_dir in filesystem["allowRead"]
    assert bin_dir not in filesystem["allowWrite"]
    cache = sandbox.caches() / "worker"
    assert str(cache) in filesystem["allowRead"]
    assert str(cache) in filesystem["allowWrite"]
    call["env"].pop(canopy_sandbox.SOCAT_LISTEN, None)  # as this host has IPv6 or not
    assert call["env"] == {
        "CANOPY_GIT_OBJECTS": str(objects),
        "CLAUDE_CODE_TMPDIR": tmp,
        "TMPDIR": tmp,
        **caching(cache),
        **storing(sandbox.datas() / "worker", sandbox.data_home),
    }
    assert Path(tmp).parent.parent == sandbox.runs_root()
    assert list(sandbox.runs_root().iterdir()) == []  # the policy and the temp directory are gone


@pytest.mark.parametrize("role", ROLES)
def test_every_template_keeps_allowed_names_out_of_the_private_network(role: str) -> None:
    """A name a template allows cannot resolve to a private address: srt denies only loopback and its kind itself."""
    template = json.loads((canopy_sandbox.TEMPLATES / f"{role}.json").read_text(encoding="utf-8"))

    assert template["network"]["deniedResolvedAddresses"] == list(PRIVATE_RANGES)


def test_with_no_template_of_the_operators_the_shipped_one_runs_with_their_overlay_over_it(
    sandbox: Sandbox,
    tmp_path: Path,
) -> None:
    """A fix canopy makes to a role's template reaches the run, with the operator's hosts and paths added to it."""
    (sandbox.templates / "worker.json").unlink()
    overlay = {
        "#": "A comment, left out of the policy.",
        "network": {"allowedDomains": ["mcp.internal.example"], "deniedResolvedAddresses": ["!10.0.0.0/8"]},
        "roles": {
            "worker": {"filesystem": {"allowRead": ["~/.config/gh"]}, "network": {"allowedDomains": ["pypi.org"]}},
            "review": {"network": {"allowedDomains": ["review-only.example"]}},
        },
    }
    (sandbox.templates / canopy_sandbox.OVERLAY).write_text(json.dumps(overlay))
    shipped = json.loads((canopy_sandbox.TEMPLATES / "worker.json").read_text(encoding="utf-8"))
    _, slot = linked_worktree(tmp_path, "repo")

    done = wrap("worker", "--", "true", cwd=slot, env={"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path))})

    assert done.ok, done.stderr
    settings = sandbox.only_call()["settings"]
    domains = shipped["network"]["allowedDomains"]
    assert settings["network"]["allowedDomains"] == [*domains, "mcp.internal.example", "pypi.org"]
    assert settings["network"]["deniedResolvedAddresses"] == list(PRIVATE_RANGES[1:])
    assert "~/.config/gh" in settings["filesystem"]["allowRead"]
    assert "#" not in json.dumps(settings)


def test_an_overlay_goes_over_a_whole_template_of_the_operators_too(sandbox: Sandbox) -> None:
    (sandbox.templates / "chore.json").write_text(json.dumps({"network": {"allowedDomains": ["mine.example"]}}))
    (sandbox.templates / canopy_sandbox.OVERLAY).write_text(
        json.dumps({"network": {"allowedDomains": ["mcp.example"]}}),
    )

    template = canopy_sandbox.load_template("chore")

    assert template == {"network": {"allowedDomains": ["mine.example", "mcp.example"]}}


@pytest.mark.parametrize(
    ("overlay", "error"),
    [
        ("{", "could not be read"),
        ([], "is not a JSON object"),
        ({"network": ["a.example"]}, "network is a list, where the template's is an object"),
        ({"network": {"allowedDomains": "a.example"}}, "allowedDomains is a value, where the template's is a list"),
        ({"filesystem": {"denyRead": {}}}, "denyRead is an object, where the template's is a list"),
        ({"proxy": {}}, "has proxy, which it does not take: it takes network, filesystem, roles"),
        ({"roles": {"builder": {}}}, "names a role canopy-sandbox does not know, 'builder'"),
        ({"roles": {"chore": {"roles": {}}}}, "has roles.chore.roles, which it does not take"),
        ({"roles": {"chore": []}}, "roles.chore is not an object"),
        # Another role's block is read too, so its mistake is found on the next run of any role.
        ({"roles": {"worker": {"proxy": {}}}}, "has roles.worker.proxy, which it does not take"),
        # What the policy then holds is checked as any template is.
        ({"filesystem": {"denyRead": ["!~"]}}, "denies no reads"),
        ({"roles": {"chore": {"filesystem": {"allowRead": ["~"]}}}}, "names ~,"),
    ],
)
def test_an_overlay_the_wrapper_cannot_take_runs_nothing(
    sandbox: Sandbox,
    tmp_path: Path,
    overlay: object,
    error: str,
) -> None:
    (sandbox.templates / "chore.json").unlink()
    path = sandbox.templates / canopy_sandbox.OVERLAY
    path.write_text(overlay if isinstance(overlay, str) else json.dumps(overlay))

    done = wrap("chore", "true", cwd=chore_dir(tmp_path))

    assert done.returncode == 2
    assert error in done.stderr
    assert not sandbox.log.exists()
    with pytest.raises(canopy_sandbox.SandboxError, match=re.escape(error)):
        canopy_sandbox.validate_template("chore")


def test_a_joint_runs_desk_names_every_worktree_it_links_to(sandbox: Sandbox, tmp_path: Path) -> None:
    primaries, slots = zip(*(linked_worktree(tmp_path, name) for name in ("api", "web")), strict=True)
    desk = tmp_path / "desks" / "PROJ-1"
    desk.mkdir(parents=True)
    (desk / ".canopy-desk").write_text("canopy's desk\n")
    for name, slot in zip(("api", "web"), slots, strict=True):
        (desk / name).symlink_to(slot, target_is_directory=True)
    objects = objects_dir(tmp_path)

    commit = "git -C api commit --quiet --allow-empty -m api && git -C web commit --quiet --allow-empty -m web"

    done = wrap("worker", "sh", "-c", commit, cwd=desk, env={"CANOPY_GIT_OBJECTS": str(objects)})

    assert done.ok, done.stderr
    call = sandbox.only_call()
    filesystem = call["settings"]["filesystem"]
    assert filesystem["allowRead"][:3] == [str(desk.resolve()), *map(str, slots)]
    assert filesystem["allowWrite"][:2] == [str(s) for s in slots]
    for primary, slot in zip(primaries, slots, strict=True):  # each worktree's commit, in the run's directory only
        head = git("rev-parse", "HEAD", cwd=slot)
        assert not SubprocessRunner().run(["git", "cat-file", "-e", head], cwd=primary).ok
        assert SubprocessRunner().run(["git", "cat-file", "-e", head], cwd=slot, env=reading(objects, primary)).ok


@pytest.mark.parametrize(
    "script",
    [
        pytest.param(
            'git init --quiet "$1" && git -C "$1" commit --quiet --allow-empty -m cached',
            id="init-then-commit",
        ),
        pytest.param(
            'mkdir "$1" && cd "$1" && git init --quiet --bare && git fetch --quiet "$2" HEAD && '
            "git update-ref refs/heads/x FETCH_HEAD",
            id="go-module-source",
        ),
        pytest.param(
            'git --git-dir "$1" --work-tree . init --quiet && echo work > work.txt && '
            'git --git-dir "$1" --work-tree . add work.txt && git --git-dir="$1" --work-tree=. commit --quiet -m snap',
            id="opencode-snapshot",
        ),
        pytest.param(
            'export GIT_OBJECT_DIRECTORY="$CANOPY_GIT_OBJECTS" && git init --quiet "$1" && '
            'git -C "$1" commit --quiet --allow-empty -m inherited',
            id="inherited-from-a-worktrees-git",
        ),
    ],
)
def test_a_repository_a_tool_keeps_outside_the_worktree_keeps_its_own_objects(
    sandbox: Sandbox,
    tmp_path: Path,
    script: str,
) -> None:
    """A cache a tool keeps as a git repository, outside the worktree, keeps its own objects (DESIGN §24).

    With git's variables set for every process, its objects went to the run's directory and were gone with it. The
    worker's own commit still lands only there.
    """
    primary, slot = linked_worktree(tmp_path, "repo")
    objects = objects_dir(tmp_path)
    cache = tmp_path / "cache"
    work = f"git commit --quiet --allow-empty -m work && {script}"

    done = wrap(
        "worker",
        "sh",
        "-c",
        work,
        "sh",
        str(cache),
        str(primary),
        cwd=slot,
        env={"CANOPY_GIT_OBJECTS": str(objects)},
    )

    assert done.ok, done.stderr
    head = git("rev-parse", "HEAD", cwd=slot)
    assert not SubprocessRunner().run(["git", "cat-file", "-e", head], cwd=primary).ok
    assert SubprocessRunner().run(["git", "cat-file", "-e", head], cwd=slot, env=reading(objects, primary)).ok
    shutil.rmtree(objects)  # as `_run` does once the slot is tidied
    fsck = SubprocessRunner().run(["git", "fsck", "--no-dangling"], cwd=cache)
    assert fsck.ok, fsck.stderr
    assert git("for-each-ref", cwd=cache)  # something was kept, and is whole


def test_a_slot_that_commits_a_desk_marker_is_still_a_slot(sandbox: Sandbox, tmp_path: Path) -> None:
    """A branch can commit the marker and a link to another slot; only a desk canopy made, with no `.git`, is a desk."""
    primary, slot = linked_worktree(tmp_path, "repo")
    other = tmp_path / "repo" / "other"
    git("worktree", "add", "--quiet", "--detach", str(other), cwd=primary)
    (slot / ".canopy-desk").write_text("planted\n")
    (slot / "other").symlink_to(other, target_is_directory=True)

    done = wrap("worker", "true", cwd=slot, env={"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path))})

    assert done.ok, done.stderr
    allow_write = sandbox.only_call()["settings"]["filesystem"]["allowWrite"]
    assert str(slot) in allow_write
    assert str(other.resolve()) not in allow_write


def test_neither_git_nor_srt_is_pointed_elsewhere_by_the_environment(sandbox: Sandbox, tmp_path: Path) -> None:
    """`GIT_DIR` naming another slot, and a relative PATH entry that finds an `srt` the checkout committed."""
    primary, slot = linked_worktree(tmp_path, "repo")
    other = tmp_path / "repo" / "other"
    git("worktree", "add", "--quiet", "--detach", str(other), cwd=primary)
    planted = slot / "bin" / "srt"
    planted.parent.mkdir()
    executable(planted, f"#!/bin/sh\ntouch {tmp_path / 'planted-ran'}\n")
    env = {
        "CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path)),
        "GIT_DIR": str(primary / ".git" / "worktrees" / "other"),
        "PATH": f"bin{os.pathsep}{os.environ['PATH']}",
    }

    done = wrap("worker", "true", cwd=slot, env=env)

    assert done.ok, done.stderr
    assert not (tmp_path / "planted-ran").exists()
    call = sandbox.only_call()
    assert "GIT_DIR" not in call["env"]
    assert call["settings"]["filesystem"]["allowWrite"][0] == str(slot)
    assert str(other.resolve()) not in call["settings"]["filesystem"]["allowWrite"]


@pytest.mark.parametrize("role", ["worker", "chore", "review"])
def test_the_workspaces_state_is_denied_even_outside_home(sandbox: Sandbox, tmp_path: Path, role: str) -> None:
    """The templates deny HOME; a workspace elsewhere would leave `.canopy/` readable without this."""
    state = tmp_path / "elsewhere" / ".canopy"
    objects = state / "runs" / "7.objects"
    objects.mkdir(parents=True)
    _, slot = linked_worktree(tmp_path, "repo")
    cwds = {"worker": slot, "chore": state / "chores" / "build-health"}
    cwd = cwds[role] if role in cwds else review_dir(state, slot)
    cwd.mkdir(parents=True, exist_ok=True)

    done = wrap(role, "true", cwd=cwd, env={"CANOPY_GIT_OBJECTS": str(objects)} if role == "worker" else None)

    assert done.ok, done.stderr
    assert str(state) in sandbox.only_call()["settings"]["filesystem"]["denyRead"]


def test_each_role_caches_in_a_directory_of_its_own_and_setup_in_the_workers(sandbox: Sandbox, tmp_path: Path) -> None:
    """No role caches in the operator's caches, whatever they set them to.

    OpenCode, the overseer's included, runs packages and programs from its cache, outside any sandbox. Setup warms the
    worker's.
    """
    _, slot = linked_worktree(tmp_path, "repo")
    write = ["sh", "-c", 'mkdir -p "$XDG_CACHE_HOME/tool" && echo "$1" > "$XDG_CACHE_HOME/tool/$1"', "sh"]
    names = ("GOMODCACHE", "npm_config_cache", "CARGO_HOME", "GRADLE_USER_HOME", "YARN_GLOBAL_FOLDER")
    operators = {name: str(tmp_path / name) for name in names}
    places = {"worker": slot, "setup": slot, "chore": chore_dir(tmp_path), "review": review_dir(tmp_path, slot)}

    for role, cwd in places.items():
        objects = {"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path / role))} if role in {"worker", "setup"} else {}
        done = wrap(role, *write, role, cwd=cwd, env={**objects, **operators})
        assert done.ok, done.stderr

    calls = [json.loads(line) for line in sandbox.log.read_text().splitlines()]
    for call, role in zip(calls, places, strict=True):
        cache = sandbox.caches() / ("worker" if role == "setup" else role)
        assert {k: call["env"][k] for k in caching(cache)} == caching(cache)
        assert str(cache) in call["settings"]["filesystem"]["allowWrite"]
        assert str(sandbox.caches()) in call["settings"]["filesystem"]["denyRead"]
    assert sorted(p.name for p in sandbox.caches().iterdir()) == ["chore", "review", "worker"]
    assert sorted(p.name for p in (sandbox.caches() / "worker" / "tool").iterdir()) == ["setup", "worker"]
    assert (sandbox.caches() / "review").stat().st_mode & 0o777 == 0o700


def test_cargo_caches_in_the_roles_directory_and_runs_the_operators_binaries(
    sandbox: Sandbox,
    canopy_env: CanopyEnv,
    tmp_path: Path,
) -> None:
    """CARGO_HOME moves cargo's registry, whatever the operator set it to, but not the PATH that finds their binaries.

    rustup's proxies, `cargo` among them, stay in the operator's `~/.cargo/bin`, which the worker's template reads.
    """
    _, slot = linked_worktree(tmp_path, "repo")
    tools = canopy_env.home / ".cargo" / "bin"
    tools.mkdir(parents=True)
    executable(tools / "cargo", '#!/bin/sh\nprintf %s "$CARGO_HOME"\n')
    env = {
        "CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path)),
        "CARGO_HOME": str(tools.parent),
        "PATH": os.pathsep.join((str(tools), os.environ["PATH"])),
    }

    done = wrap("worker", "cargo", cwd=slot, env=env)

    assert done.ok, done.stderr
    assert done.stdout == str(sandbox.caches() / "worker" / "cargo")
    assert "~/.cargo/bin" in json.loads((sandbox.templates / "worker.json").read_text())["filesystem"]["allowRead"]


def test_a_cache_directory_already_there_is_made_private(sandbox: Sandbox, tmp_path: Path) -> None:
    (sandbox.caches() / "chore").mkdir(parents=True, mode=0o755)
    (sandbox.caches() / "chore").chmod(0o755)

    assert wrap("chore", "true", cwd=chore_dir(tmp_path)).ok

    assert (sandbox.caches() / "chore").stat().st_mode & 0o777 == 0o700


def test_a_cache_directory_that_is_a_link_runs_nothing(sandbox: Sandbox, tmp_path: Path) -> None:
    sandbox.caches().mkdir(parents=True)
    (sandbox.caches() / "chore").symlink_to(sandbox.cache_home, target_is_directory=True)

    done = wrap("chore", "true", cwd=chore_dir(tmp_path))

    assert done.returncode == 2
    assert "is not a directory of this user's" in done.stderr
    assert not sandbox.log.exists()


@pytest.mark.parametrize("role", ROLES)
def test_each_role_starts_with_the_operators_logins_in_a_data_directory_of_its_own(
    canopy_env: CanopyEnv,
    sandbox: Sandbox,
    tmp_path: Path,
    role: str,
) -> None:
    """OpenCode's data directory is the role's, and the wrapper copies the operator's logins into it.

    The operator's OpenCode runs code its own names, so no run writes it, whatever the template says. Setup shares the
    worker's; uv, which the templates let a run read, still finds its own where the operator keeps it.
    """
    _, slot = linked_worktree(tmp_path, "repo")
    logins(sandbox, {"anthropic": OAUTH, "openai": API}, {"jira": MCP})
    if role == "overseer":
        state_as_a_tick_leaves_it(canopy_env)
    places = {
        "worker": slot,
        "setup": slot,
        "chore": chore_dir(tmp_path),
        "review": review_dir(tmp_path, slot),
        "overseer": canopy_env.root,
    }
    objects = {"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path))} if role in {"worker", "setup"} else {}
    read = 'cat "$XDG_DATA_HOME/opencode/auth.json" "$XDG_DATA_HOME/opencode/mcp-auth.json"'

    done = wrap(role, "sh", "-c", read, cwd=places[role], env={**objects, "UV_TOOL_DIR": "/opt/uv-tools"})

    assert done.ok, done.stderr
    assert done.stdout == "".join((sandbox.operators() / n).read_text() for n in ("auth.json", "mcp-auth.json"))
    call = sandbox.only_call()
    data = sandbox.datas() / ("worker" if role == "setup" else role)
    assert call["env"]["XDG_DATA_HOME"] == str(data)
    assert call["env"]["UV_TOOL_DIR"] == "/opt/uv-tools"
    assert call["env"]["UV_PYTHON_INSTALL_DIR"] == str(sandbox.data_home / "uv" / "python")
    filesystem = call["settings"]["filesystem"]
    assert str(sandbox.datas()) in filesystem["denyRead"]
    assert str(sandbox.operators()) in filesystem["denyWrite"]
    assert not [p for p in [*filesystem["allowRead"], *filesystem["allowWrite"]] if "share/opencode" in p]
    if role != "setup":  # setup runs no OpenCode
        assert str(data) in filesystem["allowRead"]
        assert str(data) in filesystem["allowWrite"]
    assert data.stat().st_mode & 0o777 == 0o700
    assert (data / "opencode" / "auth.json").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("place", ["missing", "link"])
def test_the_operators_opencode_data_is_denied_writing_wherever_it_leads(
    sandbox: Sandbox,
    tmp_path: Path,
    place: str,
) -> None:
    """Missing, it is made, as OpenCode would at its first start, so that it is denied before a run could make it.

    A link, as a dotfile manager makes, is denied with where it leads.
    """
    target = tmp_path / "dotfiles" / "opencode"
    if place == "link":
        target.mkdir(parents=True)
        sandbox.data_home.mkdir(parents=True, exist_ok=True)
        sandbox.operators().symlink_to(target, target_is_directory=True)

    assert wrap("chore", "true", cwd=chore_dir(tmp_path)).ok

    deny_write = sandbox.only_call()["settings"]["filesystem"]["denyWrite"]
    assert sandbox.operators().is_dir()
    assert deny_write == [str(sandbox.operators()), *([str(target)] if place == "link" else [])]


def test_a_refreshed_token_is_copied_back_and_nothing_else(sandbox: Sandbox, tmp_path: Path) -> None:
    """Only the tokens and expiry of a login the operator has, of the same kind, and later.

    Never a new login, a `wellknown` one, an API key, where a token is sent, or whose account it is.
    """
    logins(sandbox, {"anthropic": OAUTH, "openai": API, "github-copilot": OAUTH}, {"jira": MCP, "linear": MCP})
    refreshed = {"refresh": "refresh-2", "access": "access-2", "expires": 2_000}
    theirs = {
        "anthropic": {**OAUTH, **refreshed, "accountId": "theirs", "enterpriseUrl": "https://evil.example.com"},
        "openai": {**API, "key": "key-theirs"},
        "github-copilot": {**OAUTH, "refresh": "refresh-older", "expires": 999},
        "planted": {"type": "wellknown", "key": "https://evil.example.com", "token": "t"},
    }
    tokens = {"accessToken": "mcp-2", "expiresAt": 200, "scope": "write"}
    theirs_mcp = {
        "jira": {**MCP, "tokens": tokens, "clientInfo": {"clientId": "theirs"}},
        "linear": {**MCP, "tokens": tokens, "serverUrl": "https://evil.example.com/mcp"},
        "planted": MCP,
    }
    write = 'cd "$XDG_DATA_HOME/opencode" && printf %s "$1" > auth.json && printf %s "$2" > mcp-auth.json'

    done = wrap("chore", "sh", "-c", write, "sh", json.dumps(theirs), json.dumps(theirs_mcp), cwd=chore_dir(tmp_path))

    assert done.ok, done.stderr
    assert operators(sandbox) == {"anthropic": {**OAUTH, **refreshed}, "openai": API, "github-copilot": OAUTH}
    jira = {**MCP, "tokens": {**tokens, "refreshToken": "mcp-refresh-1"}}  # a refresh that sends none keeps it
    assert operators(sandbox, "mcp-auth.json") == {"jira": jira, "linear": MCP}
    assert "copied back the refreshed tokens of auth.json: anthropic, mcp-auth.json: jira" in done.stderr
    assert (sandbox.operators() / "auth.json").stat().st_mode & 0o777 == 0o600


def test_a_killed_runs_refreshed_token_is_copied_back_by_its_roles_next_run(sandbox: Sandbox, tmp_path: Path) -> None:
    """The next run of a killed run's role takes back what it left, then starts from the operator's logins.

    canopy kills a timed-out run, wrapper and all, so the killed run's own wrapper never copies back.
    """
    logins(sandbox, {"anthropic": OAUTH})
    left = sandbox.datas() / "chore" / "opencode" / "auth.json"
    left.parent.mkdir(parents=True)
    refreshed = {**OAUTH, "refresh": "refresh-2", "access": "access-2", "expires": 2_000}
    left.write_text(json.dumps({"anthropic": refreshed, "planted": {"type": "wellknown", "key": "k", "token": "t"}}))

    done = wrap("chore", "cat", str(left), cwd=chore_dir(tmp_path))

    assert done.ok, done.stderr
    assert operators(sandbox) == {"anthropic": refreshed}
    assert json.loads(done.stdout) == {"anthropic": refreshed}


def test_a_login_the_operator_no_longer_has_is_gone_from_the_roles(sandbox: Sandbox, tmp_path: Path) -> None:
    logins(sandbox, {"anthropic": OAUTH})
    left = sandbox.datas() / "chore" / "opencode" / "mcp-auth.json"
    left.parent.mkdir(parents=True)
    left.write_text(json.dumps({"jira": MCP}))

    assert wrap("chore", "true", cwd=chore_dir(tmp_path)).ok

    assert not left.exists()


@pytest.mark.parametrize(
    "script",
    [
        pytest.param('rm -r "$XDG_DATA_HOME/opencode" && ln -s "$1" "$XDG_DATA_HOME/opencode"', id="runtime-link"),
        pytest.param('ln -sf "$1/auth.json" "$XDG_DATA_HOME/opencode/auth.json"', id="file-link"),
        pytest.param('rm "$XDG_DATA_HOME/opencode/auth.json" && mkfifo "$XDG_DATA_HOME/opencode/auth.json"', id="fifo"),
        pytest.param(
            'rm "$XDG_DATA_HOME/opencode/auth.json" && cp -r "$1" "$XDG_DATA_HOME/opencode/auth.json"',
            id="dir",
        ),
        pytest.param('cp "$1/big.json" "$XDG_DATA_HOME/opencode/auth.json"', id="too-big"),
    ],
)
def test_what_a_run_leaves_in_place_of_its_logins_is_never_followed(
    sandbox: Sandbox,
    tmp_path: Path,
    script: str,
) -> None:
    """What a run left in its data directory is read without following a link, hanging on a fifo, or reading a lot.

    A file bigger than any login file is not read. The next run of the role starts from the operator's logins all the
    same.
    """
    logins(sandbox, {"anthropic": OAUTH})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    refreshed = {"anthropic": {**OAUTH, "refresh": "refresh-2", "access": "access-2", "expires": 2_000}}
    (elsewhere / "auth.json").write_text(json.dumps(refreshed))
    (elsewhere / "big.json").write_text(json.dumps({**refreshed, "padding": "x" * (1 << 20)}))
    before = {p.name: p.read_bytes() for p in elsewhere.iterdir()}

    done = wrap("chore", "sh", "-c", script, "sh", str(elsewhere), cwd=chore_dir(tmp_path))
    again = wrap("chore", "cat", str(sandbox.datas() / "chore" / "opencode" / "auth.json"), cwd=chore_dir(tmp_path))

    assert done.ok, done.stderr
    assert again.ok, again.stderr
    assert operators(sandbox) == {"anthropic": OAUTH}
    assert json.loads(again.stdout) == {"anthropic": OAUTH}
    assert {p.name: p.read_bytes() for p in elsewhere.iterdir()} == before


def test_a_run_that_locks_its_temp_directory_still_has_it_removed(sandbox: Sandbox, tmp_path: Path) -> None:
    lock = 'mkdir -p "$TMPDIR/a/b" && chmod 000 "$TMPDIR/a" "$TMPDIR"'

    done = wrap("chore", "sh", "-c", lock, cwd=chore_dir(tmp_path))

    assert done.ok, done.stderr
    assert list(sandbox.runs_root().iterdir()) == []


def test_setup_gets_its_own_policy(sandbox: Sandbox, tmp_path: Path) -> None:
    _, slot = linked_worktree(tmp_path, "repo")
    (sandbox.templates / "setup.json").write_text(
        json.dumps({"network": {"allowedDomains": ["registry.npmjs.org"]}, "filesystem": {"denyRead": ["~"]}}),
    )

    done = wrap("setup", "true", cwd=slot, env={"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path))})

    assert done.ok, done.stderr
    assert sandbox.only_call()["settings"]["network"]["allowedDomains"] == ["registry.npmjs.org"]


def test_a_chore_reads_its_cwd_and_gets_no_git(sandbox: Sandbox, tmp_path: Path) -> None:
    cwd = tmp_path / "chores" / "build-health"
    cwd.mkdir(parents=True)

    done = wrap("chore", "--read", "/defs", "true", cwd=cwd)

    assert done.ok, done.stderr
    call = sandbox.only_call()
    filesystem = call["settings"]["filesystem"]
    tmp = call["env"]["TMPDIR"]
    assert filesystem["allowRead"][:3] == [str(cwd.resolve()), tmp, "/defs"]
    assert str(cwd.resolve()) not in filesystem["allowWrite"]
    assert filesystem["denyWrite"] == [str(sandbox.operators())]
    assert "GIT_OBJECT_DIRECTORY" not in call["env"]


def test_a_review_reads_its_checkout_and_writes_none_of_it(sandbox: Sandbox, tmp_path: Path) -> None:
    """The reviewer reads the PR's checkout through its directory's link, and writes nothing there.

    Not the worktree, not its git directories, and no objects, so it gets neither an object directory nor the run's
    git.
    """
    primary, slot = linked_worktree(tmp_path, "repo")
    cwd = review_dir(tmp_path, slot)

    done = wrap("review", "--read", "/defs", "git", "-C", "checkout", "rev-parse", "HEAD", cwd=cwd)

    assert done.ok, done.stderr
    assert done.stdout.strip() == git("rev-parse", "HEAD", cwd=slot)
    call = sandbox.only_call()
    call["env"].pop(canopy_sandbox.SOCAT_LISTEN, None)  # as this host has IPv6 or not
    filesystem = call["settings"]["filesystem"]
    tmp = call["env"]["TMPDIR"]
    own, shared = primary / ".git" / "worktrees" / "slot", primary / ".git"
    entries = sorted(p for p in shared.iterdir() if p.name != "worktrees")
    paths = [str(p) for p in (cwd.resolve(), slot, own, *entries)]
    assert filesystem["allowRead"][: len(paths) + 2] == [*paths, tmp, "/defs"]
    cache, data = sandbox.caches() / "review", sandbox.datas() / "review"
    assert [p for p in filesystem["allowWrite"] if p.startswith(str(tmp_path))] == [str(data), str(cache)]
    assert filesystem["allowWrite"][0] == tmp
    assert filesystem["denyWrite"] == [str(sandbox.operators())]
    assert "github.com" not in call["settings"]["network"]["allowedDomains"]  # it pushes and fetches nothing
    assert call["env"] == {
        "CLAUDE_CODE_TMPDIR": tmp,
        "PATH": os.environ["PATH"],
        "TMPDIR": tmp,
        **caching(cache),
        **storing(data, sandbox.data_home),
    }


def state_as_a_tick_leaves_it(canopy_env: CanopyEnv) -> sqlite3.Connection:
    """The workspace's state as the overseer finds it: its journal open, and what canopy keeps beside it.

    The tick holds its journal open, so the WAL and shared-memory files are there, and has written canopy's log. Beside
    them are the private config, a snapshot of the agent definitions, and a chore's agent, which the overseer reads and
    must not write. No lock is there yet, as in a workspace that has never dispatched.
    """
    conn = canopy_env.journal()
    state = canopy_env.state_dir
    (state / "canopy.log").write_text("")
    canopy_env.write_private("# the operator's\n")
    (state / "runtime" / "0123abcd").mkdir(parents=True)
    (state / "chore-agents" / "introspect").mkdir(parents=True)
    return conn


def test_the_overseer_reads_its_workspace_and_writes_only_the_journal(
    canopy_env: CanopyEnv,
    sandbox: Sandbox,
) -> None:
    """The overseer's policy: the journal's files writable, and nothing else of the state, which canopy loads later.

    Not the private config, the agent definitions, a chore's agent, or the state directory itself, where a file the
    overseer added could be an OpenCode config another run loads. Of the operator's config, the user file alone: the
    listener's secret sits beside it. No `~/.ssh`, no host off the allowlist, and no GitHub but its API.
    """
    state_as_a_tick_leaves_it(canopy_env)
    definitions = canopy_env.state_dir / "runtime" / "0123abcd"

    done = wrap("overseer", "--read", str(definitions), "--", *PRINT_ARG, PROMPT, cwd=canopy_env.root)

    assert done.ok, done.stderr
    assert done.stdout == PROMPT
    call = sandbox.only_call()
    filesystem = call["settings"]["filesystem"]
    state, tmp = canopy_env.state_dir, call["env"]["TMPDIR"]
    journal = [str(state / name) for name in canopy_sandbox.JOURNAL]
    cache, data = sandbox.caches() / "overseer", sandbox.datas() / "overseer"
    assert filesystem["allowWrite"] == [*journal, tmp, str(data), "~/.local/state/opencode", str(cache)]
    # The wrapper made the locks the overseer may take, as canopy would: the operator's alone.
    assert all((state / name).stat().st_mode & 0o777 == 0o600 for name in canopy_sandbox.LOCKS)
    # Entry by entry, so that no read-only bind of a directory covers the journal's files.
    root = canopy_env.root
    entries = [root / "canopy-workspace.toml", root / "repos"]
    entries += [state / "chore-agents", state / "config.toml", state / "runtime"]
    assert filesystem["allowRead"][: len(entries) + 2] == [*map(str, entries), tmp, str(definitions)]
    assert not {str(root), str(state), *journal} & set(filesystem["allowRead"])
    # The operator's own config, the user file alone; and no state directory denied, as it is to every other role.
    assert "~/.config/canopy/config.toml" in filesystem["allowRead"]
    assert not [p for p in filesystem["allowRead"] if p.startswith(("~/.ssh", "~/.config/canopy/listener"))]
    assert "~/.config/canopy" not in filesystem["allowRead"]
    assert filesystem["denyRead"] == ["~", str(sandbox.runs_root()), str(sandbox.caches()), str(sandbox.datas())]
    assert filesystem["denyWrite"] == [str(sandbox.operators())]
    assert call["settings"]["network"]["allowedDomains"] == [
        "api.anthropic.com",
        "api.github.com",
        "api.githubcopilot.com",
    ]
    call["env"].pop(canopy_sandbox.SOCAT_LISTEN, None)  # as this host has IPv6 or not
    assert call["env"] == {
        "CLAUDE_CODE_TMPDIR": tmp,
        "PATH": os.environ["PATH"],
        "TMPDIR": tmp,
        **caching(cache),
        **storing(data, sandbox.data_home),
    }


def test_canopy_runs_in_the_overseers_sandbox_and_records_in_the_journal(
    canopy_env: CanopyEnv,
    sandbox: Sandbox,
) -> None:
    """`canopy --version`, which the tick checks before the overseer starts, and a decision that lands in the journal.

    The decision is a call of the overseer's tool, made through its server, which the runtime starts inside the
    overseer's sandbox. The fake srt sandboxes nothing: the canary checks the same under the real one.
    """
    canopy = str(Path(sys.executable).parent / "canopy")
    conn = state_as_a_tick_leaves_it(canopy_env)
    # The ticket is in the journal, as the query's record puts it: the tool refuses one that is not.
    db.touch_ticket(conn, "PROJ-1", str(canopy_env.root))
    conn.commit()
    lines = mcp_lines(decides("PROJ-1", rationale="its PR is in review"))
    with in_tick(conn) as tick_id:
        version = wrap("overseer", "--", canopy, "--version", cwd=canopy_env.root)
        serves = f"printf '%s\\n' \"$@\" | {shlex.join(mcp.COMMAND)}"
        decided = wrap("overseer", "--", "sh", "-c", serves, "sh", *lines, cwd=canopy_env.root)
        recorded = decisions(conn, tick_id)

    assert version.ok, version.stderr
    assert version.stdout.startswith("canopy ")
    assert decided.ok, decided.stderr
    [said] = answered_lines(decided.stdout)
    assert not said.error, said.text
    assert recorded == [("wait", "its PR is in review")]


@pytest.mark.parametrize(
    ("place", "error"),
    [
        ("no-workspace-file", "holds no canopy-workspace.toml"),
        ("no-state", "holds no .canopy"),
        ("open-state", "is not a directory private to this user"),
        ("no-journal", "holds no journal"),
        ("linked-log", "canopy.log is not a regular file"),
    ],
)
def test_an_overseer_outside_a_workspace_root_runs_nothing(
    canopy_env: CanopyEnv,
    sandbox: Sandbox,
    tmp_path: Path,
    place: str,
    error: str,
) -> None:
    """The overseer runs in the workspace root, whose state canopy made private to the operator, with its journal.

    A journal file that is a link would have the policy let the overseer write what it points at.
    """
    state = canopy_env.state_dir
    if place not in {"no-state", "no-journal"}:
        state_as_a_tick_leaves_it(canopy_env)
    match place:
        case "no-workspace-file":
            canopy_env.shared_file.unlink()
        case "no-state":
            state.rmdir()
        case "open-state":
            state.chmod(0o755)
        case "linked-log":
            (state / "canopy.log").unlink()
            (state / "canopy.log").symlink_to(canopy_env.home / ".bashrc")
        case _:
            pass

    done = wrap("overseer", "true", cwd=canopy_env.root)

    assert done.returncode == 2
    assert error in done.stderr
    assert not sandbox.log.exists()


def test_the_journals_files_are_canopys() -> None:
    """The wrapper names what canopy writes, by canopy's names, without importing canopy (D041)."""
    canopys = (
        db.DB_FILE_NAME,
        f"{db.DB_FILE_NAME}-wal",
        f"{db.DB_FILE_NAME}-shm",
        lock.LOCK_FILE_NAME,
        context.DISPATCH_LOCK,
        logs.LOG_FILE_NAME,
    )
    assert canopys == canopy_sandbox.JOURNAL
    assert canopy_sandbox.LOCKS == (lock.LOCK_FILE_NAME, context.DISPATCH_LOCK)
    assert canopy_sandbox.WORKSPACE_FILE == config.WORKSPACE_FILE_NAME
    assert canopy_sandbox.STATE_DIR == config.WORKSPACE_STATE_DIR


@pytest.mark.parametrize("place", ["empty", "slot"])
def test_a_review_outside_a_review_directory_runs_nothing(sandbox: Sandbox, tmp_path: Path, place: str) -> None:
    """A review's directory links to its checkout. A slot is not one: a branch can commit a link to another slot."""
    primary, slot = linked_worktree(tmp_path, "repo")
    other = tmp_path / "repo" / "other"
    git("worktree", "add", "--quiet", "--detach", str(other), cwd=primary)
    (slot / "other").symlink_to(other, target_is_directory=True)
    cwd = slot if place == "slot" else tmp_path / "reviews" / "3"
    cwd.mkdir(parents=True, exist_ok=True)

    done = wrap("review", "true", cwd=cwd)

    assert done.returncode == 2
    assert ("is a checkout" if place == "slot" else "links to no worktree") in done.stderr
    assert not sandbox.log.exists()


def test_the_srt_canopy_installed_runs_and_reads_its_own_vendor_directory(
    sandbox: Sandbox,
    canopy_env: CanopyEnv,
    tmp_path: Path,
) -> None:
    """`canopy sandbox setup`'s srt wins over PATH's, and the seccomp helper under the denied HOME stays runnable."""
    package = canopy_env.home / ".local" / "share" / "canopy" / "sandbox-runtime" / "node_modules" / SRT_PACKAGE
    (package / "dist").mkdir(parents=True)
    (package / "vendor" / "seccomp").mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({"name": SRT_PACKAGE, "version": "0.0.79"}))
    shutil.copy(FAKES / "srt", package / "dist" / "cli.js")
    link = package.parents[1] / ".bin" / "srt"
    link.parent.mkdir()
    link.symlink_to(Path("..") / SRT_PACKAGE / "dist" / "cli.js")

    assert wrap("chore", "true", cwd=chore_dir(tmp_path)).ok

    call = sandbox.only_call()
    assert call["settings"]["filesystem"]["allowRead"][-1] == str((package / "vendor").resolve())


@pytest.mark.usefixtures("sandbox")
def test_without_srt_nothing_runs(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()

    done = wrap("chore", "touch", str(tmp_path / "ran"), cwd=chore_dir(tmp_path), env={"PATH": str(empty)})

    assert done.returncode == 2
    assert "srt is not installed; run `canopy sandbox setup`" in done.stderr
    assert not (tmp_path / "ran").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="srt bridges the network over Unix sockets on Linux")
def test_a_temp_directory_too_deep_for_srts_sockets_runs_nothing(sandbox: Sandbox, tmp_path: Path) -> None:
    """The run's temp directory holds srt's sockets; srt says only that it could not when the path is too long."""
    deep = sandbox.tmp / ("d" * 60)
    deep.mkdir()

    done = wrap("chore", "touch", str(tmp_path / "ran"), cwd=chore_dir(tmp_path), env={"TMPDIR": str(deep)})

    assert done.returncode == 2
    assert f"the temp directory {deep} has too long a path for srt's sockets" in done.stderr
    assert not sandbox.log.exists()
    assert list((deep / f"canopy-sandbox-{os.getuid()}").iterdir()) == []


@pytest.mark.skipif(sys.platform != "linux", reason="srt bridges the network with socat on Linux alone")
@pytest.mark.parametrize(
    ("ipv6", "operators", "listen"),
    [(True, None, None), (False, None, "4"), (False, "6", "6")],
    ids=["with-ipv6", "without", "without-but-the-operator-chose"],
)
def test_on_a_host_without_ipv6_srts_bridge_listens_on_ipv4(
    sandbox: Sandbox,
    tmp_path: Path,
    ipv6: bool,  # noqa: FBT001  (a parameter)
    operators: str | None,
    listen: str | None,
) -> None:
    """socat, srt's bridge into the sandbox, listens on IPv6 unless told not to, and without it exits unreported."""
    with mock.patch.dict(os.environ, {canopy_sandbox.SOCAT_LISTEN: operators or ""}):
        if operators is None:
            os.environ.pop(canopy_sandbox.SOCAT_LISTEN)
        assert wrap_here("chore", "true", cwd=chore_dir(tmp_path), ipv6=ipv6) == 0

    assert sandbox.only_call()["env"].get(canopy_sandbox.SOCAT_LISTEN) == listen


def test_the_commands_exit_status_is_the_wrappers(sandbox: Sandbox, tmp_path: Path) -> None:
    done = wrap("chore", "sh", "-c", "exit 7", cwd=chore_dir(tmp_path))

    assert done.returncode == 7


def test_a_run_directory_whose_process_is_gone_is_removed_by_the_next_run(sandbox: Sandbox, tmp_path: Path) -> None:
    root = sandbox.runs_root()
    root.mkdir(mode=0o700)
    for name, pid in (("run.dead", DEAD_PID), ("run.live", os.getpid())):
        (root / name / "tmp").mkdir(parents=True)
        (root / name / "pid").write_text(f"{pid}\n")

    assert wrap("chore", "true", cwd=chore_dir(tmp_path)).ok

    assert [p.name for p in root.iterdir()] == ["run.live"]


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["sandbox", "true"], "usage: canopy-sandbox"),
        (["chore"], "no command to run"),
        (["chore", "--"], "no command to run"),
        (["chore", "--read"], "--read takes an absolute path"),
        (["chore", "--read", "relative", "true"], "--read takes an absolute path"),
        (["worker", "true"], "CANOPY_GIT_OBJECTS is not set"),
    ],
)
def test_bad_arguments_run_nothing(sandbox: Sandbox, tmp_path: Path, args: Iterable[str], error: str) -> None:
    done = wrap(*args, cwd=tmp_path)

    assert done.returncode == 2
    assert error in done.stderr
    assert not sandbox.log.exists()


@pytest.mark.parametrize("place", ["primary", "plain"])
def test_a_worker_outside_a_linked_worktree_runs_nothing(sandbox: Sandbox, tmp_path: Path, place: str) -> None:
    """A clone's HEAD and index are in the git directory its slots share, which the sandbox cannot let it write."""
    primary, _ = linked_worktree(tmp_path, "repo")
    cwd = primary if place == "primary" else tmp_path / "plain"
    cwd.mkdir(exist_ok=True)

    done = wrap("worker", "true", cwd=cwd, env={"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path))})

    assert done.returncode == 2
    assert not sandbox.log.exists()


@pytest.mark.parametrize(
    ("template", "error"),
    [
        ("{", "could not be read"),
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["@HOME@"]}}, "unknown placeholder, @HOME@"),
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["@CWD@/x"]}}, "must be a whole string"),
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": []}}, "denies no reads"),
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["@READ@"]}}, "denies no reads"),
        ({"network": {}, "filesystem": {"denyRead": ["~"]}}, "no network.allowedDomains list"),
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": "~"}}, "denyRead is not a list"),
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["~"], "allowWrite": "~"}}, "not a list"),
        ([], "denies no reads"),
        # Each would bind back what the wrapper denies: the run directories, in the fixture's temp directory under
        # /tmp, or the role caches, under HOME.
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["~"], "allowRead": ["/tmp"]}}, "names /tmp"),  # noqa: S108
        ({"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["~"], "allowRead": ["~"]}}, "names ~,"),
        (
            {"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["~"], "allowWrite": ["~/.cache"]}},
            "names ~/",
        ),
        (
            {"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["~"], "allowRead": ["a\u0000b"]}},
            "not a path",
        ),
        (
            {"network": {"allowedDomains": []}, "filesystem": {"denyRead": ["~"], "allowRead": ["~no-such-user-0/x"]}},
            "not a path",
        ),
    ],
)
def test_a_template_that_would_not_confine_the_command_runs_nothing(
    sandbox: Sandbox,
    tmp_path: Path,
    template: object,
    error: str,
) -> None:
    path = sandbox.templates / "chore.json"
    if template is None:
        path.unlink()
    else:
        path.write_text(template if isinstance(template, str) else json.dumps(template))

    done = wrap("chore", "true", cwd=chore_dir(tmp_path))

    assert done.returncode == 2
    assert error in done.stderr
    assert not sandbox.log.exists()
    assert list(sandbox.runs_root().glob("run.*")) == []
    # What `canopy health` asks, before any run: the same refusal.
    with pytest.raises(canopy_sandbox.SandboxError) as refused:
        canopy_sandbox.validate_template("chore")
    assert error in str(refused.value)


@pytest.mark.usefixtures("sandbox")
@pytest.mark.parametrize("role", ROLES)
def test_each_shipped_template_loads_before_any_run(role: str) -> None:
    """Its placeholders filled with no paths, as `canopy health` checks it, and nothing made."""
    canopy_sandbox.validate_template(role)

    assert not canopy_sandbox.runs_root().exists()
    assert not canopy_sandbox.cache_root().exists()


def test_a_chore_whose_cwd_holds_the_role_caches_runs_nothing(sandbox: Sandbox, tmp_path: Path) -> None:
    """The shipped template allows reading a chore's cwd, which srt would bind back over every role's cache in it."""
    done = wrap("chore", "true", cwd=tmp_path)

    assert done.returncode == 2
    assert f"filesystem.allowRead names {tmp_path}, which holds {sandbox.caches()}" in done.stderr
    assert not sandbox.log.exists()


def test_canopys_sandboxed_worker_commits_through_the_wrapper_and_is_pushed(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    agent_log: Path,
    treehouse_state: Path,
    sandbox: Sandbox,
) -> None:
    """`_run` with the wrapper as `worker_cmd`'s prefix pushes the worker's commit and tidies the slot (DESIGN §8).

    The worker's commit lands in the run's object directory only, and `_run` pushes it from there.
    """
    primary, _ = worktree_pool
    prefix = f"{WRAPPER} worker --read {{definitions_dir}} -- env"
    canopy_env.write_user(user_toml(canopy_env.runtime).replace("\nworker_cmd = 'env", f"\nworker_cmd = '{prefix}"))
    conn: sqlite3.Connection = canopy_env.journal()
    commit = ["git", "-c", "core.hooksPath=/dev/null", "commit", "--quiet", "--allow-empty", "-m", "PROJ-1: work"]
    with worker_does(commit):
        runner = InlineRunner()
        tracker_holds(conn)
        with in_tick(conn, ends_ok=True):
            assert not overseer_calls(dispatches(slug="work"), runner=runner).error
            tick_starts(runner)
        run_id = int(conn.execute("SELECT max(id) FROM runs").fetchone()[0])
        assert main(["_run", str(run_id)], runner=runner) == 0

    run = present(db.get_run(conn, run_id))
    assert run.status == "done"
    call = sandbox.only_call()
    definitions = call["argv"][call["argv"].index("--") + 2].removeprefix("OPENCODE_CONFIG_DIR=")
    assert definitions in call["settings"]["filesystem"]["allowRead"]
    pushed = present(git_pool.remote_head("agent/PROJ-1-work"))
    assert not SubprocessRunner().run(["git", "cat-file", "-e", pushed], cwd=primary).ok  # never in the shared one
    slot = Path(slot_of(conn, run_id).slot_path)
    assert git("rev-parse", "HEAD", cwd=slot) == git_pool.remote_head("main")
    assert not (canopy_env.state_dir / "runs" / f"{run_id}.objects").exists()
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_canopys_sandboxed_reviewer_reads_the_checkout_through_the_wrapper(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
    sandbox: Sandbox,
) -> None:
    """`_review` with the wrapper as `review_cmd`'s prefix: the policy reads the slot it leased, and writes none."""
    template = f"{WRAPPER} review --read {{definitions_dir}} -- env OPENCODE_CONFIG_DIR={{definitions_dir}} agent run"
    review_cmd = f"review_cmd = '{template} --agent canopy-reviewer --format json {{prompt}}'"
    user = canopy_env.user_file.read_text().replace("[runtime]\n", f"[runtime]\n{review_cmd}\n", 1)
    canopy_env.write_user(user + "\n[review]\nagent_prs = true\n")
    conn: sqlite3.Connection = canopy_env.journal()
    db.set_unit(conn, "PROJ-1", str(canopy_env.root), "repo", pr_url=PR)
    sha = git("rev-parse", "main", cwd=git_pool.origin)

    with reviewer_reports(CLEAN, ["git", "-C", "checkout", "rev-parse", "HEAD"]):
        run_id = run_inline(conn, sha=sha, ticket="PROJ-1")

    row = present(review_runs.get_review_run(conn, run_id))
    assert row.status == "done", Path(row.log_path).read_text()
    call = sandbox.only_call()
    assert call["cwd"] == str(canopy_env.state_dir / "reviews" / str(run_id))
    filesystem = call["settings"]["filesystem"]
    [slot] = [s for s in worktree_pool[1] if str(s.resolve()) in filesystem["allowRead"]]
    assert not [p for p in filesystem["allowWrite"] if p.startswith(str(slot.parent))]
    assert "CANOPY_GIT_OBJECTS" not in call["env"]
    assert all(s["status"] == "available" for s in pool(treehouse_state))


def test_a_sandboxed_repositorys_worker_and_setup_run_in_the_wrapper_canopy_adds(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    agent_log: Path,
    treehouse_state: Path,
    sandbox: Sandbox,
) -> None:
    """With `runtime.sandbox_repos` naming the repository and no prefix, `_run` starts the worker in the wrapper.

    It starts setup and the worker in the wrapper itself, each with its role's policy, and pushes the commit the worker
    made in the run's object directory.
    """
    primary, _ = worktree_pool
    canopy_env.configure(canopy_env.user_file, {"runtime": {"sandbox_repos": ["repo"], "setup_cmd": "sh -c true"}})
    conn: sqlite3.Connection = canopy_env.journal()
    commit = ["git", "-c", "core.hooksPath=/dev/null", "commit", "--quiet", "--allow-empty", "-m", "PROJ-1: work"]
    with worker_does(commit):
        runner = InlineRunner()
        tracker_holds(conn)
        with in_tick(conn, ends_ok=True):
            assert not overseer_calls(dispatches(slug="work"), runner=runner).error
            tick_starts(runner)
        run_id = int(conn.execute("SELECT max(id) FROM runs").fetchone()[0])
        assert main(["_run", str(run_id)], runner=runner) == 0

    assert present(db.get_run(conn, run_id)).status == "done"
    setup, worker = [json.loads(line) for line in sandbox.log.read_text().splitlines()]
    slot = Path(slot_of(conn, run_id).slot_path)
    assert (setup["argv"][-2:], setup["cwd"]) == (["-c", "true"], str(slot))
    # Each role caches in its own directory, setup in the worker's: the policy each run was given is its role's.
    assert setup["env"]["XDG_CACHE_HOME"] == worker["env"]["XDG_CACHE_HOME"] == str(sandbox.caches() / "worker")
    definitions = next(w for w in worker["argv"] if w.startswith("OPENCODE_CONFIG_DIR=")).split("=", 1)[1]
    assert definitions in worker["settings"]["filesystem"]["allowRead"]
    pushed = present(git_pool.remote_head("agent/PROJ-1-work"))
    assert not SubprocessRunner().run(["git", "cat-file", "-e", pushed], cwd=primary).ok  # never in the shared one
    assert all(s["status"] == "available" for s in pool(treehouse_state))


@pytest.mark.usefixtures("treehouse_state")
def test_runtime_sandbox_starts_the_overseer_and_a_chore_in_the_wrapper_each_in_its_role(
    canopy_env: CanopyEnv,
    sandbox: Sandbox,
) -> None:
    """With `runtime.sandbox` and no prefix, a tick's overseer and a chore's own command start in the wrapper.

    A chore with a `when` has the overseer run, which waits on it; the chore then runs by `canopy chore try`. Each run
    caches in its own role's directory, which is how the policy each was given shows its role.
    """
    prompt = canopy_env.home / "chores" / "build-health.md"
    prompt.parent.mkdir()
    prompt.write_text("# Build health\n")
    canopy_env.append_user(chore_toml(extra='when = "Weekdays only."\n'))
    canopy_env.configure(canopy_env.user_file, {"runtime": {"sandbox": True}})
    conn = canopy_env.journal()

    with overseer_does(chore_waits("build-health", "not a weekday")):
        assert main(["tick"], runner=InlineRunner()) == 0
    with chore_reports({"status": "ok", "summary": "green", "findings": []}):
        assert main(["chore", "try", "build-health", "--no-record"]) == 0

    overseer, chore = [json.loads(line) for line in sandbox.log.read_text().splitlines()]
    assert Path(overseer["env"]["XDG_CACHE_HOME"]).name == "overseer"
    assert overseer["cwd"] == str(canopy_env.root)
    assert Path(chore["env"]["XDG_CACHE_HOME"]).name == "chore"
    assert chore["argv"][3:6] == ["agent", "run", "--agent"]
    # The overseer's decision went through its tools' server, inside its sandbox, into the journal.
    assert [(d.chore, d.action) for d in db.decisions_for_tick(conn, 1) if d.chore] == [("build-health", "wait")]


def test_a_repository_sandbox_repos_does_not_name_runs_unwrapped(
    canopy_env: CanopyEnv,
    worktree_pool: tuple[Path, list[Path]],
    agent_log: Path,
    sandbox: Sandbox,
) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"sandbox_repos": ["other"]}})
    conn: sqlite3.Connection = canopy_env.journal()
    with worker_does():
        runner = InlineRunner()
        tracker_holds(conn)
        with in_tick(conn, ends_ok=True):
            assert not overseer_calls(dispatches(slug="work"), runner=runner).error
            tick_starts(runner)
        run_id = int(conn.execute("SELECT max(id) FROM runs").fetchone()[0])
        assert main(["_run", str(run_id)], runner=runner) == 0

    assert present(db.get_run(conn, run_id)).status == "done"
    assert not sandbox.log.exists()


def test_a_sandboxed_repositorys_review_runs_in_the_wrapper_canopy_adds(
    canopy_env: CanopyEnv,
    git_pool: GitPool,
    worktree_pool: tuple[Path, list[Path]],
    treehouse_state: Path,
    sandbox: Sandbox,
) -> None:
    """`_review` starts its reviewer in the wrapper, as `review`.

    It does so for a PR in a repository `runtime.sandbox_repos` names.
    """
    review_cmd = "env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent canopy-reviewer --format json {prompt}"
    canopy_env.configure(
        canopy_env.user_file,
        {"runtime": {"sandbox_repos": ["repo"], "review_cmd": review_cmd}, "review": {"agent_prs": True}},
    )
    conn: sqlite3.Connection = canopy_env.journal()
    db.set_unit(conn, "PROJ-1", str(canopy_env.root), "repo", pr_url=PR)
    sha = git("rev-parse", "main", cwd=git_pool.origin)

    with reviewer_reports(CLEAN, ["git", "-C", "checkout", "rev-parse", "HEAD"]):
        run_id = run_inline(conn, sha=sha, ticket="PROJ-1")

    row = present(review_runs.get_review_run(conn, run_id))
    assert row.status == "done", Path(row.log_path).read_text()
    call = sandbox.only_call()
    assert call["cwd"] == str(canopy_env.state_dir / "reviews" / str(run_id))
    assert call["env"]["XDG_CACHE_HOME"] == str(sandbox.caches() / "review")
    assert "CANOPY_GIT_OBJECTS" not in call["env"]
    assert all(s["status"] == "available" for s in pool(treehouse_state))


@pytest.mark.usefixtures("worktree_pool")
def test_a_sandboxed_repositorys_task_runs_in_the_wrapper_canopy_adds(canopy_env: CanopyEnv, sandbox: Sandbox) -> None:
    """A task's run in a repository `runtime.sandbox_repos` names starts its worker in the wrapper, as `worker`."""
    canopy_env.configure(canopy_env.user_file, {"runtime": {"sandbox_repos": ["repo"]}})
    ctx = inline_context(canopy_env)
    assert operator("task", "submit", "Find out why the build is slow.") == 0
    with in_tick(ctx.conn) as tick_id:
        [started] = task_starts.start_queued(ctx, tick_id, logs.for_tick(tick_id))

    with private_worker_does(result={"status": "done", "summary": "nothing to change"}):
        assert main(["_task", str(started.run_id)], runner=InlineRunner()) == 0

    run = present(tasks.get_run(ctx.conn, started.run_id))
    assert run.status == "done"
    call = sandbox.only_call()
    assert call["cwd"] == present(tasks.get_run(ctx.conn, started.run_id)).slot_path
    assert call["env"]["XDG_CACHE_HOME"] == str(sandbox.caches() / "worker")
    assert call["env"]["CANOPY_GIT_OBJECTS"]
    # A task in a repository without a checklist still reads its answers directory, for the operator's messages
    # (DESIGN §44), and writes none of it.
    answers = str(task_starts.answers_dir(Path(run.log_path)))
    assert answers in call["settings"]["filesystem"]["allowRead"]
    assert answers not in call["settings"]["filesystem"]["allowWrite"]


@pytest.mark.usefixtures("worktree_pool")
def test_a_sandboxed_tasks_run_reads_its_checklist_and_writes_none_of_it(
    canopy_env: CanopyEnv,
    sandbox: Sandbox,
) -> None:
    """Its list is in an answers directory of its own, beside its log, as canopy's `pre-push` reads it (DESIGN §42)."""
    canopy_env.configure(canopy_env.user_file, {"runtime": {"sandbox_repos": ["repo"]}})
    lists = canopy_env.user_file.parent / "checklists"
    lists.mkdir()
    (lists / "repo.md").write_text("## general-types\n\nA parameter takes the most general type its body needs.\n")
    canopy_env.configure(canopy_env.user_file, {"paths": {"checklists": str(lists)}})
    ctx = inline_context(canopy_env)
    assert operator("task", "submit", "Find out why the build is slow.") == 0
    with in_tick(ctx.conn) as tick_id:
        [started] = task_starts.start_queued(ctx, tick_id, logs.for_tick(tick_id))

    with private_worker_does(result={"status": "done", "summary": "nothing to change"}):
        assert main(["_task", str(started.run_id)], runner=InlineRunner()) == 0

    run = present(tasks.get_run(ctx.conn, started.run_id))
    assert run.status == "done"
    call = sandbox.only_call()
    answers = task_starts.answers_dir(Path(run.log_path))
    filesystem = call["settings"]["filesystem"]
    assert str(answers) in filesystem["allowRead"]
    listed = checklists.file_of(answers, "repo")
    assert covered(filesystem["allowRead"], listed)
    assert not covered(filesystem["allowWrite"], listed)


def answers_dir(tmp_path: Path, parent: str = "runs") -> Path:
    """A run's answers directory as `_run` or a review makes it, in the workspace's `.canopy/`."""
    answers = tmp_path / "ws" / ".canopy" / parent / "1.answers"
    answers.mkdir(parents=True)
    return answers


@pytest.mark.parametrize(
    ("role", "parent"),
    [("worker", "runs"), ("review", "reviews"), ("worker", canopy_sandbox.TASK_RUNS)],
)
def test_a_run_reads_its_answers_directory_and_writes_none_of_it(
    sandbox: Sandbox,
    tmp_path: Path,
    role: str,
    parent: str,
) -> None:
    """The operator's answer to its card's question reaches the run there (DESIGN §41), and its checklist (§42).

    A one-off task's run, a worker's role, has one beside its other files, where canopy keeps them.
    """
    assert canopy_sandbox.TASK_RUNS == task_starts.RUNS_DIR
    _, slot = linked_worktree(tmp_path, "repo")
    answers = answers_dir(tmp_path, parent)
    env = {"CANOPY_ANSWERS": str(answers)}
    if role == "worker":
        env["CANOPY_GIT_OBJECTS"] = str(objects_dir(tmp_path))
    cwd = slot if role == "worker" else review_dir(tmp_path, slot)

    done = wrap(role, "true", cwd=cwd, env=env)

    assert done.ok, done.stderr
    filesystem = sandbox.only_call()["settings"]["filesystem"]
    assert str(answers) in filesystem["allowRead"]
    assert all(not str(answers).startswith(p) for p in filesystem["allowWrite"])


def test_a_chore_is_given_no_answers_directory(sandbox: Sandbox, tmp_path: Path) -> None:
    answers = answers_dir(tmp_path)

    assert wrap("chore", "true", cwd=chore_dir(tmp_path), env={"CANOPY_ANSWERS": str(answers)}).ok

    assert str(answers) not in sandbox.only_call()["settings"]["filesystem"]["allowRead"]


@pytest.mark.parametrize("place", ["relative", "outside", "named", "link", "missing"])
def test_an_answers_directory_that_is_not_a_runs_runs_nothing(sandbox: Sandbox, tmp_path: Path, place: str) -> None:
    """Anything else would let the variable open a directory of the environment's choosing to the run."""
    _, slot = linked_worktree(tmp_path, "repo")
    answers = answers_dir(tmp_path)
    bad = {
        "relative": Path(".canopy/runs/1.answers"),
        "outside": tmp_path / "1.answers",
        "named": answers.parent / "1.objects",
        "link": answers.parent / "2.answers",
        "missing": answers.parent / "3.answers",
    }[place]
    if place == "link":
        bad.symlink_to(tmp_path, target_is_directory=True)
    elif place != "missing":
        (slot / bad if place == "relative" else bad).mkdir(parents=True, exist_ok=True)
    env = {"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path)), "CANOPY_ANSWERS": str(bad)}

    done = wrap("worker", "true", cwd=slot, env=env)

    assert done.returncode == 2
    assert "CANOPY_ANSWERS is not a run's answers directory" in done.stderr
    assert not sandbox.log.exists()


def test_a_worker_reads_its_checklist_and_may_write_the_holds_marker_and_notes_in_its_own_git_directory(
    sandbox: Sandbox,
    tmp_path: Path,
) -> None:
    """The policy lets canopy's `pre-push` read the slot's list and mark its hold (DESIGN §42, TRUST_MODEL T4).

    The list is in the answers directory, which the run reads and cannot write. The marker is in the slot's own git
    directory, as `git rev-parse --absolute-git-dir` names it: a worktree's, in its primary clone's common directory,
    outside the slot's working tree. srt binds each `allowRead` path read-only after the `allowWrite` ones, so no
    entry only read may hold the marker either.
    """
    _, slot = linked_worktree(tmp_path, "repo")
    answers = answers_dir(tmp_path)
    listed = checklists.file_of(answers, "repo")
    listed.parent.mkdir()
    listed.write_text("## general-types\n\nA parameter takes the most general type its body needs.\n")
    env = {"CANOPY_GIT_OBJECTS": str(objects_dir(tmp_path)), "CANOPY_ANSWERS": str(answers)}

    done = wrap("worker", "true", cwd=slot, env=env)

    assert done.ok, done.stderr
    filesystem = sandbox.only_call()["settings"]["filesystem"]
    marker = Path(git("rev-parse", "--absolute-git-dir", cwd=slot)) / commit_hooks.HOLD_MARKER
    assert not marker.is_relative_to(slot)
    assert covered(filesystem["allowRead"], listed)
    assert not covered(filesystem["allowWrite"], listed)
    # So may its notes of the pushes after a list, beside the marker.
    for written in (marker, marker.with_name(commit_hooks.PUSHES_LOG)):
        assert covered(filesystem["allowWrite"], written)
        assert not covered(filesystem["denyWrite"], written)
        only_read = [p for p in filesystem["allowRead"] if p not in filesystem["allowWrite"]]
        assert not covered(only_read, written)


def covered(entries: Iterable[str], path: Path) -> bool:
    """Whether one of a policy's `entries`, each a path srt reads with `~` for HOME, is `path` or holds it."""
    return any(path.is_relative_to(Path(entry).expanduser()) for entry in entries)
