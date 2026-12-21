"""`canopy sandbox setup`: the templates, the pinned srt, and what needs root (docs/SANDBOX.md).

PATH holds only the commands a test puts there: small Python stubs that record their arguments, so whether bubblewrap
or npm is installed on the machine running the tests does not matter.
"""

import json
import os
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final, TypedDict
from unittest import mock

import canopy_sandbox
import pytest

from canopy.cli.main import main
from canopy.infra.procs import SubprocessRunner
from canopy.setup import sandbox
from tests.conftest import CanopyEnv, executable

#: Records its arguments and working directory, prints $FAKE_STDOUT_<NAME>, then exits with $FAKE_EXIT_<NAME>, or 0.
STUB: Final = """\
#!{python}
import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
with open({log!r}, "a") as f:
    f.write(json.dumps({{"argv": [name, *sys.argv[1:]], "cwd": os.getcwd()}}) + "\\n")
sys.stdout.write(os.environ.get("FAKE_STDOUT_" + name.upper(), ""))
sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
sys.exit(int(os.environ.get("FAKE_EXIT_" + name.upper(), "0")))
"""
#: `npm ci`: replaces node_modules, as npm does, with an srt from the lockfile that answers its version to --version.
NPM: Final = STUB.replace(
    "sys.stderr.write",
    """if sys.argv[1:2] == ["ci"] and os.environ.get("FAKE_EXIT_NPM", "0") == "0":
    import shutil
    shutil.rmtree("node_modules", ignore_errors=True)
    lock = json.loads(Path("package-lock.json").read_text())
    version = lock["packages"]["node_modules/@anthropic-ai/sandbox-runtime"]["version"]
    srt = Path("node_modules/.bin/srt")
    srt.parent.mkdir(parents=True)
    srt.write_text("#!{python}\\nprint(" + repr(version) + ")\\n")
    srt.chmod(0o755)
sys.stderr.write""",
)
LINUX_COMMANDS: Final = ("bwrap", "socat", "rg", "npm", "canopy-sandbox")
#: What os-release says on Ubuntu, of what setup reads.
UBUNTU: Final = {"ID": "ubuntu", "ID_LIKE": "debian"}


class Call(TypedDict):
    """One run of a stub."""

    argv: list[str]
    cwd: str


@dataclass(frozen=True)
class Machine:
    """The machine the stubs play.

    The stubs' directory, which is all of PATH, the log of what they were run with, the user's id, uname, whether
    its kernel lacks IPv6, and its os-release.
    """

    bin: Path
    log: Path
    geteuid: mock.NonCallableMock
    uname: mock.NonCallableMock
    ipv6_missing: mock.NonCallableMock
    os_release: mock.NonCallableMock

    def install(self, *names: str) -> None:
        for name in names:
            path = self.bin / name
            executable(path, (NPM if name == "npm" else STUB).format(python=sys.executable, log=str(self.log)))

    def calls(self, name: str) -> list[Call]:
        if not self.log.exists():
            return []
        calls: list[Call] = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [c for c in calls if c["argv"][0] == name]


@pytest.fixture
def machine(canopy_env: CanopyEnv, tmp_path: Path) -> Iterator[Machine]:
    """An x86_64 Ubuntu machine with IPv6 and nothing installed, run by a user not root, with HOME in `canopy_env`."""
    assert canopy_env.home.is_dir()
    (tmp_path / "bin").mkdir()
    with (
        mock.patch.dict(os.environ, {"PATH": str(tmp_path / "bin")}),
        mock.patch.object(os, "geteuid", autospec=True, return_value=1000) as geteuid,
        mock.patch.object(os, "uname", autospec=True, return_value=uname("x86_64")) as host,
        mock.patch.object(canopy_sandbox, "ipv6_missing", autospec=True, return_value=False) as ipv6_missing,
        mock.patch.object(sandbox, "freedesktop_os_release", autospec=True, return_value=UBUNTU) as os_release,
    ):
        yield Machine(tmp_path / "bin", tmp_path / "calls.jsonl", geteuid, host, ipv6_missing, os_release)


def uname(machine: str) -> os.uname_result:
    return os.uname_result(("Linux", "host", "6.8.0", "#1 SMP", machine))


def runtime(canopy_env: CanopyEnv) -> Path:
    return canopy_env.home / ".local" / "share" / "canopy" / "sandbox-runtime"


