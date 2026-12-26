"""The `dispatch` tool's run: guards, lease, and the detached `canopy _run` (DESIGN §8).

Guards are code and the overseer cannot talk its way past them (DESIGN §4, TRUST_MODEL T3). A refusal is raised as
`Refusal`; the CLI records it as a `refused:<guard>` decision. The guards of plans and feedback plans, and what a
prompt says of the plan a run writes or follows, are `plan_guards`'s (DESIGN §25, §32).
"""

from __future__ import annotations

import contextlib
import functools
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence, Sized
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.core import (
    agent_models,
    checklist_answers,
    checklists,
    conversation,
    db,
    epic_changes,
    epics,
    memory,
    notice,
    outbox,
    personas,
    plans,
    pools,
    prompts,
    recorded_runs,
    replies,
    review_answers,
    sandboxing,
    ticket_models,
    trials,
    worker_rules,
)
from canopy.core.context import DISPATCH_LOCK
from canopy.core.vocab import PlannerApproval, PoolKind, RecordedKind, ResumeReason, RunKind, RunStatus, StartStatus
from canopy.core.workspace import DESKS_DIR
from canopy.infra import lock, logs, procs
from canopy.infra.text import quoted
from canopy.runs import (
    artifact_authority,
    attachments,
    drafts,
    feedback_items,
    feedback_plans,
    follow_ups,
    plan_guards,
    policy,
)

if TYPE_CHECKING:
    from canopy.core import records
    from canopy.core.context import Context

#: A ticket key reaches branch names, lease holders, paths, and argv (DESIGN §17).
KEY_RE: Final = conversation.KEY_RE
#: The branch is `<branch_prefix><KEY>-<slug>`; the slug is the overseer's short name for the work. At most 40
#: characters: lowercase words joined by single hyphens.
SLUG_RE: Final = re.compile(r"(?=[a-z0-9-]{1,40}\Z)[a-z0-9]+(?:-[a-z0-9]+)*")
#: A stacked run's base is another ticket's branch, `<branch_prefix><KEY>-<slug>`: what follows the prefix is one plain
#: ref component, so it reaches git's argv as safely as a key.
BASE_TAIL_RE: Final = re.compile(r"(?=.{1,200}\Z)[A-Za-z0-9][A-Za-z0-9_-]*")
DEFAULT_SLUG: Final = "work"
JOINT_PR_NOTE: Final = "one per repository, listed under Repositories"
#: A prompt carries at most this much of `MAP.md`.
MAX_MAP: Final = 20_000
RUNS_DIR: Final = "runs"
#: Each cursor a dispatch moves, and `review_run`, by the reason a `resume` must name for it (DESIGN §8): what the
#: dispatch handles is a reason it runs. A reason needs no cursor; `conflict`, `no_pr`, and `retarget` have none.
REASON_CURSORS: Final[Mapping[str, ResumeReason]] = {
    "ci": ResumeReason.CI,
    "review": ResumeReason.REVIEW,
    "review_run": ResumeReason.REVIEW,
    "comment": ResumeReason.REPLY,
    "message": ResumeReason.REPLY,
}
#: What names a recorded run among the runs `_guard` counts as running, beside a dry run's tickets (DESIGN §40).
RECORDED_PREFIX: Final = "recorded:"
#: The attention item a dispatch refused for a retired `fix-ci` prompt override records (DESIGN §8, §14).
FIX_CI_OVERRIDE: Final = "fix_ci_override"
#: The kinds that read a member's epic's approved plan from a copy where they start, and are told what changed in it
#: since (DESIGN §43): its plan, and the work that follows it.
_WITHIN_EPIC: Final[tuple[str, ...]] = (policy.PLAN, RunKind.IMPLEMENT, RunKind.RESUME)


class Refusal(Exception):  # noqa: N818  (a refusal is an outcome the overseer is told about, not an error)
    """A guard refused the dispatch. `guard` names it in the `refused:<guard>` decision.

    `repo` names the unit's repository when the refusal is about one unit of a ticket, such as the unit at its attempt
    limit; the attention item it raises is then about that unit.
    """

    def __init__(self, guard: str, reason: str, *, repo: str | None = None, attention: str | None = None) -> None:
        """Name the guard and say why it refused, and the attention item the refusal raises, if any."""
        super().__init__(f"{guard}: {reason}")
        self.guard = guard
        self.reason = reason
        self.repo = repo
        self.attention = attention if attention is not None else ("attempt_limit" if guard == "attempt_limit" else None)


@dataclass(frozen=True)
class Started:
    """A dispatched run: its branch, the slots it leased, one per repository, and the desk a joint run works in."""

    run_id: int
    branch: str
    slots: tuple[db.RunSlot, ...]
    pid: int
    label: str
    desk: Path | None = None
    #: Whether the run started its ticket privately, under `tracker.private` (DESIGN §22).
    starts: bool = False

    @property
    def repos(self) -> tuple[str, ...]:
        """The repositories the run works in."""
        return tuple(s.repo or "" for s in self.slots)


@dataclass(frozen=True)
class Recorded:
    """A dispatch the overseer asked for, recorded for the tick to spawn after its run (DESIGN §40)."""

    #: The recorded run's id, which the tool returns.
    recorded_id: int
    #: What the run would do, as its guards found it at the ask.
    plan: Plan


@dataclass(frozen=True)
class Leased:
    """A slot a dispatch leased, and the pool that made the lease, which it goes back to (DESIGN §18)."""

    lease: pools.Lease
    pool: PoolKind


@dataclass(frozen=True)
class Plan:
    """What a run would do: its branch, its base, its queue label, and its repositories."""

    #: A plan has no branch (""): it reads the repositories it names and changes none of them, from a desk however
    #: many it names (DESIGN §25).
    branch: str
    #: The branch it stacks on, if `base` named one.
    base: str | None
    #: The queue label, in its configured spelling. A private run has none.
    label: str
    #: The names of the units it covers, in the order the dispatch named them. A run over several is a joint run
    #: (DESIGN §18).
    repos: tuple[str, ...]
    #: A private run works a ticket the operator started; its start record authorizes it (DESIGN §22).
    private: bool = False
    #: A run that starts the ticket is its first, under `tracker.private`: it is private, and writes the start record.
    starts: bool = False

    @property
    def joint(self) -> bool:
        """Whether the run covers several repositories."""
        return len(self.repos) > 1


def start(
    ctx: Context,
    *,
    tick_id: int,
    key: str,
    kind: str,
    label: str | None,
    slug: str | None,
    base: str | None,
    context: str | None,
    repos: Sequence[str] = (),
    review: str | None = None,
    reasons: Collection[str] = (),
    cursors: AbstractSet[str] = frozenset(),
    reserved: int = 0,
    spawning: int | None = None,
) -> Started:
    """Check the guards, lease a slot in each repository, record the run, and spawn `canopy _run` for it.

    `implement` works on `<branch_prefix><KEY>-<slug>`, and later dispatches of any kind continue the branch the
    ticket's first implement named, in every repository. `base` stacks the run on another ticket's branch (DESIGN §10);
    without it the run starts from each pool's base branch. `repos` names the units the run covers, one repository each.
    A run over several repositories is a joint run (DESIGN §18). A `plan` works no unit, and writes the ticket's plan
    (DESIGN §25); a `feedback-plan` reads its units' PRs at their heads, and writes the plan their `resume` waits on
    under `policy.feedback_plan = "approve"` (DESIGN §32). A `resume` for a canopy review's findings carries them in
    `review`, read from the journal (DESIGN §21). A `resume` names why it runs in `reasons`, and `cursors` names the
    cursors the dispatch moves, with `review_run`: each needs its reason (DESIGN §8). `reserved` is
    the workers the harness's dispatches to come this tick hold ahead of this one, to leave free (DESIGN §37).
    `spawning` is the recorded run this spawns, which the guards then do not count as running, and which names the run
    from before its process is spawned; the caller closes it with the run's decision (DESIGN §40).

    Returns:
        The run that started: its id, branch, the slots it leased, the worker's pid, and its desk if it is joint.

    Raises:
        Refusal: a guard refused, or a slot could not be leased or the worker started. Nothing is left running and
            no slot is left leased: leases are all or nothing. Any other exception leaves the slots to reconcile.
    """
    # One dispatch at a time, so two cannot both pass the capacity check. Held from the plan, which reads the ticket's
    # branch, across the leases and the spawn: two first implements must not each name a branch.
    with lock.hold(ctx.state_dir / DISPATCH_LOCK, wait=True):
        guarded = _checked(
            ctx,
            tick_id,
            key,
            kind,
            _Asked(label=label, slug=slug, base=base, repos=repos, reasons=reasons, cursors=cursors),
            reserved=reserved,
            spawning=spawning,
        )
        plan = guarded.plan
        leases = _lease_all(ctx, key, plan.repos)
        try:
            started = _spawn(
                ctx,
                tick_id=tick_id,
                key=key,
                kind=kind,
                plan=plan,
                leases=leases,
                attempt=guarded.attempt,
                limit=guarded.limit,
                context=context,
                review=review,
                reasons=reasons,
                persona=guarded.persona,
                model=guarded.model,
                model_rule=guarded.model_rule,
                spawning=spawning,
            )
        except Refusal:
            # Only a refusal says no process works in the slots. Anything else, a Ctrl-C or a failing journal, may come
            # after the spawn, when they are the live run's; reconcile returns the slots no live run holds.
            _return_all(ctx, leases)
            raise
        return started


