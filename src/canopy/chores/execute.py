"""`canopy _chore <run_id>`, and `canopy chore try` in the foreground: one chore run (DESIGN §19).

Claims the run, runs the chore's command in its working directory with its timeout, parses the result line, and closes
the `chore_runs` row. There is no lease, branch, or push, so there is nothing to return or verify. The row is closed on
every exit path this process can see; SIGKILL cannot be caught, and reconcile finds that run's dead pid next tick.
"""

from __future__ import annotations

import functools
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from canopy.chores import history, install, start
from canopy.core import (
    agent_env,
    agent_models,
    chore_runs,
    db,
    definitions,
    outbox,
    progress,
    run_models,
    run_offers,
    run_result,
    sandboxing,
)
from canopy.core import chore_result as result
from canopy.core import chore_view as view
from canopy.core.config import Rendered, render_command
from canopy.core.vocab import ChoreRunStatus
from canopy.infra import logs, procs, stopping
from canopy.runtime import project_config, stdout

if TYPE_CHECKING:
    import sqlite3

    from canopy.core import records
    from canopy.core.config import Chore
    from canopy.core.context import Context
    from canopy.runtime.report import AgentOutput


class ChoreError(Exception):
    """`_chore` cannot start this run at all: it does not exist or is not waiting to start."""


class SetupError(Exception):
    """Something before the agent ran failed."""


@dataclass(frozen=True)
class Printed:
    """What a chore's agent printed: its output as read, its stderr, and its exit code."""

    output: AgentOutput
    stderr: str
    returncode: int


@dataclass(frozen=True)
class Outcome:
    """How a chore run ended: its status and the validated result, with a note when the harness decided the status.

    `printed` is what the agent printed, None when the run ended before its agent did.
    """

    status: ChoreRunStatus
    result: result.ChoreResult | None
    note: str = ""
    printed: Printed | None = None

    def result_json(self) -> str:
        """Return what `chore_runs.result_json` stores: the validated result and the harness's note, never output."""
        data: dict[str, object] = self.result.model_dump() if self.result is not None else {}
        if self.note:
            data["harness"] = self.note
        return json.dumps(data)


def execute(ctx: Context, run_id: int, *, out: TextIO) -> Outcome:
    """Do chore run `run_id` from claiming it to closing its row. The agent's output is written to `out`, the run log.

    Returns:
        How the run ended, recorded on its row unless it was already closed. A failure after the claim is `crashed`.

    Raises:
        ChoreError: the run does not exist or is not waiting to start, for example because another `_chore` has it.
    """
    run = chore_runs.get_chore_run(ctx.conn, run_id)
    if run is None:
        raise ChoreError(f"no chore run {run_id}")
    if not db.claim_run(ctx.conn, "chore_runs", run_id, os.getpid()):
        raise ChoreError(f"chore run {run_id} is not waiting to start: it is {run.status} or another process has it")
    log = logs.for_tick(run.tick_id)
    fields = {"chore_run_id": run_id, "chore": run.chore}
    log.info("chore run started", extra=fields)
    outcome = Outcome(ChoreRunStatus.CRASHED, None, "the chore run stopped before its agent finished")
    with stopping.StopOnSignal() as stop:
        try:
            outcome = _work(ctx, run, out, log)
        except stopping.Stopped as e:
            outcome = Outcome(ChoreRunStatus.CRASHED, None, str(e))
        except SetupError as e:
            outcome = Outcome(ChoreRunStatus.CRASHED, None, str(e))
            log.error("chore run not started", extra={**fields, "error": str(e)})  # noqa: TRY400
        except Exception as e:
            outcome = Outcome(ChoreRunStatus.CRASHED, None, f"{type(e).__name__}: {e}")
            log.exception("chore run failed", extra=fields)
        finally:
            stop.armed = False
            stored = outcome.result_json()
            ended = outbox.chore_ended(ctx.config, run.chore, run_id, outcome.status, stored)
            summary = outbox.chore_summary(ctx.config, run.chore, run_id, stored)
            told = functools.partial(_record_summary, ctx.conn, summary)
            if not db.finish_run(ctx.conn, "chore_runs", run_id, outcome.status, stored, event=ended, then=told):
                log.warning("chore run was already closed; its outcome is not recorded", extra=fields)
            procs.drop_lifelock(Path(run.log_path))
            log.info("chore run finished", extra={**fields, "status": outcome.status})
            run_models.read_ended(ctx, "chore_runs", run_id, log)
    return outcome