def test_setup_installs_what_it_can_and_keeps_it_on_the_next_run(machine: Machine, canopy_env: CanopyEnv) -> None:
    machine.install(*LINUX_COMMANDS)

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    assert report.todo == []
    templates = canopy_env.home / ".config" / "canopy" / "sandbox"
    # The overlay alone: each run reads the template canopy ships for its role, so a fix to one reaches it.
    assert report.written == [templates / canopy_sandbox.OVERLAY]
    assert templates.stat().st_mode & 0o777 == 0o700
    assert report.written[0].read_text() == (canopy_sandbox.TEMPLATES / canopy_sandbox.OVERLAY).read_text()
    version = sandbox.pinned_version()
    assert report.runtime == f"installed srt {version} in {runtime(canopy_env)}"
    [npm] = machine.calls("npm")[-1:]
    assert npm == {"argv": list(sandbox.NPM_CI), "cwd": str(runtime(canopy_env))}
    lock = canopy_sandbox.RUNTIME_SPEC / "package-lock.json"
    assert (runtime(canopy_env) / "package-lock.json").read_bytes() == lock.read_bytes()
    assert (runtime(canopy_env) / sandbox.INSTALLED_LOCK).read_bytes() == lock.read_bytes()
    assert machine.calls("bwrap")[-1]["argv"] == list(sandbox.USERNS_PROBE)

    again = sandbox.run_setup(SubprocessRunner(), "linux")

    assert (again.written, again.kept, again.todo) == ([], report.written, [])
    assert again.runtime == f"kept    srt {version} in {runtime(canopy_env)}"
    assert [c for c in machine.calls("npm") if c["argv"][1:2] == ["ci"]] == [npm]


def test_a_template_already_there_is_kept_as_it_is(machine: Machine, canopy_env: CanopyEnv) -> None:
    machine.install(*LINUX_COMMANDS)
    mine = canopy_env.home / ".config" / "canopy" / "sandbox" / "worker.json"
    mine.parent.mkdir(parents=True)
    mine.write_text('{"edited": true}')

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    assert mine in report.kept
    assert mine.read_text() == '{"edited": true}'


def test_a_template_kept_that_lets_a_run_write_the_operators_caches_is_to_be_changed(
    machine: Machine,
    canopy_env: CanopyEnv,
) -> None:
    """Templates from before `@CACHE@` let a worker write `~/.cache/opencode`, which the overseer runs code from."""
    machine.install(*LINUX_COMMANDS)
    templates = canopy_env.home / ".config" / "canopy" / "sandbox"
    templates.mkdir(parents=True)
    old = json.loads((canopy_sandbox.TEMPLATES / "worker.json").read_text())
    uv = str(canopy_env.home / ".cache" / "uv")
    every_roles = "~/.cache/canopy/sandbox/"
    old["filesystem"]["allowWrite"] = [
        "@TMPDIR@",
        "@DATA@",
        "~/.cache/opencode",
        uv,
        every_roles,
        "~/.cache/canopy/sandbox/x",
    ]
    (templates / "worker.json").write_text(json.dumps(old))

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = report.todo
    paths = f"~/.cache/opencode, {uv}, {every_roles}:"
    assert todo.startswith(f"{templates / 'worker.json'} lets a sandboxed run write {paths}")
    assert "add @CACHE@" in todo


@pytest.mark.parametrize("role", ["worker", "chore", "review"])
def test_a_template_kept_that_names_the_operators_opencode_data_is_to_be_changed(
    machine: Machine,
    canopy_env: CanopyEnv,
    role: str,
) -> None:
    """Templates from before `@DATA@` let a run write the operator's OpenCode data, and gave it none of its own.

    That is `~/.local/share/opencode`, whose logins and config the operator's OpenCode acts on.
    """
    machine.install(*LINUX_COMMANDS)
    templates = canopy_env.home / ".config" / "canopy" / "sandbox"
    templates.mkdir(parents=True)
    old = json.loads((canopy_sandbox.TEMPLATES / f"{role}.json").read_text())
    for key in ("allowRead", "allowWrite"):
        entries = old["filesystem"][key]
        entries[entries.index("@DATA@")] = "~/.local/share/opencode"
    old["filesystem"]["allowRead"].append(str(canopy_env.home / ".local" / "share" / "opencode" / "auth.json"))
    (templates / f"{role}.json").write_text(json.dumps(old))

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = report.todo
    auth = canopy_env.home / ".local" / "share" / "opencode" / "auth.json"
    assert todo.startswith(f"{templates / f'{role}.json'} lets a sandboxed run read ~/.local/share/opencode, {auth}:")
    assert "add @DATA@ to\nboth" in todo


