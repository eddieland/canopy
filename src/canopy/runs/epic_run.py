"""`canopy _epic <run_id>`: one run of an epic, in the slots the tick leased for it (DESIGN §43).

A plan run unless it is the epic's close-out review, which `epic_review_run.py` holds the rest of: it runs as the
reviewer, with the approved plan's copy in its desk, and keeps its findings on its row.

Checks each slot out at its repository's base, detached, makes the run's desk of links to them, and runs the planner,
`runtime.plan_cmd`, with the epic's prompt: the planner reads, and writes only its plan, `.canopy-new-plan.md` in
the desk. A copy of the epic's current plan, when it has one, waits beside it as the plan it replaces, and the plan's
file starts as that plan, for the planner to edit. On `done`,
the plan is kept only when canopy can read its ids and its breakdown in the outline's shape (`epic_outline`);
then its file is written to the state directory and its row recorded `proposed`, for the operator alone to approve.
Anything else records no plan. The desk is removed and the slots tidied and returned on every exit path this process
can see; a run whose process died is closed by reconcile (`epic_runs.end`). The run writes nothing about any
ticket.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final, Literal, TextIO

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from canopy.core import (
    agent_env,
    agent_models,
    ask_again,
    cards,
    contract,
    conversation,
    db,
    definitions,
    epic_outline,
    epics,
    git_tools,
    hostgit,
    plans,
    run_models,
    run_result,
    sandboxing,
)
from canopy.core.config import render_command
from canopy.core.vocab import EpicRunKind, PoolKind, RunStatus
from canopy.core.workspace import DESKS_DIR
from canopy.infra import logs, procs, stopping
from canopy.runs import attachments, checkpoint, desks, epic_review_run, epic_runs, epic_starts, tidy
from canopy.runs.checkpoint import SetupError
from canopy.runtime import project_config, servers, stdout

if TYPE_CHECKING:
    from collections.abc import Mapping

    from canopy.core import records
    from canopy.core.context import Context

#: The most a plan run's summary or question holds, as a worker's does.
MAX_TEXT: Final = 2000
#: The run's id as its agent's environment names it, so the operator's commands refuse inside it (DESIGN §22).
RUN_ID_PREFIX: Final = "epic-"

Text = Annotated[StrictStr, contract.bounded(MAX_TEXT)]


class EpicRunError(Exception):
    """`_epic` cannot start this run at all: it does not exist or is not waiting to start."""


class EpicPlanResult(BaseModel):
    """An epic planner's result contract (DESIGN §43): the last line of its stdout. Untrusted, so bounded.

    The plan itself is the file the planner wrote in its desk, not a field.
    """

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    status: Literal["done", "blocked", "failed"]
    summary: Text = ""
    question: Text | None = None


class Report(BaseModel):
    """What an epic's planner reports with its `result` call (DESIGN §43): the plan itself is the file it wrote."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    status: Literal["done", "blocked", "failed"] = Field(
        description="How planning ended: `done` when your plan's file holds a plan canopy can read, which alone "
        f"records one; {run_result.ENDED}",
    )
    summary: StrictStr = Field(
        default="",
        description="Your report to the operator: what the plan proposes, in a paragraph, line breaks sparingly. "
        f"{run_result.markdown(MAX_TEXT)}",
    )
    question: StrictStr | None = Field(
        default=None,
        description=f"Only when `blocked`: what you need the operator to answer. {run_result.markdown(MAX_TEXT)}",
    )


#: What an epic's planner reports.
CONTRACT: Final = run_result.Contract(
    "epic_plan",
    f"Report how planning the epic ended, once your plan is written to its file. {run_result.REPORTING}",
    Report,
)


