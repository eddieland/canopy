"""The world the soak machine plays against the real loop: a tracker, GitHub with its CI and reviewers, and trouble.

A `World` is a workspace of one repository, as `canopy_env` and `git_pool` make it, whose every process runs in this
process (`inline.py`) on the world's clock (`clock.py`). It holds a model of what lives outside canopy: the tickets
and their comments, each PR with its checks and reviews, the pool. Each step it changes that model as the step's
events say, writes it into the fakes' state files, runs one real tick, lets the detached runs the tick started run or
die, and moves the clock. Nothing in it is random: a step's events are data (`events.py` says what each does, and
`plan.py` draws them from a seed), so a plan replays the same, and one with steps or events taken out is still a plan.

An event that does not apply, such as a review of a ticket with no PR, does nothing, which is what lets a failing
plan be shrunk by removing events.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import shutil
import sqlite3
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, override
from unittest import mock

from canopy.cli.main import main
from canopy.core import config, context, db, pause, records
from canopy.core.vocab import ResumeReason, RunKind, RunStatus
from canopy.explorations import sources
from canopy.infra import logs, procs
from canopy.loop import spawns
from canopy.runtime.implementation import Version
from tests.canopy.helpers import (
    LABEL,
    TICK_DONE,
    Called,
    decides,
    json_block,
    overseer_script,
    titled_overseer,
    titled_workers,
    worker_does,
)
from tests.canopy.scenario_helpers import asks, dispatches, fails, limited, pushes
from tests.conftest import (
    HERMETIC_GIT,
    RECORDED_ENV_PREFIXES,
    SHARED_TOML,
    CanopyEnv,
    GitPool,
    Journals,
    git,
    pool_state,
    user_toml,
)
from tests.soak import deaths, detached, events
from tests.soak.clock import Clock
from tests.soak.events import REPLIER, Step
from tests.soak.inline import FAKES_DIR, FIRST_PID, Died, InlineRunner, Proc, canopy_args
from tests.soak.research import Research, task_reply

if TYPE_CHECKING:
    from canopy.core.context import Context
    from tests.soak.deaths import DiesAt
    from tests.soak.detached import Stage

#: The repository every ticket is worked in.
REPO: Final = "repo"
#: What the next runs' workers do, by name: see `World._script`.
type Fate = Literal[
    "pushes",
    "forgets",
    "fails",
    "asks",
    "silent",
    "times_out",
    "crashes",
    "dies",
    "slow",
    "waits",
    "limited",
]
#: How the overseer plays a tick it is run in, by name: see `World._overseer`.
type Overseer = Literal["sane", "greedy", "idle", "fails", "silent"]
#: Notes the commit a worker just made, in a file named for its run in the directory given: `work_reached_origin` asks
#: for each once its run is done.
NOTE_COMMIT: Final = 'git rev-parse HEAD >> "$1/$CANOPY_RUN_ID"'
#: Leaves a slot as a sandboxed worker killed inside a git command would: an object in the run's own directory, and the
#: index's lock, so the git that would move the slot off those objects fails.
UNTIDY: Final = 'touch "$CANOPY_GIT_OBJECTS/left" "$(git rev-parse --absolute-git-dir)/index.lock"'
#: Runs a git command as a sandbox has a worker's git run: what it writes goes to the run's own object directory. The
#: clone's shared refs are read-only there, so they stay as they were, and a push moves no tracking ref.
SANDBOXED: Final = """
export GIT_ALTERNATE_OBJECT_DIRECTORIES="$(git rev-parse --absolute-git-dir)/objects"
export GIT_OBJECT_DIRECTORY="$CANOPY_GIT_OBJECTS"
shared=refs/remotes/origin/agent
had=$(git for-each-ref --format='update %(refname) %(objectname)' $shared)
"$@"
code=$?
git for-each-ref --format='delete %(refname)' $shared | git update-ref --stdin
[ -z "$had" ] || echo "$had" | git update-ref --stdin
exit $code
"""


@dataclass
class Pr:
    """A pull request GitHub holds, as the world last left it."""

    url: str
    number: int
    branch: str
    head: str
    state: Literal["open", "merged", "closed"] = "open"
    checks: list[dict[str, object]] = field(default_factory=list)
    reviews: list[dict[str, object]] = field(default_factory=list)


@dataclass
class Ticket:
    """A ticket the tracker holds, as the world last left it."""

    key: str
    open: bool = True
    labeled: bool = True
    comments: list[dict[str, object]] = field(default_factory=list)
    pr: Pr | None = None


@dataclass(frozen=True)
class Ticked:
    """What one step's tick came to."""

    #: Its id, or None for a tick that never started one.
    tick_id: int | None
    #: How its row ended: a `TickStatus`, `running` for one that died, or `none`.
    status: str
    summary: str
    #: Where it died, if it did.
    died: str | None = None
    #: How long the tick itself took, in real seconds.
    seconds: float = 0.0
    #: Whether it found the disk nearly full.
    disk_low: bool = False


