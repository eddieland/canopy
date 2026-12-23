"""Three made-up stretches of the loop, as the messages canopy would send a Slack sink (DESIGN §20).

A busy week, a quiet week, and a bad day. The tickets, people, and times are invented from a fixed seed; how often each
thing happens is set from the operator's own two weeks in `docs/MEASUREMENTS.md` (M38, 2026-11-10: 155 tickets, 95
plans proposed, 58 with red checks, 40 conflicted, 104 with changes requested, 60 with untrusted feedback, 12 with a
question, 136 merged; and 435 `resume` runs to 126 `implement`). How fast the operator answers is a guess, `ANSWER`.

Each message is built by canopy's own `canopy.notify.message.Message`, so its fields and its text are the real ones.
"""

# A sketch, run by hand and imported by nothing.
# ruff: noqa: ANN401, INP001
from __future__ import annotations

import json
import operator
import random
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from canopy.core import event_names
from canopy.core.items import Item
from canopy.notify.journal import Diff
from canopy.notify.message import Event, Message

#: Monday of the weeks.
MONDAY: Final = datetime(2026, 10, 5, tzinfo=UTC)
#: The median minutes the operator takes to answer something in working hours, and the spread of it: a guess.
ANSWER: Final = 15.0
SPREAD: Final = 1.1
DAY_STARTS, DAY_ENDS = 9, 18
SATURDAY: Final = 5
UI: Final = "http://127.0.0.1:8765/"
#: Between ticks canopy delivers every half minute.
BUCKET: Final = timedelta(seconds=30)
GROUPS: Final = {"run": "runs", "plan": "runs", "ci": "runs", "follow_ups": "runs"} | {
    "review": "reviews",
    "loop": "loop",
}

TITLES: Final = """Paginate the orders list|Rate-limit the login form|Dark mode for settings|Retry webhooks on 5xx
Upgrade React Router|CSV import validation|Cache product thumbnails|Localize the checkout into German
Offline queue for mobile orders|Fix timezone in invoice dates|Search suggestions|Image upload progress
Audit log export|Drop the legacy cart|Feature flags for checkout|Export button on the orders page|SSO callback route
Remember the last provider|Billing v2 invoices|Stop double-charging on retry|Deep links into orders
Sort the customers table|Expire old sessions|Trim the bundle's locale data|Show refunds in the ledger
Bulk-edit product tags|Webhook signature rotation|Fix the flaky upload test|Persist table filters|Faster cold start
Two-factor recovery codes|Address autocomplete|Split the orders module|Soft-delete customers|Print packing slips
Retry the nightly import|Replace moment with Temporal|Show stock on the cart|Archive finished projects
Move avatars to object storage|Validate VAT numbers|Undo for bulk delete|Queue emails per tenant
Keyboard focus in dialogs|Close idle connections|Mask card numbers in logs|Order notes on mobile|Report slow queries
Clean up feature flags|Typed API client|Empty state for reports|Fix the rounding in discounts|Rename the plan tiers
Compress backups|Tenant-aware cache keys|Resume interrupted uploads|Batch the price updates|Show who edited an order
Trace the checkout|Speed up the test database|Accessible date picker|Split invoices by region|Hide archived tags
Pin the base images|Webhook delivery log|Warn before leaving a form|Merge duplicate customers
Remove the old exporter|Limit API page size|Save drafts of products|Mobile push opt-in|Translate error pages
Track parcel status|Sync the product feed""".replace(
    "\n",
    "|",
).split("|")
QUESTIONS: Final = (
    "Should the export button be red or blue? The design doc says red, the toolbar uses blue.",
    "The old endpoint still has 40 calls a day from the mobile app. Remove it now, or keep it for one more release?",
    "Two tables hold the customer's address. Which one is the source of truth for invoices?",
    "The ticket says 30 days, the privacy page says 90. Which should sessions expire after?",
    "The vendor's sandbox rejects our key. Can you renew it, or should I test against the recorded responses?",
    "Merging duplicates needs a rule for two different emails. Keep the newest, or ask the customer?",
)
SUMMARIES: Final = (
    "Added the change with tests; the old path is kept behind the flag.",
    "One module changed and its tests with it. Nothing else calls it.",
    "Moved the check into the shared client, so all three callers get it.",
    "Implemented as planned. The migration is reversible and was run on a copy.",
)
FIXES: Final = {
    "ci": "Fixed the failing type check in the client and pushed.",
    "conflict": "Merged main and resolved the conflict in the routes file.",
    "review": "Addressed both findings: a missing index, and an error that was swallowed.",
    "changes": "Renamed the helper as asked, and added the edge case to the tests.",
}