@dataclass(frozen=True)
class Outcome:
    """How a plan run ended: its status, its validated result, the harness's note, and the plan it recorded."""

    status: RunStatus
    #: A planner's result, or a close-out reviewer's.
    result: BaseModel | None
    note: str = ""
    #: The plan the run recorded; None when it recorded none.
    plan_id: int | None = None

    def result_json(self) -> str:
        """Return what `epic_runs.result_json` stores: the validated result and the harness's note.

        Returns:
            The JSON, never the planner's output.
        """
        data: dict[str, object] = self.result.model_dump(mode="json") if self.result is not None else {}
        if self.note:
            data["harness"] = self.note
        return json.dumps(data)


def execute(ctx: Context, run_id: int, *, out: TextIO) -> Outcome:
    """Do plan run `run_id`, from claiming it to returning its slots and closing its row. Output goes to `out`.

    Returns:
        How the run ended, as its row was closed with. A setup failure, a signal, or an unexpected error is `crashed`,
        with why in its note.

    Raises:
        EpicRunError: the run does not exist or is not waiting to start, for example because another process
            has it.
    """
    run = epic_runs.get_run(ctx.conn, run_id)
    if run is None:
        raise EpicRunError(f"no epic plan run {run_id}")
    if not db.claim_run(ctx.conn, "epic_runs", run_id, os.getpid()):
        msg = f"epic plan run {run_id} is not waiting to start: it is {run.status} or another process has it"
        raise EpicRunError(msg)
    for slot in epic_runs.slots_of(ctx.conn, run_id):
        # Before any git step: reconcile checks it for a process that dies before putting a changed link back.
        epic_runs.set_git_link(ctx.conn, run_id, slot.repo, hostgit.read_link(Path(slot.slot_path)))
    log = logs.for_tick(run.tick_id)
    fields = {"epic_run_id": run_id, "epic": run.epic_id}
    log.info("epic plan run started", extra=fields)
    outcome = Outcome(RunStatus.CRASHED, None, "the plan run stopped before its planner finished")
    with stopping.StopOnSignal() as stop:
        try:
            tidy.make_objects(epic_runs.objects_dir(Path(run.log_path)))
            outcome = _work(ctx, run, out, log)
        except stopping.Stopped as e:
            outcome = Outcome(RunStatus.CRASHED, None, str(e))
        except SetupError as e:
            outcome = Outcome(RunStatus.CRASHED, None, str(e))
            log.error("epic plan run setup failed", extra={**fields, "error": str(e)})  # noqa: TRY400
        except Exception as e:
            outcome = Outcome(RunStatus.CRASHED, None, f"{type(e).__name__}: {e}")
            log.exception("epic plan run failed", extra=fields)
        finally:
            # From here on a signal is ignored: returning the slots and closing the row must not be interrupted.
            stop.armed = False
            current = epic_runs.get_run(ctx.conn, run_id) or run
            epic_runs.release(ctx, current, log)
            if not epic_runs.close_run(ctx.conn, run_id, outcome.status, outcome.result_json()):
                log.warning("epic plan run was already closed; its outcome is not recorded", extra=fields)
            procs.drop_lifelock(Path(run.log_path))
            log.info("epic plan run finished", extra={**fields, "status": outcome.status})
            run_models.read_ended(ctx, "epic_runs", run_id, log)
    return outcome


def _work(ctx: Context, run: records.EpicRun, out: TextIO, log: logs.TickAdapter) -> Outcome:
    """Check each slot out at its base, run the planner in the desk, and keep the plan it wrote if canopy can read it.

    Returns:
        How the run ended.
    """
    slots = epic_runs.slots_of(ctx.conn, run.id)
    trees = {slot.repo: Path(slot.slot_path) for slot in slots}
    for slot in slots:
        git = checkpoint.Git(ctx.runner, Path(slot.slot_path), slot.repo)
        checkpoint.check_out(git, slot.base_branch, fetched=slot.pool is PoolKind.CANOPY)
    if run.kind is EpicRunKind.REVIEW:
        return _review(ctx, run, trees, out, log)
    replaced = epics.current_plan(ctx.conn, run.epic_id)
    desk_files = _desk_files(ctx, run, replaced)
    result, text = _run_agent(ctx, run, trees, out, log, desk_files=desk_files, agent=_planner(ctx))
    parsed = contract.last_line(EpicPlanResult, text)
    if result.timed_out:
        if result.stalled:
            note = run_result.killed("the planner", result, minutes=0, stall_minutes=ctx.config.runtime.stall_minutes)
            return Outcome(RunStatus.TIMEOUT, parsed, note)
        return Outcome(RunStatus.TIMEOUT, parsed, "the planner ran out of time")
    if parsed is None:
        return Outcome(RunStatus.UNKNOWN, None, f"the planner {run_result.MISSING}")
    if parsed.status != "done":
        return Outcome(RunStatus(parsed.status), parsed)
    seed = desk_files.get(plans.WRITTEN)
    return _keep(ctx, run, parsed, frozenset(trees), log, replaced=replaced if seed is not None else None, seed=seed)


