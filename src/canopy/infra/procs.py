"""The single subprocess boundary.

Every external process canopy runs (`treehouse`, `git`, the agent runtime, `notify`) goes through a `Runner`. Nothing
else in the package imports `subprocess`; ruff's banned-api rule enforces that. Code that needs to run a process takes
a `Runner` argument, so tests can pass a fake one.

While traces are on, each process `run` waits for is a span, `git fetch`, named for its program and its subcommand, with
its exit code and whether it timed out: never its other arguments, its input, or its output, which may hold text canopy
read (D132). A process `spawn` detaches is not: it outlives the span, and starts a trace of its own.
"""

from __future__ import annotations

import contextlib
import errno
import io
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, Final, Protocol, cast

from canopy.infra import http_spans, lock, tracing

#: How canopy starts itself, before a command's name: this installation, not a `canopy` from PATH. `-P` keeps the
#: working directory, often the workspace's root, off the import path, so no file there can stand in for a module canopy
#: imports (TRUST_MODEL T7). An option and not `PYTHONSAFEPATH`, which the agents and their commands would inherit.
CANOPY: Final = (sys.executable, "-P", "-m", "canopy")
#: The variable a child started with a timeout finds its deadline in, as Unix seconds: the moment `run` kills it, taken
#: when its clock starts, so the two agree (DESIGN §33). A child started without a timeout gets none, not even one its
#: parent had: a deadline is for the process it was set for alone.
DEADLINE_ENV: Final = "CANOPY_DEADLINE"
#: What a subcommand looks like, `fetch` or `pr-view`, for a span to be named for it: a short word of lowercase letters
#: and hyphens, so a key, a path, a hash, a URL, or a sentence is never one.
SUBCOMMAND: Final = re.compile(r"[a-z][a-z-]{0,23}")
#: The options canopy puts before a subcommand, git's, that take the next argument as their value.
_OPTIONS_WITH_VALUE: Final = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"})
#: The options canopy puts before a subcommand that take no value.
_FLAGS: Final = frozenset(
    {"--no-pager", "--no-replace-objects", "--literal-pathspecs", "--no-optional-locks", "--bare"},
)
#: How many characters of a child's stdout a bounded read takes at a time.
_CHUNK: Final = 64 * 1024
#: A line a streamed pipe's reader passes to the calling thread, with what takes it; None in place of the line once the
#: pipe has reached its end.
type _Line = tuple[Callable[[str], None], str | None]


class ProcError(Exception):
    """A process could not be started at all."""


class CommandNotFoundError(ProcError):
    """The executable is not on PATH or not executable."""


class Stop(Exception):  # noqa: N818 - it asks for a stop; it reports no error
    """Raised by a streamed pipe's callback to end the child: its group is killed as at its timeout.

    `Runner.run` does not raise it again: the result is `timed_out`, with `stopped` the reason given, so the caller
    closes the run as it closes one that timed out.
    """

    def __init__(self, reason: str) -> None:
        """Ask for the child to end, for `reason`, which the result keeps as `stopped`."""
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Result:
    """What came back from one process run.

    `timed_out` is True when the run hit its timeout and was killed. `returncode` is then the kill signal as a negative
    number, and `stdout` and `stderr` hold whatever was written before the kill.
    """

    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    #: Whether the child printed nothing for its idle timeout and was killed for it, `timed_out` set with it.
    stalled: bool = False
    #: The longest time, in seconds, a streamed child printed no line: from its start to its first line, between two,
    #: or from its last to its end. None for a run that streamed no pipe.
    longest_quiet: float | None = None
    #: Why a streamed pipe's callback ended the child by raising `Stop`, `timed_out` set with it; None when none did.
    stopped: str | None = None

    @property
    def ok(self) -> bool:
        """Whether the process exited 0 without timing out."""
        return self.returncode == 0 and not self.timed_out

    @property
    def killed(self) -> str:
        """What a run log's exit line adds for a killed run: ` (stopped)`, ` (stalled)`, ` (timed out)`, or nothing."""
        if self.stopped is not None:
            return " (stopped)"
        if self.stalled:
            return " (stalled)"
        return " (timed out)" if self.timed_out else ""