@dataclass
class World:
    """What happened, by when canopy would hear of it: events, and attention items opened and closed."""

    rng: random.Random
    events: list[tuple[datetime, str, dict[str, Any]]] = field(default_factory=list)
    changes: list[tuple[datetime, bool, Item]] = field(default_factory=list)
    titles: dict[str, str] = field(default_factory=dict)
    run: int = 400
    plan: int = 60
    #: Each need of the operator's: when it arose, and when it was settled.
    waits: list[tuple[datetime, datetime, str]] = field(default_factory=list)

    def event(self, at: datetime, kind: str, **fields: Any) -> None:
        """Record an event."""
        self.events.append((at, kind, fields))

    def raised(self, at: datetime, until: datetime, item: Item) -> None:
        """Record an attention item open from the tick after `at` to the tick after `until`."""
        self.changes += [(at, True, item), (until, False, item)]

    def minutes(self, low: float, high: float) -> timedelta:
        """Between `low` and `high` minutes.

        Returns:
            The time.
        """
        return timedelta(minutes=self.rng.uniform(low, high))

    def tick(self, at: datetime) -> datetime:
        """The tick that sees what happened at `at`: a run's end or a poll wakes the loop within a few minutes.

        Returns:
            Its time.
        """
        return at + self.minutes(1, 4)

    def answered(self, at: datetime, what: str, median: float = ANSWER) -> datetime:
        """When the operator settles what was put to them at `at`: at their pace, in working hours.

        Returns:
            The time.
        """
        until = working(at) + timedelta(minutes=min(self.rng.lognormvariate(0, SPREAD) * median, 60 * 26))
        until = working(until)
        self.waits.append((at, until, what))
        return until


def working(at: datetime) -> datetime:
    """`at`, or the start of the next working day when it is outside working hours.

    Returns:
        The time.
    """
    while at.weekday() >= SATURDAY or not DAY_STARTS <= at.hour < DAY_ENDS:
        day = at if at.hour < DAY_STARTS and at.weekday() < SATURDAY else at + timedelta(days=1)
        at = day.replace(hour=DAY_STARTS, minute=(at.minute + at.hour) % 40, second=0)
        if at.weekday() >= SATURDAY:
            at = at.replace(hour=0)
    return at