def prepare(ctx: Context, name: str, chore: Chore, prompt: str) -> tuple[Path, Rendered, str]:
    """Return where chore `name` runs, the command that runs it with `prompt`, and the definitions snapshot's digest.

    Raises:
        SetupError: its `cwd` is not a directory, OpenCode config there or above shadows one of canopy's agents, or
            its model cannot be written into the agent installed with it.
    """
    cwd = _cwd(ctx, name, chore)
    # The shipped `canopy-chore` is merged with whatever runtime config its working directory has (D044), and the
    # runtime reads project config from the directories above it too.
    here = cwd.resolve()
    refused = project_config.refusal((here, *here.parents), version=ctx.config.runtime.version)
    if refused is not None:
        raise SetupError(refused)
    template = chore.cmd if chore.cmd is not None else ctx.config.runtime.chore_cmd
    installed = agent_models.installed_agent(chore.cmd)
    if installed is None:
        # A chore with a model of its own runs the copy of the chore's agent canopy renders for it (DESIGN §19).
        template = agent_models.chore_template(template, name, chore.model)
    else:
        # One that runs the agent installed with it has its model written into that copy, now rather than at install,
        # so a change of config needs no reinstall.
        try:
            install.write_model(installed, agent_models.of_chore(ctx.config, chore).model)
        except install.InstallError as e:
            raise SetupError(f"{e}. `canopy chore install {name}` copies the agent afresh") from e
    snapshot = definitions.ensure(ctx.state_dir, ctx.config)
    rendered = render_command(template, prompt, snapshot, f"chore:{name}")
    # In the wrapper, by `runtime.sandbox`, its own command too; a chore has no repository for `sandbox_repos` to name.
    argv = sandboxing.wrap(ctx.config.runtime, (), "chore", rendered.argv, snapshot)
    return cwd, Rendered(argv, rendered.stdin), snapshot.name


def reported(ctx: Context, done: procs.Result) -> str:
    """The result a chore's finished agent reported with canopy's `result` tool: its last call its server took (§13).

    Returns:
        The result as one line of JSON; "" when it reported none, as a chore that runs the operator's own command does,
        whose result is its last line.
    """
    return run_result.reported(
        done.stdout,
        result.CHORE.asked(),
        server=history.SERVER,
        version=ctx.config.runtime.version,
    )


def outcome_of(
    done: procs.Result,
    output: AgentOutput,
    chore: Chore,
    *,
    reported: str = "",
    stall_minutes: int = 0,
) -> Outcome:
    """Return how a chore's agent ended: timed out, its validated result, or `unknown` with none or one refused.

    Its result is `reported`, what it reported with canopy's `result` tool, or else the last line of `output`, as a
    chore that runs the operator's own command prints it (DESIGN §19). `stall_minutes` is `runtime.stall_minutes`, which
    a note says of an agent killed for printing nothing.
    """
    printed = Printed(output, done.stderr, done.returncode)
    if done.timed_out:
        note = run_result.killed("the chore", done, minutes=chore.timeout_minutes, stall_minutes=stall_minutes)
        return Outcome(ChoreRunStatus.TIMEOUT, None, note, printed)
    text = reported or output.text
    parsed = result.parse(text)
    if parsed is None:
        # A result refused is not one missing: the note names the field and the rule, never the value (#2751).
        why = result.rejected(text)
        said = f"reported a result canopy refused ({why})" if why is not None else run_result.MISSING
        note = f"the chore {said}; its findings are not recorded"
        return Outcome(ChoreRunStatus.UNKNOWN, None, note, printed)
    # A guard in code: the prompt asks for at most `max_findings`, and a chore that lists more has the rest counted.
    return Outcome(ChoreRunStatus(parsed.status), result.capped(parsed, chore.max_findings), printed=printed)


