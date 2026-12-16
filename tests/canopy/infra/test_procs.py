import contextlib
import gc
import json
import os
import signal
import sys
import time
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.infra import lock, procs, tracing
from canopy.infra.procs import CommandNotFoundError, ProcError, SubprocessRunner
from tests.canopy.helpers import spans
from tests.conftest import executable


def test_captures_stdout_and_exit_code(agent_log: Path) -> None:
    with mock.patch.dict(os.environ, {"FAKE_AGENT_RESULT": '{"status":"failed"}', "FAKE_AGENT_EXIT": "7"}):
        result = SubprocessRunner().run(["agent", "hello"])
    assert result.args == ("agent", "hello")
    assert result.returncode == 7
    assert not result.ok
    assert not result.timed_out
    assert result.stdout.splitlines()[-1] == '{"status":"failed"}'


def test_runs_in_cwd_with_merged_env(agent_log: Path, tmp_path: Path) -> None:
    workdir = tmp_path / "slot"
    workdir.mkdir()
    result = SubprocessRunner().run(["agent"], cwd=workdir, env={"FAKE_AGENT_RESULT": "last"})
    assert result.ok
    assert result.stdout.splitlines()[-1] == "last"
    # FAKE_AGENT_LOG came from the inherited environment, FAKE_AGENT_RESULT from `env`.
    assert json.loads(agent_log.read_text())["cwd"] == str(workdir)


def test_a_child_given_a_cwd_gets_a_pwd_naming_it(tmp_path: Path) -> None:
    # OpenCode runs its tools in $PWD, not its working directory, so a stale inherited PWD misplaces a worker's edits.
    # `env` prints PWD as given; a shell would correct it and hide the bug.
    with mock.patch.dict(os.environ, {"PWD": "/somewhere/else"}):
        workdir = tmp_path / "slot"
        workdir.mkdir()
        for env in (None, {"EXTRA": "1"}):
            result = SubprocessRunner().run(["env"], cwd=workdir, env=env)
            assert f"PWD={workdir}" in result.stdout.splitlines()
        log = tmp_path / "spawn.log"
        pid = SubprocessRunner().spawn(["env"], cwd=workdir, log_path=log)
        # `spawn` drops its Popen, whose `__del__` reaps the child if it has already exited, as `env` may have.
        with contextlib.suppress(ChildProcessError):
            os.waitpid(pid, 0)
        assert f"PWD={workdir}" in log.read_text().splitlines()


def test_timeout_kills_and_keeps_partial_output(agent_log: Path) -> None:
    started = time.monotonic()
    with mock.patch.dict(os.environ, {"FAKE_AGENT_SLEEP": "30"}):
        result = SubprocessRunner().run(["agent"], timeout=0.5)
    assert time.monotonic() - started < 10
    assert result.timed_out
    assert not result.ok
    assert "fake agent: starting" in result.stdout
    assert "nothing to do" not in result.stdout


def test_timeout_leaves_no_descendant_behind(tmp_path: Path) -> None:
    """A wrapper's children die with it: what a sandbox prefix starts is in the group a timeout kills."""
    # The grandchild holds a FIFO's write end, not the run's pipes, so a survivor shows up here rather than hang the
    # run. Its reader sees EOF only once every writer has exited: unlike asking after a pid, that cannot mistake a
    # reused pid or an unreaped zombie for a survivor.
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
    # The grandchild says its pid, so a failure can say what state it was left in.
    script = f"sh -c 'echo $$; exec sleep 30' > {fifo} 2> /dev/null & wait"

    def read() -> bytes | None:
        """What the FIFO holds: None while a writer is open with nothing written, b"" once none is."""
        with contextlib.suppress(BlockingIOError):
            return os.read(reader, 64)
        return None

    said: list[bytes] = []

    def await_grandchild(_pid: int) -> None:
        # The timeout starts after this returns, so on a loaded machine it cannot kill the shell before the grandchild
        # has said its pid. Until a writer opens the FIFO, a read sees no writer and returns b"" too.
        deadline = time.monotonic() + 10
        while not said and time.monotonic() < deadline:
            if line := read():
                said.append(line)
            time.sleep(0.01)

    try:
        result = SubprocessRunner().run(["sh", "-c", script], timeout=0.5, on_start=await_grandchild)
        assert result.timed_out
        [grandchild] = (int(line) for line in said)
        deadline = time.monotonic() + 5
        while (left := read()) != b"" and time.monotonic() < deadline:
            time.sleep(0.05)
        assert left == b"", f"grandchild {grandchild} outlived the timeout: {_stat(grandchild)}"
    finally:
        os.close(reader)