def test_a_template_kept_that_lets_a_run_read_a_directory_with_a_credential_is_to_be_changed(
    machine: Machine,
    canopy_env: CanopyEnv,
) -> None:
    """Templates before #2313 named `~/.cargo` and `~/.config/git` whole, and srt's allowRead outranks its denyRead."""
    machine.install(*LINUX_COMMANDS)
    templates = canopy_env.home / ".config" / "canopy" / "sandbox"
    templates.mkdir(parents=True)
    old = json.loads((canopy_sandbox.TEMPLATES / "worker.json").read_text())
    old["filesystem"]["allowRead"] += [
        "~/.cargo",
        str(canopy_env.home / ".config" / "git"),
        "~/.config/git/credentials",
    ]
    # What srt lets a run write it lets it read, and a path is the same however it is spelled.
    old["filesystem"]["allowWrite"] += ["~/.local/../.cargo/"]
    (templates / "worker.json").write_text(json.dumps(old))

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = report.todo
    git_dir = canopy_env.home / ".config" / "git"
    assert todo.startswith(
        f"{templates / 'worker.json'} lets a sandboxed run read ~/.cargo, {git_dir}, ~/.local/../.cargo/, and "
        "with them "
        "~/.cargo/credentials.toml, ~/.config/git/credentials:",
    )


def test_the_shipped_templates_name_no_directory_with_a_credential(machine: Machine, canopy_env: CanopyEnv) -> None:
    """Kept whole, as setup copied them before the overlay: each is said to miss canopy's fixes, none to change."""
    machine.install(*LINUX_COMMANDS)
    templates = canopy_env.home / ".config" / "canopy" / "sandbox"
    templates.mkdir(parents=True)
    for role in canopy_sandbox.ROLES:
        shutil.copy(canopy_sandbox.TEMPLATES / f"{role}.json", templates)

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    overlay = templates / canopy_sandbox.OVERLAY
    whole = [templates / f"{r}.json" for r in canopy_sandbox.ROLES]
    assert (report.written, report.kept, report.todo) == ([overlay], whole, [])
    assert [n for n in report.notes if "whole template" in n] == [
        sandbox.WHOLE_TEMPLATE.format(template=path, overlay=overlay) for path in whole
    ]


@pytest.mark.parametrize("key", ["allowRead", "allowWrite"])
def test_a_template_kept_without_the_runs_own_data_is_to_be_changed(
    machine: Machine,
    canopy_env: CanopyEnv,
    key: str,
) -> None:
    """Without `@DATA@`, the run's OpenCode cannot reach the data directory the wrapper copies the logins into."""
    machine.install(*LINUX_COMMANDS)
    templates = canopy_env.home / ".config" / "canopy" / "sandbox"
    templates.mkdir(parents=True)
    old = json.loads((canopy_sandbox.TEMPLATES / "chore.json").read_text())
    old["filesystem"][key].remove("@DATA@")
    (templates / "chore.json").write_text(json.dumps(old))
    shutil.copy(canopy_sandbox.TEMPLATES / "setup.json", templates)  # setup runs no OpenCode, and needs none

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = report.todo
    assert todo.startswith(f"{templates / 'chore.json'} leaves @DATA@ out of its allowRead or allowWrite")


def test_a_lockfile_that_changed_is_installed_again(machine: Machine, canopy_env: CanopyEnv) -> None:
    machine.install(*LINUX_COMMANDS)
    sandbox.run_setup(SubprocessRunner(), "linux")
    (runtime(canopy_env) / sandbox.INSTALLED_LOCK).write_text("{}")

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    assert report.runtime.startswith("installed srt")
    assert len([c for c in machine.calls("npm") if c["argv"][1:2] == ["ci"]]) == 2