class Runner(Protocol):
    """Runs external processes. `SubprocessRunner` is the real one; tests pass fakes."""

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
        timeout: float | None = None,
        idle_timeout: float | None = None,
        on_start: Callable[[int], None] | None = None,
        on_line: Callable[[str], None] | None = None,
        on_err_line: Callable[[str], None] | None = None,
        stdout_to_file: bool = False,
        max_stdout: int | None = None,
        unset: Iterable[str] = (),
    ) -> Result:
        """Run `args` to completion and capture its output.

        Args:
            args: The command and its arguments. Never passed through a shell.
            cwd: Working directory for the child. Defaults to the current one. When given, the child's `PWD` names
                it, overriding any `PWD` in `env`.
            env: Entries merged over the inherited environment.
            stdin: Text written to the child's stdin. When None, stdin is `/dev/null`.
            timeout: Seconds before the child's process group is killed. None waits forever. With one, the child's
                `DEADLINE_ENV` names when, whatever `env` or the inherited environment says; without, it has none.
            idle_timeout: Seconds the child may print no line on a streamed pipe, from its start or its last line,
                before its process group is killed as at `timeout`, the result's `stalled` and `timed_out` set. None
                never does. Only with `on_line` or `on_err_line`.
            on_start: Called with the child's pid, which is also its process group id, once it has started.
            on_line: Called with each line of the child's stdout, its newline kept, as the child prints it, on the
                calling thread. `stdout` in the result holds the same lines. `Stop` raised by it kills the child's group
                as at `timeout`, the result's `stopped` and `timed_out` set. Any other exception it raises kills the
                child and propagates.
            on_err_line: Called as `on_line` is, with each line of the child's stderr, which the result's `stderr`
                holds. A carriage return ends a line as a newline does, and reads as one, so each update a progress
                meter draws over the last arrives as a line of its own, once the child prints the next character,
                which tells it from a carriage return and newline. Not with `stdout_to_file` or `max_stdout`.
            stdout_to_file: Capture stdout through a temporary file rather than a pipe, read once the child exits, for
                a child that loses what it has not yet written to a full pipe when it exits. Not with `on_line`.
            max_stdout: Keep at most this many characters of stdout; the rest is read and dropped as the child writes
                it, so the child runs to its end and canopy holds no more than this. Not with `on_line` or
                `stdout_to_file`.
            unset: Variables removed from the child's environment, beside any the runner removes from every child's,
                whatever the inherited environment or `env` holds.

        Returns:
            The exit code and captured output. `timed_out` is set when `timeout` expired.

        Raises:
            CommandNotFoundError: The executable is missing or not executable.
            ProcError: The process could not be started, for example because `cwd` does not exist.
            ValueError: More than one of `on_line`, `stdout_to_file`, and `max_stdout` was given, `on_err_line` with
                either of the last two, or `idle_timeout` without `on_line` or `on_err_line`.
        """
        ...

    def spawn(self, args: Sequence[str], *, cwd: Path, log_path: Path) -> int:
        """Start `args` detached and return its pid without waiting.

        Args:
            args: The command and its arguments. Never passed through a shell.
            cwd: Working directory for the child, which its `PWD` also names. It gets no `DEADLINE_ENV`.
            log_path: File the child's stdout and stderr are appended to, created readable only by the operator.
                The child holds the lock beside it, `lifelock(log_path)`, for its whole life; `running` asks after it.

        Returns:
            The child's pid. The child leads its own session, so it outlives its parent and whatever process group
            the parent is in.

        Raises:
            CommandNotFoundError: The executable is missing or not executable.
            ProcError: The process could not be started, or another process holds its lifelock.
        """
        ...