@dataclass(frozen=True)
class Settings:
    """How a world is made: its pool, its limits, and how many tickets it may hold."""

    slots: int = 3
    max_workers: int = 2
    max_tickets: int = 12
    #: Config tables merged into the user file, as `scenario.configures` merges them.
    config: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    runtime: Version = Version.TWO


@dataclass
class Runs:
    """What the next runs do, all those one tick starts: set by events, and spent once a tick has started any."""

    #: What their workers do.
    fate: Fate = "pushes"
    #: The stage each is killed at, when their fate is `dies`.
    dies_at: Stage = "working"
    #: Whether their workers' commits go to their run's own object directory, as a sandbox has them.
    sandboxed: bool = False
    #: Whether their workers leave their slots so canopy cannot tidy them (`UNTIDY`).
    untidy: bool = False


@dataclass
class Now:
    """What one step's events set, for that step alone (`events.py`)."""

    #: How the overseer plays its tick, if the tick runs one.
    overseer: Overseer = "sane"
    #: Whether its tick starts no run its overseer asks for until the overseer's run has ended.
    late: bool = False
    #: The sources that fail: `tracker`, `vcs`.
    down: set[str] = field(default_factory=set)
    #: Whether its tick finds the disk nearly full.
    disk_low: bool = False
    #: Where its tick dies, if it does.
    dies_at: DiesAt | None = None


