"""The operator's notes, a page server and the agents' replies. Only canopy writes the journal."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from canopy.core import db, exploration_rounds, explorations, records
from canopy.core.conversation import Refused
from canopy.core.vocab import ExplorationSourceKind, ExplorationStatus, SourceState
from canopy.explorations import pages
from canopy.infra import procs
from tests.canopy.exploration_helpers import brief, reads, report
from tests.canopy.helpers import context, reported

if TYPE_CHECKING:
    from collections.abc import Sequence

    from tests.soak.world import World


@dataclass
class Research:
    """Keep decisions by round number, since wall time can go backwards."""

    current: int = 0
    fate: str = "repeat"
    page: str = "available"
    revision: int = 0
    pending: set[tuple[int, str]] = field(default_factory=set)
    accepted: dict[tuple[int, str], int] = field(default_factory=dict)
    urls: set[str] = field(default_factory=set)
    unauthorized: list[str] = field(default_factory=list)
    copies: dict[str, str] = field(default_factory=dict)
    edited: set[tuple[int, int]] = field(default_factory=set)
    stopped: dict[int, int] = field(default_factory=dict)
    #: Sequence numbers at the last new input, independent of the host clock.
    inputs: dict[int, int] = field(default_factory=dict)
    #: Only a round still running at the edit can conclude on stale wording. A later preparation can
    #: independently find no readable file and leave the same last round in the journal.
    in_flight: set[int] = field(default_factory=set)
    before: int = 0
    quiet: dict[int, int] = field(default_factory=dict)
    active_round: int = 0

    def snapshot(self, world: World, *, quiet: bool = False) -> None:
        """Remember which rounds already started before a tick or the quiet suffix."""
        rounds = records.select(records.ExplorationRound).all(world.conn)
        self.in_flight = {r.id for r in rounds if r.outcome is None}
        self.before = max((r.id for r in rounds), default=0)
        if quiet:
            self.quiet = {r.exploration_id: r.n for r in sorted(rounds, key=lambda r: r.n)}

    def open(self, world: World, kind: str) -> None:
        """Open with one undecided source. Bound the population so quiet ticks can drain it."""
        if self.current >= 3:
            return
        source = self._source(world, self.current + 1, kind, 1)
        found = explorations.open_(
            world.conn,
            "Why did builds slow?",
            sources=[source],
            every_minutes=30,
            max_rounds=6,
            max_cost_usd=0.60 if self.current % 2 else None,
            until="Identify the cause",
        )
        self.current = found.id
        self.pending.add((found.id, source.name))

    def _source(self, world: World, key: int, kind: str, n: int) -> explorations.Source:
        name = f"notes{key}x{n}"
        if kind == "page":
            return explorations.Source(name, f"https://example.org/{name}", ExplorationSourceKind.PAGE)
        path = world.tmp / f"{name}.txt"
        path.write_text(f"Build time for {name} was ten minutes.")
        return explorations.Source(name, str(path), ExplorationSourceKind.FILE)

    def act(self, world: World, action: str) -> None:
        """Steer the latest live exploration, including while its old round is held."""
        conn = world.conn
        found = next((e for e in explorations.every(conn) if e.status is not ExplorationStatus.STOPPED), None)
        if not found:
            return
        key = found.id
        sources = explorations.resources(conn, key)
        last = explorations.latest_round(conn, key)
        n = last.n if last else 0
        if action in {"file", "page"} and len(sources) < 8:
            source = self._source(world, key, action, len(sources) + 1)
            explorations.propose(conn, key, source, reason="Check newer timings")
            self.pending.add((key, source.name))
        elif action in {"yes", "no"}:
            self._decide(world, sources, n, accept=action == "yes")
        elif action in {"remove", "change"}:
            self._change_file(world, sources, remove=action == "remove")
        elif action == "edit":
            explorations.edit(
                conn,
                key,
                question=f"Why did build {world.next_id()} slow down?",
            )
            self.edited.add((key, n))
            self.inputs[key] = n
        elif action == "stop":
            world.operator("stop", f"exploration:{key}")
            self.stopped[key] = n
        elif action == "advise":
            self.inputs[key] = n
            world.operator("reply", f"exploration:{key}", "Check the timings again.")
        elif action == "budget":
            explorations.set_budget(
                conn,
                key,
                max_rounds=found.max_rounds + 3,
                max_cost_usd=(found.max_cost_usd or 2) + 1,
            )

    def _change_file(self, world: World, sources: Sequence[records.ExplorationSource], *, remove: bool) -> None:
        local = next((s for s in sources if s.kind is ExplorationSourceKind.FILE), None)
        if local:
            path = Path(local.path)
            if remove:
                path.unlink(missing_ok=True)
            else:
                path.write_text(f"New timings at step {world.steps}")

    def _decide(self, world: World, sources: Sequence[records.ExplorationSource], n: int, *, accept: bool) -> None:
        waiting = next((s for s in sources if s.state is SourceState.PROPOSED), None)
        if waiting is None:
            return
        key = waiting.exploration_id
        explorations.decide(world.conn, key, waiting.id, accept=accept)
        self.pending.remove((key, waiting.name))
        if accept:
            self.inputs[key] = n
            self.accepted[key, waiting.name] = n
            if waiting.kind is ExplorationSourceKind.PAGE:
                self.urls.add(waiting.path)
                pages.schedule(world.conn, key, waiting.id, daily=True)
                self.refresh(world, key, waiting.id)

    def refresh(self, world: World, key: int, source_id: int) -> None:
        """Ask for a check. The shared host may still be cooling down."""
        ctx = context(world.env, world.runner)
        try:
            pages.refresh(ctx, key, source_id)
        except Refused as exc:
            if exc.guard != "rate_limit":
                raise
        finally:
            ctx.conn.close()

    def copying(self, source: records.ExplorationSource, *_args: object, **_kwargs: object) -> None:
        """Observe even a copy attempt abandoned before the journal records a round."""
        if (source.exploration_id, source.name) not in self.accepted:
            self.unauthorized.append(f"attempted to copy unapproved source {source.id}")

    def request(self, argv: Sequence[str], address: str) -> procs.Result:
        """Answer the isolated reader command without contacting a site."""
        if address not in self.urls:
            self.unauthorized.append(address)
        if self.page == "slow":
            return procs.Result(tuple(argv), 1, "", "", timed_out=True)
        if self.page == "gone":
            return procs.Result(tuple(argv), 0, json.dumps({"problem": "404"}), "")
        text = f"Timings for {address} revision {self.revision}"
        self.copies[address] = text
        return procs.Result(tuple(argv), 0, json.dumps({"text": text}), "")

    def agent(self, world: World) -> dict[str, str]:
        """Read the same files again or ask for help, answering the advice owed at launch."""
        # A held round runs in a fork. Keep evidence of invocations outside the journal it checks.
        with (world.tmp / "round-agents").open("a") as log:
            print(self.active_round, file=log)
        made = exploration_rounds.get(world.conn, self.active_round)
        assert made
        given = [
            item for name, files in exploration_rounds.given_of(made).items() for item in reads(*files, source=name)
        ]
        answers = [{"advice": i, "answer": "Checked."} for i in json.loads(made.duties_json)["answer"]]
        if self.fate in {"asks", "slow_ask"}:
            sent = report("stuck", question="Which build?", answers=answers)
        elif self.fate == "done":
            sent = report(
                "done",
                rule_met=True,
                conclusion="The build waited.",
                brief=brief(),
                reads=given,
                answers=answers,
            )
        else:
            sent = report("unchanged", reads=given, answers=answers)
        return {
            f"FAKE_EXPLORATION_{k}": v for k, v in reported(sent.model_dump(mode="json", exclude_none=True), ()).items()
        }


def task_reply(world: World) -> dict[str, str]:
    """Wait fifteen minutes between legs and finish on the last authorized return."""
    result: dict[str, object] = {"status": "done", "summary": "Compared."}
    if not world.task_final_leg:
        result = {
            "status": "waiting",
            "summary": "Build running",
            "check_in": {"by": db.format_time(world.clock.now() + timedelta(minutes=15)), "next": "Compare builds."},
        }
    return {f"FAKE_WORKER_PRIVATE_{k}": v for k, v in reported(result, ()).items()}