class SubprocessRunner:
    """The real runner.

    Each child starts in its own session, so a timeout kills the whole process group. Agent runtimes spawn their own
    children; killing only the direct child would leave those running.
    """

    #: Variables removed from every child's environment, whatever the inherited one or a call's `env` holds.
    unset: AbstractSet[str] = frozenset()

    def __init__(self, *, unset: Iterable[str] = ()) -> None:
        """Remove `unset` from every child's environment."""
        self.unset = frozenset(unset)

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
        timeout: float | None = None,
        idle_timeout: float | None = None,
        on_start: Callable[[int], None] | None = None,
        on_line: Callable[[str], None] | None = None,
        on_err_line: Callable[[str], None] | None = None,
        stdout_to_file: bool = False,
        max_stdout: int | None = None,
        unset: Iterable[str] = (),
    ) -> Result:
        """Run `args` to completion and capture its output. See `Runner.run`.

        Returns:
            The exit code and captured output. `timed_out` is set when `timeout` expired.

        Raises:
            CommandNotFoundError: The executable is missing or not executable.
            ProcError: `cwd` cannot be used as the working directory, or the arguments are too long to start.
            OSError: The process could not be started for any other reason.
            ValueError: More than one of `on_line`, `stdout_to_file`, and `max_stdout` was given, `on_err_line` with
                either of the last two, or `idle_timeout` without `on_line` or `on_err_line`.
        """
        if idle_timeout is not None and on_line is None and on_err_line is None:
            raise ValueError("idle_timeout counts the lines of a streamed pipe, so it needs on_line or on_err_line")
        if on_line is not None and stdout_to_file:
            raise ValueError("on_line reads stdout from a pipe, which stdout_to_file replaces")
        if max_stdout is not None and (on_line is not None or stdout_to_file):
            raise ValueError("max_stdout reads stdout from a pipe of its own, which on_line and stdout_to_file replace")
        if on_err_line is not None and (stdout_to_file or max_stdout is not None):
            raise ValueError("on_err_line streams as on_line does, which stdout_to_file and max_stdout replace")
        program, subcommand = named(args)
        with (
            tracing.span(f"{program} {subcommand}" if subcommand else program) as traced,
            # Its HTTP requests are spans under its own, recorded as it exits (D132).
            http_spans.recorded() as spans_env,
        ):
            traced.set_standard({"process.executable.name": program})
            traced.set(subcommand=subcommand)
            result = self._captured(
                tuple(args),
                cwd=cwd,
                env={**(env or {}), **spans_env} if spans_env else env,
                stdin=stdin,
                timeout=timeout,
                idle_timeout=idle_timeout,
                on_start=on_start,
                on_line=on_line,
                on_err_line=on_err_line,
                stdout_to_file=stdout_to_file,
                max_stdout=max_stdout,
                unset=self.unset | frozenset(unset),
            )
            traced.set_standard({"process.exit.code": result.returncode})
            traced.set(timed_out=result.timed_out)
            if result.timed_out:
                traced.fail("TimeoutExpired")
            return result

    def _captured(
        self,
        argv: tuple[str, ...],
        *,
        cwd: Path | None,
        env: Mapping[str, str] | None,
        stdin: str | None,
        timeout: float | None,
        idle_timeout: float | None,
        on_start: Callable[[int], None] | None,
        on_line: Callable[[str], None] | None,
        on_err_line: Callable[[str], None] | None,
        stdout_to_file: bool,
        max_stdout: int | None,
        unset: AbstractSet[str],
    ) -> Result:
        """Run `argv` as `run` does, its stdout through a temporary file when `stdout_to_file`, without `unset`.

        Returns:
            The exit code and captured output.
        """
        # Text, in the encoding and with the newlines `text=True` decodes a pipe with.
        with tempfile.TemporaryFile("w+") if stdout_to_file else contextlib.nullcontext() as out:
            result = self._run(
                argv,
                cwd=cwd,
                env=env,
                stdin=stdin,
                timeout=timeout,
                idle_timeout=idle_timeout,
                on_start=on_start,
                on_line=on_line,
                on_err_line=on_err_line,
                out=out,
                max_stdout=max_stdout,
                unset=unset,
            )
            if out is None:
                return result
            out.seek(0)
            return replace(result, stdout=out.read())

    def _run(
        self,
        argv: tuple[str, ...],
        *,
        cwd: Path | None,
        env: Mapping[str, str] | None,
        stdin: str | None,
        timeout: float | None,
        idle_timeout: float | None,
        on_start: Callable[[int], None] | None,
        on_line: Callable[[str], None] | None,
        on_err_line: Callable[[str], None] | None,
        out: IO[str] | None,
        max_stdout: int | None,
        unset: AbstractSet[str],
    ) -> Result:
        """Run `argv` as `run` does, its stdout to `out` when given, where the result's `stdout` is then empty.

        Returns:
            The exit code and captured output.

        Raises:
            CommandNotFoundError: The executable is missing or not executable.
            ProcError: `cwd` cannot be used as the working directory.
            OSError: The process could not be started for any other reason.
        """
        # Taken as the clock `timeout` counts on starts, so the child's deadline is never later than its kill.
        deadline = None if timeout is None else time.time() + timeout
        full_env = _child_env(cwd, env, unset, deadline)
        try:
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                env=full_env,
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE if out is None else out,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except OSError as e:
            refused = _not_started(e, argv, cwd=cwd, env=full_env)
            if refused is None:
                raise
            raise refused from e

        # Leaving the block closes the pipes, which communicate() leaves open when a signal interrupts it.
        with proc:
            try:
                if on_start is not None:
                    on_start(proc.pid)
                if on_line is not None or on_err_line is not None:
                    return _stream(
                        proc,
                        argv,
                        stdin,
                        timeout,
                        idle_timeout=idle_timeout,
                        on_line=on_line,
                        on_err_line=on_err_line,
                    )
                if max_stdout is not None:
                    return _bounded(proc, argv, stdin, timeout, max_stdout)
                stdout, stderr = proc.communicate(stdin, timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_group(proc.pid, timed_out=True)
                stdout, stderr = proc.communicate()
                return Result(argv, proc.returncode, stdout or "", stderr, timed_out=True)
            except BaseException:
                _kill_group(proc.pid)
                proc.wait()
                raise
        return Result(argv, proc.returncode, stdout or "", stderr)

    def spawn(self, args: Sequence[str], *, cwd: Path, log_path: Path) -> int:
        """Start `args` detached and return its pid. See `Runner.spawn`.

        Returns:
            The child's pid. The child leads its own session.

        Raises:
            CommandNotFoundError: The executable is missing.
            ProcError: The process could not be started, or another process holds its lifelock.
        """
        argv = tuple(args)
        try:
            # Taken before the child exists and passed to it, so the lock is held from before its pid is recorded.
            # The child's own children do not inherit it: `run` and `spawn` close every fd they do not pass.
            held = lock.take(lifelock(log_path))
        except lock.LockBusyError as e:
            raise ProcError(f"cannot start {argv[0]}: {e}") from e
        try:
            fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        except BaseException:
            drop_lifelock(log_path)
            os.close(held)
            raise
        env = _child_env(cwd, None, self.unset, None)
        try:
            # stdin and stdout are never the caller's: a caller whose output is captured through a pipe would
            # otherwise wait for the detached child to close it.
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=fd,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                pass_fds=(held,),
            )
        except FileNotFoundError as e:
            drop_lifelock(log_path)
            raise CommandNotFoundError(f"command not found: {argv[0]}") from e
        except OSError as e:
            drop_lifelock(log_path)
            raise ProcError(f"cannot start {argv[0]}: {e.strerror}") from e
        except ProcError:
            drop_lifelock(log_path)
            raise
        finally:
            # The child's copy of `held` keeps the lock; a child that never started leaves it free.
            os.close(fd)
            os.close(held)
        # The child is detached on purpose. Popen reaps it later if it exits while this process still runs.
        return proc.pid