@dataclass
class World:
    """A workspace, the fakes' state behind it, and a model of what is outside canopy. See the module's docstring."""

    tmp: Path
    env: CanopyEnv
    pool: GitPool
    settings: Settings
    capacity: config.Capacity
    runner: InlineRunner = field(default_factory=InlineRunner)
    clock: Clock = field(default_factory=Clock)
    research: Research = field(default_factory=Research)
    task_final_leg: bool = False
    tickets: list[Ticket] = field(default_factory=list)
    #: How many steps it has played.
    steps: int = 0
    #: Each step as it played, for a failure's report.
    story: list[str] = field(default_factory=list)
    #: Each tick as it ended, in order.
    ticks: list[Ticked] = field(default_factory=list)
    #: Detached runs held at work, or not yet scheduled by the machine, by pid, and the step each goes on at.
    slow: dict[int, int] = field(default_factory=dict)
    #: The run of each worker's agent at work now, by the agent's pid. An agent outlives a killed `_run`.
    agents: dict[int, int] = field(default_factory=dict)
    #: The runs whose end was cut short once their rows were closed: what they left goes with the next tick.
    cut: set[int] = field(default_factory=set)
    #: The lease of each slot a run left so it cannot be tidied, by the slot's path, until the operator puts it right.
    untidied: dict[str, str] = field(default_factory=dict)
    #: Whether a worker's git has ever written to its run's own object directory.
    sandboxed: bool = False
    #: Each run that has ended, as its row was first seen closed.
    ended: dict[int, tuple[object, ...]] = field(default_factory=dict)
    #: Each cursor the last tick moved: its ticket's key, its name, and what it was and is.
    moved: list[tuple[str, str, object, object]] = field(default_factory=list)
    #: Whether the start of a run going on now is the tick's own thread's, which no interrupt reaches.
    on_watch: bool = False
    #: What this step's events set, for this step alone.
    now: Now = field(default_factory=Now)
    #: What the events so far have set for the next runs.
    coming: Runs = field(default_factory=Runs)
    #: Which of `deaths.ENDING` the next tick to end a dead run is killed at; None for none.
    ending: DiesAt | None = None
    #: The ticket filed once everything is well again, which the loop must then take up (`events.calms`).
    last_filed: str | None = None
    _conn: sqlite3.Connection | None = None
    _logged: int = 0
    _watch: spawns._Watch | None = None
    _ids: int = 0

    # The journal

    @property
    def conn(self) -> sqlite3.Connection:
        """The workspace's journal, on one connection of the world's own, opened at its first read."""
        if self._conn is None:
            self._conn = self.env.journal()
        return self._conn

    @property
    def state_dir(self) -> Path:
        """The workspace's state directory."""
        return self.env.state_dir

    def operator(self, *args: str, dies_at: DiesAt | None = None) -> tuple[int | None, str]:
        """Run `canopy ARGS` as the operator, here, killed at `dies_at` if given.

        Returns:
            Its exit code, None if it was killed, and what it printed.
        """
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), deaths.dying(self, dies_at):
            try:
                code: int | None = main(list(args), runner=self.runner)
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
            except Died:
                code = None
        return code, out.getvalue()

    # A step

    def play(self, step: Step, between: Callable[[], None] = lambda: None) -> Ticked:
        """Play one step: its events, a tick, the runs the tick left, and the time it takes.

        `between` is called once the tick has ended and before the runs it started do, which is when as many run at
        once as ever will: a check made only after them would miss two that ran side by side.

        Returns:
            What the tick came to.
        """
        self.steps += 1
        for event in step.events:
            events.happens(self, event)
        if self.research.current:
            self.research.snapshot(self)
        self._publish()
        cursors = self._cursors()
        ticked = self._tick()
        self.ticks.append(ticked)
        moved = self._cursors()
        self.moved = [(*at, cursors.get(at), now) for at, now in moved.items() if now != cursors.get(at)]
        between()
        ran = self._run_detached()
        self._adopt()
        self.story.append(f"{self.steps}. {step} -> tick {ticked.tick_id} {ticked.status}{ran}")
        self.now = Now()
        self.clock.passes(timedelta(minutes=step.minutes))
        self.clock.stamp(self.state_dir)
        return ticked

    # The tick

    def _tick(self) -> Ticked:
        began = time.monotonic()
        if pause.paused(self.conn) is not None:
            # As `canopy loop` does between its ticks; `canopy tick` alone would run one all the same.
            return Ticked(None, "none", "paused", None, 0.0)
        before = self._last_tick()
        died: str | None = None
        self._watch = None
        with contextlib.ExitStack() as stack:
            if self.now.disk_low:
                usage = shutil.disk_usage(self.state_dir)._replace(free=1024)
                stack.enter_context(mock.patch.object(shutil, "disk_usage", return_value=usage))
            stack.enter_context(deaths.dying(self, self.now.dies_at or self.ending))
            out = io.StringIO()
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(out))
            try:
                main(["tick"], runner=self.runner)
            except Died as e:
                died = str(e)
        if "Aborted!" in out.getvalue():
            died = "interrupted"
        after = self._last_tick()
        seconds = time.monotonic() - began
        if after is None or (before is not None and after["id"] == before["id"]):
            return Ticked(None, "none", out.getvalue().strip(), died, seconds)
        low = self.now.disk_low
        return Ticked(int(after["id"]), str(after["status"]), str(after["summary"] or ""), died, seconds, low)

    def _last_tick(self) -> sqlite3.Row | None:
        found: sqlite3.Row | None = self.conn.execute("SELECT * FROM ticks ORDER BY id DESC LIMIT 1").fetchone()
        return found

    def _cursors(self) -> dict[tuple[str, str], object]:
        """Every cursor the journal holds, by its ticket's key and its name."""
        found: dict[tuple[str, str], object] = {}
        for key, comment, message in self.conn.execute("SELECT key, comment_cursor, last_message_id FROM tickets"):
            found |= {(key, "comment"): comment, (key, "message"): message}
        for key, repo, review, ci in self.conn.execute(
            "SELECT ticket_key, repo, review_cursor, ci_cursor FROM ticket_units",
        ):
            found |= {(key, f"{repo} review"): review, (key, f"{repo} ci"): ci}
        return {at: cursor for at, cursor in found.items() if cursor is not None}

    def _starts_asked(self) -> None:
        """Start the runs the overseer has asked for so far, as the tick's own thread does while the overseer runs."""
        watch = self._watch
        if watch is None or self.now.late or watch.stopping.is_set():
            return
        conn = db.connect(context.db_path(watch.ctx.ws))
        # The tick's process does it, not the agent whose environment this is.
        with contextlib.closing(conn), mock.patch.dict(os.environ):
            os.environ.pop("CANOPY_TICK_ID", None)
            self.on_watch = True
            try:
                watch._start_asked(replace(watch.ctx, conn=conn))  # noqa: SLF001
            finally:
                self.on_watch = False

    # The agents

    def _plays(self, argv: Sequence[str], stdin: str | None) -> Mapping[str, str] | procs.Result:
        """What the agent run `argv` does, as the fake's settings in its environment, or how it ends at once."""
        role = argv[argv.index("--agent") + 1] if "--agent" in argv else ""
        if role == "canopy-overseer":
            script = self._overseer_script(stdin or argv[-1])
            return {f"FAKE_OVERSEER_{name}": value for name, value in script.items()}
        if role == "canopy-exploration":
            return self.research.agent(self)
        if role == "canopy-worker-private":
            return task_reply(self)
        if role.startswith("canopy-worker"):
            return self._worker(argv)
        return {}

    def _worker(self, argv: Sequence[str]) -> Mapping[str, str] | procs.Result:
        title = next((a.removeprefix("--title=") for a in argv if a.startswith("--title=")), "")
        key = title.split()[0] if title.split() else "PROJ-0"
        number = key.rpartition("-")[2]
        match self.coming.fate:
            case "fails":
                script = fails()
            case "asks":
                script = asks().for_ticket(key)
            case "silent":
                script = worker_does(result="not json")
            case "limited":
                script = limited()
            case "times_out":
                return procs.Result(tuple(argv), -9, "fake agent: starting\n", "", timed_out=True)
            case _:
                url = f"https://github.com/acme/{REPO}/pull/{number}"
                script = pushes(prs={REPO: url}).for_ticket(key)
        settings = dict(script.settings)
        commands: list[list[str]] = json.loads(settings.get("COMMANDS", "[]"))
        if commands:
            commits, *pushing = commands
            self.made.mkdir(exist_ok=True)
            # One that forgets to push leaves it to canopy (DESIGN §8, the checkpoint invariant).
            noted = ["sh", "-c", NOTE_COMMIT, "sh", str(self.made)]
            commands = [commits, noted, *([] if self.coming.fate == "forgets" else pushing)]
        if self.coming.sandboxed:
            commands = [["sh", "-c", SANDBOXED, "sh", *command] for command in commands]
        if self.coming.untidy:
            commands.append(["sh", "-c", UNTIDY])
        settings["COMMANDS"] = json.dumps(commands)
        prefix = "FAKE_WORKER_PRIVATE_" if "private" in argv[argv.index("--agent") + 1] else "FAKE_WORKER_"
        return {f"{prefix}{name}": value for name, value in settings.items()}

    def _overseer_script(self, prompt: str) -> Mapping[str, str]:
        """The overseer's script for the tick whose state block `prompt` carries, as this step's overseer plays."""
        state = json_block(prompt)
        result = TICK_DONE
        listed: list[dict[str, Any]] = state.get("tickets", [])
        seen: list[dict[str, Any]] = state.get("observations", {}).get("tickets", [])
        observed = {str(t["key"]): t for t in seen}
        keys = list(dict.fromkeys([*(str(t["key"]) for t in listed), *observed]))
        match self.now.overseer:
            case "silent":
                return overseer_script(result="I am done.").settings
            case "fails":
                return overseer_script(result=TICK_DONE, exit_code=1).settings
            case "idle":
                moves = [decides(key) for key in keys]
            case "greedy":
                # It asks for everything, twice, whatever the state says: the guards are the harness's.
                ci = [ResumeReason.CI]
                asked = [[dispatches(k), dispatches(k, RunKind.RESUME, reasons=ci), dispatches(k)] for k in keys]
                moves = [move for each in asked for move in each] + [decides(key) for key in keys]
            case _:
                by_key = {str(t["key"]): t for t in listed}
                moves = [_sane(by_key.get(key, {"key": key}), observed.get(key, {})) for key in keys]
        return overseer_script(*moves, result=result).settings

    # The detached runs

    def _run_detached(self) -> str:
        """Run, hold, or kill each detached run that is due. Returns what became of them, for the story."""
        told: list[str] = []
        started = False
        for proc in [p for p in self.runner.children.values() if p.alive]:
            what = " ".join(canopy_args(proc.args))
            if proc.pid in self.slow:
                if self.slow[proc.pid] <= self.steps:
                    told.append(f"{what} {self._goes_on(proc)}")
                continue
            args = canopy_args(proc.args)
            if args[0] == "_explore":
                told.append(f"{what} {self._round(proc, int(args[1]))}")
                continue
            if args[0] == "_task":
                self.task_final_leg = (
                    records.select(records.TaskCheckIn)
                    .where("child_id = ? AND number = max_returns", int(args[1]))
                    .exists(self.conn)
                )
                told.append(f"{what} exits {self.runner.execute(proc)}")
                continue
            told.append(f"{what} {self._plays_out(proc)}")
            started = True
        if started:
            self.coming = Runs()
        self._note_untidied()
        return f"; {', '.join(told)}" if told else ""

    def _round(self, proc: Proc, round_id: int) -> str:
        self.research.active_round = round_id
        fate = self.research.fate
        try:
            if fate in {"slow", "slow_ask", "dies"}:
                if not self._reaches(proc, "working"):
                    return "ended before its agent started"
                if fate == "dies":
                    self.kill(proc)
                else:
                    self.slow[proc.pid] = self.steps + 3
                return fate
            return f"exits {self.runner.execute(proc)} ({fate})"
        finally:
            self.research.fate = "repeat"

    def _plays_out(self, proc: Proc) -> str:
        """What becomes of the detached run `proc`, just started, as this step has it. Returns it, for the story."""
        fate = self.coming.fate
        match fate:
            case "crashes":
                self.runner.kill(proc)
                became = "killed"
            case "waits":
                self.slow[proc.pid] = self.steps + 3
                became = "not scheduled yet"
            case "slow":
                became = "ended before its agent started"
                if self._reaches(proc, "working"):
                    self.slow[proc.pid] = self.steps + 3
                    became = "held at work"
            case "dies":
                at = self.coming.dies_at
                became = f"ended and was never {at}"
                if self._reaches(proc, at):
                    self.kill(proc)
                    became = f"killed once {at}"
                    if at == "closed":
                        self.cut.add(int(proc.log_path.stem))
            case _:
                became = f"exits {self.runner.execute(proc)} ({fate})"
        return became

    def _note_untidied(self) -> None:
        """Note each slot a worker left locked (`UNTIDY`), with the lease of the run that left it so."""
        for slot in self.pool.slots:
            if (slot / ".git" / "index.lock").exists() and str(slot) not in self.untidied:
                query = "SELECT lease_id FROM run_slots WHERE slot_path = ? ORDER BY run_id DESC LIMIT 1"
                [lease_id] = self.conn.execute(query, (str(slot),)).fetchone()
                self.untidied[str(slot)] = lease_id

    def put_slots_right(self) -> None:
        """Take away what keeps canopy from tidying each slot noted as left so."""
        for slot in self.untidied:
            (Path(slot) / ".git" / "index.lock").unlink()
        self.untidied.clear()

    @property
    def made(self) -> Path:
        """The directory of the commits workers made, a file for each run (`NOTE_COMMIT`)."""
        return self.tmp / "made"

    def _reaches(self, proc: Proc, stage: Stage) -> bool:
        """Run `proc` up to `stage` and hold it there. Returns whether it got there, its agent at work if so."""
        if self._conn is not None:
            # SQLite's connections do not survive a fork; the next read opens another.
            self._conn.close()
            self._conn = None
        if not detached.start(self.runner, proc, stage, self.clock):
            return False
        if stage == "working" and canopy_args(proc.args)[0] == "_run":
            found = self.conn.execute("SELECT id, worker_pid FROM runs WHERE pid = ?", (proc.pid,)).fetchone()
            assert found is not None, "an agent is at work for a run whose process never claimed it"
            # Without it nothing could end the agent once its run is gone, and no invariant would know of it.
            assert found["worker_pid"] is not None, f"run {found['id']} has an agent at work, and no pid of it"
            self.agents[found["worker_pid"]] = found["id"]
        return True

    def _goes_on(self, proc: Proc) -> str:
        """Let the held run `proc` go on to its end. Returns how it ended, for the story."""
        del self.slow[proc.pid]
        if proc.stopped is None:
            kept, self.coming = self.coming, Runs()
            code = self.runner.execute(proc)
            self.coming = kept
            return f"starts at last, and exits {code}"
        code = detached.goes_on(proc, self.clock)
        if canopy_args(proc.args)[0] == "_explore":
            return f"goes on, and exits {code}"
        self.agents = {pid: run for pid, run in self.agents.items() if run != int(proc.log_path.stem)}
        return f"goes on, and exits {code}"

    def kill(self, proc: Proc) -> None:
        """Kill the detached run `proc` where it is. Its agent, if it is at work, goes on."""
        self.runner.kill(proc)
        self.slow.pop(proc.pid, None)

    # The world outside, written for the fakes

    def _publish(self) -> None:
        """Write the tracker and GitHub as they stand into the fakes' state files."""
        lines: list[dict[str, object]] = []
        for ticket in self.tickets:
            labels = [{"name": LABEL}] if ticket.labeled else []
            state = "open" if ticket.open else "closed"
            line: dict[str, object] = {"kind": "ticket", "key": ticket.key, "title": f"Do {ticket.key}"}
            lines.append({**line, "state": state, "labels": labels})
            lines += [{"kind": "comment", "ticket": ticket.key, **comment} for comment in ticket.comments]
        query = [t.key for t in self.tickets if t.open and t.labeled]
        tracker: dict[str, object] = {"lines": lines, "query": query}
        if "tracker" in self.now.down:
            tracker = {"lines": [], "end": None, "exit": 1, "stderr": "the tracker is down"}
        (self.tmp / "connector.json").write_text(json.dumps({"jira": tracker}))
        prs: dict[str, object] = {}
        for ticket in self.tickets:
            if (pr := ticket.pr) is not None:
                shown = {"head_sha": pr.head, "state": pr.state, "title": f"{ticket.key}: the change"}
                prs[pr.url] = {"pr": shown, "reviews": pr.reviews, "checks": pr.checks}
        # The reader is asked for the branches under canopy's prefix alone, and one outside it is refused.
        ours = {name: sha for name, sha in self._branches().items() if name.startswith("agent/")}
        github: dict[str, object] = {"prs": prs, "branches": {REPO: ours}}
        if "vcs" in self.now.down:
            github["down"] = True
        (self.tmp / "github.json").write_text(json.dumps(github))

    def _branches(self) -> dict[str, str]:
        listed = git("for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads", cwd=self.pool.origin)
        return dict(line.split() for line in listed.splitlines())

    def _adopt(self) -> None:
        """GitHub holds each PR a run opened, at its branch's head, its checks starting as a push starts them."""
        branches = self._branches()
        rows = self.conn.execute("SELECT ticket_key, branch, pr_url FROM ticket_units WHERE pr_url IS NOT NULL")
        by_key = {ticket.key: ticket for ticket in self.tickets}
        for key, branch, url in rows.fetchall():
            ticket, head = by_key.get(key), branches.get(branch)
            if ticket is None or head is None:
                continue
            if ticket.pr is None or ticket.pr.url != url:
                ticket.pr = Pr(url, int(url.rsplit("/", 1)[1]), branch, head)
            elif ticket.pr.head != head and ticket.pr.state == "open":
                # A push: the checks run again at the new head.
                ticket.pr.head = head
                ticket.pr.checks.clear()

    # What the events change

    def file_ticket(self, *, over: bool = False) -> str | None:
        """File a new ticket, open and labeled for canopy, unless the tracker holds as many as the settings allow.

        Returns:
            Its key, or None when it was not filed, which `over` the limit it is all the same.
        """
        if not over and len(self.tickets) >= self.settings.max_tickets:
            return None
        self.tickets.append(Ticket(f"PROJ-{len(self.tickets) + 1}"))
        return self.tickets[-1].key

    def ticket(self, index: int) -> Ticket | None:
        """The ticket `index` names, counted round, or None when none is filed."""
        return self.tickets[index % len(self.tickets)] if self.tickets else None

    def open_pr(self, index: int) -> Pr | None:
        """The open PR of the ticket `index` names, or None."""
        ticket = self.ticket(index)
        return ticket.pr if ticket is not None and ticket.pr is not None and ticket.pr.state == "open" else None

    def running(self) -> list[str]:
        """The tickets with a run the journal holds as running, by key, the oldest run's first."""
        query = "SELECT ticket_key FROM runs WHERE status = ? ORDER BY id"
        return [str(row["ticket_key"]) for row in self.conn.execute(query, (RunStatus.RUNNING,))]

    def raised(self) -> list[dict[str, Any]]:
        """Each line canopy logged with a traceback since this was last asked: what it raised, and went on from."""
        log = self.state_dir / logs.LOG_FILE_NAME
        if not log.exists():
            return []
        with log.open() as f:
            # A log rotated since starts again from its beginning.
            f.seek(self._logged if self._logged <= log.stat().st_size else 0)
            lines = f.read().splitlines()
            self._logged = f.tell()
        return [line for line in map(json.loads, lines) if line.get("exc")]

    def next_id(self) -> int:
        """An id nothing outside canopy has yet: a comment's, a review's, a check run's."""
        self._ids += 1
        return self._ids

    def time(self) -> str:
        """The world's time, as the tracker and GitHub print one."""
        return db.format_time(self.clock.now())

    def _kill_group(self, pgid: int, *, timed_out: bool = False) -> bool:
        """`procs.kill_group` for a world whose pids are not real: a detached run it holds dies, or a run's agent."""
        del timed_out
        proc = self.runner.children.get(pgid)
        if proc is not None and proc.alive:
            self.kill(proc)
            return True
        return self.agents.pop(pgid, None) is not None

    def _alive(self, pid: int) -> bool:
        if pid in self.agents:
            return True
        proc = self.runner.children.get(pid)
        return proc.alive if proc is not None else pid < FIRST_PID and _REAL_ALIVE(pid)