def _stat(pid: int) -> str:
    """What /proc says of `pid`: its state, parent, and group, which follow its parenthesized command name."""
    try:
        state, parent, group = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[:3]
    except OSError as e:
        return f"no /proc entry ({e.strerror})"
    return f"state {state}, parent {parent}, group {group}"


def test_stdin_is_passed(fakes_on_path: Path, tmp_path: Path) -> None:
    script = tmp_path / "echo-stdin"
    executable(script, "#!/bin/sh\ncat\n")
    result = SubprocessRunner().run([str(script)], stdin="the attention diff\n")
    assert result.ok
    assert result.stdout == "the attention diff\n"


def test_missing_command_raises(tmp_path: Path) -> None:
    with pytest.raises(CommandNotFoundError, match="command not found"):
        SubprocessRunner().run([str(tmp_path / "no-such-command")])


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches any directory")
def test_missing_command_behind_an_unsearchable_path_dir_is_not_found(tmp_path: Path) -> None:
    # exec reports EACCES, not ENOENT, when a PATH directory cannot be searched, as on WSL.
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o000)
    try:
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([str(locked), str(tmp_path)])}):
            with pytest.raises(CommandNotFoundError, match="command not found: no-such-command"):
                SubprocessRunner().run(["no-such-command"])
            script = tmp_path / "not-executable"
            script.write_text("#!/bin/sh\n")
            with pytest.raises(CommandNotFoundError, match="command not executable: not-executable"):
                SubprocessRunner().run(["not-executable"])
        # Relative and empty PATH entries resolve against the child's cwd, as exec resolves them.
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin" / "relative-tool").write_text("#!/bin/sh\n")
        (tmp_path / "cwd-tool").write_text("#!/bin/sh\n")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([str(locked), "bin", ""])}):
            for name in ("relative-tool", "cwd-tool"):
                with pytest.raises(CommandNotFoundError, match=f"command not executable: {name}"):
                    SubprocessRunner().run([name], cwd=tmp_path)
    finally:
        locked.chmod(0o700)


def test_missing_cwd_is_not_reported_as_missing_command(agent_log: Path, tmp_path: Path) -> None:
    with pytest.raises(ProcError, match="working directory") as exc:
        SubprocessRunner().run(["agent"], cwd=tmp_path / "gone")
    assert not isinstance(exc.value, CommandNotFoundError)


def test_an_argument_past_the_systems_limit_says_how_long_it_is(agent_log: Path) -> None:
    with pytest.raises(ProcError, match="too long to start agent: its longest argument is 200,000 bytes, its env"):
        SubprocessRunner().run(["agent", "x" * 200_000])


def test_on_start_gets_the_pid_that_leads_the_group(agent_log: Path) -> None:
    started: list[int] = []
    assert SubprocessRunner().run(["agent"], on_start=started.append).ok
    [pid] = started
    assert pid != os.getpid()
    assert not procs.alive(pid)


def test_an_interrupted_run_kills_its_child_and_closes_its_pipes() -> None:
    """A Ctrl-C or SIGTERM mid-run reaches the caller, with the child's group killed and nothing left open."""
    pids: list[int] = []

    def interrupt(pid: int) -> None:
        pids.append(pid)
        raise KeyboardInterrupt

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(KeyboardInterrupt):
            SubprocessRunner().run(["sleep", "30"], on_start=interrupt)
        gc.collect()
    assert not procs.alive(pids[0])
    assert [str(w.message) for w in caught if issubclass(w.category, ResourceWarning)] == []


