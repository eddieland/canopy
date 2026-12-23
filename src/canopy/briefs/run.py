"""`canopy brief run`: an agent reads one commit of a repository and writes a derisking brief of it (DESIGN §49).

The operator starts one, in the foreground, and only with `brief.enabled`. The agent is the reviewer's, which has no
tool that writes (`core.readers`): it reads the checkout, its history, the tickets named, and copies of the documents
attached, and what it reports is the brief. canopy looks for each quote while the agent runs (`result.check`) and once
more when it has ended, so what a brief says of its quotes is the harness's own finding. With `brief.second_reader`,
the same agent runs again, on what the first reported and in the same slot, and says of each item whether it holds.

A brief records nothing in the journal, and nothing the loop reads changes: no run, attention item, notification, or
spend comes of one. Its slot is leased as `HOLDER`, a free one or none, and counts against no limit of the loop's; it
starts only while the loop's own runs leave room for one more (`capacity.max_workers`).
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from canopy.briefs import kept, result, second, sources
from canopy.briefs.kept import Brief, Second, Status
from canopy.core import agent_env, agent_models, db, definitions, prompts, readers, run_result
from canopy.infra import lock, logs, procs
from canopy.runtime import stdout

if TYPE_CHECKING:
    from canopy.core import pools
    from canopy.core.context import Context
    from canopy.core.workspace import Repo

#: The lease holder of a brief's slot: not a `canopy:` holder, so a tick's reconcile does not return it as a dead run's.
HOLDER: Final = "canopy-brief"
#: Held while a brief is written, so one runs at a time and a slot leased as `HOLDER` is a dead one's.
LOCK_FILE: Final = "brief.lock"
#: The most documents a brief is given, and the most bytes of each: about what one agent reads whole with the code.
MAX_DOCUMENTS: Final = 8
MAX_DOCUMENT_BYTES: Final = 256 * 1024
#: What the run is called to its agent's tools: no review's name, so it keeps no card and is asked nothing (§41).
_RUN_PREFIX: Final = "brief-"
#: In a brief's own directory: the agents' working directory while they run, and what each was sent and printed.
_CWD: Final = "run"
_PROMPT_FILE: Final = "prompt.md"
_LOG_FILE: Final = "agent.log"
_SECOND_PROMPT_FILE: Final = "second-prompt.md"
_SECOND_LOG_FILE: Final = "second-agent.log"
#: In the agents' working directory: the brief as its second reader is given it.
_GIVEN_FILE: Final = "brief.json"


class BriefError(Exception):
    """No brief was started, and why."""


@dataclass(frozen=True)
class Order:
    """What the operator asked a brief of, checked."""

    repo: Repo
    about: str
    tickets: Sequence[str]
    #: Each document's name and text.
    documents: Sequence[tuple[str, str]]


def order(
    ctx: Context,
    *,
    repo: str | None = None,
    about: str | None = None,
    tickets: Collection[str] = (),
    documents: Sequence[Path] = (),
) -> Order:
    """Check what the operator asked for, before anything starts.

    `repo` may be left out in a workspace of one repository.

    Returns:
        The order, its documents read.

    Raises:
        BriefError: briefs are off, the repository is not one the workspace has cloned, a document cannot be used, or
            the reviewer's model is not one the runtime lists.
    """
    if not ctx.config.brief.enabled:
        raise BriefError("briefs are off: set enabled = true under [brief] in your private config")
    found = _repo(ctx, repo)
    if len(documents) > MAX_DOCUMENTS:
        raise BriefError(f"{len(documents)} documents; a brief is given at most {MAX_DOCUMENTS}")
    read: dict[str, str] = {}
    for path in documents:
        if path.name in read:
            raise BriefError(f"two documents are named {path.name}: a brief names each by its file name")
        read[path.name] = _document(path)
    chosen = agent_models.of_template(ctx.config.runtime.models, ctx.config.runtime.review_cmd)
    if chosen is not None:
        try:
            agent_models.check(
                ctx.runner,
                ctx.workspace.root,
                chosen,
                version=ctx.config.runtime.version,
                conn=ctx.conn,
            )
        except agent_models.ModelError as e:
            raise BriefError(f"{e.guard}: {e.reason}") from e
    return Order(found, (about or "").strip(), tuple(dict.fromkeys(tickets)), tuple(read.items()))


def planned(ctx: Context, wanted: Order) -> list[str]:
    """What a brief of `wanted` would be written from, for `--dry-run`.

    Returns:
        A few lines.
    """
    minutes = f"{ctx.config.brief.timeout_minutes} minutes"
    more = ", and a second reader as many" if ctx.config.brief.second_reader else ""
    return [
        f"would brief {wanted.repo.name} at the head of its default branch, in a free slot of its pool",
        f"about: {wanted.about or 'running and changing it as it stands'}",
        f"tickets: {', '.join(wanted.tickets) or 'none'}",
        f"documents: {', '.join(name for name, _ in wanted.documents) or 'none'}",
        f"the agent, the reviewer's, has {minutes}{more}; nothing was started",
    ]


def run(ctx: Context, wanted: Order) -> Brief:
    """Write a brief of `wanted`, and keep it whatever came of its agent.

    Returns:
        The brief, as kept.

    Raises:
        BriefError: another brief is being written, the loop's runs leave no room, or no slot is free.
    """
    log = logs.for_tick(None)
    repo = wanted.repo.name
    try:
        with lock.hold(ctx.state_dir / LOCK_FILE):
            readers.return_left(ctx, [repo], HOLDER, log)
            with lock.hold(ctx.dispatch_lock_path, wait=True):
                _check_room(ctx)
                lease = readers.lease_free(ctx, repo, HOLDER)
            try:
                brief = _written(ctx, wanted, lease)
            finally:
                readers.give_back(ctx, repo, lease, log)
    except lock.LockBusyError as e:
        raise BriefError(f"another `canopy brief run` is running in this workspace ({e})") from e
    except readers.NoSlot as e:
        raise BriefError(f"no_slot: {e}") from e
    log.info("brief written", extra={"brief": brief.number, "repo": repo, "status": brief.status})
    return brief


def _repo(ctx: Context, name: str | None) -> Repo:
    ws = ctx.workspace
    names = ", ".join(r.name for r in ws.repos) or "none yet"
    if name is None and len(ws.repos) != 1:
        raise BriefError(f"name the repository with --repo: {names}")
    found = ws.repos[0] if name is None else ws.repo(name)
    if found is None:
        raise BriefError(f"{name!r} is not a repository in this workspace ({names})")
    if not found.cloned:
        raise BriefError(f"{found.name} has no clone at {found.path}; run `canopy workspace sync`")
    return found


def _document(path: Path) -> str:
    """The text of a document the operator attached.

    Returns:
        The text.

    Raises:
        BriefError: it cannot be read, is too large or not UTF-8, or has a name no source could be written with.
    """
    if ":" in path.name or not path.name.isprintable():
        raise BriefError(f"{path.name!r} cannot be named in a source: rename it without a colon")
    try:
        data = path.read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise BriefError(f"{path} cannot be read as text: {e}") from e
    if len(data) > MAX_DOCUMENT_BYTES:
        raise BriefError(f"{path} is {len(data)} bytes; a document is at most {MAX_DOCUMENT_BYTES}")
    return text


def _check_room(ctx: Context) -> None:
    """A brief holds a slot and runs an agent, so it starts only when the loop could start one more run itself.

    Raises:
        BriefError: the loop's runs fill `capacity.max_workers`.
    """
    busy, most = db.busy_workers(ctx.conn), ctx.config.capacity.max_workers
    if busy >= most:
        raise BriefError(f"capacity: {busy} of {most} workers, reviews, and tasks are running; try again after one")


def _written(ctx: Context, wanted: Order, lease: pools.Lease) -> Brief:
    """Run the agent on `wanted` in `lease`'s slot, and keep what it reported.

    Returns:
        The brief, kept, `crashed` when something but the agent failed.
    """
    number, where = kept.new_dir(ctx.state_dir)
    slot, documents = lease.path, where / kept.DOCUMENTS_DIR
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    brief = Brief(
        number=number,
        started_at=started,
        repo=wanted.repo.name,
        url=wanted.repo.url or "",
        branch=lease.base_branch,
        commit="",
        about=wanted.about,
        tickets=wanted.tickets,
        documents=[name for name, _ in wanted.documents],
        status=Status.CRASHED,
        note="the brief stopped before its agent finished",
    )
    cwd = where / _CWD
    try:
        readers.git(ctx.runner, slot, "fetch", "--quiet", "origin", lease.base_branch)
        sha = readers.git(ctx.runner, slot, "rev-parse", "FETCH_HEAD")
        brief = brief.model_copy(update={"commit": sha})
        readers.check_out(ctx.runner, slot, sha)
        readers.own_dir(ctx, cwd, slot, "a brief")
        for root in (documents, cwd / kept.DOCUMENTS_DIR):
            _write_documents(root, wanted.documents)
        attached = documents if wanted.documents else None
        looked_in = result.Where(checkout=slot, documents=cwd / kept.DOCUMENTS_DIR if attached else None)
        title = f"brief of {brief.repo}"
        role = _Role(title, _PROMPT_FILE, _LOG_FILE, result.CONTRACT, result.WHERE_ENV, looked_in)
        done = _agent(ctx, brief, role, _prompt(ctx, brief, cwd), where)
        brief = _ended(ctx, brief, done, slot, attached)
        if ctx.config.brief.second_reader and brief.status is Status.DONE and brief.report is not None:
            # Kept first, saying it is unchecked, so a run stopped in its second reading leaves a brief that owns to it.
            unended = Second(status=Status.UNKNOWN, note="canopy stopped before the reading ended")
            kept.save(ctx.state_dir, brief.model_copy(update={"second_reading": unended}))
            brief = brief.model_copy(update={"second_reading": _second(ctx, brief, brief.report, slot, where)})
    except readers.Unreadable as e:
        brief = brief.model_copy(update={"status": Status.FAILED, "note": str(e)})
    except (
        readers.SetupError,
        prompts.PromptError,
        definitions.DefinitionsError,
        procs.ProcError,
        OSError,
    ) as e:
        brief = brief.model_copy(update={"note": f"{type(e).__name__}: {e}"})
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
        kept.save(ctx.state_dir, brief)
    return brief


def _write_documents(root: Path, documents: Sequence[tuple[str, str]]) -> None:
    if documents:
        root.mkdir(mode=0o700)
    for name, text in documents:
        logs.write_private(root / name, text)


def _prompt(ctx: Context, brief: Brief, cwd: Path, *, given: Path | None = None) -> str:
    """The prompt of the agent that writes the brief, or with `given`, of the one that checks the brief in that file.

    Returns:
        The rendered prompt.
    """
    return prompts.render_brief(
        ctx.config,
        {
            "TRACKER_PROVIDER": ctx.config.tracker.provider,
            "MAX_WORDS": str(result.MAX_WORDS),
            "TIMEOUT_MINUTES": str(ctx.config.brief.timeout_minutes),
            "REPO": brief.repo,
            "SHA": brief.commit,
            "CHECKOUT": str(cwd / readers.CHECKOUT_LINK),
            "BASE": brief.branch,
            "ABOUT": brief.about or None,
            "TICKETS": "\n".join(f"- {key}" for key in brief.tickets) or None,
            "DOCUMENTS": "\n".join(f"- `{cwd / kept.DOCUMENTS_DIR / name}`" for name in brief.documents) or None,
            **({"BRIEF": str(given)} if given is not None else {}),
        },
        second=given is not None,
    )


@dataclass(frozen=True)
class _Role:
    """What one of a brief's two agents is run for, and where what it was sent and printed is kept."""

    title: str
    prompt_file: str
    log_file: str
    contract: run_result.Contract
    #: The variable its server reads `looked_in` from, to hold its report to the sources.
    where_env: str
    looked_in: result.Where