def _review(
    ctx: Context,
    run: records.EpicRun,
    trees: Mapping[str, Path],
    out: TextIO,
    log: logs.TickAdapter,
) -> Outcome:
    """Fetch the members' PRs, copy the approved plan into the desk, and run the close-out reviewer (DESIGN §43).

    Returns:
        How the review ended: `done` or `failed` as the reviewer reported, its result kept on the row.
    """
    epic_review_run.fetch(ctx, run.epic_id, trees, log, {"epic_run_id": run.id, "epic": run.epic_id})
    plan = epics.approved_plan(ctx.conn, run.epic_id)
    text = epics.approved_text(ctx.state_dir, plan) if plan is not None else None
    if text is None:
        return Outcome(RunStatus.CRASHED, None, "the epic's plan is not as the operator approved it; no review ran")
    desk_files = {epic_review_run.PLAN_COPY: text}
    result, reported = _run_agent(ctx, run, trees, out, log, desk_files=desk_files, agent=_reviewer(ctx))
    parsed = epic_review_run.parse(reported)
    if result.timed_out:
        if result.stalled:
            note = run_result.killed("the reviewer", result, minutes=0, stall_minutes=ctx.config.runtime.stall_minutes)
            return Outcome(RunStatus.TIMEOUT, parsed, note)
        return Outcome(RunStatus.TIMEOUT, parsed, "the reviewer ran out of time")
    if parsed is None:
        return Outcome(RunStatus.UNKNOWN, None, f"the reviewer {run_result.MISSING}")
    return Outcome(RunStatus(parsed.status), parsed)


def _keep(
    ctx: Context,
    run: records.EpicRun,
    parsed: EpicPlanResult,
    repos: frozenset[str],
    log: logs.TickAdapter,
    *,
    replaced: records.EpicPlan | None = None,
    seed: str | None = None,
) -> Outcome:
    """Keep the plan a `done` planner wrote, if canopy can read its ids and breakdown, as the epic's newest.

    `replaced` is the plan this run replaces, and `seed` its text, which the plan's file started with.

    Returns:
        `done` with the plan recorded; `unknown` when there is no plan canopy can read, or the planner left the seeded
        file as it was though the operator asked for changes; `crashed` when it could not be kept.
    """
    reading = plans.read(Path(run.desk_path) / plans.WRITTEN)
    if reading.text is None:
        return Outcome(RunStatus.UNKNOWN, parsed, f"its {plans.WRITTEN} is {reading.problem}; no plan was recorded")
    subject = conversation.Ref(conversation.EPIC, str(run.epic_id))
    if (
        replaced is not None
        and seed is not None
        and plans.unrevised(ctx.conn, subject, replaced, seed=seed, text=reading.text, started_at=run.started_at)
    ):
        return Outcome(RunStatus.UNKNOWN, parsed, plans.UNREVISED)
    try:
        epic_outline.read(reading.text, repos=repos)
    except epic_outline.OutlineError as e:
        note = f"its plan's ids or breakdown cannot be read: {e.reason}; no plan was recorded"
        return Outcome(RunStatus.UNKNOWN, parsed, note)
    try:
        written = epics.write_plan(ctx.state_dir, run.epic_id, run.id, reading.text)
    except (plans.PlanFileError, OSError) as e:
        return Outcome(RunStatus.CRASHED, parsed, f"its plan could not be kept: {e}")
    plan = epics.record_plan(ctx.conn, run.epic_id, run.id, written)
    log.info("epic plan recorded", extra={"epic": run.epic_id, "plan": plan.id, "size": plan.size})
    return Outcome(RunStatus.DONE, parsed, plan_id=plan.id)