def test_on_line_gets_each_line_of_stdout_as_it_is_printed(tmp_path: Path) -> None:
    """The child waits for a file `on_line` makes on its first line: it ends only if lines arrive before it does."""
    flag = tmp_path / "flag"
    script = f"echo one; echo noise >&2; while [ ! -e {flag} ]; do sleep 0.01; done; printf 'two\\nthree'"
    seen: list[str] = []

    def on_line(line: str) -> None:
        seen.append(line)
        flag.touch()

    result = SubprocessRunner().run(["sh", "-c", script], timeout=10, on_line=on_line)
    assert result.ok
    assert seen == ["one\n", "two\n", "three"]
    assert (result.stdout, result.stderr) == ("one\ntwo\nthree", "noise\n")


def test_on_line_with_stdin_and_a_timeout(tmp_path: Path) -> None:
    seen: list[str] = []
    result = SubprocessRunner().run(["sh", "-c", "cat; sleep 30"], stdin="the diff\n", timeout=0.5, on_line=seen.append)
    assert result.timed_out
    assert not result.ok
    assert seen == ["the diff\n"]
    assert result.stdout == "the diff\n"


def test_an_on_line_that_raises_kills_the_child_and_closes_its_pipes() -> None:
    pids: list[int] = []

    def on_line(_line: str) -> None:
        raise KeyboardInterrupt

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(KeyboardInterrupt):
            SubprocessRunner().run(["sh", "-c", "echo hi; exec sleep 30"], on_start=pids.append, on_line=on_line)
        gc.collect()
    assert not procs.alive(pids[0])
    assert [str(w.message) for w in caught if issubclass(w.category, ResourceWarning)] == []


def test_on_err_line_gets_each_line_of_stderr_as_it_is_printed_a_carriage_return_ending_one(tmp_path: Path) -> None:
    """The child waits for a file `on_err_line` makes on its first line, as `on_line`'s test does."""
    flag = tmp_path / "flag"
    script = (
        f"echo one >&2; echo out; while [ ! -e {flag} ]; do sleep 0.01; done; "
        "printf 'two  1%%\\rtwo 100%%\\r\\nthree' >&2"
    )
    seen: list[str] = []

    def on_err_line(line: str) -> None:
        seen.append(line)
        flag.touch()

    result = SubprocessRunner().run(["sh", "-c", script], timeout=10, on_err_line=on_err_line)
    assert result.ok
    assert seen == ["one\n", "two  1%\n", "two 100%\n", "three"]
    assert (result.stdout, result.stderr) == ("out\n", "one\ntwo  1%\ntwo 100%\nthree")


def test_on_line_and_on_err_line_each_get_their_own_pipe() -> None:
    out: list[str] = []
    err: list[str] = []
    script = "echo a; echo b >&2; echo c; echo d >&2"
    result = SubprocessRunner().run(["sh", "-c", script], on_line=out.append, on_err_line=err.append)
    assert (out, err) == (["a\n", "c\n"], ["b\n", "d\n"])
    assert (result.stdout, result.stderr) == ("a\nc\n", "b\nd\n")


def test_on_err_line_with_a_timeout_keeps_what_was_printed_before_the_kill() -> None:
    seen: list[str] = []
    result = SubprocessRunner().run(
        ["sh", "-c", "echo partial >&2; exec sleep 30"],
        timeout=0.5,
        on_err_line=seen.append,
    )
    assert result.timed_out
    assert seen == ["partial\n"]
    assert result.stderr == "partial\n"


def test_a_child_that_prints_nothing_for_its_idle_timeout_is_killed_as_stalled() -> None:
    """Its group goes, as at a timeout, and the line it printed before the kill still reaches `on_line`."""
    pids: list[int] = []
    seen: list[str] = []
    started = time.monotonic()
    result = SubprocessRunner().run(
        ["sh", "-c", "echo hello; exec sleep 30"],
        timeout=30,
        idle_timeout=0.5,
        on_start=pids.append,
        on_line=seen.append,
    )
    assert time.monotonic() - started < 10
    assert (result.stalled, result.timed_out, result.ok) == (True, True, False)
    assert result.killed == " (stalled)"
    assert seen == ["hello\n"]
    assert not procs.alive(pids[0])
    assert result.longest_quiet is not None
    assert result.longest_quiet >= 0.5