def record(
    ctx: Context,
    *,
    tick_id: int,
    key: str,
    kind: str,
    label: str | None,
    slug: str | None,
    base: str | None,
    request: Mapping[str, object],
    repos: Sequence[str] = (),
    reasons: Collection[str] = (),
    cursors: AbstractSet[str] = frozenset(),
    reserved: int = 0,
) -> Recorded:
    """Check the guards a live dispatch would, and record the run the overseer asked for, for the tick to spawn (§40).

    Nothing is leased or spawned: the recorded run counts as running, the ticket's one run and a worker of capacity,
    until the tick spawns it once the overseer's run has ended, under the guards again. `request` is the overseer's
    request, which the spawn makes again. The guards are those `start` checks before it leases.

    Returns:
        The recorded run's id, and the plan of the run it would start.

    Raises:
        Refusal: a guard refused.
    """
    with lock.hold(ctx.state_dir / DISPATCH_LOCK, wait=True):
        asked = _Asked(label=label, slug=slug, base=base, repos=repos, reasons=reasons, cursors=cursors)
        asking_tick = recorded_runs.asking_tick(ctx.conn, tick_id)
        plan = _checked(ctx, tick_id, key, kind, asked, reserved=reserved, asking_tick=asking_tick).plan
        recorded = recorded_runs.record(
            ctx.conn,
            tick_id=tick_id,
            kind=RecordedKind.DISPATCH,
            request=request,
            ticket_key=key,
        )
    return Recorded(recorded, plan)


def check(
    ctx: Context,
    *,
    tick_id: int,
    key: str,
    kind: str,
    label: str | None,
    slug: str | None,
    base: str | None,
    repos: Sequence[str] = (),
    reasons: Collection[str] = (),
    cursors: AbstractSet[str] = frozenset(),
    reserved: int = 0,
) -> Plan:
    """Check the guards a live dispatch would, for a dry run, and return the plan of the run it would start (D036).

    Nothing is leased, recorded, or spawned. The dry-run dispatches this tick already recorded stand in for the runs
    they would have started, so the `running` and `capacity` guards refuse what a live tick would. The leases, prompt,
    and spawn are not tried, so `no_slot`, `bad_prompt`, and `spawn_failed` never appear in a dry run.

    Returns:
        The plan: the run's branch, base, the queue label it was dispatched under, and its repositories.

    Raises:
        Refusal: a guard refused.
    """
    # Each stands for a run this dry run would have started: a worker run, or a review, which holds a slot too. A
    # review of a PR with no ticket is named by its PR, so it counts toward capacity and blocks no ticket.
    planned = [
        d.ticket_key or f"pr:{d.pr}"
        for d in db.decisions_for_tick(ctx.conn, tick_id)
        if d.action.startswith("dispatch:") and (d.ticket_key is not None or d.pr is not None)
    ]
    with lock.hold(ctx.state_dir / DISPATCH_LOCK, wait=True):
        asked = _Asked(label=label, slug=slug, base=base, repos=repos, reasons=reasons, cursors=cursors)
        return _checked(ctx, tick_id, key, kind, asked, reserved=reserved, planned=planned).plan


@dataclass(frozen=True)
class _Asked:
    """What a dispatch asks of the guards, beside its ticket and kind: the label, branch, repositories, and reasons."""

    label: str | None
    slug: str | None
    base: str | None
    repos: Sequence[str]
    reasons: Collection[str]
    cursors: AbstractSet[str]


@dataclass(frozen=True)
class _Guarded:
    """What the guards fixed of a run they let start: its plan, attempt and limit, persona, and model."""

    plan: Plan
    attempt: int
    limit: int
    persona: personas.Persona | None
    model: str | None
    #: The `runtime.worker_model_rules` rule that chose `model`, named by what it matches; None for none.
    model_rule: str | None = None


def _checked(
    ctx: Context,
    tick_id: int,
    key: str,
    kind: str,
    asked: _Asked,
    *,
    reserved: int,
    planned: Sequence[str] = (),
    spawning: int | None = None,
    asking_tick: int | None = None,
) -> _Guarded:
    """Check every guard of a `kind` dispatch of `key` before its leases, under the dispatch lock its caller holds.

    Returns:
        What the guards fixed of the run.

    Raises:
        Refusal: a guard refused.
    """
    check_kind(kind)
    _check_notice(ctx, tick_id, kind, asked.reasons)
    plan = _plan(
        ctx,
        key,
        kind,
        label=asked.label,
        repos=asked.repos,
        slug=asked.slug,
        base=asked.base,
        reasons=asked.reasons,
        cursors=asked.cursors,
    )
    attempt, limit = _guard(
        ctx,
        key,
        kind,
        plan.repos,
        planned=planned,
        reasons=asked.reasons,
        reserved=reserved,
        spawning=spawning,
        asking_tick=asking_tick,
    )
    # Fixed now, before a slot is leased: a persona that cannot be used refuses the run whole (DESIGN §31).
    persona = _check_persona(ctx, key, kind)
    # And its model, looked up in the runtime's list now: one it lacks refuses the run whole (DESIGN §13).
    model, rule = _check_model(ctx, key, kind, private=plan.private)
    return _Guarded(plan, attempt, limit, persona, model, rule)


def check_kind(kind: str) -> None:
    """Refuse a retired kind, whose old runs still read.

    `fix-ci` is replaced by a `resume` with the reason `ci` (DESIGN §8), `split` by follow-up tickets (DESIGN §18),
    and `needs-plan`, a triage before a plan, by planning every ticket the policy plans (DESIGN §25).

    Raises:
        Refusal: `bad_kind`, for `fix-ci`, `split`, or `needs-plan`.
    """
    if kind == policy.RETIRED:
        raise Refusal(
            "bad_kind",
            "fix-ci is retired: a resume fixes CI now; dispatch kind resume, reasons ci",
        )
    if kind == policy.SPLIT:
        raise Refusal(
            "bad_kind",
            "split is retired: a worker files follow-up tickets now, so a request to split is guidance to the "
            "ticket's next implement or resume",
        )
    if kind == policy.NEEDS_PLAN:
        raise Refusal("bad_kind", "needs-plan is retired: a ticket that needs a plan is planned; dispatch plan")


def runs_dir(ctx: Context) -> Path:
    """Where run logs and rendered worker prompts live, readable only by the operator (TRUST_MODEL T2).

    Returns:
        `<state_dir>/runs`, created if it is missing.
    """
    path = ctx.state_dir / RUNS_DIR
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def prompt_file(ctx: Context, run_id: int) -> Path:
    """Return the file holding run `run_id`'s rendered worker prompt."""
    return runs_dir(ctx) / f"{run_id}.prompt"


def desk_path(ctx: Context, key: str) -> Path:
    """Return where a joint run for `key` links its worktrees: `<workspace>/desks/<KEY>`. One worker per ticket."""
    return ctx.workspace.root / DESKS_DIR / key