def _desk_files(ctx: Context, run: records.EpicRun, current: records.EpicPlan | None) -> dict[str, str]:
    """Return the files the desk starts with: the epic's current plan, as the plan this run replaces and as its file.

    Read bounded and never through a link, as any plan is (DESIGN §25); one that is no longer a plan is left out. The
    plan's file starts as that plan, which the planner edits; a first plan's starts with none. Beside them, the copies
    of the epic's attachments its prompt names that it still holds, read again against their hashes (§22).

    Returns:
        The files by their paths in the desk, empty when the epic has no current plan and no attachments.

    Raises:
        SetupError: an attachment's file is gone or changed since it was attached, so the planner is never run.
    """
    found: dict[str, str] = {}
    if current is not None:
        reading = plans.read(epics.plan_path(ctx.state_dir, run.epic_id, current.run_id))
        if reading.text is not None:
            found = {plans.REPLACED: reading.text, plans.WRITTEN: reading.text}
    subject = conversation.Ref(conversation.EPIC, str(run.epic_id))
    try:
        attached = attachments.copies(ctx.conn, ctx.state_dir, subject, run.started_at)
    except attachments.AttachmentFileError as e:
        raise SetupError(f"{e}; the planner did not start") from e
    return found | {f"{attachments.RUN_DIR}/{c.name}": c.text for c in attached}


@dataclass(frozen=True)
class _Agent:
    """Who an epic's run runs: its planner, or its close-out reviewer."""

    #: What the run's log and the servers' settings call it.
    role: Literal["planner", "reviewer"]
    #: Its command, from the runtime's config.
    template: str
    #: What it reports with its `result` call.
    contract: run_result.Contract
    sandbox: sandboxing.Role
    timeout_minutes: int


def _planner(ctx: Context) -> _Agent:
    runtime = ctx.config.runtime
    template = runtime.worker_template(runtime.plan_cmd)
    return _Agent("planner", template, CONTRACT, "worker", runtime.worker_timeout_minutes)


def _reviewer(ctx: Context) -> _Agent:
    runtime = ctx.config.runtime
    return _Agent("reviewer", runtime.review_cmd, epic_review_run.CONTRACT, "review", runtime.review_timeout_minutes)


