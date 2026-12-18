"""What a running tick's overseer or a run's agent has printed so far, kept as it prints it (DESIGN §6, §19, §22).

Each line goes to the log as it comes, so the web UI reads a running session's transcript from it, and what its events
report so far, its session and what it has spent, goes on the tick or the chore, task, or review run, whose change the
UI's stream carries. A tick's also records its overseer's latest tool call (§8).
A review run's and a task run's also record their agent's card (§41), and a task run's the operator's messages its
agent fetched (§44). A worker run's `_run` keeps its own, which also records the latest tool call, the card, and the
fetches on the run.
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, TextIO

from canopy.core import cards, db, records, run_inbox, sql
from canopy.infra import procs
from canopy.runtime.watch import Watch

if TYPE_CHECKING:
    from collections.abc import Mapping

    from canopy.infra import logs
    from canopy.runtime.implementation import Version
    from canopy.runtime.report import Usage


class Progress:
    """Called with each line an agent prints: writes it to `out`, and records on its row what its events say so far.

    A line comes on the thread that runs the agent, so this may use the journal connection. A journal write that fails
    is logged, not raised: raising would kill the agent, and the session and spend are recorded again when it ends.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        table: db.ProgressTable,
        row_id: int,
        out: TextIO,
        log: logs.TickAdapter,
        *,
        agent: str,
        fields: Mapping[str, object],
        version: Version,
        max_cost_usd: float | None = None,
    ) -> None:
        """Watch the agent of the row `row_id` in `table`; the log's lines name it `agent`, with `fields`.

        Its lines are read as the runtime `version` runs prints them. Once what it has spent passes `max_cost_usd`, its
        process is ended (`check_cost`); None never ends it.
        """
        self.conn = conn
        self.table: db.ProgressTable = table
        self.row_id = row_id
        self.out = out
        self.log = log
        self.agent = agent
        self.fields = fields
        self.max_cost_usd = max_cost_usd
        model = sql.select("model").from_("{}", sql.name(table)).where("id = ?", row_id)
        self.watch = Watch(version=version, model=records.fetch_value(conn, str, model))

    def __call__(self, line: str) -> None:
        """Write `line` to the log, and record the session at its first event and the spend at each model call's end.

        A review run's reviewer's and a task run's worker's tool calls are counted as each ends, and a `status` call's
        card recorded; a task's asks no question (DESIGN §41). A tick's overseer's latest tool call is recorded (§8).

        Raises:
            Stop: what the agent has spent, recorded first, passed `max_cost_usd`.
        """
        self.out.write(line)
        self.out.flush()
        change = self.watch.read(line)
        if change is None:
            return
        # A review's reviewer and a task's worker keep a card, with the tool calls since it (§41); no other agent here
        # does. A tick keeps its overseer's latest tool call instead (§8).
        table = self.table if self.table in ("review_runs", "task_runs") else None
        called = change.called if table is not None else None
        did = change.did if self.table == "ticks" else None
        if not change.started and change.usage is None and called is None and did is None:
            return
        try:
            # One transaction, so a tool call's progress and its card are recorded together or not at all.
            with db.transaction(self.conn):
                if change.started or change.usage is not None or did is not None:
                    db.set_progress(self.conn, self.table, self.row_id, change.session_id, usage=change.usage, did=did)
                if table is not None and called is not None:
                    card = cards.read_call(called, may_ask=table != "task_runs")
                    cards.record_call(self.conn, table, self.row_id, card)
                    if table == "task_runs":
                        # A task's run fetches the operator's messages to it as a worker's does (§44).
                        run_inbox.record_fetch(self.conn, table, self.row_id, called)
        except sqlite3.Error as e:
            self.log.warning("agent progress not recorded", extra={**self.fields, "agent": self.agent, "error": str(e)})
        if change.started:
            self.log.info(
                "agent session started",
                extra={**self.fields, "agent": self.agent, "session_id": change.session_id},
            )
        check_cost(change.usage, self.max_cost_usd)


def check_cost(usage: Usage | None, max_cost_usd: float | None) -> None:
    """End a run whose spend so far, `usage`, has passed `max_cost_usd`, `runtime.max_run_cost_usd` (TRUST_MODEL T3).

    Called from the callback reading the run's output, after the spend is recorded, so the run's row keeps what it
    spent up to the stop. A run whose events give no readable cost, `usage` None, is never ended here.

    Raises:
        Stop: the spend passed the ceiling; the runner kills the run's group as at its timeout, the note the reason.
    """
    if usage is None or max_cost_usd is None or usage.cost_usd <= max_cost_usd:
        return
    raise procs.Stop(f"stopped at ${usage.cost_usd:.2f}, past runtime.max_run_cost_usd of ${max_cost_usd:g}")