def in_desk(kind: str, repos: Sized) -> bool:
    """Whether a `kind` run over `repos` works in a desk: a joint run, a plan, or a feedback plan.

    A plan's desk holds the plan it replaces, and a feedback plan's its PRs' items too.

    Returns:
        True for a run over several repositories, and for every plan and feedback plan.
    """
    return len(repos) > 1 or kind in (policy.PLAN, policy.FEEDBACK_PLAN)


def valid_slug(value: str) -> bool:
    """Slugs reach branch names and argv, like keys.

    Returns:
        True if `value` is lowercase words joined by single hyphens, at most 40 characters.
    """
    return SLUG_RE.fullmatch(value) is not None


def branch_name(prefix: str, key: str, slug: str) -> str:
    """Return the branch a ticket's work is pushed to."""
    return f"{prefix}{key}-{slug}"


def repositories_note(
    ctx: Context,
    branch: str,
    slots: Sequence[db.RunSlot],
    prs: Mapping[str, str],
    desk: Path | None,
) -> str:
    """Return the worker prompt's `{{REPOSITORIES}}` section: each repository the run works in (DESIGN §18)."""
    if desk is None:
        lines = ["This run works in one repository:"]
    else:
        lines = [
            (
                f"This is a joint run over {len(slots)} repositories: one change, held in one context. `{desk}` is a "
                "desk, a directory holding one link per repository's worktree. Work in each repository through its "
                "link, and run git inside it (`git -C <name> ...`). Anything else you leave in the desk is discarded."
            ),
            "",
        ]
    for s in slots:
        name = s.repo or ""
        found = ctx.workspace.repo(name)
        summary = f" {found.summary}" if found is not None and found.summary else ""
        where = desk / name if desk is not None else s.slot_path
        pr = prs.get(name) or f"not recorded; look up the PR for `{branch}` in `{name}` through the GitHub MCP"
        lines.append(f"- `{name}` at `{where}`: branch `{branch}` from `{s.base_branch}`; PR: {pr}.{summary}")
    if desk is not None:
        lines += [
            "",
            (
                "Each repository gets its own PR against its own base branch, with the same title prefix. Each PR's "
                "body links its sibling PRs and says which one merges first. Your ticket comment lists every PR."
            ),
        ]
    return "\n".join(lines)


def map_note(ctx: Context) -> str | None:
    """Return `MAP.md`'s text for a prompt: an agent in a desk may not read files outside it (DESIGN §18).

    Returns:
        The text, cut to `MAX_MAP`, or why a `MAP.md` there cannot be read; None, which leaves the prompt's section out,
        without one or with an empty one.
    """
    path = ctx.workspace.map_prose
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError as e:
        return f"MAP.md could not be read ({e.strerror})."
    if len(text) > MAX_MAP:
        return f"{text[:MAX_MAP]}\n\n[MAP.md is longer than {MAX_MAP} characters; the rest is left out.]"
    return text or None


def _planned_repositories(
    ctx: Context,
    kind: str,
    branch: str,
    slots: Sequence[db.RunSlot],
    *,
    prs: Mapping[str, str],
    desk: Path | None,
    base: str | None,
) -> str:
    """Return a run's `{{REPOSITORIES}}`: a plan's at their bases, a feedback plan's at their PRs' heads, or a worker's.

    `base` is the branch the run is stacked on, if any, which a plan's section says.

    Returns:
        The section.
    """
    if kind == policy.PLAN:
        return plan_guards.plan_repositories_note(ctx, slots, desk, base)
    if kind == policy.FEEDBACK_PLAN:
        return plan_guards.feedback_repositories_note(ctx, branch, slots, prs, desk)
    return repositories_note(ctx, branch, slots, prs, desk)


def stacking_note(branch: str, base: str | None) -> str:
    """Return the worker prompt's `{{STACKING}}` paragraph: whether the run builds on another ticket's open PR."""
    if base is None:
        return "This ticket is not stacked on another ticket's branch."
    return (
        f"This ticket is stacked: `{base}` is the branch of another ticket's open PR, and this work builds on it. "
        f"Never push to `{base}` or change its PR. The PR for `{branch}` targets `{base}`, so it shows only this "
        "ticket's commits; its body names the PR it builds on and says it merges after that one."
    )


def _plan(
    ctx: Context,
    key: str,
    kind: str,
    *,
    label: str | None,
    repos: Sequence[str],
    slug: str | None,
    base: str | None,
    reasons: Collection[str] = (),
    cursors: AbstractSet[str] = frozenset(),
) -> Plan:
    private = _check_start(ctx, key)
    # A started ticket's start record authorizes it, checked in code; a public ticket's `label` is its queue label
    # observed, by the claims (D051).
    configured = "" if private else _check_label(ctx.config.tracker.labels, key, label)
    starts = not private and _starts_privately(ctx, key)
    _check_reasons(kind, reasons, cursors, base=base)
    names = _check_repos(ctx, key, repos)
    if kind == policy.PLAN:
        _refuse(plan_guards.plan_refusal(ctx, key, slug=slug))
        # A ticket to be stacked is planned at the branch its implement will start from (DESIGN §10).
        if base is not None:
            _check_plan_base(ctx.config.trust.branch_prefix, key, base)
        return Plan(branch="", base=base, label=configured, repos=names, private=private or starts, starts=starts)
    if kind == policy.FEEDBACK_PLAN:
        # It reads each unit's PR at its head, the ticket's branch (DESIGN §32): one that is not due is refused before
        # the branch is read, and one with a unit that has no branch or no PR after.
        _refuse(plan_guards.feedback_plan_refusal(ctx, key, base=base))
        branch = _branch(ctx, key, kind, slug, names)
        _refuse(plan_guards.feedback_prs_refusal(ctx, key, names, _unit_prs(ctx, key)))
        return Plan(branch=branch, base=None, label=configured, repos=names, private=private or starts, starts=starts)
    _refuse(plan_guards.planned_refusal(ctx, key, kind, names, reasons))
    branch = _branch(ctx, key, kind, slug, names)
    if base is not None:
        _check_base(ctx.config.trust.branch_prefix, branch, base)
    return Plan(branch=branch, base=base, label=configured, repos=names, private=private or starts, starts=starts)


def _refuse(refused: tuple[str, str] | None) -> None:
    """Raise the guard and reason a feature's check returned, if it returned one.

    Raises:
        Refusal: the guard `refused` names.
    """
    if refused is not None:
        raise Refusal(*refused)


def _check_reasons(kind: str, reasons: Collection[str], cursors: AbstractSet[str], *, base: str | None) -> None:
    """Refuse a `resume` that does not name why it runs, or reasons on another kind (DESIGN §8).

    What the harness can check of the reasons, it does: each cursor the dispatch moves is a reason it runs, and a
    `retarget` is for a PR whose blocker merged, so it takes no `base`, which says the blocker is still open.

    Raises:
        Refusal: `bad_reason`, for a `resume` with no reason, a reason on another kind, a cursor without its reason,
            or `retarget` with `base`.
    """
    if kind != RunKind.RESUME:
        if reasons:
            raise Refusal("bad_reason", "reasons say why a resume runs; they are for resume only")
        return
    if not reasons:
        raise Refusal(
            "bad_reason",
            f"reasons is required for a resume: name why it runs, one or more of {', '.join(ResumeReason)}",
        )
    for cursor in sorted(cursors):
        needed = REASON_CURSORS.get(cursor)
        if needed is not None and needed not in reasons:
            moved = "review_run" if cursor == "review_run" else f"cursor {cursor}"
            raise Refusal(
                "bad_reason",
                f"{moved} is handled by a resume for {needed}: add {needed} to reasons",
            )
    if ResumeReason.RETARGET in reasons and base is not None:
        raise Refusal(
            "bad_reason",
            "reasons retarget is for a PR whose blocker merged, and base says it is still open",
        )