def named(args: Sequence[str]) -> tuple[str, str | None]:
    """What a span of running `args` is named for: its program, and its subcommand when it has one.

    The program is the executable's file name, never its directory. The subcommand is its first argument after the
    options canopy puts before one, git's, whose values it knows, and only when it looks like one (`SUBCOMMAND`). Any
    other option ends the search with none: what follows it may be its value, text canopy read.

    Returns:
        The program, and the subcommand or None.
    """
    program = Path(args[0]).name if args else ""
    rest = iter(args[1:])
    word = next(rest, None)
    while word in _OPTIONS_WITH_VALUE or word in _FLAGS:
        if word in _OPTIONS_WITH_VALUE:
            next(rest, None)
        word = next(rest, None)
    return program, word if word is not None and SUBCOMMAND.fullmatch(word) else None


def _child_env(
    cwd: Path | None,
    env: Mapping[str, str] | None,
    unset: AbstractSet[str],
    deadline: float | None,
) -> dict[str, str] | None:
    """Return the child's environment: the inherited one, `env` merged over it, `unset` removed; None to inherit it.

    A child given a working directory gets `PWD` naming it, as a shell's `cd` would, whatever `env` says. Some programs
    trust `PWD` over the real working directory: OpenCode runs its tools in `PWD`, so an inherited one would put a
    worker's edits in the directory canopy was started from instead of its worktree.

    A child with a `deadline` gets `DEADLINE_ENV` naming it, in whole seconds, rounded down so it is never late; one
    without gets none, so a process canopy starts from inside an agent run does not take the run's deadline as its own.

    While tracing is on, the child gets the current span as `TRACEPARENT`, so a canopy process it is continues the trace
    (`tracing.carrier`).
    """
    traced = tracing.carrier()
    inherited = cwd is None and env is None and not unset and deadline is None
    if inherited and not traced and DEADLINE_ENV not in os.environ:
        return None
    merged = {**os.environ, **traced, **(env or {})}
    merged.pop(DEADLINE_ENV, None)
    if deadline is not None:
        merged[DEADLINE_ENV] = str(int(deadline))
    if cwd is not None:
        merged["PWD"] = str(cwd.absolute())
    return {name: value for name, value in merged.items() if name not in unset}


