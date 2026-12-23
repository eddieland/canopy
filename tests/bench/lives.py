"""The lives of a large journal's tickets, drawn from a seed: their runs, plans, questions, PRs, and reviews.

A ticket is planned or not, implemented, asks the operator a question now and then, and opens a PR in one repository
or two; its checks go red and its reviewers ask for changes until it is approved and merged, closed, or left open.
Times are seconds since the journal's first moment. Nothing here touches a database: `journal` writes what this draws.

The shares and the lengths are made up to be of a believable size, not measured: what the benchmark needs of them is
that each table holds rows in the numbers, and with the spread, that a journal of years would.
"""

from __future__ import annotations

import contextlib
import random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from canopy.core.vocab import (
    CheckConclusion,
    PlanEffort,
    PlannerApproval,
    PlanStatus,
    PrState,
    ResumeReason,
    ReviewState,
    RunKind,
    RunStatus,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

MINUTE: Final = 60.0
HOUR: Final = 60 * MINUTE
DAY: Final = 24 * HOUR
#: The workspace's repositories, the busiest first. `vault` is private: its workers' runs are.
REPOS: Final = ("api", "web", "mobile", "billing", "infra", "vault")
PRIVATE: Final = "vault"
REPO_WEIGHTS: Final = (30, 28, 16, 12, 8, 6)
CHECKS: Final = ("lint", "unit", "types", "build", "e2e")
REVIEWERS: Final = ("alice", "bob", "carol", "dave", "erin", "frank", "grace")
#: How a run that failed ended, with how often, and what canopy noted of it.
FAILURES: Final = (
    (RunStatus.FAILED, 50, "the worker exited 1 without a result line"),
    (RunStatus.TIMEOUT, 25, "timed out after 90 minutes"),
    (RunStatus.UNKNOWN, 10, "the result line was not JSON"),
    (RunStatus.UNPUSHED, 9, "the branch has commits the worker did not push"),
    (RunStatus.CRASHED, 6, "canopy found the runner gone"),
)
#: The last week is not like the rest, so a report of what changed has something to find: more red checks, and a way to
#: fail that no run ended in before.
ODD_DAYS: Final = 7
NEW_FAILURE: Final = (RunStatus.FAILED, "the push was refused: the remote's hook wants a signed commit")
#: Runs for a red check were `fix-ci` runs before this share of the journal, and resumes for `ci` since.
FIX_CI_UNTIL: Final = 0.3
#: The most rounds of red checks and changes asked for that one PR goes through.
MAX_ROUNDS: Final = 9


@dataclass(eq=False, slots=True)
class Run:
    """A worker or plan run. `journal` numbers it once every run is drawn, in the order they started."""

    ticket: Ticket
    kind: RunKind
    start: float
    #: None while it runs still, at the journal's end.
    end: float | None
    status: RunStatus
    reasons: Sequence[ResumeReason] = ()
    note: str | None = None
    #: The PRs its result names.
    prs: Sequence[Pr] = ()
    plan: Plan | None = None
    feedback: FeedbackPlan | None = None
    id: int = 0


@dataclass(eq=False, slots=True)
class Plan:
    """A plan of a ticket, and its approval."""

    run: Run
    at: float
    level: PlannerApproval
    effort: PlanEffort
    status: PlanStatus = PlanStatus.PROPOSED
    approved_at: float | None = None
    by_planner: bool = False
    id: int = 0


@dataclass(eq=False, slots=True)
class FeedbackPlan:
    """A plan of what to do about a PR's review, approved by the operator."""

    run: Run
    at: float
    pr: Pr
    status: PlanStatus = PlanStatus.PROPOSED
    approved_at: float | None = None
    spent: Run | None = None
    id: int = 0


@dataclass(eq=False, slots=True)
class Question:
    """What a worker asked the operator, and when they answered, if they have."""

    run: Run
    at: float
    answered_at: float | None = None


@dataclass(eq=False, slots=True)
class Pr:
    """A PR as GitHub has it."""

    ticket: Ticket
    repo: str
    number: int
    created: float
    #: Each check run that ended: the head's number, the check, how it ended, and when.
    checks: list[tuple[int, str, CheckConclusion, float]] = field(default_factory=list)
    #: Each review: who, what they said, and when.
    reviews: list[tuple[str, ReviewState, float]] = field(default_factory=list)
    heads: int = 1
    ready: float | None = None
    state: PrState = PrState.OPEN
    ended: float | None = None

    @property
    def url(self) -> str:
        return f"https://github.com/acme/{self.repo}/pull/{self.number}"

    def sha(self, head: int) -> str:
        """Its `head`-th head's, from 1: made up, and no other PR's."""
        return f"{REPOS.index(self.repo):02x}{self.number:08x}{head:04x}".ljust(40, "0")


@dataclass(eq=False, slots=True)
class Ticket:
    """A ticket, and everything that happened to it, in no one order."""

    key: str
    seen: float
    repos: Sequence[str]
    runs: list[Run] = field(default_factory=list)
    plans: list[Plan] = field(default_factory=list)
    feedback: list[FeedbackPlan] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    prs: list[Pr] = field(default_factory=list)
    #: When a tick marked it done.
    done: float | None = None
    closed: bool = False


class _LeftError(Exception):
    # Nothing more happens to the ticket: the journal ends first, or its runs failed until it needed a person.
    pass


class Lives:
    """Draws tickets, each from the one stream of random numbers its seed starts."""

    def __init__(self, seed: int, length: float) -> None:
        """Draw for a journal `length` seconds long."""
        self.random = random.Random(seed)  # noqa: S311  (a journal drawn again from its seed, not a secret)
        self.length = length
        self._numbers = dict.fromkeys(REPOS, 0)

    def ticket(self, key: str, seen: float) -> Ticket:
        """One ticket first seen at `seen`, lived to its end or to the journal's."""
        repos = self.random.choices(REPOS, REPO_WEIGHTS)
        if repos[0] != PRIVATE and self.random.random() < 0.07:
            repos.append(self.random.choice([r for r in REPOS if r not in {repos[0], PRIVATE}]))
        ticket = Ticket(key, seen, repos)
        with contextlib.suppress(_LeftError):
            self._live(ticket)
        return ticket

    def spread(self, median: float, sigma: float) -> float:
        """A length with a long tail: half fall under `median`."""
        return median * self.random.lognormvariate(0, sigma)

    def _live(self, ticket: Ticket) -> None:
        at = ticket.seen + self.random.expovariate(1 / (20 * MINUTE))
        plan = None
        if self.random.random() < 0.6:
            plan = self._plan(ticket, at)
            if plan.approved_at is None:
                return
            at = plan.approved_at + self.random.expovariate(1 / (6 * MINUTE))
        run = self._worked(ticket, at, RunKind.IMPLEMENT, plan=plan)
        if run is None or run.end is None:
            return
        if self.random.random() < 0.13:
            run = self._asks(ticket, run)
            if run is None or run.end is None:
                return
        opened = run.end - MINUTE
        for repo in ticket.repos:
            self._numbers[repo] += 1
            ticket.prs.append(Pr(ticket, repo, self._numbers[repo], opened))
        run.prs = ticket.prs
        for pr in ticket.prs:
            self._reviewed(ticket, pr)
        self._ends(ticket)

    # The ticket's plan: written, now and then written again after a reply, and approved, dropped, or left waiting.
    def _plan(self, ticket: Ticket, at: float) -> Plan:
        while True:
            run = self._worked(ticket, at, RunKind.PLAN)
            if run is None or run.end is None:
                raise _LeftError
            plan = Plan(
                run,
                run.end,
                PlannerApproval.NORMAL if at > 0.5 * self.length else PlannerApproval.OFF,
                self.random.choices(list(PlanEffort), (45, 40, 15))[0],
            )
            ticket.plans.append(plan)
            if plan.level is not PlannerApproval.OFF and self.random.random() < 0.4:
                plan.by_planner, waited = True, MINUTE
            else:
                waited = self.spread(3 * HOUR, 1.4)
            fate = 1.0 if plan.by_planner else self.random.random()
            if fate < 0.04:
                return plan
            self._reaches(plan.at + waited)
            if fate < 0.14:
                plan.status = PlanStatus.SUPERSEDED
                at = plan.at + waited
                continue
            plan.status, plan.approved_at = PlanStatus.APPROVED, plan.at + waited
            return plan

    # A run that ended well, after as many that failed as it took; None once the ticket needs a person.
    def _worked(
        self,
        ticket: Ticket,
        at: float,
        kind: RunKind,
        reasons: Sequence[ResumeReason] = (),
        *,
        plan: Plan | None = None,
        feedback: FeedbackPlan | None = None,
    ) -> Run | None:
        for _ in range(4):
            self._reaches(at)
            median = {RunKind.IMPLEMENT: 24, RunKind.PLAN: 9, RunKind.FEEDBACK_PLAN: 6}.get(kind, 12) * MINUTE
            run = Run(ticket, kind, at, at + min(self.spread(median, 0.6), 90 * MINUTE), RunStatus.DONE, reasons)
            run.plan, run.feedback = plan, feedback
            ticket.runs.append(run)
            if run.end is not None and run.end >= self.length:
                run.end, run.status = None, RunStatus.RUNNING
                raise _LeftError
            odd = at > self.length - ODD_DAYS * DAY
            if odd and self.random.random() < 0.03:
                run.status, run.note = NEW_FAILURE
            elif self.random.random() < 0.09:
                failed = self.random.choices(FAILURES, [often for _, often, _ in FAILURES])[0]
                run.status, run.note = failed[0], failed[2]
            else:
                return run
            at = (run.end or at) + self.random.uniform(3, 15) * MINUTE
        return None

    # The run ends blocked on a question instead, and the operator's answer resumes it.
    def _asks(self, ticket: Ticket, run: Run) -> Run | None:
        run.status = RunStatus.BLOCKED
        question = Question(run, run.end or run.start)
        ticket.questions.append(question)
        answered = question.at + self.spread(2 * HOUR, 1.3)
        self._reaches(answered)
        question.answered_at = answered
        return self._resumed(ticket, answered, ResumeReason.REPLY)

    def _resumed(self, ticket: Ticket, at: float, *reasons: ResumeReason) -> Run | None:
        return self._worked(ticket, at + self.random.uniform(1, 8) * MINUTE, RunKind.RESUME, reasons)

    # One PR's rounds: its checks, then its review, each a run and a new head when it asks for one.
    def _reviewed(self, ticket: Ticket, pr: Pr) -> None:
        at = pr.created
        for _ in range(MAX_ROUNDS):
            at, red = self._checked(pr, at)
            if red:
                if at < FIX_CI_UNTIL * self.length:
                    run = self._worked(ticket, at + 4 * MINUTE, RunKind.FIX_CI)
                else:
                    run = self._resumed(ticket, at, ResumeReason.CI)
            else:
                pr.ready = pr.ready or at
                at += self.spread(4 * HOUR, 1.3)
                self._reaches(at)
                state = self.random.choices(
                    (ReviewState.APPROVED, ReviewState.CHANGES_REQUESTED, ReviewState.COMMENTED),
                    (41, 46, 13),
                )[0]
                pr.reviews.append((self.random.choice(REVIEWERS), state, at))
                if state is ReviewState.APPROVED:
                    if self.random.random() >= 0.1:
                        return
                    run = self._resumed(ticket, at + HOUR, ResumeReason.CONFLICT)
                elif self.random.random() < 0.2:
                    run = self._replied(ticket, pr, at)
                else:
                    run = self._resumed(ticket, at, ResumeReason.REVIEW)
            if run is None or run.end is None:
                raise _LeftError
            run.prs = (pr,)
            pr.heads += 1
            at = run.end

    # A review answered by a feedback plan, which the operator approves, and the resume it is spent on.
    def _replied(self, ticket: Ticket, pr: Pr, at: float) -> Run | None:
        run = self._worked(ticket, at + 5 * MINUTE, RunKind.FEEDBACK_PLAN)
        if run is None or run.end is None:
            return None
        if ticket.feedback:
            ticket.feedback[-1].status = PlanStatus.SUPERSEDED
        plan = FeedbackPlan(run, run.end, pr)
        ticket.feedback.append(plan)
        approved = plan.at + self.spread(90 * MINUTE, 1.2)
        self._reaches(approved)
        plan.status, plan.approved_at = PlanStatus.APPROVED, approved
        spent = self._worked(ticket, approved + 2 * MINUTE, RunKind.RESUME, (ResumeReason.REVIEW,), feedback=plan)
        plan.spent = spent
        return spent

    # A head's checks: when the last ended, and whether one was red.
    def _checked(self, pr: Pr, at: float) -> tuple[float, bool]:
        odd = at > self.length - ODD_DAYS * DAY
        red = self.random.choice(CHECKS) if self.random.random() < (0.5 if odd else 0.33) else None
        last = at
        for check in CHECKS:
            ended = at + self.spread(7 * MINUTE, 0.5)
            self._reaches(ended)
            conclusion = CheckConclusion.FAILURE if check == red else CheckConclusion.SUCCESS
            pr.checks.append((pr.heads, check, conclusion, ended))
            last = max(last, ended)
        return last, red is not None

    # Merged, for most: each PR once the last is approved. A few are closed instead, and a few stay open for good.
    def _ends(self, ticket: Ticket) -> None:
        fate = self.random.random()
        if fate >= 0.96:
            return
        approved = max((at for pr in ticket.prs for _, _, at in pr.reviews), default=ticket.prs[0].created)
        for pr in ticket.prs:
            ended = approved + self.spread(3 * HOUR, 1.2)
            self._reaches(ended)
            pr.state, pr.ended = PrState.MERGED if fate < 0.93 else PrState.CLOSED, ended
        done = max(pr.ended or 0.0 for pr in ticket.prs) + self.random.uniform(1, 5) * MINUTE
        self._reaches(done)
        ticket.done, ticket.closed = done, fate >= 0.93

    def _reaches(self, at: float) -> None:
        if at >= self.length:
            raise _LeftError