def _run_agent(
    ctx: Context,
    run: records.EpicRun,
    trees: Mapping[str, Path],
    out: TextIO,
    log: logs.TickAdapter,
    *,
    desk_files: Mapping[str, str],
    agent: _Agent,
) -> tuple[procs.Result, str]:
    """Run `agent`'s command in the run's desk with the epic's prompt, for its timeout.

    The desk starts with `desk_files`, by name, readable only by the operator.

    A planner reads and writes only its plan, and a reviewer nothing, so the places it reads config from must name
    none of the tracker server's tools (DESIGN §25). It reads its worktrees' history through canopy's read-only git
    tools. The session, cost, and tool calls the runtime reported are recorded at once.

    Returns:
        The agent's process and the result it reported, as one line of JSON; "" when it reported none.

    Raises:
        SetupError: a place the planner reads config from shadows canopy's definitions or names a tracker tool, or the
            desk cannot be made.
    """
    runtime = ctx.config.runtime
    tools = ctx.config.tracker.tools()
    # A planner in a desk starts in no repository, so the runtime may look above it: those directories are checked.
    places = [*trees.values(), ctx.workspace.root / DESKS_DIR, ctx.workspace.root]
    refused = project_config.refusal(
        places,
        version=runtime.version,
        tracker_server=tools.server if tools is not None else None,
    )
    if refused is not None:
        raise SetupError(refused)
    prompt = epic_starts.prompt_file(Path(run.log_path)).read_text(encoding="utf-8")
    models = agent_models.of_run(ctx.config, agent.template, run.model)
    # The prompt's fixed instructions are its agent's body, in a snapshot every epic's run of its kind shares (§13).
    bodies, message = definitions.run_prompt(prompt, agent.template)
    snapshot = definitions.ensure(ctx.state_dir, ctx.config, models, bodies)
    template, title = agent.template, f"epic:{run.epic_id}"
    command = render_command(template, message, snapshot, title)
    argv = sandboxing.wrap(runtime, list(trees), agent.sandbox, command.argv, snapshot)
    try:
        desk = desks.make(ctx.workspace.root, epic_runs.desk_key(run.epic_id), trees.items())
        for name, text in desk_files.items():
            # The attachments' copies are in a directory of their own.
            attachments.make_parents(desk, name)
            logs.write_private(desk / name, text)
    except (desks.DeskError, OSError) as e:
        raise SetupError(str(e)) from e
    timeout_minutes = agent.timeout_minutes
    log.info(
        "running the epic's agent",
        extra={
            "role": agent.role,
            "epic_run_id": run.id,
            "cmd": argv[0],
            "cwd": str(desk),
            "timeout_minutes": timeout_minutes,
        },
    )
    out.write(f"--- {agent.role} stdout ---\n")
    out.flush()
    # It runs without a prompt or the operator's editor and terminal, as every agent does (TRUST_MODEL T4).
    env = {
        **agent_env.ENV,
        conversation.RUN_ID_ENV: f"{RUN_ID_PREFIX}{run.id}",
        tidy.OBJECTS_ENV: str(epic_runs.objects_dir(Path(run.log_path))),
    }
    served = {cards.SERVER: cards.SERVER_COMMAND, git_tools.SERVER: git_tools.command(trees)}
    env |= servers.env(
        served,
        version=runtime.version,
        cwd=ctx.workspace.root.absolute(),
        disabled=runtime.mcp_servers.disabled_for(agent.role),
        cache_ttl=runtime.cache_ttl,
    )
    reports = agent.contract.asked()
    env |= reports.env()

    def start(again: ask_again.Again | None) -> procs.Result:
        words, stdin = argv, command.stdin
        if again is not None:
            out.write(f"--- {agent.role} asked again for its result ---\n")
            resent = again.render(template, snapshot, title)
            words, stdin = sandboxing.wrap(runtime, list(trees), agent.sandbox, resent.argv, snapshot), resent.stdin
        ran = ctx.runner.run(
            words,
            cwd=desk,
            env=env,
            stdin=stdin,
            timeout=again.seconds if again is not None else timeout_minutes * 60,
            idle_timeout=runtime.stall_seconds,
            unset=agent_env.unset(os.environ),
            on_start=lambda pid: db.set_agent_pid(ctx.conn, "epic_runs", run.id, pid),
            on_line=lambda line: _echo(out, line),
        )
        out.write(f"\n--- {agent.role} stderr ---\n{ran.stderr}\n")
        out.write(run_result.exit_lines(agent.role, ran))
        out.flush()
        return ran

    # A run that ends with no result is asked once more for it, in its session (DESIGN §13).
    seconds = timeout_minutes * 60
    result, reported = ask_again.run(start, reports, server=cards.SERVER, version=runtime.version, seconds=seconds)
    output = stdout.read(result.stdout, version=runtime.version)
    if output.session_id is not None or output.usage is not None:
        db.set_run_report(
            ctx.conn,
            "epic_runs",
            run.id,
            output.session_id,
            output.usage,
            digest=snapshot.name,
            tools=output.tools,
            calls=output.calls,
        )
    return result, reported


def _echo(out: TextIO, line: str) -> None:
    """Write a line the agent printed to the run's log as it prints it."""
    out.write(f"{line}\n")