def _not_started(
    e: OSError,
    argv: Sequence[str],
    *,
    cwd: Path | None,
    env: Mapping[str, str] | None,
) -> ProcError | None:
    """Say in canopy's words why `argv` could not be started, from what starting it raised, `e`.

    Returns:
        The error to raise in its place; None for a failure to raise as it is.
    """
    # A bad cwd raises the same exception types as a bad executable; `filename` says which one failed.
    if cwd is not None and e.filename is not None and os.fspath(e.filename) == os.fspath(cwd):
        return ProcError(f"cannot use working directory {cwd}: {e.strerror}")
    if isinstance(e, FileNotFoundError):
        return CommandNotFoundError(f"command not found: {argv[0]}")
    # exec reports EACCES for a missing command when some PATH directory cannot be searched, as WSL's Windows
    # directories often cannot. Only a command that exists is "not executable".
    if isinstance(e, PermissionError):
        reason = "not executable" if _exists(argv[0], cwd=cwd, env=env) else "not found"
        return CommandNotFoundError(f"command {reason}: {argv[0]}")
    # Linux holds one argument or variable to 128 KiB, and all of them to its ARG_MAX: a prompt placed in the argv
    # rather than on stdin can pass the first. Both sizes are named, since either may be the cause.
    if e.errno == errno.E2BIG:
        longest = max(len(os.fsencode(a)) for a in argv)
        environ = sum(len(os.fsencode(f"{k}={v}")) + 1 for k, v in (env or os.environ).items())
        return ProcError(
            f"arguments and environment too long to start {argv[0]}: its longest argument is {longest:,} bytes, its "
            f"environment {environ:,}",
        )
    return None