def test_a_child_that_keeps_printing_outlasts_its_idle_timeout_and_ends_at_its_timeout() -> None:
    seen: list[str] = []
    result = SubprocessRunner().run(
        ["sh", "-c", "while true; do echo tick; sleep 0.05; done"],
        timeout=1.5,
        idle_timeout=0.5,
        on_line=seen.append,
    )
    assert (result.timed_out, result.stalled) == (True, False)
    assert result.killed == " (timed out)"
    # Ticks went on well past the idle timeout.
    assert len(seen) > 10
    assert result.longest_quiet is not None
    assert result.longest_quiet < 0.5


def test_a_streamed_run_measures_its_longest_silence() -> None:
    result = SubprocessRunner().run(["sh", "-c", "echo a; sleep 0.3; echo b"], timeout=10, on_line=lambda _: None)
    assert result.ok
    assert not result.stalled
    assert result.longest_quiet is not None
    assert 0.25 <= result.longest_quiet < 5
    # A run that streamed nothing measures nothing.
    assert SubprocessRunner().run(["true"]).longest_quiet is None


def test_a_callback_that_raises_stop_ends_the_child_as_a_timeout_with_its_reason() -> None:
    """The group goes, the result says why, and lines printed before the kill still reach the callback."""
    pids: list[int] = []
    seen: list[str] = []

    def take(line: str) -> None:
        seen.append(line)
        if line == "two\n":
            raise procs.Stop("enough")

    started = time.monotonic()
    result = SubprocessRunner().run(
        ["sh", "-c", "echo one; echo two; echo three; exec sleep 30"],
        timeout=30,
        on_start=pids.append,
        on_line=take,
    )
    assert time.monotonic() - started < 10
    assert (result.stopped, result.timed_out, result.stalled, result.ok) == ("enough", True, False, False)
    assert result.killed == " (stopped)"
    assert seen[:2] == ["one\n", "two\n"]
    assert not procs.alive(pids[0])


def test_idle_timeout_is_only_with_a_streamed_pipe() -> None:
    with pytest.raises(ValueError, match="idle_timeout"):
        SubprocessRunner().run(["true"], idle_timeout=1)


def test_a_streamed_line_that_is_not_utf8_is_passed_on_with_replacement_characters() -> None:
    """A byte the encoding cannot decode, as a remote's message may hold, neither stops the reader nor hangs the run."""
    out: list[str] = []
    err: list[str] = []
    script = r"printf 'ok\377\n'; printf 'remote: \377\376 bad\nafter\n' >&2"
    result = SubprocessRunner().run(["sh", "-c", script], timeout=10, on_line=out.append, on_err_line=err.append)
    assert result.ok
    assert out == ["ok�\n"]
    assert err == ["remote: �� bad\n", "after\n"]
    assert result.stderr == "remote: �� bad\nafter\n"


def test_on_err_line_is_not_with_stdout_to_file_or_max_stdout() -> None:
    with pytest.raises(ValueError, match="on_err_line"):
        SubprocessRunner().run(["true"], on_err_line=print, stdout_to_file=True)
    with pytest.raises(ValueError, match="on_err_line"):
        SubprocessRunner().run(["true"], on_err_line=print, max_stdout=1)


#: A child that writes as a runtime built on Bun does: one write that does not wait for a full pipe to drain, then exit.
WRITES_ONCE: Final = """
import contextlib, os, sys
os.set_blocking(1, False)
with contextlib.suppress(BlockingIOError):
    os.write(1, b"x" * 200_000)
sys.stderr.write("done\\n")
"""