@dataclass
class Story:
    """One ticket's life in the loop."""

    world: World
    key: str
    repo: str
    pr: int

    @property
    def url(self) -> str:
        """Its PR."""
        return f"https://github.com/acme/{self.repo}/pull/{self.pr}"

    @property
    def branch(self) -> str:
        """Its branch."""
        return f"agent/{self.key}"

    def ran(self, at: datetime, kind: str, status: str, took: timedelta, attempt: int = 1, **more: Any) -> datetime:
        """One run, dispatched by the tick at `at`.

        Returns:
            When it ended.
        """
        w = self.world
        w.run += 1
        run = w.run
        fields = {"ticket": self.key, "run": run, "run_kind": kind}
        w.event(at, "run.started", **fields, branch=self.branch, attempt=attempt, limit=4)
        ended = at + took
        pushed = kind != "plan" and status == "done"
        result: dict[str, Any] = {
            "status": status,
            "branch": self.branch if kind != "plan" else None,
            "pr": self.url if pushed else None,
            "prs": [self.url] if pushed else [],
            "summary": None,
            "question": None,
            "message": run + 900,
        }
        w.event(ended, "run.ended", **fields, **{**result, **more})
        return ended

    def fixed(self, at: datetime, what: str, attempt: int) -> datetime:
        """A `resume` run that addresses `what`.

        Returns:
            When it ended.
        """
        return self.ran(at, "resume", "done", self.world.minutes(6, 22), attempt, summary=FIXES[what])

    def asks(self, at: datetime, reason: str, detail: str, median: float = ANSWER, repo: str | None = None) -> datetime:
        """An attention item the operator settles.

        Returns:
            When the loop saw it settled.
        """
        w = self.world
        seen = w.tick(at)
        until = w.answered(seen, reason, median)
        gone = w.tick(until)
        w.raised(seen, gone, Item(self.key, reason, detail, seen.isoformat(), repo))
        return gone

    def told(self, end: datetime) -> None:
        """Tell it from its label at `end` until it is merged."""
        w, rng = self.world, self.world.rng
        at = w.tick(end)
        if rng.random() < 0.68:  # noqa: PLR2004  (plans)
            end = self.ran(at, "plan", "done", w.minutes(4, 12), summary="Planned in three steps.")
            w.plan += 1
            if rng.random() < 0.1:  # noqa: PLR2004  (its planner approves it)
                why = "One file, no new behavior."
                w.event(end, "plan.approved", ticket=self.key, run=w.run, plan=w.plan, feedback=False, reason=why)
                at = w.tick(end)
            else:
                w.event(end, "plan.proposed", ticket=self.key, run=w.run, plan=w.plan)
                detail = f"plan {w.plan} waits: canopy plan {self.key} --approve or canopy reply {self.key}"
                at = self.asks(end, "plan_review", detail)
        end = self.implemented(at)
        attempt = 1
        for _ in range(rng.choice((1, 1, 2, 2, 3))):
            end, attempt = self.settled(end, attempt)
            end, more = self.reviewed(end)
            if more:
                end = self.fixed(w.tick(end), "review", attempt)
                attempt += 1
        # A coworker reads it.
        while True:
            seen = w.tick(end)
            read = working(seen) + timedelta(minutes=rng.lognormvariate(0, 1.0) * 110)
            read = working(read)
            gone = w.tick(read)
            detail = f"{self.url} waits on a reviewer"
            w.raised(seen, gone, Item(self.key, "needs_reviewer", detail, seen.isoformat(), self.repo))
            roll = rng.random()
            if roll < 0.30:  # noqa: PLR2004
                end = self.fixed(gone, "changes", attempt)
            elif roll < 0.48 and attempt < 7:  # noqa: PLR2004
                detail = f"1 review comment on {self.url} from dave, who is not a trusted reviewer"
                at = self.asks(read, "untrusted_review", detail, repo=self.repo)
                end = self.fixed(at, "changes", attempt)
            else:
                break
            attempt += 1
        self.asks(read, "ready_to_merge", f"{self.url} is approved and green", 45, self.repo)

    def implemented(self, at: datetime) -> datetime:
        """Its `implement` run, which may ask a question or break first.

        Returns:
            When its PR opened.
        """
        w, rng = self.world, self.world.rng
        roll = rng.random()
        if roll < 0.09:  # noqa: PLR2004
            question = QUESTIONS[w.run % len(QUESTIONS)]
            end = self.ran(at, "implement", "blocked", w.minutes(8, 25), question=question)
            detail = f"message {w.run + 900}: {question}; answer with `canopy reply {self.key}`"
            at = self.asks(end, "awaiting_reply", detail)
        elif roll < 0.15:  # noqa: PLR2004
            why = "The test database never came up, so nothing was verified."
            end = self.ran(at, "implement", "failed", w.minutes(8, 25), summary=why)
            detail = (
                f"run:{w.run} (implement, {self.branch}) ended failed: {why}; log /home/op/.canopy/runs/{w.run}.log"
            )
            at = self.asks(end, "worker_failed", detail)
        end = self.ran(at, "implement", "done", w.minutes(14, 55), summary=SUMMARIES[w.run % len(SUMMARIES)])
        if rng.random() < 0.05:  # noqa: PLR2004
            filed = {f"ABC-{rng.randint(300, 390)}": self.repo}
            w.event(end, "follow_ups.filed", ticket=self.key, run=w.run, follow_ups=filed, count=1)
        return end

    def settled(self, end: datetime, attempt: int) -> tuple[datetime, int]:
        """Its checks, and main moving under it.

        Returns:
            When it was green, and how many times it was resumed.
        """
        w, rng = self.world, self.world.rng
        end += w.minutes(5, 14)
        if rng.random() < 0.28:  # noqa: PLR2004
            end = self.fixed(w.tick(end), "ci", attempt) + w.minutes(5, 14)
            attempt += 1
        if rng.random() < 0.16:  # noqa: PLR2004
            end = self.fixed(w.tick(end), "conflict", attempt) + w.minutes(5, 14)
            attempt += 1
        return end, attempt

    def reviewed(self, end: datetime) -> tuple[datetime, bool]:
        """Canopy's own review of its head.

        Returns:
            When it ended, and whether it found anything.
        """
        w = self.world
        w.run += 1
        found = w.rng.random() < 0.5  # noqa: PLR2004
        end = w.tick(end) + w.minutes(3, 9)
        fields = {"pr": self.url, "repo": self.repo, "ticket": self.key, "run": w.run, "status": "done"}
        verdict = {"verdict": "findings" if found else "clean", "impact": "normal", "findings": 2 if found else 0}
        w.event(end, "review.ended", **fields, **verdict)
        return end, found