def test_an_install_that_failed_is_tried_again_though_its_lockfile_is_in_place(
    machine: Machine,
    canopy_env: CanopyEnv,
) -> None:
    """A new canopy's lockfile, copied in before npm ci failed, beside the srt an older canopy installed."""
    machine.install(*LINUX_COMMANDS)
    sandbox.run_setup(SubprocessRunner(), "linux")
    (runtime(canopy_env) / sandbox.INSTALLED_LOCK).write_text("{}")  # what an older canopy installed
    with mock.patch.dict(os.environ, {"FAKE_EXIT_NPM": "1"}):
        failed = sandbox.run_setup(SubprocessRunner(), "linux")
    assert (runtime(canopy_env) / "package-lock.json").is_file()
    assert (runtime(canopy_env) / "node_modules" / ".bin" / "srt").is_file()

    again = sandbox.run_setup(SubprocessRunner(), "linux")

    assert failed.todo[0].startswith("npm could not install srt")
    assert again.runtime.startswith("installed srt")
    assert len([c for c in machine.calls("npm") if c["argv"][1:2] == ["ci"]]) == 3


def test_what_is_missing_is_said_and_nothing_else_is_tried(machine: Machine, canopy_env: CanopyEnv) -> None:
    machine.install("bwrap", "canopy-sandbox")

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    assert [t.split(". ")[0] for t in report.todo] == [
        f"npm is not on PATH, so srt {sandbox.pinned_version()} is not installed",
        "srt needs socat, ripgrep",
    ]
    assert "sudo apt-get install socat ripgrep" in report.todo[1]
    assert report.runtime == ""
    assert not runtime(canopy_env).exists()


@pytest.mark.parametrize(
    ("release", "install"),
    [
        ({"ID": "fedora"}, "Install them:\n    sudo dnf install socat ripgrep"),
        ({"ID": "rocky", "ID_LIKE": "rhel centos fedora"}, "Install them:\n    sudo dnf install socat ripgrep"),
        ({"ID": "arch"}, "Install them:\n    sudo pacman -S socat ripgrep"),
        ({"ID": "opensuse-tumbleweed", "ID_LIKE": "opensuse suse"}, "Install them:\n    sudo zypper install socat"),
        ({"ID": "alpine"}, "Install them:\n    sudo apk add socat ripgrep"),
        ({"ID": "linuxmint", "ID_LIKE": "ubuntu debian"}, "Install them:\n    sudo apt-get install socat ripgrep"),
        ({"ID": "nixos"}, "Install them with your package manager, such as:\n    sudo apt-get install socat"),
        (OSError("no os-release"), "Install them with your package manager, such as:\n    sudo apt-get install"),
    ],
)
def test_what_is_missing_is_installed_by_the_distributions_own_package_manager(
    machine: Machine,
    release: dict[str, str] | OSError,
    install: str,
) -> None:
    machine.install("bwrap", "npm", "canopy-sandbox")
    machine.os_release.side_effect = release if isinstance(release, OSError) else None
    machine.os_release.return_value = release

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = [t for t in report.todo if t.startswith("srt needs socat, ripgrep. ")]
    assert install in todo


def test_a_failed_npm_install_is_reported(machine: Machine) -> None:
    machine.install(*LINUX_COMMANDS)
    with mock.patch.dict(os.environ, {"FAKE_EXIT_NPM": "1", "FAKE_STDERR": "npm error 404 Not Found\n"}):
        report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = report.todo
    assert todo.startswith(f"npm could not install srt {sandbox.pinned_version()}")
    assert todo.endswith("npm error 404 Not Found")


@pytest.mark.parametrize(
    ("restricted", "profile", "says"),
    [
        ("1", None, "AppArmor restricts unprivileged ones"),
        ("0", None, "no userns"),
        ("1", "loaded", "bwrap-userns-restrict profile denies every"),
        ("0", "loaded", "bwrap-userns-restrict profile denies every"),
        ("1", "disabled", "AppArmor restricts unprivileged ones"),
    ],
)
def test_bubblewrap_that_cannot_make_a_sandbox_says_why(
    machine: Machine,
    tmp_path: Path,
    restricted: str,
    profile: str | None,
    says: str,
) -> None:
    """Ubuntu 24.04 restricts user namespaces by a sysctl; 26.04 also by a profile for bwrap, which the fix disables."""
    machine.install(*LINUX_COMMANDS)
    setting = tmp_path / "apparmor_restrict_unprivileged_userns"
    setting.write_text(f"{restricted}\n")
    apparmor = tmp_path / "apparmor.d"
    (apparmor / "disable").mkdir(parents=True)
    if profile is not None:
        (apparmor / "bwrap-userns-restrict").touch()
    if profile == "disabled":
        (apparmor / "disable" / "bwrap-userns-restrict").symlink_to(apparmor / "bwrap-userns-restrict")
    with (
        mock.patch.object(sandbox, "APPARMOR_USERNS", setting),
        mock.patch.object(sandbox, "BWRAP_PROFILE", apparmor / "bwrap-userns-restrict"),
        mock.patch.object(sandbox, "BWRAP_PROFILE_DISABLED", apparmor / "disable" / "bwrap-userns-restrict"),
        mock.patch.dict(os.environ, {"FAKE_EXIT_BWRAP": "1", "FAKE_STDERR": "bwrap: no userns\n"}),
    ):
        report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = [t for t in report.todo if "bubblewrap" in t]
    assert says in todo
    lifts = "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0" in todo
    assert lifts is (restricted == "1" or profile == "loaded")
    assert ("sudo apparmor_parser -R" in todo) is (profile == "loaded")