def test_stdout_to_file_keeps_what_a_full_pipe_would_lose() -> None:
    piped = SubprocessRunner().run([sys.executable, "-c", WRITES_ONCE])
    assert len(piped.stdout) < 200_000
    result = SubprocessRunner().run([sys.executable, "-c", WRITES_ONCE], stdout_to_file=True)
    assert result.ok
    assert (result.stdout, result.stderr) == ("x" * 200_000, "done\n")


def test_stdout_to_file_keeps_what_was_written_before_a_timeout() -> None:
    result = SubprocessRunner().run(["sh", "-c", "echo partial; exec sleep 30"], timeout=0.5, stdout_to_file=True)
    assert result.timed_out
    assert result.stdout == "partial\n"


def test_stdout_to_file_is_not_streamed_line_by_line() -> None:
    with pytest.raises(ValueError, match="on_line"):
        SubprocessRunner().run(["true"], on_line=print, stdout_to_file=True)


#: A child that prints far more than a bounded read keeps, on stdout in many writes, then says on stderr it finished.
PRINTS_MUCH: Final = """
import sys
for _ in range(64):
    sys.stdout.write("y" * 65_536)
sys.stdout.flush()
sys.stderr.write("finished\\n")
"""


def test_max_stdout_keeps_the_start_of_stdout_and_lets_the_child_run_to_its_end() -> None:
    result = SubprocessRunner().run([sys.executable, "-c", PRINTS_MUCH], stdin="ignored", max_stdout=100_001)
    assert result.ok
    assert (result.stdout, result.stderr) == ("y" * 100_001, "finished\n")


def test_max_stdout_keeps_all_of_a_short_output() -> None:
    assert SubprocessRunner().run(["printf", "short"], max_stdout=100).stdout == "short"


def test_max_stdout_keeps_what_was_written_before_a_timeout() -> None:
    result = SubprocessRunner().run(["sh", "-c", "echo partial; exec sleep 30"], timeout=0.5, max_stdout=4)
    assert result.timed_out
    assert result.stdout == "part"


def test_max_stdout_reads_its_own_pipe() -> None:
    with pytest.raises(ValueError, match="max_stdout"):
        SubprocessRunner().run(["true"], max_stdout=1, on_line=print)
    with pytest.raises(ValueError, match="max_stdout"):
        SubprocessRunner().run(["true"], max_stdout=1, stdout_to_file=True)


def test_spawn_detaches_and_logs(agent_log: Path, tmp_path: Path) -> None:
    log = tmp_path / "run.log"
    with mock.patch.dict(os.environ, {"FAKE_AGENT_RESULT": "spawned result"}):
        pid = SubprocessRunner().spawn(["agent", "x"], cwd=tmp_path, log_path=log)
    assert os.getpgid(pid) == pid  # its own session, so its own group
    deadline = time.monotonic() + 10
    while procs.alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not procs.alive(pid)
    assert log.read_text().splitlines()[-1] == "spawned result"
    assert log.stat().st_mode & 0o777 == 0o600
    assert json.loads(agent_log.read_text())["cwd"] == str(tmp_path)


def test_spawn_missing_command(tmp_path: Path) -> None:
    with pytest.raises(CommandNotFoundError):
        SubprocessRunner().spawn([str(tmp_path / "nope")], cwd=tmp_path, log_path=tmp_path / "log")


def test_alive_and_kill_group(agent_log: Path, tmp_path: Path) -> None:
    assert procs.alive(os.getpid())
    assert not procs.alive(0)
    assert not procs.alive(4_194_305)
    assert not procs.kill_group(4_194_305)
    assert not procs.kill_group(1)
    with mock.patch.dict(os.environ, {"FAKE_AGENT_SLEEP": "30"}):
        pid = SubprocessRunner().spawn(["agent"], cwd=tmp_path, log_path=tmp_path / "log")
    assert procs.alive(pid)
    assert procs.kill_group(pid)
    deadline = time.monotonic() + 10
    while procs.alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not procs.alive(pid)  # the zombie was reaped, not counted as alive