def week(seed: int, tickets: int) -> World:
    """A week of `tickets` tickets, labeled in working hours.

    Returns:
        What happened.
    """
    w = World(random.Random(seed))  # noqa: S311  (a made-up week)
    labeled = sorted(
        MONDAY + timedelta(days=w.rng.randrange(5), hours=w.rng.uniform(DAY_STARTS, DAY_ENDS - 1))
        for _ in range(tickets)
    )
    for i, at in enumerate(labeled):
        key = f"ABC-{120 + i}"
        w.titles[key] = TITLES[i % len(TITLES)]
        Story(w, key, w.rng.choice(("api", "web", "web", "mobile")), 90 + i).told(at)
    for day in (0, 3):
        at = MONDAY + timedelta(days=day, hours=10, minutes=12)
        advisory = "lodash 4.17.20 has a prototype pollution advisory"
        w.raised(
            at,
            w.answered(at, "finding", 200),
            Item("chore:deps", f"advisory-{day}", advisory, at.isoformat(), finding=True),
        )
    return w


def bad_day() -> World:
    """A Wednesday: CI's runners fail all morning, then the agent runtime's sign-in lapses, then the disk fills.

    Returns:
        What happened.
    """
    w = World(random.Random(11))  # noqa: S311  (a made-up day)
    wednesday = MONDAY + timedelta(days=2)
    stories = [Story(w, f"ABC-{180 + i}", ("api", "web", "mobile")[i % 3], 150 + i) for i in range(11)]
    for i, story in enumerate(stories):
        w.titles[story.key] = TITLES[20 + i]
    # Eight green PRs go red in half an hour; each is resumed, and three are left as flaky for the operator.
    for i, story in enumerate(stories[:8]):
        end = story.fixed(wednesday + timedelta(hours=9, minutes=20 + 4 * i), "ci", 2)
        if i % 3 == 0:
            why = "The runner lost its network while it fetched the browser."
            w.event(
                end,
                "ci.flaky",
                ticket=story.key,
                run=w.run,
                prs=[story.url],
                kicked=[],
                estimate=why,
                cause="runner",
                other_cause=None,
                note=None,
            )
            story.asks(end, "flaky_rerun", f"rerun the failed check on {story.url}: {why}", repo=story.repo)
        else:
            end = story.fixed(w.tick(end + w.minutes(8, 16)), "ci", 3)
            detail = f"{story.repo}: resume would be attempt 4 of 3; canopy grant {story.key} resume"
            story.asks(end, "attempt_limit", detail, repo=story.repo)
    # The runtime's sign-in lapses at 13:05: what runs crashes, and so does what is tried again; ticks fail with it.
    down, up = wednesday + timedelta(hours=13, minutes=5), wednesday + timedelta(hours=14, minutes=50)
    for i, story in enumerate(stories[5:]):
        end = story.ran(down - w.minutes(5, 30), "implement", "crashed", down - down + timedelta(minutes=31 + i))
        seen = w.tick(end)
        detail = f"run:{w.run} (implement, {story.branch}) ended crashed; log /home/op/.canopy/runs/{w.run}.log"
        w.raised(seen, w.tick(up), Item(story.key, "crashed", detail, seen.isoformat()))
        w.waits.append((seen, up, "crashed"))
        story.ran(w.tick(up) + w.minutes(1, 6), "implement", "done", w.minutes(20, 50), 2, summary=SUMMARIES[i % 4])
    failing = down + timedelta(minutes=34)
    w.event(failing, "loop.failing", count=3, status="overseer_failed", tick=2291, log=".canopy/ticks/2291.log")
    w.waits.append((failing, up, "loop"))
    w.event(up, "loop.recovered", failed=8)
    full = wednesday + timedelta(hours=16, minutes=20)
    detail = (
        "1.2 GiB free where the pools are, under loop.min_free_disk_mib: nothing starts until a tick finds the space"
    )
    w.raised(full, w.answered(full, "disk_low"), Item(None, "disk_low", detail, full.isoformat()))
    return w