def _exists(command: str, *, cwd: Path | None, env: Mapping[str, str] | None) -> bool:
    """Whether `command` names a file, looked up the way exec looks it up: as a path, or in each PATH directory.

    Returns:
        True when a regular file is found. A directory that cannot be searched counts as not having it.
    """
    # The child changes into `cwd` before exec, so a relative or empty PATH entry, like a relative command, resolves
    # against it. An absolute entry replaces `cwd` in the join.
    base = Path(cwd or ".")
    dirs = [""] if os.sep in command else os.get_exec_path(env)
    candidates = [base / d / command for d in dirs]
    for candidate in candidates:
        # The directories that make exec report EACCES make this raise it too.
        with contextlib.suppress(OSError):
            if candidate.is_file():
                return True
    return False


def lifelock(log_path: Path) -> Path:
    """Return the lock a child `spawn` started with `log_path` holds for its whole life: the log's path, `.lock`."""
    return log_path.with_suffix(".lock")


def drop_lifelock(log_path: Path) -> None:
    """Remove the lifelock of the run logging to `log_path`, so the file does not outlive the run.

    Only once the run's row is closed, or its process never started: nothing asks whether it is `running` then. It is
    the last thing a close removes, so a file beside a closed row tells reconcile the close was cut short. A row
    still `running` with no lock file is asked after by its pid, which may since name another process. Removing the
    file does not release the lock; its holder's exit does. A file that cannot be removed is left, as it does no harm.
    """
    with contextlib.suppress(OSError):
        lifelock(log_path).unlink()


def running(log_path: Path, pid: int | None) -> bool:
    """Return whether the child `spawn` started with `log_path` is still running: whether its lifelock is held.

    The lock goes when the process exits, before it is a zombie, and names no pid that could be reused. A process an
    earlier canopy started holds none, and reads as running while its `pid`, if recorded, is `alive`.
    """
    path = lifelock(log_path)
    if path.exists():
        return lock.held(path)
    return pid is not None and alive(pid)


def _stream(
    proc: subprocess.Popen[str],
    argv: tuple[str, ...],
    stdin: str | None,
    timeout: float | None,
    *,
    idle_timeout: float | None,
    on_line: Callable[[str], None] | None,
    on_err_line: Callable[[str], None] | None,
) -> Result:
    """What `communicate` does, but each line of a pipe given a callback goes to it, on this thread, as it is printed.

    Threads read the pipes and write stdin, so a child that fills one pipe while canopy waits on another never blocks.
    Only this thread calls `on_line` and `on_err_line`, so they may use what this thread owns, such as a journal
    connection.

    Returns:
        The exit code and captured output, `timed_out` set when `timeout` expired and the child's group was killed, and
        `stalled` with it when `idle_timeout` did, or `stopped` when a callback raised `Stop`.
    """
    # `run` opened both as pipes.
    out, err = cast("IO[str]", proc.stdout), cast("IO[str]", proc.stderr)
    lines: queue.SimpleQueue[_Line] = queue.SimpleQueue()
    stdout: list[str] = []
    stderr: list[str] = []
    streamed = 0
    readers: list[threading.Thread] = []  # those that read a pipe whole, waited for once the streamed ones end
    workers: list[threading.Thread] = []
    for pipe, callback, into in ((out, on_line, stdout), (err, on_err_line, stderr)):
        if callback is None:
            readers.append(threading.Thread(target=_read_all, args=(pipe, into), daemon=True))
        else:
            streamed += 1
            workers.append(threading.Thread(target=_read_lines, args=(pipe, lines, _kept(into, callback)), daemon=True))
    workers += readers
    if stdin is not None:
        workers.append(threading.Thread(target=_write_all, args=(proc.stdin, stdin), daemon=True))
    for worker in workers:
        worker.start()
    deadline = _Deadline(proc.pid, timeout)
    quiet = _Quiet(idle_timeout)
    try:
        _pump(lines, streamed, deadline, quiet)
        _wait(proc, readers, deadline)
    except BaseException:
        _kill_group(proc.pid)
        raise
    finally:
        # The readers stop at the pipes' end, which the child's exit or a kill brings, before `run` closes the pipes.
        for worker in workers:
            worker.join()
    return Result(
        argv,
        proc.returncode,
        "".join(stdout),
        "".join(stderr),
        timed_out=deadline.expired,
        stalled=quiet.stalled,
        longest_quiet=round(quiet.longest, 3),
        stopped=deadline.stopped,
    )