def test_alive_ignores_zombies_it_cannot_reap(agent_log: Path, tmp_path: Path) -> None:
    # A zombie that is not this process's child, as a killed `_run` leaves when nothing reaps it, reads as dead.
    script = tmp_path / "orphan"
    executable(script, "#!/bin/sh\nsleep 30 &\necho $!\nexec sleep 30\n")
    if not Path("/proc/self/stat").exists():
        pytest.skip("needs /proc")
    pid = SubprocessRunner().spawn([str(script)], cwd=tmp_path, log_path=tmp_path / "log")
    deadline = time.monotonic() + 10
    while not (tmp_path / "log").read_text().strip() and time.monotonic() < deadline:
        time.sleep(0.02)
    child = int((tmp_path / "log").read_text().split()[0])
    os.kill(child, signal.SIGKILL)  # a zombie until its parent, the script, waits; it never does
    while Path(f"/proc/{child}/stat").read_text().rpartition(")")[2].split()[0] != "Z":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert not procs.alive(child)
    procs.kill_group(pid)


def test_a_spawned_child_holds_its_lifelock_until_it_exits(tmp_path: Path) -> None:
    log = tmp_path / "7.log"
    pid = SubprocessRunner().spawn(["sleep", "30"], cwd=tmp_path, log_path=log)
    assert procs.lifelock(log) == tmp_path / "7.lock"
    assert lock.held(procs.lifelock(log))
    assert procs.running(log, None)
    os.kill(pid, signal.SIGKILL)
    with contextlib.suppress(ChildProcessError):
        os.waitpid(pid, 0)
    # Released at exit, though the pid still names a process: this one.
    assert not procs.running(log, os.getpid())


def test_what_a_spawned_child_starts_does_not_hold_its_lifelock(tmp_path: Path) -> None:
    # As `_run` runs its worker: when `_run` dies and its worker lives on, the run reads as gone, so it is reconciled.
    log, pidfile = tmp_path / "7.log", tmp_path / "worker"
    script = (
        "from canopy.infra.procs import SubprocessRunner; "
        f"SubprocessRunner().run(['sh', '-c', 'echo $$ > {pidfile}.tmp && mv {pidfile}.tmp {pidfile}; exec sleep 30'])"
    )
    pid = SubprocessRunner().spawn([sys.executable, "-c", script], cwd=tmp_path, log_path=log)
    deadline = time.monotonic() + 10
    while not pidfile.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    worker = int(pidfile.read_text())
    try:
        os.kill(pid, signal.SIGKILL)
        with contextlib.suppress(ChildProcessError):
            os.waitpid(pid, 0)
        assert procs.alive(worker)
        assert not procs.running(log, None)
    finally:
        procs.kill_group(worker)


def test_spawn_refuses_while_another_process_holds_the_lifelock(tmp_path: Path) -> None:
    log = tmp_path / "7.log"
    held = lock.take(procs.lifelock(log))
    try:
        with pytest.raises(ProcError, match="held by another process"):
            SubprocessRunner().spawn(["sleep", "30"], cwd=tmp_path, log_path=log)
    finally:
        os.close(held)
    assert not lock.held(procs.lifelock(log))


def test_a_spawn_that_starts_nothing_leaves_no_lifelock(tmp_path: Path) -> None:
    log = tmp_path / "7.log"
    with pytest.raises(CommandNotFoundError):
        SubprocessRunner().spawn(["canopy-no-such-command"], cwd=tmp_path, log_path=log)
    assert not procs.lifelock(log).exists()


def test_running_asks_after_the_pid_only_without_a_lifelock(tmp_path: Path) -> None:
    log = tmp_path / "7.log"
    # Started by a canopy from before lifelocks: the pid is all there is.
    assert procs.running(log, os.getpid())
    assert not procs.running(log, None)
    os.close(lock.take(procs.lifelock(log)))
    assert not procs.running(log, os.getpid())


def test_alive_reads_a_pid_reaped_after_the_signal_check_as_dead() -> None:
    # The window between `kill(pid, 0)` and reading /proc: a zombie's parent reaps it, and its /proc entry goes.
    if not Path("/proc/self/stat").exists():
        pytest.skip("needs /proc")
    result = SubprocessRunner().run(["sh", "-c", "echo $$"])
    reaped = int(result.stdout)
    # `kill(pid, 0)` says the pid is still there.
    with mock.patch.object(procs.os, "kill", autospec=True, return_value=None):
        assert not procs.alive(reaped)