_REAL_ALIVE: Final = procs.alive
#: What a sane overseer resumes a ticket for, by the phase its unit or it holds, first match first.
_RESUMES: Final[Mapping[str, ResumeReason]] = {
    "ci_red": ResumeReason.CI,
    "changes_requested": ResumeReason.REVIEW,
    "review_findings": ResumeReason.REVIEW,
    "human_replied": ResumeReason.REPLY,
    "conflicted": ResumeReason.CONFLICT,
    "pushed_no_pr": ResumeReason.NO_PR,
}


def _sane(ticket: Mapping[str, Any], observed: Mapping[str, Any]) -> Called:
    """What an overseer that follows its prompt does with `ticket`, as the state block lists and observes it."""
    key = str(ticket["key"])
    if observed.get("candidate") is False:
        # Closed in the tracker, or no longer labeled for canopy: its work here is over, or not canopy's.
        action = "done" if observed.get("why") == "closed" else "skip"
        return decides(key, action, f"the tracker says {observed.get('why')}")
    units: Sequence[Mapping[str, Any]] = [*ticket.get("units", []), *observed.get("units", [])]
    phases = [*observed.get("derived", []), *(p for unit in units for p in unit.get("derived", []))]
    phases += [str(unit["phase"]) for unit in units if unit.get("phase")]
    if "ready" in phases:
        return dispatches(key)
    for phase, reason in _RESUMES.items():
        if phase in phases:
            return dispatches(key, RunKind.RESUME, reasons=[reason])
    return decides(key)