def _agent(ctx: Context, brief: Brief, role: _Role, prompt: str, where: Path) -> procs.Result:
    """Run an agent in `role`, its prompt and output kept in the brief's directory, `where`.

    Returns:
        Its finished process.
    """
    logs.write_private(where / role.prompt_file, prompt)
    process = readers.reader(
        ctx,
        prompt,
        role.looked_in.checkout,
        models=None,
        title=role.title,
        repo=brief.repo,
        run=f"{_RUN_PREFIX}{brief.number}",
        reports=role.contract.asked(),
    )
    with logs.open_private(where / role.log_file) as out:
        out.write("--- agent stdout ---\n")
        out.flush()
        done = ctx.runner.run(
            process.argv,
            cwd=where / _CWD,
            env={**process.env, role.where_env: role.looked_in.model_dump_json()},
            stdin=process.stdin,
            timeout=ctx.config.brief.timeout_minutes * 60,
            unset=agent_env.unset(os.environ),
            on_line=lambda line: print(line, end="", file=out),
        )
        out.write(f"\n--- agent stderr ---\n{done.stderr}\n")
        out.write(run_result.exit_lines("agent", done))
    return done


def _ended(ctx: Context, brief: Brief, done: procs.Result, slot: Path, documents: Path | None) -> Brief:
    """The brief its agent's process left: what it reported, each quote looked for again by the harness itself.

    Returns:
        `brief`, with how it ended, what it cost, if its runtime said, and the report.
    """
    cost = _cost(ctx, done)
    if done.timed_out:
        note = _timed_out(ctx, done, "the brief's agent")
        return brief.model_copy(update={"status": Status.TIMEOUT, "note": note, "cost_usd": cost})
    try:
        report = result.Report.model_validate_json(readers.reported(ctx, done, result.CONTRACT.asked()))
    except ValidationError:
        note = f"the brief's agent {run_result.MISSING}"
        return brief.model_copy(update={"status": Status.UNKNOWN, "note": note, "cost_usd": cost})

    def commit(sha: str) -> str | None:
        try:
            return readers.git(ctx.runner, slot, "show", "--no-patch", "--format=%an%n%ae%n%aI%n%B", sha, "--")
        except readers.Unreadable:
            return None

    return brief.model_copy(
        update={
            "status": Status(report.status),
            "note": "",
            "cost_usd": cost,
            "report": report,
            "quotes": kept.checked(report, sources.Roots(slot, documents, commit)),
        },
    )