def _bounded(
    proc: subprocess.Popen[str],
    argv: tuple[str, ...],
    stdin: str | None,
    timeout: float | None,
    limit: int,
) -> Result:
    """What `communicate` does, but only the first `limit` characters of stdout are kept, the rest read and dropped.

    Threads read the pipes and write stdin, as `_stream`'s do, so the child never blocks on a full pipe.

    Returns:
        The exit code and captured output, `timed_out` set when `timeout` expired and the child's group was killed.
    """
    # `run` opened both as pipes.
    out, err = cast("IO[str]", proc.stdout), cast("IO[str]", proc.stderr)
    stdout: list[str] = []
    stderr: list[str] = []
    readers = [
        threading.Thread(target=_read_at_most, args=(out, stdout, limit), daemon=True),
        threading.Thread(target=_read_all, args=(err, stderr), daemon=True),
    ]
    workers = list(readers)
    if stdin is not None:
        workers.append(threading.Thread(target=_write_all, args=(proc.stdin, stdin), daemon=True))
    for worker in workers:
        worker.start()
    deadline = _Deadline(proc.pid, timeout)
    try:
        _wait(proc, readers, deadline)
    except BaseException:
        _kill_group(proc.pid)
        raise
    finally:
        for worker in workers:
            worker.join()
    return Result(argv, proc.returncode, "".join(stdout), "".join(stderr), timed_out=deadline.expired)


def _wait(proc: subprocess.Popen[str], readers: Iterable[threading.Thread], deadline: _Deadline) -> None:
    """Wait for `readers` to reach their pipes' end and `proc` to exit, expiring `deadline` when either outlasts it."""
    for reader in readers:
        reader.join(deadline.left())
        if reader.is_alive():
            deadline.expire()
    try:
        proc.wait(deadline.left())
    except subprocess.TimeoutExpired:
        deadline.expire()
        proc.wait()


class _Deadline:
    """When a timeout expires, and whether it did: expiring kills the child's group, and leaves no deadline after."""

    def __init__(self, pgid: int, timeout: float | None) -> None:
        self.pgid = pgid
        self.at = None if timeout is None else time.monotonic() + timeout
        self.expired = False
        #: Why a callback ended the child early (`Stop`); None while none has.
        self.stopped: str | None = None

    def left(self) -> float | None:
        return None if self.at is None else max(0.0, self.at - time.monotonic())

    def expire(self) -> None:
        _kill_group(self.pgid, timed_out=True)
        self.expired = True
        self.at = None

    def stop(self, reason: str) -> None:
        """End the child early, for `reason`; only the first reason is kept, and the group is killed once."""
        if self.stopped is None and not self.expired:
            self.stopped = reason
            self.expire()


class _Quiet:
    """How long the streamed pipes have printed nothing: the longest yet, and whether it outlasted the idle timeout."""

    def __init__(self, idle: float | None) -> None:
        self.idle = idle
        self.last = time.monotonic()
        self.longest = 0.0
        self.stalled = False

    def left(self, deadline: _Deadline) -> float | None:
        """How long until the idle timeout runs out.

        Returns:
            The seconds left; None while there is no idle timeout, or once the group was killed.
        """
        if self.idle is None or deadline.expired:
            return None
        return max(0.0, self.last + self.idle - time.monotonic())

    def heard(self) -> None:
        """A line came, or a pipe ended: the quiet before it is measured, and the idle clock starts again."""
        now = time.monotonic()
        self.longest = max(self.longest, now - self.last)
        self.last = now