def _stop_logging() -> None:
    """Take canopy's log off the world's file: its directory goes next, and the process may log on, as a test does."""
    logger = logging.getLogger("canopy")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.propagate = True


@contextlib.contextmanager
def opened(tmp: Path, settings: Settings | None = None) -> Generator[World]:
    """A new world in the empty directory `tmp`, until the block ends.

    Yields:
        The world, with no ticket yet and no tick run.
    """
    settings = settings or Settings()
    home, root = tmp / "home", tmp / "ws"
    repo = root / "repos" / REPO
    (repo / ".git").mkdir(parents=True)
    home.mkdir()
    journals = Journals()
    config_dir = home / ".config"
    env = CanopyEnv(
        root,
        repo,
        home,
        config_dir / "canopy" / "config.toml",
        root / "canopy-workspace.toml",
        journals,
        runtime=settings.runtime,
    )
    env.write_shared(SHARED_TOML)
    # Timed returns require the default private worker command (§50).
    env.write_user(
        "\n".join(
            line for line in user_toml(settings.runtime).splitlines() if not line.startswith("private_worker_cmd")
        )
        + "\n",
    )
    env.state_dir.mkdir(mode=0o700)
    variables = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(config_dir),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "USER": "tester",
        "PATH": os.pathsep.join([str(FAKES_DIR), os.environ.get("PATH", "")]),
        "FAKE_TREEHOUSE_STATE": str(tmp / "treehouse.json"),
        "FAKE_GITHUB_STATE": str(tmp / "github.json"),
        "FAKE_CONNECTOR_STATE": str(tmp / "connector.json"),
        "FAKE_AGENT_LOG": str(tmp / "agent.log"),
        "OTEL_SDK_DISABLED": "true",
        **HERMETIC_GIT,
    }
    clock = Clock()
    with contextlib.ExitStack() as stack:
        stack.callback(_stop_logging)
        stack.enter_context(mock.patch.dict(os.environ, variables))
        # As the tests' own fixture does: `make soak` may itself run in a canopy worker, whose variables name its run.
        for name in [k for k in os.environ if k.startswith(RECORDED_ENV_PREFIXES)]:
            os.environ.pop(name)
        stack.enter_context(contextlib.chdir(root))
        titled_workers(env)
        titled_overseer(env)
        env.configure(
            env.user_file,
            {
                "connect": {"sources": {"jira": {"kind": "tracker", "cmd": "connector jira"}}},
                "capacity": {"max_workers": settings.max_workers, "max_explorations": 1},
                # As few as config takes, so two runs of one tick are enough to hold the next (DESIGN §15).
                "policy": {"outage_runs": 2},
                "trust": {"authorized_repliers": [REPLIER], "trusted_reviewers": [REPLIER]},
                **settings.config,
            },
        )
        pool = _seed_pool(env, tmp, settings.slots)
        world = World(tmp, env, pool, settings, config.load(root).capacity, clock=clock)
        stack.enter_context(deaths.around(sources, "_copy_source", before=world.research.copying))
        world.runner.on_page = world.research.request
        world.runner.on_agent = world._plays  # noqa: SLF001  (the world is the runner's agents)
        stack.enter_context(clock.installed())
        stack.enter_context(mock.patch.object(procs, "kill_group", world._kill_group))  # noqa: SLF001
        stack.enter_context(mock.patch.object(procs, "alive", world._alive))  # noqa: SLF001
        world.runner.on_call = world._starts_asked  # noqa: SLF001

        class Watch(spawns._Watch):  # noqa: SLF001
            """The tick's watch for what its overseer asks for, which the world has look after each call.

            The real one polls on a thread, so when it looks would depend on real time, and a plan would not replay.
            """

            def __init__(self, ctx: Context, tick_id: int, log: logs.TickAdapter) -> None:
                super().__init__(ctx, tick_id, log)
                world._watch = self  # noqa: SLF001

            @override
            def run(self) -> None:
                """Do nothing: `World._starts_asked` looks instead."""

        stack.enter_context(mock.patch.object(spawns, "_Watch", Watch))
        try:
            yield world
        finally:
            world.runner.close()
            journals.close()


def _seed_pool(env: CanopyEnv, tmp: Path, slots: int) -> GitPool:
    """A bare origin with one commit on `main`, and `slots` clones of it as the fake treehouse's pool."""
    origin = tmp / "origin.git"
    origin.mkdir()
    git("init", "--quiet", "--bare", "--initial-branch=main", cwd=origin)
    seed = tmp / "seed"
    seed.mkdir()
    git("init", "--quiet", "--initial-branch=main", cwd=seed)
    git("commit", "--quiet", "--allow-empty", "-m", "initial", cwd=seed)
    git("push", "--quiet", str(origin), "main", cwd=seed)
    made: list[Path] = []
    for n in range(1, slots + 1):
        slot = tmp / "pool" / str(n) / REPO
        slot.parent.mkdir(parents=True)
        git("clone", "--quiet", str(origin), str(slot), cwd=tmp)
        git("checkout", "--quiet", "--detach", cwd=slot)
        made.append(slot)
    listed = [{"name": str(i), "path": str(p), "status": "available"} for i, p in enumerate(made, 1)]
    (tmp / "treehouse.json").write_text(pool_state(env.repo, listed, max_trees=slots))
    return GitPool(origin, tuple(made))