def _second(ctx: Context, brief: Brief, report: result.Report, slot: Path, where: Path) -> Second:
    """Have an agent that did not write `brief` check it. Whatever comes of that, the brief stands as it was written.

    Returns:
        How its run ended, and its reading when that is one of this brief.
    """
    cwd = where / _CWD
    file, given = cwd / _GIVEN_FILE, second.given(report)
    documents = cwd / kept.DOCUMENTS_DIR if brief.documents else None
    looked_in = second.Where(checkout=slot, documents=documents, brief=file)
    title = f"second reading of a brief of {brief.repo}"
    role = _Role(title, _SECOND_PROMPT_FILE, _SECOND_LOG_FILE, second.CONTRACT, second.WHERE_ENV, looked_in)
    try:
        logs.write_private(file, given.model_dump_json(indent=1) + "\n")
        done = _agent(ctx, brief, role, _prompt(ctx, brief, cwd, given=file), where)
    except (prompts.PromptError, definitions.DefinitionsError, procs.ProcError, OSError) as e:
        return Second(status=Status.CRASHED, note=f"{type(e).__name__}: {e}")
    cost = _cost(ctx, done)
    if done.timed_out:
        return Second(status=Status.TIMEOUT, note=_timed_out(ctx, done, "the second reader"), cost_usd=cost)
    try:
        reading = second.Reading.model_validate_json(readers.reported(ctx, done, second.CONTRACT.asked()))
    except ValidationError:
        return Second(status=Status.UNKNOWN, note=f"the second reader {run_result.MISSING}", cost_usd=cost)
    if reading.status != "done":
        return Second(status=Status.FAILED, note=reading.summary, cost_usd=cost)
    if found := second.faults(reading, given, sources.Roots(slot, documents)):
        return Second(status=Status.UNKNOWN, note=f"its reading is not of this brief: {found[0]}", cost_usd=cost)
    return Second(status=Status.DONE, cost_usd=cost, reading=reading)


def _cost(ctx: Context, done: procs.Result) -> float | None:
    usage = stdout.read(done.stdout, version=ctx.config.runtime.version).usage
    return usage.cost_usd if usage is not None else None


def _timed_out(ctx: Context, done: procs.Result, who: str) -> str:
    limit, stall = ctx.config.brief.timeout_minutes, ctx.config.runtime.stall_minutes
    return run_result.killed(who, done, minutes=limit, stall_minutes=stall)
