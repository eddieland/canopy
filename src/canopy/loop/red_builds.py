"""What the harness would do about a red build, derived in shadow (DESIGN §37, ROADMAP M38), so `ci_red` is measured.

`phases` says that `ci_red` holds, and a `wait` and a `resume` both agree with it, so its comparison cannot say whether
the harness would do the right one. Each tick, for each ticket only that row held for, the ones the harness would take,
this derives the one move §37 names, from the observations and the journal alone:

- `resume`, naming the checks that failed past the unit's `ci` cursor;
- `wait`, held by one of `BuildHold`: a label of the PR's that `policy.hold_labels` names, which people shelved it with;
  a blocker the PR is stacked on whose own checks failed; the unit's `resume` limit; or the cooldown after a run on CI;
- `leave`, for the overseer: a check that may have run while a notice was in force, since whether the notice explains it
  is judgment; failures a worker already had; an item the overseer holds on the ticket; a `resume` a feedback plan
  gates; more than one red unit; and anything it rests on that no source read.

No source says when a check started, so one may have run during a notice when any was in force between `max_age_minutes`
before its head was first observed and its failure was: that leaves more to the overseer, never less.

Nothing acts on these rows, and the state block does not show them. The PR's labels are not kept past the next read, so
the move is recorded in `build_derivations` as the tick reads it, and `canopy agreement` compares it with what the
overseer did (`compare`), a row for each action. Enabling either is a PR of its own, on a measurement of them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Final

from canopy.core import db, notice, observe, records
from canopy.core.vocab import BuildAction, BuildHold, CheckStatus, Phase, PrState, ResumeReason, RunKind
from canopy.loop import claims, harness_dispatches, phases
from canopy.runs import feedback_plans, policy
from canopy.runs.dispatch import Refusal

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Sequence
    from datetime import datetime

    from canopy.core.context import Context

_RESUME: Final = "dispatch:resume"
#: The guards that refuse a `resume` for want of room, not for anything about the build: the overseer asked for it.
_ROOM: Final = frozenset(f"{RunKind.RESUME}:{g}" for g in ("capacity", "reserved", "no_slot", policy.RUNTIME_FAILING))


@dataclass(frozen=True)
class Move:
    """What the harness would do this tick about the red build of a ticket only `ci_red` held for."""

    ticket_key: str
    repo: str
    action: BuildAction
    #: The checks a resume names, or why it waits or is left to the overseer.
    reason: str
    #: What holds it, for a wait alone.
    held_by: BuildHold | None = None


def derive(ctx: Context, tick_id: int, derived: Iterable[phases.Derived], now: datetime) -> list[Move]:
    """Derive the harness's move for each ticket of tick `tick_id`'s derivation `derived` only `ci_red` held for.

    A ticket with any stale subject, or that is no fresh, open candidate, has none: the harness would not take it.

    Returns:
        Them, by ticket.
    """
    by_ticket: dict[str, list[phases.Derived]] = {}
    for d in derived:
        by_ticket.setdefault(d.ticket_key, []).append(d)
    red = {key: found for key, found in by_ticket.items() if _alone(found)}
    if not red:
        return []
    kept = harness_dispatches.held(ctx.conn)
    return [_move(ctx, tick_id, key, red[key], now, kept=key in kept) for key in sorted(red)]


def record(conn: sqlite3.Connection, tick_id: int, moves: Iterable[Move]) -> None:
    """Record what tick `tick_id` derived, in one transaction."""
    columns = ("tick_id", "ticket_key", "repo", "action", "reason", "held_by")
    rows = [(tick_id, m.ticket_key, m.repo, m.action, m.reason, m.held_by) for m in moves]
    with db.transaction(conn):
        records.insert_rows(records.BuildDerivation, columns).many(conn, rows)


@dataclass(frozen=True)
class Compared:
    """How the move derived for one ticket compares with what the overseer did about it in one tick."""

    ticket_key: str
    #: `resume` or `wait`: a move left to the overseer is not compared.
    action: BuildAction
    #: Why it disagrees; None when it agrees.
    why: str | None = None
    #: On a disagreement, what the overseer decided, or what a guard refused it when it decided nothing, as
    #: `phases.Compared` has them; each beside what held the build where the move was a wait, so a ruling on one hold is
    #: of no other.
    decided: Sequence[str] = ()
    refused: Sequence[str] = ()
    #: On a disagreement, the one decision the move allows.
    allowed: Sequence[str] = ()


def compare(conn: sqlite3.Connection, tick_id: int) -> list[Compared]:
    """Compare tick `tick_id`'s moves with the overseer's decisions about their tickets.

    A `resume` agrees when the overseer dispatched one, or asked for one a guard refused for want of room. A `wait`
    agrees when it recorded `wait` and dispatched nothing, or asked for a `resume` the guard that is its hold refused.

    Returns:
        One comparison per ticket with a move the harness did not decide, by key; none for a move left to the overseer.
    """
    rows = (
        records.select(records.BuildDerivation)
        .where("tick_id = ? AND action != ?", tick_id, BuildAction.LEAVE)
        .order_by("ticket_key")
        .all(conn)
    )
    if not rows:
        return []
    said = phases.Decisions.read(conn, tick_id)
    return [
        _compared(row, said.chosen(row.ticket_key), sorted(said.refused.get(row.ticket_key, ())))
        for row in rows
        if row.ticket_key not in said.by_harness
    ]


def _compared(row: records.BuildDerivation, chosen: Sequence[str], refused: Sequence[str]) -> Compared:
    dispatched = any(a.startswith("dispatch:") for a in chosen)
    if row.action is BuildAction.RESUME:
        agrees = _RESUME in chosen or (not dispatched and not _ROOM.isdisjoint(refused))
        allowed = _RESUME
    else:
        agrees = not dispatched and ("wait" in chosen or f"{RunKind.RESUME}:{row.held_by}" in refused)
        allowed = "wait"
    if agrees:
        return Compared(row.ticket_key, row.action)
    despite = "" if row.held_by is None else f" despite {row.held_by}"
    return Compared(
        row.ticket_key,
        row.action,
        f"derived {row.action}: {row.reason}; decided {', '.join(chosen) or 'nothing'}",
        decided=tuple(f"{a}{despite}" for a in chosen),
        refused=() if chosen else tuple(f"{guard}{despite}" for guard in refused),
        allowed=(allowed,),
    )


def _alone(subjects: Sequence[phases.Derived]) -> bool:
    """Whether `ci_red` is the one row that held for a fresh, open candidate, over its derived `subjects`.

    Returns:
        False too for a ticket with a stale subject.
    """
    own = subjects[0]
    if own.repo is not None or own.closed or not own.candidate or any(s.stale is not None for s in subjects):
        return False
    return {p for s in subjects for p in s.phases} == {Phase.CI_RED}


def _move(
    ctx: Context,
    tick_id: int,
    key: str,
    subjects: Sequence[phases.Derived],
    now: datetime,
    *,
    kept: bool,
) -> Move:
    """The move for ticket `key`, `kept` when the overseer holds an item on it.

    Returns:
        The move.
    """
    red = [s.repo for s in subjects if s.phases and s.repo is not None]
    repo = red[0]
    unit = next((u for u in db.units(ctx.conn, key) if u.repo == repo), None)
    pr = _pr(ctx.conn, unit.pr_url if unit is not None else None)
    if len(red) > 1:
        return Move(key, repo, BuildAction.LEAVE, f"more than one of its units is red: {', '.join(red)}")
    if unit is None or pr is None or pr.head_sha is None:
        return Move(key, repo, BuildAction.LEAVE, "its PR's head was not observed")
    cursor = unit.ci_cursor
    failed = [
        c
        for c in failed_checks(ctx, repo, pr.url, pr.head_sha)
        if cursor is None or (c.number is not None and c.number > cursor)
    ]
    return _Build(ctx, tick_id, now, key, repo, pr, failed).move(kept=kept)


@dataclass(frozen=True)
class _Build:
    """The red build of one ticket's one red unit, and what a move for it reads."""

    ctx: Context
    tick_id: int
    now: datetime
    key: str
    repo: str
    pr: records.ObservedPr
    #: The failures past the unit's `ci` cursor.
    failed: Sequence[records.ObservedCheck]

    def move(self, *, kept: bool) -> Move:
        """Return the move: what people shelved waits whatever else is so, then what is judgment, then what holds it."""
        if label := self._hold_label():
            return self._wait(BuildHold.HOLD_LABEL, f"its PR carries the label {label}")
        if why := "the overseer holds an item on it" if kept else self._judgment():
            return self._leave(why)
        checks = ", ".join(sorted({c.name for c in self.failed}))
        return self._stacked() or self._limited() or Move(self.key, self.repo, BuildAction.RESUME, checks)

    def _wait(self, held_by: BuildHold, why: str) -> Move:
        return Move(self.key, self.repo, BuildAction.WAIT, why, held_by)

    def _leave(self, why: str) -> Move:
        return Move(self.key, self.repo, BuildAction.LEAVE, why)

    def _hold_label(self) -> str | None:
        """The first of the PR's labels `policy.hold_labels` names, matched as GitHub matches labels, without case.

        Returns:
            It as the PR carries it, or None.
        """
        held = {label.casefold() for label in self.ctx.config.policy.hold_labels}
        names: list[object] = json.loads(self.pr.labels)
        return next((n for n in names if isinstance(n, str) and n.casefold() in held), None)

    def _judgment(self) -> str | None:
        """Why the failed checks are the overseer's to weigh.

        Returns:
            Why, or None when a `resume` for them needs no judgment: no feedback plan gates it, none may have run during
            a notice, and the claims would take it (`claims.check`), so a worker has not had them all.
        """
        ctx = self.ctx
        if (
            feedback_plans.needed(ctx.config.policy, {ResumeReason.CI})
            or feedback_plans.current(ctx.conn, self.key) is not None
        ):
            return "a feedback plan gates its resume"
        ended = [db.parse_time(c.state_observed_at) for c in self.failed if c.state_observed_at is not None]
        if self.pr.head_observed_at is None or not ended or len(ended) < len(self.failed):
            return "when its checks ran is not known"
        pushed = db.parse_time(self.pr.head_observed_at) - self._max_age
        if any(db.parse_time(n.set_at) <= max(ended) for n in notice.since(ctx.conn, pushed)):
            return "a check may have run while a notice was in force"
        try:
            claims.check(
                ctx,
                self.tick_id,
                self.now,
                key=self.key,
                kind=RunKind.RESUME,
                label=None,
                repos=(self.repo,),
                reasons=(ResumeReason.CI,),
                cursors={},
                review_run=None,
                base=None,
            )
        except Refusal as r:
            return f"the claims refuse its resume {r.guard}"
        return None

    @property
    def _max_age(self) -> timedelta:
        return timedelta(minutes=self.ctx.config.connect.max_age_minutes)

    def _stacked(self) -> Move | None:
        """The move of a PR that targets one of the loop's own branches, or may (§10).

        Returns:
            A wait when the blocker's own checks failed at its head; a move left to the overseer when the blocker's PR
            is not read fresh and open; None for a PR on another base, or on a blocker's whose checks did not fail.
        """
        ctx, base = self.ctx, self.pr.base_ref
        if base is None:
            return self._leave("its PR's base was not observed")
        if not base.startswith(ctx.config.trust.branch_prefix):
            return None
        units = (
            records.select(records.TicketUnit)
            .where("repo = ? AND branch = ? AND ticket_key != ?", self.repo, base, self.key)
            .order_by("ticket_key")
            .all(ctx.conn)
        )
        for unit in units:
            blocker = _pr(ctx.conn, unit.pr_url)
            if blocker is None or blocker.head_sha is None or blocker.state is not PrState.OPEN:
                continue
            if db.parse_time(blocker.observed_at) < self.now - self._max_age:
                continue
            if failed_checks(ctx, self.repo, blocker.url, blocker.head_sha):
                return self._wait(BuildHold.BLOCKER_RED, f"it is stacked on {unit.ticket_key}, whose PR is red")
            return None
        return self._leave(f"no open PR of its base, {base}, was read fresh")

    def _limited(self) -> Move | None:
        """The wait a `resume` for `ci` alone of the unit would be refused for (`policy.blocked`).

        Returns:
            It, or None when neither the unit's limit nor its cooldown holds it.
        """
        ctx, unit = self.ctx, policy.unit(self.key, self.repo)
        refused = policy.blocked(
            f"{self.key} in {self.repo}",
            RunKind.RESUME,
            counts=policy.unit_attempts(ctx.conn, self.key, self.repo),
            limit=policy.unit_limits(ctx.config, policy.grants(ctx.conn).get(unit, {}))[RunKind.RESUME],
            cooldown_until=policy.ci_cooldowns(ctx.conn, ctx.config, self.now).get(unit),
            reasons=frozenset({ResumeReason.CI}),
        )
        if refused is None:
            return None
        guard, why = refused
        return self._wait(BuildHold(guard), why)


def failed_checks(ctx: Context, repo: str | None, url: str, head: str) -> list[records.ObservedCheck]:
    """The checks at `head` of the PR at `url`, in `repo`, whose failure is CI's (§30).

    Returns:
        Them, by name.
    """
    roles = ctx.workspace.check_roles(repo)
    query = records.select(records.ObservedCheck).where("pr_url = ? AND head_sha = ?", url, head).order_by("name")
    return [
        c
        for c in query.all(ctx.conn)
        if roles.fails_ci(c.name) and c.status is CheckStatus.COMPLETED and c.conclusion in observe.FAILED
    ]


def _pr(conn: sqlite3.Connection, url: str | None) -> records.ObservedPr | None:
    return records.select(records.ObservedPr).where("url = ?", url).one(conn) if url is not None else None