def _check_start(ctx: Context, key: str) -> bool:
    """Return whether `key` is a private ticket, refusing a dispatch its start record forbids (DESIGN §22).

    A started ticket is private whatever labels it carries. A stopped one is dispatched by nothing until the operator
    starts it again.

    Returns:
        True if the ticket has a start record and is started, False if it has none.

    Raises:
        Refusal: the ticket was stopped (`stopped`), or no tracker tools are known for a private worker
            (`no_read_tools`).
    """
    record = conversation.start_of(ctx.conn, key)
    if record is None:
        return False
    if not conversation.is_started(record):
        raise Refusal("stopped", f"{key} was stopped with `canopy stop`; nothing dispatches it until `canopy start`")
    if ctx.config.tracker.tools() is None:
        raise Refusal(
            "no_read_tools",
            "no tracker tools are known for a private worker; set tracker.mcp_server and read_tools",
        )
    return True


def _starts_privately(ctx: Context, key: str) -> bool:
    """Return whether this dispatch starts a labeled ticket privately, under `tracker.private` (DESIGN §22).

    Only a ticket canopy never ran is started so: one already worked in public keeps its conversation on the tracker.

    Returns:
        True if the run will be private and write the ticket's start record, False if it stays public.

    Raises:
        Refusal: no tracker tools are known for a private worker (`no_read_tools`).
    """
    if not ctx.config.tracker.private or db.has_runs(ctx.conn, key):
        return False
    if ctx.config.tracker.tools() is None:
        raise Refusal(
            "no_read_tools",
            "tracker.private is set, but no tracker tools are known for a private worker; set tracker.mcp_server and "
            "read_tools",
        )
    return True


def _check_label(labels: Sequence[str], key: str, label: str | None) -> str:
    """Refuse a dispatch that does not name one of the operator's queue labels (DESIGN §8, D051).

    This holds the label to config; the claims check it against the tracker source's observation of the ticket first,
    and give one the overseer left out from that observation (`loop.claims`), so it is a claim only where nothing
    observes the ticket. It is recorded with the decision. Labels match case-insensitively, as GitHub's do; the
    configured spelling is returned. The refusal never lists the configured labels, so an overseer cannot copy one from
    it without reading the ticket.

    Returns:
        The configured label `label` names.

    Raises:
        Refusal: `unauthorized`, when no label is named or it is not a configured queue label.
    """
    if label is None:
        raise Refusal("unauthorized", f"label is required: name the queue label you read on {key}")
    for configured in labels:
        if configured.casefold() == label.casefold():
            return configured
    raise Refusal("unauthorized", f"{label!r} is not a configured queue label; name the one you read on {key}")


def _check_repos(ctx: Context, key: str, repos: Sequence[str]) -> tuple[str, ...]:
    """Refuse a repository the run cannot work in, and return the names of the ones it will (DESIGN §18).

    Every name in `repos` must be a repository in the map with a primary clone; naming one the ticket has no unit in yet
    adds that unit. A repository named twice is one unit.

    Returns:
        Each repository's name once, in the order first named.

    Raises:
        Refusal: `unknown_repo`, when none is named, or one is not in the map or has no primary clone;
            `mixed_sandbox`, when some of them are sandboxed and some not (DESIGN §24).
    """
    ws = ctx.workspace
    names = ", ".join(r.name for r in ws.repos) or "none yet"
    if not repos:
        raise Refusal("unknown_repo", f"repos is required: name the repositories for {key} ({names})")
    chosen: list[str] = []
    for repo in repos:
        found = ws.repo(repo)
        if found is None:
            raise Refusal("unknown_repo", f"{repo!r} is not a repository in this workspace ({names})")
        if not found.cloned:
            raise Refusal(
                "unknown_repo",
                f"{repo} has no clone at {found.path}; the operator runs `canopy workspace sync`",
            )
        if found.name not in chosen:
            chosen.append(found.name)
    mixed = sandboxing.mixed(ctx.config.runtime, chosen)
    if mixed is not None:
        raise Refusal("mixed_sandbox", mixed)
    return tuple(chosen)


def _branch(ctx: Context, key: str, kind: str, slug: str | None, repos: Sequence[str]) -> str:
    """Return the run's branch: the ticket's, fixed by its first implement and the same in every unit (D058).

    Raises:
        Refusal: a slug is invalid, names another branch than the recorded one, or is given for a kind other than
            implement (`bad_slug`); or a kind other than implement has no recorded branch to continue, for the ticket
            or in one of `repos` (`no_branch`).
    """
    ticket = db.get_ticket(ctx.conn, key)
    recorded = ticket.branch if ticket is not None and ticket.branch else None
    if kind == RunKind.IMPLEMENT:
        if recorded is None:
            slug = DEFAULT_SLUG if slug is None else slug
            if not valid_slug(slug):
                raise Refusal("bad_slug", f"slug must match {SLUG_RE.pattern}")
            return branch_name(ctx.config.trust.branch_prefix, key, slug)
        if slug is not None and branch_name(ctx.config.trust.branch_prefix, key, slug) != recorded:
            raise Refusal(
                "bad_slug",
                f"{key}'s branch is {recorded}, named by its first implement; leave out slug",
            )
        return recorded
    if slug is not None:
        raise Refusal("bad_slug", f"{kind} continues the ticket's recorded branch; slug is for implement")
    if recorded is None:
        raise Refusal("no_branch", f"{key} has no branch in the journal for {kind} to continue; dispatch implement")
    with_branch = {str(u.repo) for u in db.units(ctx.conn, key) if u.branch}
    for repo in repos:
        if repo not in with_branch:
            raise Refusal(
                "no_branch",
                f"{key} has no branch in {repo} for {kind} to continue; dispatch implement with repos {repo}",
            )
    return recorded


def _check_base(prefix: str, branch: str, base: str) -> None:
    """Refuse a base that is not another ticket's agent branch, so a PR cannot target a release branch (DESIGN §10).

    Raises:
        Refusal: `bad_base`, when `base` is not the branch prefix and one plain ref component, or is `branch` itself.
    """
    tail = base.removeprefix(prefix)
    if tail == base or BASE_TAIL_RE.fullmatch(tail) is None:
        raise Refusal("bad_base", f"base must be another ticket's branch, {prefix}<KEY>-<slug>")
    if base == branch:
        raise Refusal("bad_base", f"{branch} cannot be stacked on itself")


def _check_plan_base(prefix: str, key: str, base: str) -> None:
    """Refuse a plan's base that is not another ticket's agent branch (DESIGN §10): a plan has no branch to compare.

    Raises:
        Refusal: `bad_base`, when `base` has not the shape `_check_base` asks, or is a branch named for `key` itself.
    """
    _check_base(prefix, "", base)
    named = f"{prefix}{key}"
    if base == named or base.startswith(f"{named}-"):
        raise Refusal("bad_base", f"{key}'s plan cannot be stacked on {base}, a branch of its own")


def _check_persona(ctx: Context, key: str, kind: str) -> personas.Persona | None:
    """Return the persona a `kind` run for `key` gets, its own, the ticket's, or `[personas]`'s, read now (DESIGN §31).

    It is never fallen back from: a run in a voice nobody chose would read as the chosen one's. A refusal spends no
    attempt and leases no slot, and raises an attention item of its guard's name, since only the operator can fix it.

    Returns:
        The persona, or None for a kind no persona reaches.

    Raises:
        Refusal: `persona_missing`, when the persona has no file, or `bad_persona`, when its file is one canopy would
            not put in a prompt.
    """
    agent = personas.agent_of(kind)
    if agent is None:
        return None
    try:
        return personas.for_run(ctx.conn, ctx.config, agent, key)
    except personas.PersonaError as e:
        raise Refusal(e.guard, e.reason, attention=e.guard) from e