def _pump(lines: queue.SimpleQueue[_Line], pipes: int, deadline: _Deadline, quiet: _Quiet) -> None:
    """Pass each line in `lines` to what takes it until each of `pipes` streamed pipes has reached its end.

    The group is killed when `deadline` expires, or when no line comes for `quiet`'s idle timeout, which it records.
    """
    while pipes:
        left, idle = deadline.left(), quiet.left(deadline)
        try:
            take, line = lines.get(timeout=idle if left is None or (idle is not None and idle < left) else left)
        except queue.Empty:
            # Whichever ran out first. What the group printed before the kill is still read, and still passed on.
            quiet.stalled = deadline.left() != 0.0
            deadline.expire()
            continue
        quiet.heard()
        if line is None:
            pipes -= 1
            continue
        try:
            take(line)
        except Stop as e:
            # What the group printed before the kill is still read, and still passed on.
            deadline.stop(e.reason)


def _kept(into: list[str], callback: Callable[[str], None]) -> Callable[[str], None]:
    """Return what takes a streamed line: it keeps the line in `into`, for the result, then passes it to `callback`."""

    def take(line: str) -> None:
        into.append(line)
        callback(line)

    return take


def _read_lines(pipe: IO[str], lines: queue.SimpleQueue[_Line], take: Callable[[str], None]) -> None:
    # A byte the encoding cannot decode, as a remote's message to git may hold, reads as U+FFFD rather than ending this
    # thread with no end marker, which would leave `_pump` waiting for it past any timeout.
    cast("io.TextIOWrapper", pipe).reconfigure(errors="replace")
    try:
        for line in pipe:
            lines.put((take, line))
    finally:
        lines.put((take, None))


def _read_all(pipe: IO[str], into: list[str]) -> None:
    into.append(pipe.read())


def _read_at_most(pipe: IO[str], into: list[str], limit: int) -> None:
    # Read to the end, so the child is never blocked on a full pipe, and keep only the first `limit` characters.
    kept = 0
    while chunk := pipe.read(_CHUNK):
        if kept < limit:
            into.append(chunk[: limit - kept])
            kept += len(into[-1])


def _write_all(pipe: IO[str], text: str) -> None:
    # A child need not read all of its stdin, as `communicate` allows.
    with contextlib.suppress(BrokenPipeError):
        pipe.write(text)
    with contextlib.suppress(BrokenPipeError):
        pipe.close()


def alive(pid: int) -> bool:
    """Return whether process `pid` exists and has not exited.

    A zombie counts as exited: it is reaped here if it is this process's own child, and recognized from `/proc` where
    there is one. A reused pid is not detected; a pid that belongs to some other process reads as alive.

    Returns:
        True when the process exists and is not a zombie, or when its state cannot be read. False otherwise.
    """
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # it exists, owned by someone else
    with contextlib.suppress(ChildProcessError):
        reaped, _ = os.waitpid(pid, os.WNOHANG)
        if reaped == pid:
            return False
    stat = Path(f"/proc/{pid}/stat")
    try:
        # The state is the field after the parenthesized command name, which may itself contain spaces or ")".
        state = stat.read_text().rpartition(")")[2].split()[0]
    except (OSError, IndexError) as e:
        # A zombie whose parent reaped it since the signal check has no entry left, where there is a /proc to have one.
        return not (isinstance(e, FileNotFoundError) and Path("/proc/self/stat").exists())
    return state not in ("Z", "X")


def kill_group(pgid: int, *, timed_out: bool = False) -> bool:
    """SIGKILL process group `pgid`, if any process is still in it. Returns whether one was.

    Every child `SubprocessRunner` starts leads its own group, so its pid is the group id. A pid is not reused while a
    group of that id has members, so this reaches only what is left of that child and its descendants, unless the whole
    group has already exited and the pid has since gone to a new group leader. A kill is an event, `process.killed`, on
    the span open now, saying whether the child's timeout brought it (`timed_out`).

    Returns:
        True when the signal was sent. False when the group had no process left, or `pgid` is 0 or 1.
    """
    if pgid <= 1:
        return False
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return False
    tracing.event("process.killed", timed_out=timed_out)
    return True


def _kill_group(pgid: int, *, timed_out: bool = False) -> None:
    kill_group(pgid, timed_out=timed_out)