def _work(ctx: Context, run: records.ChoreRun, out: TextIO, log: logs.TickAdapter) -> Outcome:
    name = run.chore
    # Read the config this process loaded: a chore deleted since its run started does not run. The overseer's run
    # needs it configured; the operator's try, with no tick, only defined, as `canopy chore try` checked.
    chores = view.configured if run.tick_id is not None else view.defined
    chore = chores(ctx.config, ctx.workspace).get(name)
    if chore is None:
        raise SetupError(f"chore {name} is no longer configured for this workspace")
    run_id = run.id
    # Beside the row's log, so a run started before an upgrade moved the directory still finds its prompt.
    prompt = start.prompt_file(Path(run.log_path)).read_text(encoding="utf-8")
    cwd, command, digest = prepare(ctx, name, chore, prompt)
    argv = command.argv
    log.info(
        "running chore",
        extra={"chore_run_id": run_id, "cmd": argv[0], "cwd": str(cwd), "timeout_minutes": chore.timeout_minutes},
    )
    out.write("--- chore stdout ---\n")
    out.flush()
    # The operator's commands refuse inside canopy's own runs (DESIGN §22); its history tool reads this chore's runs
    # from this workspace's journal, wherever `cwd` is.
    env = history.run_env(ctx, f"{history.RUN_PREFIX}{run_id}")
    with run_offers.probing(
        ctx.conn,
        "chore_runs",
        run_id,
        ctx.runner,
        argv,
        version=ctx.config.runtime.version,
        cwd=cwd,
        env=env,
        log=log,
    ):
        done = ctx.runner.run(
            argv,
            cwd=cwd,
            env=env,
            stdin=command.stdin,
            timeout=chore.timeout_minutes * 60,
            # Only canopy's chore agent: a chore that runs the operator's own command may print nothing for as long as
            # its work takes.
            idle_timeout=ctx.config.runtime.stall_seconds if chore.cmd is None else None,
            unset=agent_env.unset(os.environ),
            on_start=lambda pid: db.set_agent_pid(ctx.conn, "chore_runs", run_id, pid),
            # Each line reaches the run log as the agent prints it, so a running chore's transcript is what it did so
            # far.
            on_line=progress.Progress(
                ctx.conn,
                "chore_runs",
                run_id,
                out,
                log,
                agent="chore",
                fields={"chore_run_id": run_id},
                version=ctx.config.runtime.version,
                max_cost_usd=ctx.config.runtime.max_run_cost_usd,
            ),
        )
    out.write(f"\n--- chore stderr ---\n{done.stderr}\n")
    out.write(run_result.exit_lines("chore", done))
    out.flush()
    output = stdout.read(done.stdout, version=ctx.config.runtime.version)
    if output.session_id is not None or output.usage is not None:
        db.set_run_report(
            ctx.conn,
            "chore_runs",
            run_id,
            output.session_id,
            output.usage,
            digest=digest,
            tools=output.tools,
            calls=output.calls,
        )
        spent = output.usage.spent() if output.usage else {}
        log.info("chore reported", extra={"chore_run_id": run_id, "session_id": output.session_id, **spent})
    stall_minutes = ctx.config.runtime.stall_minutes
    return outcome_of(done, output, chore, reported=reported(ctx, done), stall_minutes=stall_minutes)


def _record_summary(conn: sqlite3.Connection, summary: db.Event | None) -> None:
    """Record a chore's `chore.summary` event, if it has one, in the transaction that closes its run."""
    if summary is not None:
        db.record_event(conn, summary)


def _cwd(ctx: Context, name: str, chore: Chore) -> Path:
    """The chore's working directory: its `cwd`, or a directory of its own that only the operator can read.

    Returns:
        The chore's `cwd` when it sets one, else its own directory, made if it is missing.

    Raises:
        SetupError: its `cwd` is not a directory.
    """
    if chore.cwd is not None:
        if not chore.cwd.is_dir():
            raise SetupError(f"chore {name}'s cwd {chore.cwd} is not a directory")
        return chore.cwd
    cwd = start.default_cwd(ctx, name)
    cwd.mkdir(mode=0o700, exist_ok=True)
    return cwd