def _check_model(ctx: Context, key: str, kind: str, *, private: bool) -> tuple[str | None, str | None]:
    """Return the model a `kind` run asks for, looked up now in the list the runtime would look it up in (DESIGN §13).

    The model is the one ticket `key`'s override chooses for the run's agent, else, for a worker, the arm of a
    `runtime.trials.worker` trial that drew the ticket (`trials`, drawing it now at its first implement), else the one
    a `runtime.worker_model_rules` rule chose by the ticket's approved plan (`worker_rules`), else the one
    `runtime.models` chooses for the agent the run's template runs, which canopy writes into that agent's definition.
    The list is read in the workspace root, not a repository's clone or slot, whose own runtime config could change it.
    It is never fallen back from: a run on a model nobody chose would read as the one the operator chose. A refusal
    spends no attempt and leases no slot, and raises an attention item of its guard's name, since only the operator can
    fix it.

    Returns:
        The model as the run records it, `provider/model` or `provider/model@variant`, or None when nothing chooses one
        for the agent, which runs on the runtime's default; and the rule that chose it, or None for none.

    Raises:
        Refusal: `model_missing`, when the runtime does not list the model or its variant, or `model_list_failed`, when
            its list could not be read.
    """
    runtime = ctx.config.runtime
    agent = ticket_models.agent_of(kind)
    worker = runtime.private_worker_cmd if private else runtime.worker_cmd
    template = runtime.plan_cmd if agent == "planner" else worker
    models = ticket_models.models_for(ctx.conn, ctx.config, key, agent)
    mine = ticket_models.override(ctx.conn, key, agent)
    worker = agent == "worker" and mine is None
    drawn = trials.for_run(ctx.conn, ctx.config, key, kind) if worker else None
    arm = drawn.arm if drawn is not None else None
    ruled = worker_rules.for_run(ctx.conn, ctx.config, ctx.state_dir, key, kind) if worker and arm is None else None
    if arm is not None:
        models[agent] = arm
    elif ruled is not None:
        models[agent] = ruled.model
    model = agent_models.of_template(models, template)
    if model is None:
        return None, None
    if mine == model.name:
        # A code span, so the web UI sets the command as code, as any other item's command (ui/DESIGN.md).
        chosen = f"for {key}'s {agent} runs (`canopy model {key}{_agent_flag(agent)}`)"
    elif drawn is not None and arm is not None:
        chosen = f"by runtime.trials.worker (until {drawn.until}), which drew {key} into this arm"
    elif ruled is not None:
        chosen = f"by runtime.worker_model_rules ({ruled.rule}) for {key}'s approved plan"
    else:
        chosen = "in runtime.models"
    try:
        agent_models.check(
            ctx.runner,
            ctx.workspace.root,
            model,
            version=ctx.config.runtime.version,
            chosen=chosen,
            conn=ctx.conn,
        )
    except agent_models.ModelError as e:
        raise Refusal(e.guard, e.reason, attention=e.guard) from e
    return model.name, ruled.rule if ruled is not None else None


def _agent_flag(agent: ticket_models.Agent) -> str:
    # The `--agent` `canopy model` names `agent` with: none for the workers, whose override `canopy model KEY` sets.
    return "" if agent == "worker" else f" --agent {agent}"


def _check_notice(ctx: Context, tick_id: int, kind: str, reasons: Collection[str]) -> None:
    """Refuse a `resume` for CI when the operator set or cleared a notice to workers after this tick read the journal.

    The overseer decided from a state block without it, and a CI fix at a failure the notice explains spends an
    attempt that never resets (D030); the loop's next tick, which the notice wakes, decides with it (DESIGN §8).

    Raises:
        Refusal: (`notice_changed`) the notice moved after the tick's read.
    """
    if kind != RunKind.RESUME or ResumeReason.CI not in reasons:
        return
    tick = db.get_tick(ctx.conn, tick_id)
    read = tick.read_at if tick is not None else None
    if read is not None and notice.moved_after(ctx.conn, read):
        raise Refusal(
            "notice_changed",
            "the operator set or cleared a notice to workers after this tick read the journal; the next tick decides "
            "the resume for CI with it",
        )


def _guard(
    ctx: Context,
    key: str,
    kind: str,
    repos: Sequence[str],
    *,
    planned: Sequence[str] = (),
    reasons: Collection[str] = (),
    reserved: int = 0,
    spawning: int | None = None,
    asking_tick: int | None = None,
) -> tuple[int, int]:
    """Refuse unless a `kind` run for `key` over `repos` may start now. Returns the run's attempt number and limit.

    Attempt limits and the CI cooldown are per unit: the run is refused if any unit it covers is at its limit or, for
    a `resume` whose only reason is `ci`, in its cooldown. A unit's limit is the policy's plus the runs the operator
    granted it (DESIGN §22). The run's attempt number and limit are those of the unit with the most runs of the kind.
    `planned` holds the tickets a dry run has already dispatched this tick; each counts as a running run, as each run
    recorded for the tick to spawn does, but `spawning`, the one being spawned (DESIGN §40). `reserved` workers are
    held for the harness's dispatches to come (DESIGN §37).

    Returns:
        The run's attempt number and attempt limit.

    Raises:
        Refusal: a run is already working `key`, is recorded for it, or the dry run dispatched it (`running`), the
            newest runs say the agent's runtime is failing (`runtime_failing`, `policy.outage`), a unit,
            or the ticket for a plan, is at its attempt limit (`attempt_limit`) or a unit in its CI cooldown
            (`cooldown`), or the workers are at capacity (`capacity`), or the run would leave fewer free than
            `reserved` (`reserved`). A refusal about one unit names its repository.
    """
    running = db.running_runs(ctx.conn, "runs", held_tick=asking_tick)
    planned = _check_running(ctx, key, running, planned, spawning=spawning, asking_tick=asking_tick)
    # Before the attempt limits: a refusal makes no run, so an outage spends no ticket's attempts (DESIGN §15).
    outage = policy.outage(ctx.conn, ctx.config, datetime.now(UTC))
    if outage is not None:
        raise Refusal(policy.RUNTIME_FAILING, outage.detail)
    if kind == policy.FEEDBACK_PLAN:
        return _guard_feedback_plan(ctx, key, repos, running, planned, reserved=reserved, asking_tick=asking_tick)
    if kind in policy.TICKET_KINDS:
        # A plan is the ticket's, not a unit's: its count is per ticket.
        done = policy.ticket_attempts(ctx.conn, kind).get(key, 0)
        ticket_limit = policy.ticket_limit(ctx.conn, ctx.config, key, kind)
        refused = policy.blocked(key, kind, counts={kind: done}, limit=ticket_limit, cooldown_until=None)
        if refused is not None:
            raise Refusal(*refused)
        _check_capacity(ctx, running, planned, reserved=reserved, asking_tick=asking_tick)
        return done + 1, ticket_limit
    counts = policy.attempts(ctx.conn)
    granted = policy.grants(ctx.conn)
    cooldowns = policy.ci_cooldowns(ctx.conn, ctx.config, datetime.now(UTC))
    # (attempt, -limit) per unit: the unit with the most runs sets both, and of those, the one with the lowest limit.
    numbered: list[tuple[int, int]] = []
    for repo in repos:
        unit = policy.unit(key, repo)
        unit_counts = counts.get(unit, dict.fromkeys(policy.KINDS, 0))
        limit = policy.unit_limits(ctx.config, granted.get(unit, {}))[kind]
        refused = policy.blocked(
            f"{key} in {repo}",
            kind,
            counts=unit_counts,
            limit=limit,
            cooldown_until=cooldowns.get(unit),
            reasons=frozenset(reasons),
        )
        if refused is not None:
            raise Refusal(*refused, repo=repo)
        numbered.append((unit_counts[kind] + 1, -limit))
    _check_capacity(ctx, running, planned, reserved=reserved, asking_tick=asking_tick)
    attempt, negative_limit = max(numbered, default=(1, -policy.limits(ctx.config)[kind]))
    return attempt, -negative_limit


def _check_running(
    ctx: Context,
    key: str,
    running: Iterable[records.Run],
    planned: Sequence[str],
    *,
    spawning: int | None,
    asking_tick: int | None,
) -> list[str]:
    """Refuse a second run of `key`: one running, one recorded for the tick to spawn, or one this dry run dispatched.

    Returns:
        `planned`, with each run recorded for the tick to spawn but `spawning`: each holds a worker as a running one
        does (DESIGN §40).

    Raises:
        Refusal: (`running`) `key` has a run running, recorded, or dispatched by this dry run.
    """
    for run in running:
        if run.ticket_key == key:
            detail = f"run {run.id} is already working {key}"
            if run.status is not RunStatus.RUNNING:
                detail = f"run {run.id} already holds {key}'s dispatch for this tick"
            raise Refusal("running", detail)
    held = recorded_runs.holding(ctx.conn, but=spawning, asking_tick=asking_tick)
    for recorded in held:
        if recorded.kind is RecordedKind.DISPATCH and recorded.ticket_key == key:
            raise Refusal(
                "running",
                f"recorded run {recorded.id} is already {key}'s one run, which the tick starts once the overseer's "
                "run ends",
            )
    if key in planned:
        raise Refusal("running", f"this dry run already dispatched {key}")
    return [*planned, *(f"{RECORDED_PREFIX}{r.id}" for r in recorded_runs.workers(held))]


