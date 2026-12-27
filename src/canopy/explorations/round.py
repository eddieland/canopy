"""`canopy _explore <round_id>`: one round of an exploration, from claiming its run to settling it (DESIGN §47).

A round is a chore's run by an agent of its own, `canopy-exploration`, which is denied every tool but its `result`
(TRUST_MODEL T6). Its message is the prompt canopy wrote and then the sources' text, which canopy reads from its own
copies and marks (`texts`); the copies go before the agent starts, so the desk it starts in is empty. It is given the
chore's history server, which holds its `result`, and no other of canopy's. Its one output is its `result` call.
`settle` holds that to the rules in code, whatever the tool held it to while the agent ran, records what canopy keeps
of it, and removes the copies; it is called on every exit path this process can see, and `settle_dead` settles the
round of a process that is gone.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Final, TextIO

from canopy.chores import history
from canopy.core import (
    agent_env,
    chore_runs,
    conversation,
    db,
    dead_runs,
    definitions,
    exploration_age,
    exploration_result,
    exploration_rounds,
    explorations,
    progress,
    run_models,
    run_offers,
    run_result,
    sandboxing,
)
from canopy.core.config import render_command
from canopy.core.vocab import ChoreRunStatus
from canopy.explorations import sources, start, texts
from canopy.infra import logs, procs, stopping
from canopy.runtime import project_config, servers, stdout

if TYPE_CHECKING:
    from collections.abc import Mapping

    from canopy.core import records
    from canopy.core.context import Context
    from canopy.core.exploration_result import Report

#: The longest a round's agent may run: a round is one step.
ROUND_TIMEOUT_MINUTES: Final = 30
#: What a settled round says when its process was gone before it reported.
GONE: Final = "the round's process is gone"
#: What a settled round says when the operator's stop ended it.
STOPPED: Final = "the operator stopped the exploration while the round ran"


class RoundError(Exception):
    """`_explore` cannot start this round at all: it does not exist or is not waiting to start."""


class SetupError(Exception):
    """Something before the agent ran failed."""


def explore(ctx: Context, round_id: int, *, out: TextIO) -> records.ExplorationRound:
    """Do round `round_id` from claiming its run to settling it. The agent's output is written to `out`, the run log.

    Returns:
        The round as settled. A failure after the claim settles it `failed`, with the harness's note.

    Raises:
        RoundError: the round does not exist or is not waiting to start, for example because another `_explore` has it.
    """
    found = exploration_rounds.get(ctx.conn, round_id)
    run = chore_runs.get_chore_run(ctx.conn, found.run_id) if found is not None else None
    if found is None or run is None:
        raise RoundError(f"no exploration round {round_id}")
    if not db.claim_run(ctx.conn, "chore_runs", run.id, os.getpid()):
        raise RoundError(f"round {round_id} is not waiting to start: its run is {run.status} or another process has it")
    log = logs.for_tick(run.tick_id)
    fields = {"exploration": found.exploration_id, "round": found.n, "chore_run_id": run.id}
    log.info("exploration round started", extra=fields)
    report: Report | None = None
    note, status = "the round stopped before its agent finished", ChoreRunStatus.CRASHED
    settled = found
    with stopping.StopOnSignal() as stop:
        try:
            report, note, status = _work(ctx, found, run, out, log)
        except (stopping.Stopped, SetupError) as e:
            note = str(e)
        except Exception as e:
            note = f"{type(e).__name__}: {e}"
            log.exception("exploration round failed", extra=fields)
        finally:
            stop.armed = False
            settled = settle(ctx, round_id, report, note=note, status=status)
            procs.drop_lifelock(Path(run.log_path))
            log.info("exploration round finished", extra={**fields, "outcome": settled.outcome})
            run_models.read_ended(ctx, "chore_runs", run.id, log)
    return settled


def settle(
    ctx: Context,
    round_id: int,
    report: Report | None,
    *,
    note: str = "",
    status: ChoreRunStatus | None = None,
) -> records.ExplorationRound:
    """Settle round `round_id` given what its agent reported, and remove its copies of the sources (DESIGN §47).

    The whole of what follows a round's run: the desk's copies go, then `exploration_rounds.settle` holds `report` to
    the rules, records what canopy keeps of it and where the exploration stands, and closes the round's chore run. The
    copies go first, so a process that dies between the two leaves a round to settle, and only while the round has no
    outcome, in the transaction that gives it one: once settled, the desk is the next round's.

    Args:
        ctx: The workspace.
        round_id: The round.
        report: What its agent reported; None for a run that failed to report.
        note: The harness's word on how the run ended.
        status: How the run ended when the harness decided it, a timeout or a crash; None to derive it.

    Returns:
        The round as recorded.
    """
    with db.transaction(ctx.conn):
        found = exploration_rounds.get(ctx.conn, round_id)
        if found is not None and found.outcome is None:
            sources.clear(sources.desk_of(ctx.state_dir, found.exploration_id))
        return exploration_rounds.settle(ctx.conn, round_id, report, note=note, status=status)


def settle_dead(ctx: Context, log: logs.TickAdapter) -> list[int]:
    """Settle `failed` every round whose chore run is no longer running, as reconcile leaves one whose process died.

    Called by a tick before it starts a round, so nothing prepares one meanwhile. A process that died between settling
    its round and leaving left its lifelock's file, and a tick that died while it prepared a round left copies of the
    sources no round runs on: both go here, whatever the exploration's standing.

    Returns:
        The ids of the rounds this call settled.
    """
    settled: list[int] = []
    lifelocks = (ctx.state_dir / sources.EXPLORATIONS_DIR).glob(f"*/{sources.RUNS_DIR}/*.lock")
    for left in dead_runs.unfinished(ctx.conn, "chore_runs", lifelocks):
        procs.drop_lifelock(Path(left.log_path))
    for found in exploration_rounds.dead(ctx.conn):
        settle(ctx, found.id, None, note=GONE)
        settled.append(found.id)
        log.warning(
            "exploration round's process is gone; round settled failed",
            extra={"exploration": found.exploration_id, "round": found.n, "chore_run_id": found.run_id},
        )
    for exploration_id, desk in sources.copied(ctx.state_dir):
        if explorations.running_round(ctx.conn, exploration_id) is None:
            sources.clear(desk)
    return settled


def stop_running(ctx: Context, exploration_id: int) -> records.ExplorationRound | None:
    """End the running round of exploration `exploration_id` now, as the operator's stop asks (DESIGN §47).

    Its processes are killed as a task's are at a stop: its `_explore` first, so it starts no agent after this, then
    the agent. The run is read again for one of either recorded meanwhile, and once more after the round is settled
    `failed`, its run closed `crashed`, a chore run having no `stopped`, and its copies of the sources removed: a
    closed run takes no process, so one that claimed it just before is the last there can be.

    Returns:
        The round as settled, or None when none was running.
    """
    found = explorations.running_round(ctx.conn, exploration_id)
    run = chore_runs.get_chore_run(ctx.conn, found.run_id) if found is not None else None
    if found is None or run is None:
        return None
    killed = _kill_run(ctx, run.id, frozenset())
    # Read twice: an `_explore` killed just as it started its agent may record that agent after the first read.
    killed = _kill_run(ctx, run.id, killed)
    settled = settle(ctx, found.id, None, note=STOPPED, status=ChoreRunStatus.CRASHED)
    _kill_run(ctx, run.id, killed)
    procs.drop_lifelock(Path(run.log_path))
    return settled


def run_env(ctx: Context, run_id: int, standing_path: Path) -> dict[str, str]:
    """The environment a round's agent runs with: a chore's, less canopy's reports, with its own result (§47).

    The operator's commands refuse inside it (DESIGN §22). It is given the chore's history server alone, whose history
    its definition denies and whose `result` tool takes an exploration's report, held while the agent runs to the
    `Standing` at `standing_path`.

    Returns:
        The variables to set on the agent's process.
    """
    root = ctx.ws.root.absolute()
    return {
        **agent_env.ENV,
        conversation.RUN_ID_ENV: f"{history.RUN_PREFIX}{run_id}",
        history.WORKSPACE_ENV: str(root),
        **servers.env(
            {history.SERVER: history.SERVER_COMMAND},
            version=ctx.config.runtime.version,
            cwd=root,
            disabled=ctx.config.runtime.mcp_servers.disabled_for("chore"),
            cache_ttl=ctx.config.runtime.cache_ttl,
        ),
        **exploration_result.CONTRACT.asked().env(),
        exploration_result.STANDING_ENV: str(standing_path),
    }


def _kill_run(ctx: Context, run_id: int, killed: frozenset[int]) -> frozenset[int]:
    """Kill the processes chore run `run_id` names now, its own first, but for those `killed` already.

    Never this process's own, as an `_explore` run in-process by tests has.

    Returns:
        `killed` and what this killed.
    """
    now = chore_runs.get_chore_run(ctx.conn, run_id)
    named = [pid for pid in (now.pid, now.agent_pid) if pid is not None] if now is not None else []
    for pid in named:
        if pid not in killed and pid not in (os.getpid(), os.getpgid(0)):
            procs.kill_group(pid)
    return killed | frozenset(named)


def _work(
    ctx: Context,
    found: records.ExplorationRound,
    run: records.ChoreRun,
    out: TextIO,
    log: logs.TickAdapter,
) -> tuple[Report | None, str, ChoreRunStatus | None]:
    """Run the round's agent and read what it reported.

    Returns:
        The report, None when it reported none canopy could read; the harness's note on that; and the run's status
        when the harness decided it, a timeout.

    Raises:
        SetupError: the chores' command is one no round runs, runtime config at the desk or above it shadows one of
            canopy's agents, a git checkout encloses the desk, or a copy of a source is not what canopy copied.
    """
    run_id = run.id
    log_path = Path(run.log_path)
    prompt = start.prompt_file(log_path).read_text(encoding="utf-8").removesuffix(start.NOT_KEPT)
    desk = sources.desk_of(ctx.state_dir, found.exploration_id)
    runtime = ctx.config.runtime
    # The round's own definition is merged with whatever runtime config its directory has (D044), and the runtime
    # reads project config from the directories above it too.
    here = desk.resolve()
    refused = project_config.refusal((here, *here.parents), version=runtime.version)
    if refused is not None:
        raise SetupError(refused)
    # `start.prepare` refuses these two first and leaves the exploration stuck; here they hold whoever started it.
    try:
        template = start.command(ctx.config)
    except start.NotStarted as e:
        raise SetupError(str(e)) from None
    checkout = project_config.enclosing_checkout(desk)
    if checkout is not None:
        raise SetupError(project_config.enclosed_message(desk, checkout, "an exploration's round"))
    dates = exploration_age.files_of(ctx.conn, found)
    ages = exploration_age.days_by_file(dates, db.parse_time(found.started_at).date())
    message = _message(prompt, desk, exploration_rounds.given_of(found), ages)
    snapshot = definitions.ensure(ctx.state_dir, ctx.config)
    rendered = render_command(template, message, snapshot, f"{explorations.PREFIX}{found.exploration_id}")
    argv = sandboxing.wrap(runtime, (), "chore", rendered.argv, snapshot)
    log.info("running exploration round", extra={"chore_run_id": run_id, "cmd": argv[0], "cwd": str(desk)})
    out.write("--- chore stdout ---\n")
    out.flush()
    env = run_env(ctx, run_id, start.standing_file(log_path))
    with run_offers.probing(
        ctx.conn,
        "chore_runs",
        run_id,
        ctx.runner,
        argv,
        version=runtime.version,
        cwd=desk,
        env=env,
        log=log,
    ):
        done = ctx.runner.run(
            argv,
            cwd=desk,
            env=env,
            stdin=rendered.stdin,
            timeout=ROUND_TIMEOUT_MINUTES * 60,
            idle_timeout=runtime.stall_seconds,
            unset=agent_env.unset(os.environ),
            on_start=lambda pid: db.set_agent_pid(ctx.conn, "chore_runs", run_id, pid),
            on_line=progress.Progress(
                ctx.conn,
                "chore_runs",
                run_id,
                out,
                log,
                agent="chore",
                fields={"chore_run_id": run_id},
                version=runtime.version,
                max_cost_usd=runtime.max_run_cost_usd,
            ),
        )
    out.write(f"\n--- chore stderr ---\n{done.stderr}\n")
    out.write(run_result.exit_lines("chore", done))
    out.flush()
    output = stdout.read(done.stdout, version=runtime.version)
    if output.session_id is not None or output.usage is not None:
        db.set_run_report(
            ctx.conn,
            "chore_runs",
            run_id,
            output.session_id,
            output.usage,
            digest=snapshot.name,
            tools=output.tools,
            calls=output.calls,
        )
    if done.timed_out:
        note = run_result.killed("the round", done, minutes=ROUND_TIMEOUT_MINUTES, stall_minutes=runtime.stall_minutes)
        return None, note, ChoreRunStatus.TIMEOUT
    text = run_result.reported(
        done.stdout,
        exploration_result.CONTRACT.asked(),
        server=history.SERVER,
        version=runtime.version,
    )
    report = exploration_result.parse(text)
    if report is None:
        why = exploration_result.rejected(text)
        said = f"reported a result canopy refused ({why})" if why is not None else run_result.MISSING
        return None, f"the round {said}", None
    return report, "", None


def _message(
    prompt: str,
    desk: Path,
    given: Mapping[str, Mapping[str, str]],
    ages: Mapping[tuple[str, str], int],
) -> str:
    """Return a round's whole message, `prompt` and then the text of the files `given`, and remove the copies in `desk`.

    Raises:
        SetupError: a copy could not be read, or is not what canopy copied.
    """
    try:
        section = texts.section(desk, given, ages=ages, result=run_result.tool_name(history.SERVER))
    except (OSError, texts.ChangedError) as e:
        # An error of the system names the file, and a file's name in a source is whatever anyone called it.
        why = (e.strerror or type(e).__name__) if isinstance(e, OSError) else str(e)
        raise SetupError(f"the text of its sources could not be read: {why}") from None
    sources.clear(desk)
    return f"{prompt.rstrip()}\n\n{section}"