def test_a_removed_variable_reaches_no_child_whatever_gives_it(tmp_path: Path) -> None:
    with mock.patch.dict(os.environ, {"CANOPY_GONE": "inherited", "CANOPY_KEPT": "1"}):
        printed = [
            *(
                SubprocessRunner(unset={"CANOPY_GONE"}).run(["env"], env=env).stdout
                for env in (None, {"CANOPY_GONE": "x"})
            ),
            spawned_output(SubprocessRunner(unset={"CANOPY_GONE"}), tmp_path),
        ]
        # Without it, the variable is inherited as ever.
        kept = spawned_output(SubprocessRunner(), tmp_path)
    for output in printed:
        lines = output.splitlines()
        assert "CANOPY_KEPT=1" in lines
        assert not [line for line in lines if line.startswith("CANOPY_GONE=")]
    assert "CANOPY_GONE=inherited" in kept.splitlines()


def test_a_variable_one_run_removes_reaches_that_child_alone() -> None:
    runner = SubprocessRunner(unset={"CANOPY_GONE"})
    inherited = {"CANOPY_GONE": "inherited", "CANOPY_ONCE": "inherited", "CANOPY_KEPT": "1"}
    with mock.patch.dict(os.environ, inherited):
        once = runner.run(["env"], env={"CANOPY_SET": "1"}, unset=["CANOPY_ONCE"])
        after = runner.run(["env"])
    # Removed beside what the runner removes from every child, and `env` still set.
    assert {"CANOPY_KEPT=1", "CANOPY_SET=1"} <= set(once.stdout.splitlines())
    assert not [line for line in once.stdout.splitlines() if line.startswith(("CANOPY_GONE=", "CANOPY_ONCE="))]
    # The next run inherits it as ever.
    assert "CANOPY_ONCE=inherited" in after.stdout.splitlines()


@pytest.mark.parametrize("on_line", [None, print], ids=["captured", "streamed"])
def test_a_child_with_a_timeout_learns_its_deadline_from_the_clock_that_kills_it(
    on_line: Callable[[str], None] | None,
) -> None:
    # Whatever the inherited environment or `env` says: the deadline is the timeout's (DESIGN §33).
    with mock.patch.dict(os.environ, {procs.DEADLINE_ENV: "1"}):
        before = time.time()
        printed = SubprocessRunner().run(["env"], env={procs.DEADLINE_ENV: "2"}, timeout=600, on_line=on_line).stdout
        after = time.time()
    [deadline] = [int(line.split("=", 1)[1]) for line in printed.splitlines() if line.startswith("CANOPY_DEADLINE=")]
    assert int(before) + 600 <= deadline <= after + 600


def test_a_child_without_a_timeout_gets_no_deadline_not_even_its_parents(tmp_path: Path) -> None:
    with mock.patch.dict(os.environ, {procs.DEADLINE_ENV: "1"}):
        printed = [
            SubprocessRunner().run(["env"]).stdout,
            SubprocessRunner().run(["env"], env={procs.DEADLINE_ENV: "2"}).stdout,
            spawned_output(SubprocessRunner(), tmp_path),
        ]
    for output in printed:
        assert not [line for line in output.splitlines() if line.startswith("CANOPY_DEADLINE=")]


def spawned_output(runner: SubprocessRunner, tmp_path: Path) -> str:
    """What `env`, spawned by `runner` in `tmp_path`, logged once it exited."""
    log = tmp_path / f"{len(list(tmp_path.glob('*.log')))}.log"
    pid = runner.spawn(["env"], cwd=tmp_path, log_path=log)
    deadline = time.monotonic() + 10
    while procs.running(log, None) and time.monotonic() < deadline:
        time.sleep(0.01)
    # A child spawned directly is this process's until something reaps it.
    with contextlib.suppress(ChildProcessError):
        os.waitpid(pid, 0)
    return log.read_text()