def _guard_feedback_plan(
    ctx: Context,
    key: str,
    repos: Sequence[str],
    running: Sequence[object],
    planned: Sequence[str],
    *,
    reserved: int,
    asking_tick: int | None,
) -> tuple[int, int]:
    """Refuse a feedback plan run for a unit at its limit, or past capacity (DESIGN §32, TRUST_MODEL T3).

    Its runs count per unit, apart from the unit's other kinds, and never reset; the operator's grants raise the limit.

    Returns:
        The run's attempt number and attempt limit: the unit with the most feedback plan runs sets both.

    Raises:
        Refusal: a unit at its feedback plan limit (`attempt_limit`), naming its repository, `capacity`, or `reserved`.
    """
    counts = policy.feedback_plan_attempts(ctx.conn)
    granted = policy.grants(ctx.conn)
    numbered: list[tuple[int, int]] = []
    for repo in repos:
        unit = policy.unit(key, repo)
        done = counts.get(unit, 0)
        limit = policy.feedback_plan_limit(ctx.config, granted.get(unit, {}))
        refused = policy.blocked(
            f"{key} in {repo}",
            policy.FEEDBACK_PLAN,
            counts={policy.FEEDBACK_PLAN: done},
            limit=limit,
            cooldown_until=None,
        )
        if refused is not None:
            raise Refusal(*refused, repo=repo)
        numbered.append((done + 1, -limit))
    _check_capacity(ctx, running, planned, reserved=reserved, asking_tick=asking_tick)
    attempt, negative_limit = max(numbered, default=(1, -ctx.config.policy.max_feedback_plan_attempts))
    return attempt, -negative_limit


def _check_capacity(
    ctx: Context,
    running: Sequence[object],
    planned: Sequence[str],
    *,
    reserved: int,
    asking_tick: int | None,
) -> None:
    """Refuse when `max_workers` runs that hold a slot are running: workers', reviews', tasks', plans' (§21, §36, §43).

    Raises:
        Refusal: `capacity`, when running runs, review runs, task runs, and those in `planned`, the dry run's and the
            recorded ones, number `max_workers` or more; `reserved`, when the run would leave fewer free than the
            `reserved` workers the harness's dispatches to come hold ahead of it (DESIGN §37).
    """
    max_workers = ctx.config.capacity.max_workers
    others = sum(
        len(db.running_runs(ctx.conn, t, held_tick=asking_tick)) for t in ("review_runs", "task_runs", "epic_runs")
    )
    busy = len(running) + others + len(planned)
    if busy >= max_workers:
        held = sum(p.startswith(RECORDED_PREFIX) for p in planned)
        planned_note = f", counting {len(planned) - held} this dry run dispatched" if len(planned) > held else ""
        planned_note += f", counting {held} recorded for the tick to start after the overseer" if held else ""
        raise Refusal("capacity", f"{busy} of {max_workers} workers are running{planned_note}")
    if busy + reserved >= max_workers:
        raise Refusal(
            "reserved",
            f"{max_workers - busy} of {max_workers} workers are free, and the harness's dispatches to come this tick "
            f"that rank above this one hold {reserved} (the state block's `dispatches_to_come`)",
        )


def _lease_all(ctx: Context, key: str, repos: Sequence[str]) -> list[tuple[str, Leased]]:
    """Lease a slot in each repository's pool, or none: a lease that fails returns those already made (DESIGN §18).

    Returns:
        Each repository's name and its lease, with the pool that made it, in the order of `repos`.

    Raises:
        Refusal: `no_slot`, when a repository's pool could not lease a slot.
    """
    kind = ctx.config.pools.backend
    leases: list[tuple[str, Leased]] = []
    for repo in repos:
        try:
            leases.append((repo, Leased(ctx.pool(repo).lease(key), kind)))
        except pools.PoolError as e:
            _return_all(ctx, leases)
            raise Refusal("no_slot", f"{repo}: {e}") from e
    return leases


def _return_all(ctx: Context, leases: Iterable[tuple[str, Leased]]) -> None:
    """Return slots a dispatch leased and cannot use. A return that fails is left to the next tick's reconcile."""
    for repo, leased in leases:
        lease = leased.lease
        with contextlib.suppress(pools.PoolError):
            ctx.pool_of(leased.pool, repo).return_slot(
                lease.path,
                lease_id=lease.lease_id,
                lease_holder=lease.lease_holder,
            )


