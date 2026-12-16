"""What agent memory adds to a worker's prompt, whole, rendered from journals written by hand, against snapshots.

DESIGN §28. The fields memory adds to a run's `result` tool at each pair of modes, as the tool's schema describes them
to the worker, the ticket digest, and the lessons digest. Other tests assert on the part their behavior needs; these
hold the whole text, so a change to its wording or shape is a diff in review. The
snapshots are syrupy's, in `__snapshots__/test_memory_rendered/`; `make snapshots` records the ones that differ.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest

from canopy.core import db, memory
from canopy.core.vocab import MemoryMode, RunKind, RunStatus
from canopy.runs import worker
from tests.canopy.helpers import KEY, in_tick

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping

    from pydantic import BaseModel
    from syrupy.assertion import SnapshotAssertion

    from canopy.core import run_result

#: Every pair of modes but both off, which asks for no field.
MODES: Final = [
    (notes, proposals)
    for notes in MemoryMode
    for proposals in MemoryMode
    if MemoryMode.OFF not in (notes, proposals) or notes is not proposals
]


@pytest.mark.parametrize(("notes", "proposals"), MODES, ids=[f"notes-{n}-proposals-{p}" for n, p in MODES])
def test_the_memory_fields(markdown_snapshot: SnapshotAssertion, notes: MemoryMode, proposals: MemoryMode) -> None:
    """A worker's `result` tool lists each memory field only while the tier that owns it allows it."""
    groups = memory.asked_groups(memory.Modes(ticket_notes=notes, proposals=proposals))
    assert memory_fields(worker.WORKER.input(groups), worker.WORKER.input()) == markdown_snapshot


def test_with_memory_off_a_run_is_asked_for_no_memory_field() -> None:
    off = memory.Modes(ticket_notes=MemoryMode.OFF, proposals=MemoryMode.OFF)
    assert memory.asked_groups(off) == []
    assert memory.asked_groups(off, writes=False) == []


@pytest.mark.parametrize("contract", [worker.PLAN, worker.FEEDBACK_PLAN], ids=lambda c: c.name)
def test_the_memory_fields_of_a_plan(markdown_snapshot: SnapshotAssertion, contract: run_result.Contract) -> None:
    """A planner, served lessons at `use`, is asked only which it relied on or found wrong."""
    modes = memory.Modes(ticket_notes=MemoryMode.OFF, proposals=MemoryMode.USE)
    groups = memory.asked_groups(modes, writes=False)
    assert groups == ["cited"]
    assert memory_fields(contract.input(groups), contract.input()) == markdown_snapshot


def test_the_ticket_digest_of_a_ticket_with_notes(
    conn: sqlite3.Connection,
    markdown_snapshot: SnapshotAssertion,
) -> None:
    first = run(conn, RunKind.IMPLEMENT, RunStatus.FAILED)
    second = run(conn, RunKind.FIX_CI, RunStatus.DONE)
    run(conn, RunKind.RESUME, RunStatus.DONE)
    note(
        conn,
        first,
        "cause-ci-timeout",
        "CI times out in the integration job. Evidence: test_sync_large hangs past 600s. Next: mark it slow.",
        head="repo@1a2b3c4",
        status="superseded",
    )
    note(
        conn,
        second,
        "cause-ci-timeout",
        "The integration job waits on a lock. Evidence: src/sync.py:88. Next: release it in teardown.",
        head="repo@5d6e7f8",
    )
    note(
        conn,
        first,
        "dead-end-mock-clock",
        "Mocking the clock\u200b does not help. Evidence: the test still hangs. Next: skip this approach.",
    )
    assert memory.ticket_digest(conn, KEY).text == markdown_snapshot


def test_the_ticket_digest_of_a_ticket_without_notes(
    conn: sqlite3.Connection,
    markdown_snapshot: SnapshotAssertion,
) -> None:
    run(conn, RunKind.IMPLEMENT, RunStatus.DONE)
    assert memory.ticket_digest(conn, KEY).text == markdown_snapshot


@pytest.mark.parametrize(
    ("repos", "cite", "repo_only"),
    [(("api",), True, False), (("web",), False, False), (("api",), True, True)],
    ids=["a-run-in-api-that-cites", "the-operators-digest-of-web", "a-plan-in-api"],
)
def test_the_lessons_digest(
    conn: sqlite3.Connection,
    markdown_snapshot: SnapshotAssertion,
    repos: tuple[str, ...],
    *,
    cite: bool,
    repo_only: bool,
) -> None:
    lesson(conn, "tests-need-docker", "Start Docker before the tests. Why: they fail without it. When: any test run.")
    lesson(conn, "api-schema-first", "Change the schema before the client. Why: CI checks it. When: API work.", "api")
    conn.execute(
        "INSERT INTO memories (scope, ticket_key, key, body, status, author, run_id, created_at) "
        "VALUES ('proposal', ?, 'pending-one', 'Never shown: a proposal waits on the operator.', 'pending', "
        "'worker', ?, '2026-10-16T09:00:00Z')",
        (KEY, run(conn, RunKind.IMPLEMENT, RunStatus.DONE)),
    )
    assert memory.lessons_digest(conn, repos, cite=cite, repo_only=repo_only).text == markdown_snapshot


def memory_fields(asked: type[BaseModel], bare: type[BaseModel]) -> str:
    """The fields the tool's input `asked` holds beyond `bare`'s, each as its schema describes it to the agent."""
    schema = asked.model_json_schema()
    properties: Mapping[str, Mapping[str, object]] = schema["properties"]
    lines: list[str] = []
    for name in sorted(set(properties) - set(bare.model_json_schema()["properties"])):
        lines.append(f"- `{name}`: {properties[name]['description']}")
        items = properties[name].get("items")
        ref = items.get("$ref") if isinstance(items, dict) else None
        if isinstance(ref, str):
            entry: Mapping[str, Mapping[str, object]] = schema["$defs"][ref.rpartition("/")[2]]["properties"]
            lines += [f"  - `{field}`: {entry[field]['description']}" for field in entry]
    return "\n".join(lines) + "\n"


def run(conn: sqlite3.Connection, kind: RunKind, status: RunStatus) -> int:
    """A run of `KEY` that ended `status`."""
    with in_tick(conn) as tick_id:
        db.touch_ticket(conn, KEY, "repo")
        run_id = db.insert_run(
            conn,
            tick_id=tick_id,
            key=KEY,
            kind=kind,
            branch="agent/PROJ-1-work",
            slots=(),
            runs_dir=Path("/runs"),
        )
        conn.execute("UPDATE runs SET status = ? WHERE id = ?", (status, run_id))
    return run_id


def note(
    conn: sqlite3.Connection,
    run_id: int,
    key: str,
    body: str,
    *,
    head: str | None = None,
    status: str = "active",
) -> None:
    """A note of `KEY` that run `run_id` wrote."""
    conn.execute(
        "INSERT INTO memories (scope, ticket_key, key, body, status, author, run_id, head, created_at) "
        "VALUES ('ticket', ?, ?, ?, ?, 'worker', ?, ?, '2026-10-16T09:00:00Z')",
        (KEY, key, body, status, run_id, head),
    )


def lesson(conn: sqlite3.Connection, key: str, body: str, repo: str | None = None) -> None:
    """A lesson in force, as the operator promoted it."""
    conn.execute(
        "INSERT INTO memories (scope, repo, key, body, status, author, created_at, approved_at) "
        "VALUES ('lesson', ?, ?, ?, 'active', 'operator', '2026-10-16T09:00:00Z', '2026-10-16T09:00:00Z')",
        (repo, key, body),
    )
