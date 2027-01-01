"""The fakes of `tests/fakes`, run in this process behind `procs.Runner`, so a tick costs no Python start-up.

A real tick starts a connector, the GitHub reader, and treehouse each as a process, and a run its agent and the agent's
MCP servers. Each fake is a script; loaded as a module here, its `main` runs with the argv, stdin, environment, and
working directory canopy gave the process, and what it printed comes back as the process's result. Everything else,
git above all, runs for real.

A detached child, `canopy _run` and its like, is not started: `spawn` records it as a `Proc` that holds its lifelock,
as the child would, and the world decides when it runs, in this process or part-way in a fork of it (`detached.py`),
or that it dies.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import threading
from collections.abc import Callable, Collection, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final
from unittest import mock

from canopy.cli.main import main
from canopy.core import cards, conversation, run_inbox, run_result
from canopy.infra import lock, procs
from canopy.loop import mcp

if TYPE_CHECKING:
    from tests.soak.detached import Stopped

FAKES_DIR: Final = Path(__file__).resolve().parents[1] / "fakes"
#: No process has a pid this high (Linux's `pid_max` is at most 2**22), so a signal to one reaches nothing.
FIRST_PID: Final = 2**22 + 1
#: The fakes run here, by the name canopy runs each under.
INLINE: Final = frozenset({"connector", "canopy-connect-github", "canopy-post-github", "treehouse", "agent"})


class Died(BaseException):
    """A simulated process was killed where it stood.

    A `BaseException`, so no `except Exception` of canopy's catches it, as none catches a SIGKILL. What an `except
    BaseException` or a `finally` still runs starts no process (`InlineRunner.dead`) and reaches no journal
    (`deaths.py`).
    """


@dataclass
class Proc:
    """A detached child `spawn` was asked for, which runs when the world says, in this process."""

    pid: int
    args: tuple[str, ...]
    cwd: Path
    log_path: Path
    #: The environment it was started in, which it keeps whatever the world's becomes.
    environ: dict[str, str]
    #: The fd holding its lifelock, or None once it has exited or died.
    held: int | None
    #: The process it runs in while it is stopped part-way (`detached.start`), or None.
    stopped: Stopped | None = None

    @property
    def alive(self) -> bool:
        """Whether it has neither exited nor died."""
        return self.held is not None

    def release(self) -> None:
        """Let go of its lifelock, as a process does when it exits, however it exits."""
        if self.held is not None:
            os.close(self.held)
            self.held = None


@dataclass
class InlineRunner:
    """Runs the fakes in this process and everything else for real, and holds each detached child until told."""

    #: Each detached child asked for and not yet run or dead, oldest first.
    pending: list[Proc] = field(default_factory=list)
    #: Every detached child ever asked for, by pid.
    children: dict[int, Proc] = field(default_factory=dict)
    #: What plays each agent's run, called with its argv and what was piped to it: it gives the fake's settings for
    #: the run, as variables of its environment, or how the run ends at once.
    on_agent: Callable[[Sequence[str], str | None], Mapping[str, str] | procs.Result] | None = None
    #: The isolated reader of one accepted page.
    on_page: Callable[[Sequence[str], str], procs.Result] | None = None
    #: Called after each tool call an agent makes, for what canopy does beside a run while the run goes on.
    on_call: Callable[[], None] | None = None
    #: How many processes it ran in this process, and how many for real, by program.
    counts: dict[str, int] = field(default_factory=dict)
    #: Where the process running now was killed, if it was: a dead process starts no other, so each start raises `Died`.
    dead: str | None = None
    _fakes: dict[str, ModuleType] = field(default_factory=dict)
    _next_pid: int = FIRST_PID
    #: Held while a program runs here: it changes the process's own argv, stdin, stdout, environment, and directory,
    #: and a tick reads its sources side by side, each on a thread.
    _one_at_a_time: threading.RLock = field(default_factory=threading.RLock)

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
    ) -> procs.Result:
        """Run `args`: a fake in this process, anything else as a real process. See `procs.Runner.run`.

        Returns:
            What the program printed and how it exited.
        """
        self._check_alive()
        extra, argv = _without_env(args)
        if argv[1:] == ["-I", "-m", "canopy_http.page"]:
            assert self.on_page
            assert stdin
            return self.on_page(argv, stdin)
        # Like tests/fakes/opencode, hand the default runtime's run straight to the fake agent.
        if argv[1:2] == ["serve"]:
            return procs.Result(tuple(args), 1, "", "no runtime service in the soak")
        if argv[1:2] == ["run"] and "--agent" in argv:
            argv[0] = "agent"
        program = Path(argv[0]).name
        self.counts[program] = self.counts.get(program, 0) + 1
        if program not in INLINE and not _is_canopy(argv):
            return procs.SubprocessRunner().run(
                args,
                cwd=cwd,
                env=env,
                stdin=stdin,
                timeout=timeout,
                idle_timeout=idle_timeout,
                on_start=on_start,
                on_line=on_line,
                on_err_line=on_err_line,
                stdout_to_file=stdout_to_file,
                max_stdout=max_stdout,
                unset=unset,
            )
        pid = self._pid()
        if on_start is not None:
            on_start(pid)
        environ = {**(env or {}), **extra}
        if cwd is not None:
            environ["PWD"] = str(cwd)
        if program == "agent" and self.on_agent is not None:
            played = self.on_agent(argv, stdin)
            if isinstance(played, procs.Result):
                _lines(played.stdout, on_line)
                return played
            environ.update(played)
        code, out, err = self._inline(program, argv, stdin=stdin, environ=environ, cwd=cwd, unset=unset)
        _lines(out, on_line)
        _lines(err, on_err_line)
        if max_stdout is not None:
            out = out[:max_stdout]
        return procs.Result(tuple(args), code, out, err)

    def spawn(self, args: Sequence[str], *, cwd: Path, log_path: Path) -> int:
        """Record the detached child `args` as started, holding its lifelock, and return its pid. It has run nothing.

        Returns:
            The pid it is known by, which no real process has.

        Raises:
            ProcError: Another process holds its lifelock.
        """
        self._check_alive()
        try:
            held = lock.take(procs.lifelock(log_path))
        except lock.LockBusyError as e:
            raise procs.ProcError(f"cannot start {args[0]}: {e}") from e
        log_path.touch(mode=0o600)
        proc = Proc(self._pid(), tuple(args), cwd, log_path, dict(os.environ), held)
        self.pending.append(proc)
        self.children[proc.pid] = proc
        return proc.pid

    def execute(self, proc: Proc) -> int | None:
        """Run the detached child `proc` to its end, in this process, as the pid it was started as.

        Returns:
            Its exit code, or None if it died on the way (`Died`), its lifelock gone either way.
        """
        if proc in self.pending:
            self.pending.remove(proc)
        out = io.StringIO()
        try:
            with (
                mock.patch.dict(os.environ, proc.environ, clear=True),
                contextlib.chdir(proc.cwd),
                mock.patch.object(os, "getpid", autospec=True, return_value=proc.pid),
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(out),
            ):
                return main(canopy_args(proc.args), runner=self)
        except Died:
            return None
        finally:
            with proc.log_path.open("a") as log:
                log.write(out.getvalue())
            proc.release()

    def kill(self, proc: Proc) -> None:
        """End the detached child `proc` where it is, not started or stopped part-way: its lifelock goes, no more."""
        if proc in self.pending:
            self.pending.remove(proc)
        if proc.stopped is not None:
            proc.stopped.kill()
            proc.stopped = None
        proc.release()

    def close(self) -> None:
        """End every detached child still held, as the world ends."""
        for proc in self.children.values():
            self.kill(proc)

    def skip_pids(self, count: int) -> None:
        """Give none of the next `count` pids: a fork of this process gives them."""
        self._next_pid += count

    def _check_alive(self) -> None:
        if self.dead is not None:
            raise Died(self.dead)

    def _pid(self) -> int:
        self._next_pid += 1
        return self._next_pid

    def _inline(
        self,
        program: str,
        argv: Sequence[str],
        *,
        stdin: str | None,
        environ: Mapping[str, str],
        cwd: Path | None,
        unset: Iterable[str],
    ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(self._one_at_a_time)
            stack.enter_context(mock.patch.dict(os.environ, environ))
            for name in unset:
                os.environ.pop(name, None)
            if cwd is not None:
                stack.enter_context(contextlib.chdir(cwd))
            stack.enter_context(mock.patch.object(sys, "argv", list(argv)))
            stack.enter_context(mock.patch.object(sys, "stdin", io.StringIO(stdin or "")))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            try:
                code = self._main(program, argv)
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def _main(self, program: str, argv: Sequence[str]) -> int:
        if _is_canopy(argv):
            args = canopy_args(argv)
            if args[:1] == ["_mcp"]:
                # The server keeps a copy of its stdout's fd, which a program run here has none of.
                mode, start = _mode(set(args[1:]))
                mcp.serve(
                    sys.stdin.read().encode().splitlines(),
                    sys.stdout.write,
                    lambda: mcp.opened(self, start),
                    mode,
                )
                return 0
            return main(args, runner=self)
        fake = self._fake(program)
        match program:
            case "treehouse":
                return int(fake.main(list(argv[1:])))
            case "agent":
                with self._agent_runs_here(fake):
                    return int(fake.main(list(argv[1:])))
            case _:
                return int(fake.main())

    def _fake(self, program: str) -> ModuleType:
        name = "github" if program.endswith("-github") else program
        if name not in self._fakes:
            loader = SourceFileLoader(f"tests_soak_fake_{name}", str(FAKES_DIR / name))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            assert spec is not None
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
            self._fakes[name] = module
        return self._fakes[name]

    @contextlib.contextmanager
    def _agent_runs_here(self, fake: ModuleType) -> Generator[None]:
        """The fake agent's commands and MCP servers run through this runner, and it reads what was piped once a run."""

        def run_command(command: Sequence[str], **_: object) -> _Completed:
            ran = self.run(command, cwd=Path.cwd())
            return _Completed(ran.returncode, ran.stdout, ran.stderr)

        fake.piped.cache_clear()
        with (
            mock.patch.object(fake.subprocess, "run", run_command),
            mock.patch.object(fake, "served", self._served),
            mock.patch.object(fake.time, "sleep", _no_sleep),
        ):
            yield

    def _served(
        self,
        entry: Mapping[str, Any],
        calls: Collection[list[Any]],
        wait: Callable[[], None] | None = None,
    ) -> list[tuple[str, bool, int, int]]:
        """Answer `calls` as the local MCP server `entry` names would, in this process (`mcp.run_stdio`).

        Each call starts once `wait` returns, at once if None, as the fake agent's own `served` does.
        """
        flags = set(entry["command"][5:])
        cwd = Path(entry.get("cwd") or Path.cwd())
        answers: list[tuple[str, bool, int, int]] = []
        with contextlib.chdir(cwd):
            mode, start = _mode(flags)
            for n, (name, arguments) in enumerate(calls, 1):
                if wait is not None:
                    wait()
                request: dict[str, object] = {"jsonrpc": "2.0", "id": n, "method": "tools/call"}
                request["params"] = {"name": name, "arguments": arguments}
                line = json.dumps(request, default=str).encode()
                response = mcp.answer(line, lambda: mcp.opened(self, start), mode)
                assert response is not None
                if self.on_call is not None:
                    self.on_call()
                result = response.get("result")
                if not isinstance(result, dict):
                    answers.append((str(response.get("error")), True, 0, 0))
                    continue
                text = "".join(c["text"] for c in result["content"])
                answers.append((text, bool(result["isError"]), 0, 0))
        return answers


@dataclass(frozen=True)
class _Completed:
    """What the fake agent reads of a command it ran, as `subprocess.run` gives it."""

    returncode: int
    stdout: str
    stderr: str


def _lines(printed: str, take: Callable[[str], None] | None) -> None:
    """Hand each line a program `printed` to `take`, as the real runner does when it is given one."""
    if take is not None:
        for line in printed.splitlines(keepends=True):
            take(line)


def _no_sleep(seconds: float) -> None:
    """An agent's sleep takes no real time: how long a run is held is the world's to say."""
    del seconds


def _mode(flags: Collection[str]) -> tuple[mcp.Mode, Path]:
    """What `canopy _mcp` with `flags` serves, and the workspace it serves it from, as `mcp.run_stdio` chooses."""
    chore, status = "--chore" in flags, "--status" in flags
    root = os.environ.get(mcp.history.WORKSPACE_ENV) if chore or "--reports" in flags else None
    run = os.environ.get(conversation.RUN_ID_ENV, "")
    progress = (
        mcp.RESULT_ALONE
        if not cards.RUN_ID_RE.fullmatch(run) and run_result.ENV in os.environ
        else mcp.STATUS
        if run_inbox.may_message(run)
        else mcp.REVIEW_STATUS
    )
    mode = mcp.CHORE if chore else mcp.REPORTS if "--reports" in flags else progress if status else mcp.OVERSEER
    if chore or status:
        mode = mcp.reporting(mode, os.environ)
    return mode, Path(root) if root else Path.cwd()


def _without_env(args: Sequence[str]) -> tuple[dict[str, str], list[str]]:
    """`args` without a leading `env NAME=VALUE ...`, and the variables it set."""
    argv = list(args)
    extra: dict[str, str] = {}
    if argv and Path(argv[0]).name == "env":
        argv = argv[1:]
        while argv and "=" in argv[0] and not argv[0].startswith("-"):
            name, _, value = argv.pop(0).partition("=")
            extra[name] = value
    return extra, argv


def _is_canopy(argv: Sequence[str]) -> bool:
    """Whether `argv` runs canopy itself: `canopy ...`, or `python [-P] -m canopy ...`."""
    return Path(argv[0]).name == "canopy" or _module_at(argv) is not None


def canopy_args(argv: Sequence[str]) -> list[str]:
    """The arguments canopy itself is given in `argv`, which runs it."""
    at = _module_at(argv)
    return list(argv[1:]) if at is None else list(argv[at + 2 :])


def _module_at(argv: Sequence[str]) -> int | None:
    """Where `-m canopy` is in a Python command's options, or None."""
    for at, word in enumerate(argv[1:4], start=1):
        if word == "-m":
            return at if list(argv[at + 1 : at + 2]) == ["canopy"] else None
    return None