def _spawn(
    ctx: Context,
    *,
    tick_id: int,
    key: str,
    kind: str,
    plan: Plan,
    leases: Iterable[tuple[str, Leased]],
    attempt: int,
    limit: int,
    context: str | None,
    review: str | None = None,
    reasons: Collection[str] = (),
    persona: personas.Persona | None = None,
    model: str | None = None,
    model_rule: str | None = None,
    spawning: int | None = None,
) -> Started:
    # `model` is what the run's agent runs on, as `_check_model` found it listed; None for the runtime's default.
    # `model_rule` is the rule that chose it, if one did.
    cfg = ctx.config
    branch = plan.branch
    # A stacked run starts from, and opens its PRs against, the other ticket's branch; `_run` checks it is on origin.
    slots = tuple(
        db.RunSlot(
            repo=repo,
            slot_path=leased.lease.path,
            lease_id=leased.lease.lease_id,
            lease_holder=leased.lease.lease_holder,
            base_branch=plan.base if plan.base is not None else leased.lease.base_branch,
            pool=leased.pool,
        )
        for repo, leased in leases
    )
    desk = desk_path(ctx, key) if in_desk(kind, plan.repos) else None
    # A plan and a feedback plan each write a plan, with one prompt for public and private tickets.
    planning = kind in (policy.PLAN, policy.FEEDBACK_PLAN)
    # The level the planner is asked at, kept on its run so a report can split plans by it (DESIGN §25).
    offered = (
        cfg.policy.planner_may_approve
        if planning and cfg.policy.planner_approves() and plan_guards.planner_may_approve(ctx, key, kind)
        else PlannerApproval.OFF
    )
    prs = _unit_prs(ctx, key)
    bases = {s.base_branch for s in slots}
    repliers = ", ".join(f"`{r}`" for r in cfg.trust.authorized_repliers)
    first = slots[0]
    values = {
        "KEY": key,
        "SLOT": str(desk if desk is not None else first.slot_path),
        "BRANCH": branch,
        "BASE": first.base_branch if len(bases) == 1 else "each repository's base branch, listed under Repositories",
        "STACKING": stacking_note(branch, plan.base),
        "REPOSITORIES": _planned_repositories(ctx, kind, branch, slots, prs=prs, desk=desk, base=plan.base),
        "TRACKER_PROVIDER": cfg.tracker.provider,
        "NEEDS_HUMAN_LABEL": cfg.tracker.needs_human_label,
        "TIMEOUT_MINUTES": str(cfg.runtime.worker_timeout_minutes),
        "ATTEMPT": str(attempt),
        "MAX_ATTEMPTS": str(limit),
        "PR_URL": JOINT_PR_NOTE if plan.joint else _pr_note(prs.get(first.repo or ""), branch),
        # The overseer's, which ticket and PR text can steer: quoted, so no line of it passes for the prompt's own.
        "CONTEXT": quoted(context) if context else None,
        "REVIEW_FINDINGS": review or None,
        # Follows the result, as memory's contract does: the field a resume answers its review's findings in.
        review_answers.REVIEW_ANSWERS: review_answers.contract_text() if review else "",
        "AUTHORIZED_REPLIERS": repliers or "none (no reply may instruct you)",
        "TRUSTED_REVIEWERS": prompts.trusted_reviewers(cfg.trust.trusted_reviewers),
        "LABELS": ", ".join(f"`{label}`" for label in cfg.tracker.labels),
        "MAP": map_note(ctx),
        "WORKER_COMMENT": prompts.worker_comment(cfg.trust.comment_prefix, cfg.trust.comment_suffix),
        "MARK_COMMENTS": prompts.mark_comments(cfg.trust.comment_prefix, cfg.trust.comment_suffix),
        "OPEN_PR": prompts.open_pr(cfg.runtime.pr_skill),
        "PLAN": None,
        "PLAN_FILE": plans.REPLACED,
        "PLAN_OUT": plans.WRITTEN,
        "MAX_PLAN_CHARS": f"{plans.MAX_CHARS:,}",
        "REASONS": prompts.reasons_note(tuple(reasons), private=plan.private),
        "FOLLOW_UPS": _follow_ups_note(ctx, key, private=plan.private),
        "SPLIT": prompts.SPLIT_ADVICE,
        "PLAN_REVIEW": prompts.plan_review(offered, feedback=kind == policy.FEEDBACK_PLAN),
    }
    if kind == policy.FEEDBACK_PLAN:
        values |= {
            "ITEMS_FILE": feedback_items.ITEMS,
            "CHANGES_FILE": feedback_items.CHANGES,
            "PULL_REQUESTS": ", ".join(f"`{prs[s.repo or '']}`" for s in slots),
        }
    # A joint run's worker learns its repositories only from these, so an override without them fails closed.
    required: tuple[str, ...] = prompts.REQUIRED_JOINT if plan.joint and not planning else ()
    # What of a member's epic's plan changing its prompt tells it, which its insert takes out of the member's notice.
    told: tuple[str, ...] = ()
    if planning:
        # One prompt for public and private tickets: a private one's conversation holds the operator's messages, and
        # its start record, not a label, authorizes it (DESIGN §25).
        values["AUTHORIZATION"] = prompts.plan_authorization(cfg.tracker.labels, private=plan.private)
        values["OPERATOR_MESSAGES"] = (
            conversation.prompt_conversation(ctx.conn, key)
            if plan.private
            else conversation.prompt_operator_messages(ctx.conn, key, authorized=_authorized(ctx, key))
        )
    elif plan.private:
        values["CONVERSATION"] = conversation.prompt_conversation(ctx.conn, key)
    else:
        operator = conversation.prompt_operator_messages(ctx.conn, key, authorized=_authorized(ctx, key))
        values["OPERATOR_MESSAGES"] = operator
        values["PREVIOUS_RUNS"] = conversation.prompt_previous_runs(ctx.conn, key)
        # What the worker must hear: the operator's messages (D093), and the comments on artifacts that are authority.
        if operator is not None:
            required = (*required, *prompts.REQUIRED_OPERATOR)
    if review is not None:
        required = (*required, *prompts.REQUIRED_REVIEW)
    # A member of an epic with an approved plan plans and works within it, from a copy its run puts where it starts.
    member = epics.member_epic(ctx.conn, ctx.state_dir, key) if kind in _WITHIN_EPIC else None
    if member is not None:
        # The ids changes of the epic's plan reached it by since it was last told, told once, as data (DESIGN §43).
        pending = epic_changes.pending(ctx.conn, key)
        told = tuple(pending.ids) if pending is not None else ()
        note = prompts.epic_note if kind == policy.PLAN else prompts.epic_work_note
        values["EPIC"] = note(member.epic_id, member.entries, epics.EPIC_COPY, dropped=member.dropped, changed=told)
        required = (*required, *prompts.REQUIRED_EPIC)
    # `_run` writes the copy where the worker starts: its desk, or its one worktree (DESIGN §25).
    followed = plan_guards.plan_note(ctx, key, kind, (desk or first.slot_path) / plans.COPY, reasons)
    if followed is not None:
        values["PLAN"], values["SPLIT"], split_required = _followed_values(ctx, key, followed, private=plan.private)
        required = (*required, *prompts.REQUIRED_PLAN_COPY, *split_required)
    # `_run` copies them where the worker starts, as it does the plan, its epic's beside its own (DESIGN §22, §43).
    attached = attachments.of(ctx.conn, conversation.Ref(conversation.TICKET, key))
    epic = attachments.epic_of(ctx.conn, key)
    epic_attached = attachments.of(ctx.conn, epic) if epic is not None else []
    values["ATTACHMENTS"] = prompts.attachments_note(
        (desk or first.slot_path) / attachments.RUN_DIR,
        attachments.sizes(attached),
        epic=str(epic),
        epic_files=attachments.sizes(epic_attached, under=attachments.EPIC_DIR),
    )
    if attached or epic_attached:
        required = (*required, *prompts.REQUIRED_ATTACHMENTS)
    if kind == RunKind.RESUME:
        _check_retired_overrides(ctx, plan.repos)
    prompt, remembered, replied = _render(
        ctx,
        key,
        kind,
        values,
        required,
        repos=plan.repos,
        private=plan.private,
        persona=persona,
        model=model,
        planner_model=followed.planner_model if followed is not None else None,
    )

    run_id = db.insert_run(
        ctx.conn,
        tick_id=tick_id,
        key=key,
        kind=kind,
        branch=branch,
        slots=slots,
        runs_dir=runs_dir(ctx),
        # A plan or a feedback plan pushes nothing, and leaves the ticket's branch and units as they are.
        works_units=kind not in (*policy.TICKET_KINDS, policy.FEEDBACK_PLAN),
        started=outbox.run_started(cfg, key=key, kind=kind, branch=branch, attempt=attempt, limit=limit),
        private=plan.private,
        check=functools.partial(_check_start_again, ctx, key, plan),
        plan_id=followed.plan_id if followed is not None else None,
        reasons=tuple(r for r in ResumeReason if r in reasons),
        rendered=functools.partial(
            _record_rendered,
            ctx,
            remembered=remembered,
            replied=replied,
            feedback_plan_id=followed.feedback_plan_id if followed is not None else None,
            rendered_in=(key, kind, persona),
            epic_told=told,
        ),
        feedback_plan_id=followed.feedback_plan_id if followed is not None else None,
        persona=persona.name if persona is not None else None,
        persona_digest=persona.digest if persona is not None else None,
        persona_text=persona.text if persona is not None else None,
        model=model,
        model_rule=model_rule,
        plan_review=offered if planning else None,
    )
    pid = _launch(ctx, run_id, prompt, spawning)
    return Started(run_id=run_id, branch=branch, slots=slots, pid=pid, label=plan.label, desk=desk, starts=plan.starts)


def _authorized(ctx: Context, key: str) -> list[records.Message]:
    """The messages of a public ticket's comments on artifacts that are authority, which its worker hears (§38).

    Returns:
        The messages, oldest first.
    """
    return artifact_authority.authorized(ctx.conn, key, frozenset(ctx.config.artifacts.authorized_authors))


def _follow_ups_note(ctx: Context, key: str, *, private: bool) -> str:
    """Return an implement's or a resume's `{{FOLLOW_UPS}}`: whether its worker may file follow-ups, and how (§18).

    Returns:
        What a follow-up is, the bound, the repositories it may name, and the result field; or why it files none.
    """
    limit = ctx.config.policy.max_follow_ups
    parent = follow_ups.get_follow_up(ctx.conn, key)
    if parent is not None:
        return prompts.no_follow_ups(f"{key} is itself a follow-up of {parent.parent_key}, and a follow-up files none")
    if limit == 0:
        return prompts.no_follow_ups("the operator set policy.max_follow_ups to 0")
    return prompts.follow_ups(
        limit,
        [r.name for r in ctx.workspace.repos],
        needs_human=ctx.config.tracker.needs_human_label,
        labels=ctx.config.tracker.labels,
        private=private,
    )


def _followed_values(
    ctx: Context,
    key: str,
    followed: plan_guards.Followed,
    *,
    private: bool,
) -> tuple[str, str, tuple[str, ...]]:
    """Return the `{{PLAN}}` and `{{SPLIT}}` of an implement or a resume that follows a plan, and what they require.

    With the ticket's plan's split approved, the worker does the first piece and files the rest, within the follow-ups
    `_follow_ups_note` lets it file, and a private one none, since its follow-ups carry nothing from the plan (DESIGN
    §18, §25); a resume that follows a feedback plan keeps to the first piece and files none. An override that drops
    `{{SPLIT}}` then fails to render, since its worker would do the whole plan.

    Returns:
        The plan's note, the split's, and the placeholders the prompt must then use beside `{{PLAN}}`.
    """
    if followed.pieces is None:
        return followed.note, prompts.SPLIT_ADVICE, ()
    if followed.feedback_plan_id is not None:
        return followed.note, prompts.feedback_split_note(followed.pieces), prompts.REQUIRED_SPLIT
    limit = ctx.config.policy.max_follow_ups
    if private or follow_ups.get_follow_up(ctx.conn, key) is not None:
        limit = 0
    return followed.note, prompts.split_note(followed.pieces, limit), prompts.REQUIRED_SPLIT