@pytest.mark.parametrize(
    ("args", "named"),
    [
        (["/usr/bin/git", "-C", "/slot", "-c", "core.hooksPath=/dev/null", "fetch", "origin"], ("git", "fetch")),
        (["opencode", "run", "--print-logs", "fix PROJ-1"], ("opencode", "run")),
        (["/usr/bin/git", "--no-pager", "--git-dir", "/slot/.git", "log"], ("git", "log")),
        # Another program's option may take what follows as its value, which is not read past.
        (["agent", "--prompt", "hello", "run"], ("agent", None)),
        (["notify", "--message", "done"], ("notify", None)),
        (["canopy-github", "pr-view"], ("canopy-github", "pr-view")),
        # Nothing that is not a word a subcommand would be: a key, a hash, a path, a sentence.
        (["git", "PROJ-12"], ("git", None)),
        (["git", "3f9a2c1"], ("git", None)),
        (["notify", "/home/me/secret"], ("notify", None)),
        (["agent", "fix the login bug"], ("agent", None)),
        (["agent"], ("agent", None)),
    ],
)
def test_a_command_is_named_for_its_program_and_subcommand_alone(
    args: list[str],
    named: tuple[str, str | None],
) -> None:
    assert procs.named(args) == named


def test_a_traced_command_is_a_span_of_its_exit_and_never_its_arguments_or_output(
    agent_log: Path,
    tmp_path: Path,
) -> None:
    tracing.configure(tmp_path, "file")
    with mock.patch.dict(os.environ, {"FAKE_AGENT_RESULT": "printed-secret", "FAKE_AGENT_EXIT": "3"}):
        SubprocessRunner().run(["agent", "run", "argued-secret"], stdin="typed-secret")
    with mock.patch.dict(os.environ, {"FAKE_AGENT_SLEEP": "30"}):
        SubprocessRunner().run(["agent"], timeout=0.5)
    tracing.configure(tmp_path, "off")
    exited, timed_out = spans(tmp_path / tracing.TRACES_FILE_NAME)
    assert exited["name"] == "agent run"
    assert exited["attributes"] == {
        "process.executable.name": "agent",
        "canopy.subcommand": "run",
        "process.exit.code": "3",
        "canopy.timed_out": False,
    }
    # An exit that is not 0 is the command's answer, not a failure of its span; a timeout is one.
    assert exited["status"] == {"code": 0}
    assert (timed_out["name"], timed_out["attributes"]["canopy.timed_out"]) == ("agent", True)
    assert timed_out["status"] == {"code": 2, "message": "TimeoutExpired"}
    # The kill is a moment in it, which an exit that needed none lacks.
    assert [(e["name"], e["attributes"]) for e in timed_out["events"]] == [
        ("process.killed", {"canopy.timed_out": True}),
    ]
    assert exited["events"] == []
    assert "secret" not in (tmp_path / tracing.TRACES_FILE_NAME).read_text()


def test_a_streamed_command_that_times_out_and_a_kill_asked_for_are_each_a_moment_in_their_span(tmp_path: Path) -> None:
    tracing.configure(tmp_path, "file")
    SubprocessRunner().run(["sh", "-c", "exec sleep 30"], timeout=0.5, on_line=list[str]().append)
    with tracing.span("reconcile"):
        pid = SubprocessRunner().spawn(["sh", "-c", "exec sleep 30"], cwd=tmp_path, log_path=tmp_path / "log")
        assert procs.kill_group(pid)
        assert not procs.kill_group(1)
    streamed, reconciled = spans(tmp_path / tracing.TRACES_FILE_NAME)
    assert [(e["name"], e["attributes"]) for e in streamed["events"]] == [
        ("process.killed", {"canopy.timed_out": True}),
    ]
    # A group with nothing to kill is no moment.
    assert [(e["name"], e["attributes"]) for e in reconciled["events"]] == [
        ("process.killed", {"canopy.timed_out": False}),
    ]