@pytest.mark.parametrize(
    ("says", "too_old"),
    [("bubblewrap 0.4.0\n", "0.4.0"), ("0.5\n", None), ("bubblewrap 0.9.0\n", None)],
)
def test_a_bubblewrap_older_than_srt_fully_supports_is_to_be_upgraded(
    machine: Machine,
    says: str,
    too_old: str | None,
) -> None:
    machine.install(*LINUX_COMMANDS)
    with mock.patch.dict(os.environ, {"FAKE_STDOUT_BWRAP": says}):
        report = sandbox.run_setup(SubprocessRunner(), "linux")

    if too_old is None:
        assert report.todo == []
        return
    [todo] = report.todo
    assert todo.startswith(f"bubblewrap {too_old} is older than 0.5.0, the oldest srt fully supports.")
    assert "Install\nbubblewrap 0.5.0 or later" in todo


def test_a_machine_srt_has_no_seccomp_filter_for_is_said(machine: Machine) -> None:
    machine.install(*LINUX_COMMANDS)
    machine.uname.return_value = uname("riscv64")

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    [todo] = report.todo
    assert todo.startswith("srt has no seccomp filter for riscv64, only for x86_64 and aarch64.")
    assert "SSH agent" in todo


def test_a_kernel_without_ipv6_is_noted_and_left_to_the_wrapper(machine: Machine) -> None:
    machine.install(*LINUX_COMMANDS)
    machine.ipv6_missing.return_value = True

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    assert report.notes == [sandbox.NO_IPV6]
    assert report.todo == []


def test_macos_needs_ripgrep_and_no_bubblewrap(machine: Machine) -> None:
    machine.install("npm", "canopy-sandbox")
    machine.uname.return_value = uname("arm64")  # macOS's name for it, which needs no seccomp filter
    machine.ipv6_missing.return_value = True  # srt runs no socat bridge there

    report = sandbox.run_setup(SubprocessRunner(), "darwin")

    assert report.todo == ["srt needs ripgrep: brew install ripgrep"]
    assert report.notes == []
    assert machine.calls("bwrap") == []


def test_root_and_an_install_without_the_wrapper_on_path_are_told_what_to_do(machine: Machine) -> None:
    machine.install("bwrap", "socat", "rg", "npm")
    machine.geteuid.return_value = 0

    report = sandbox.run_setup(SubprocessRunner(), "linux")

    assert report.todo == [mock.ANY, sandbox.WRAPPER_MISSING]
    assert report.todo[0].startswith("canopy is running as root")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the command checks the machine it runs on")
def test_the_command_prints_what_it_did_and_the_line_that_turns_the_sandbox_on(
    machine: Machine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    machine.install(*LINUX_COMMANDS)

    assert main(["sandbox", "setup"]) == 0
    out = capsys.readouterr().out
    assert "wrote   " in out
    assert "installed srt" in out
    assert "To do" not in out
    assert "Note" not in out
    assert "  [runtime]\n  sandbox = true\n" in out

    machine.ipv6_missing.return_value = True
    assert main(["sandbox", "setup"]) == 0
    assert f"\nNote: {sandbox.NO_IPV6}\n" in capsys.readouterr().out

    (machine.bin / "rg").unlink()
    assert main(["sandbox", "setup"]) == 1
    assert "To do: srt needs ripgrep" in capsys.readouterr().out