def _launch(ctx: Context, run_id: int, prompt: str, spawning: int | None) -> int:
    """Write run `run_id`'s prompt, readable only by the operator, and spawn its detached `canopy _run`.

    `spawning` is the recorded run it starts, if any, which names it first (DESIGN §40).

    Returns:
        The pid of `canopy _run`, which claims the run.

    Raises:
        Refusal: `spawn_failed`, when the prompt could not be written or the process started; the run is closed
            `crashed`.
        RuntimeError: the run's row is gone, which nothing but a broken journal does.
    """
    run = db.get_run(ctx.conn, run_id)
    if run is None:
        raise RuntimeError(f"run {run_id} vanished")
    try:
        logs.write_private(prompt_file(ctx, run_id), prompt)
        argv = [*procs.CANOPY, "_run", str(run_id)]
        recorded_runs.starting(ctx.conn, spawning, run_id)
        pid = ctx.runner.spawn(argv, cwd=ctx.repo_root, log_path=Path(run.log_path))
    except (OSError, procs.ProcError) as e:
        note = json.dumps({"harness": f"could not start the worker: {e}"})
        conversation.close_run(ctx.conn, ctx.config, run, RunStatus.CRASHED, note)
        raise Refusal("spawn_failed", str(e)) from e
    db.claim_run(ctx.conn, "runs", run_id, pid)
    return pid


def _check_retired_overrides(ctx: Context, repos: Sequence[str]) -> None:
    """Refuse every `resume` while the operator overrides a retired `fix-ci` prompt (DESIGN §8).

    Nothing renders that file now, so a `resume` for CI would run without the operator's instructions in it. The
    refusal raises an attention item on the unit, since it holds every `resume`, not only CI's, and would otherwise
    look idle.

    Raises:
        Refusal: `bad_prompt`, with the `fix_ci_override` attention item, while such an override exists.
    """
    found = prompts.retired_overrides(ctx.config)
    if not found:
        return
    names = " and ".join(str(p) for p in found)
    raise Refusal(
        "bad_prompt",
        f"{names} overrides a fix-ci prompt, which canopy no longer uses: a resume fixes CI now. Merge what it adds "
        "into your override of worker-resume.md (or worker-resume-private.md), under its failed-checks section, then "
        "remove it",
        repo=repos[0] if len(repos) == 1 else None,
        attention=FIX_CI_OVERRIDE,
    )


def _render(
    ctx: Context,
    key: str,
    kind: str,
    values: Mapping[str, str | None],
    required: Sequence[str],
    *,
    repos: Collection[str],
    private: bool,
    persona: personas.Persona | None,
    model: str | None,
    planner_model: str | None,
) -> tuple[str, memory.Rendered | None, replies.Rendered | None]:
    """Render the worker prompt, with agent memory's part (§28), how its comments reach GitHub (§29), and its persona.

    `model` is the one the run's agent runs on, which the commit trailer names (`prompts.commit_trailer`), and
    `planner_model` that of the planner whose approved plan it follows, which a second trailer names
    (`prompts.planner_trailer`).

    Returns:
        The prompt; memory's part of it for the run to record, or None when no memory tier reaches the run; and the
        comments' part, or None for a kind that comments nowhere.

    Raises:
        Refusal: `bad_prompt`, when the prompt file cannot be read or does not render, or a list of one of `repos` the
            run would hear cannot be used (§42).
    """
    lists: list[checklists.Checklist] = []
    if checklists.reminded(kind):
        # Read now to refuse a list canopy cannot use, and to tell the worker its push may be held: the run reads its
        # lists again as it starts, into its answers directory, and never runs without them.
        try:
            lists = checklists.for_repos(ctx.config, repos)
        except checklists.ChecklistError as e:
            raise Refusal("bad_prompt", str(e)) from e
    # Follows the result, as memory's contract does: the field a run given a list answers it in (§42).
    values = {**values, checklist_answers.CHECKLIST: checklist_answers.contract_text(lists)}
    remembered = memory.render(ctx.conn, ctx.config, key=key, kind=kind, repos=repos)
    if remembered is not None:
        values = {**values, **remembered.values}
        required = (*required, *remembered.required)
    units = {str(u.pr_url) for u in db.units(ctx.conn, key) if u.pr_url and u.repo in repos}
    sent = {pr: ids for pr, ids in drafts.sent_by_pr(ctx.conn).items() if pr in units}
    replied = replies.render(ctx.config, kind, private=private, sent=sent)
    if replied is not None:
        values = {**values, **replied.values}
        required = (*required, *replied.required)
    try:
        prompt = prompts.render_worker(
            ctx.config,
            kind,
            values,
            required=required,
            private=private,
            notice=notice.for_prompt(ctx.conn),
            persona=persona,
            model=model,
            planner_model=planner_model,
        )
    except (OSError, prompts.PromptError) as e:
        raise Refusal("bad_prompt", str(e)) from e
    return prompt, remembered, replied


def _record_rendered(
    ctx: Context,
    run_id: int,
    *,
    remembered: memory.Rendered | None,
    replied: replies.Rendered | None,
    feedback_plan_id: int | None,
    rendered_in: tuple[str, str, personas.Persona | None],
    epic_told: Collection[str] = (),
) -> None:
    """Record what run `run_id`'s prompt was rendered under, inside the transaction that inserts it.

    A `resume` that follows a feedback plan spends its approval here, so one approval goes ahead once (DESIGN §32).
    `rendered_in` is the run's ticket, kind, and persona: a persona chosen for its agent's next run alone is spent
    here, so it reaches that run alone (§31). `epic_told` are the ids of its epic's plan's changes the prompt told a
    member's run, which leave the member's notice here, so a run is told them once (§43).

    Raises:
        Refusal: (`unplanned`) the feedback plan is no longer approved and unspent; the run is not inserted.
    """
    if remembered is not None:
        memory.record_rendered(ctx.conn, run_id, remembered)
    if replied is not None:
        replies.record_rendered(ctx.conn, run_id, replied)
    key, kind, persona = rendered_in
    if epic_told:
        epic_changes.told(ctx.conn, key, epic_told)
    agent = personas.agent_of(kind)
    if agent is not None and persona is not None:
        personas.spend_next(ctx.conn, key, agent, persona.name)
    if feedback_plan_id is not None and not feedback_plans.spend(ctx.conn, feedback_plan_id, run_id):
        raise Refusal(
            "unplanned",
            f"feedback plan {feedback_plan_id} was replaced or spent while this dispatch was planned",
        )


def _check_start_again(ctx: Context, key: str, plan: Plan) -> None:
    """Check the start record again inside the run's insert, writing it for a run that starts the ticket (DESIGN §22).

    `canopy stop` marks the record in a transaction of its own, so whichever commits first wins.

    Raises:
        Refusal: the ticket was stopped (`stopped`), or started privately (`private`), since the dispatch was planned.
    """
    if plan.starts and conversation.start_of(ctx.conn, key) is None:
        db.set_start(ctx.conn, conversation.TICKET, key, status=StartStatus.STARTED, channel=conversation.LABEL)
    if plan.private != conversation.is_started(conversation.start_of(ctx.conn, key)):
        what = "was stopped" if plan.private else "was started privately"
        raise Refusal("stopped" if plan.private else "private", f"{key} {what} while this dispatch was planned")


def _unit_prs(ctx: Context, key: str) -> dict[str, str]:
    """Return the PR the journal recorded for each of `key`'s units, by repository name."""
    found: dict[str, str] = {}
    for u in db.units(ctx.conn, key):
        if u.pr_url:
            found[str(u.repo)] = str(u.pr_url)
    return found


def _pr_note(pr_url: str | None, branch: str) -> str:
    return pr_url or f"not recorded; look up the PR for `{branch}` through the GitHub MCP"