def messages(w: World) -> list[dict[str, Any]]:
    """What canopy sends a `json` sink over `w`, a message for each half minute in which anything happened.

    Returns:
        The messages, in order, each as the sink reads it.
    """
    buckets: dict[int, tuple[list[Any], list[Any]]] = defaultdict(lambda: ([], []))
    start = MONDAY
    for e in w.events:
        buckets[(e[0] - start) // BUCKET][0].append(e)
    for c in w.changes:
        buckets[(c[0] - start) // BUCKET][1].append(c)
    listed: list[Item] = []
    number = 0
    out: list[dict[str, Any]] = []
    for at, (events, changes) in sorted(buckets.items()):
        now = start + (at + 1) * BUCKET
        added = [i for _, new, i in changes if new]
        gone = [i for _, new, i in changes if not new]
        both = [i for i in added if i in gone]
        added, gone = [i for i in added if i not in both], [i for i in gone if i not in both]
        listed = [i for i in listed if i not in gone] + added
        sent: list[Event] = []
        for when, kind, fields in sorted(events, key=operator.itemgetter(0)):
            number += 1
            name = event_names.name_of(GROUPS[kind.split(".")[0]], kind, fields)
            sent.append(Event(number, kind, when.isoformat(), fields, name))
        diff = Diff(
            added,
            [(i.subject, i.reason) for i in gone],
            [i.subject for i in gone],
            [(i.ticket_key, i.reason, i.repo) for i in gone],
            [False for _ in gone],
        )
        path = Path("/home/op/acme/.canopy/attention.md")
        message = Message("slack", "/home/op/acme", path, diff, len(listed), sent, None, now, w.titles, UI)
        if not message.is_empty():
            out.append(json.loads(message.json()))
    return out


def summary(w: World) -> Mapping[str, int]:
    """How much `w` holds.

    Returns:
        Each count, by what it counts.
    """
    ends = [f for _, k, f in w.events if k == "run.ended"]
    return {
        "tickets": len(w.titles),
        "runs": len(ends),
        "resumes": sum(f["run_kind"] == "resume" for f in ends),
        "implements": sum(f["run_kind"] == "implement" for f in ends),
        "plans": sum(k == "plan.proposed" for _, k, _ in w.events),
        "questions": sum(f["status"] == "blocked" for f in ends),
        "reviews": sum(k == "review.ended" for _, k, _ in w.events),
        "needs": len(w.waits),
    }
