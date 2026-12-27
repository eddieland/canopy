"""Which models served an OpenCode 2 session, read from `opencode session export` as OpenCode 2.1.2 prints it."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Final
from unittest import mock

import pytest

from canopy.infra import procs
from canopy.runtime.opencode2 import session_models
from canopy.runtime.report import MAX_MODELS, OTHER_MODELS, ModelUse, SessionModels

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

#: The columns of OpenCode 2.1.4's tables that a sandbox role's database is read by.
SCHEMA: Final = """
CREATE TABLE session_v2 (id text PRIMARY KEY, version text NOT NULL);
CREATE TABLE session_message (
    id text PRIMARY KEY, session_id text NOT NULL, type text NOT NULL, seq integer NOT NULL, data text NOT NULL
);
"""
#: What OpenCode 2.1.2 exported, sanitized, of the recorded run in `recorded/run.jsonl`: five replies of one model.
RECORDED: Final = Path(__file__).parent / "recorded" / "export.json"


@pytest.fixture(autouse=True)
def data_home(tmp_path: Path) -> Iterator[Path]:
    """The operator's `$XDG_DATA_HOME`, which holds the sandbox roles' databases: none but what a test writes."""
    with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(tmp_path)}):
        yield tmp_path


def assistant(
    provider: str,
    model: str,
    cost: float,
    *,
    variant: str | None = None,
    message: str = "msg_2",
) -> dict[str, object]:
    """A reply as `opencode session export --sanitize` prints it, its content redacted; no variant for the default."""
    ref: dict[str, object] = {"id": model, "providerID": provider}
    if variant is not None:
        ref["variant"] = variant
    return {"id": message, "type": "assistant", "agent": "canopy-worker", "model": ref, "content": [], "cost": cost}


#: The prompt and a model switch, which name no model that served.
OTHERS: Final[tuple[dict[str, object], ...]] = (
    {"id": "msg_0", "type": "model-switched", "model": {"id": "asked", "providerID": "anthropic"}},
    {"id": "msg_1", "type": "user", "text": "[redacted:text]", "files": []},
)


def exported(*messages: object) -> str:
    return json.dumps({"info": {"id": "ses_1", "title": "[redacted:session-title:ses_1]"}, "messages": messages})


def runner(stdout: str = "", *, code: int = 0, stderr: str = "", timed_out: bool = False) -> mock.NonCallableMagicMock:
    def printed(args: Sequence[str], **_: object) -> procs.Result:
        return procs.Result(tuple(args), code, stdout, stderr, timed_out=timed_out)

    found = mock.create_autospec(procs.SubprocessRunner, instance=True)
    found.run.side_effect = printed
    return found


def read(export: procs.Runner, session_id: str = "ses_1") -> SessionModels:
    return session_models.read(export, cwd=Path("/ws"), session_id=session_id)


def test_a_recorded_export_gives_its_one_model_and_what_its_replies_cost() -> None:
    found = read(runner(RECORDED.read_text()))
    assert found.outcome == "found"
    assert [(m.model, m.replies) for m in found.models] == [("anthropic/stand-in", 5)]
    assert found.models[0].cost_usd == pytest.approx(0.00548125)


def test_each_model_s_replies_and_cost_are_summed_the_most_costly_first_on_a_private_server() -> None:
    export = runner(
        exported(
            *OTHERS,
            assistant("anthropic", "claude-haiku", 0.125, message="msg_2"),
            assistant("openrouter", "anthropic/claude-sonnet", 0.25, message="msg_3"),
            assistant("anthropic", "claude-haiku", 0.25, message="msg_4"),
            assistant("local", "free", 0, message="msg_5"),
        ),
    )
    assert read(export) == SessionModels(
        "found",
        (
            ModelUse("anthropic/claude-haiku", 2, 0.375),
            ModelUse("openrouter/anthropic/claude-sonnet", 1, 0.25),
            ModelUse("local/free", 1, 0.0),
        ),
        replies={
            "msg_2": "anthropic/claude-haiku",
            "msg_3": "openrouter/anthropic/claude-sonnet",
            "msg_4": "anthropic/claude-haiku",
            "msg_5": "local/free",
        },
        compactions=0,
    )
    # Sanitized, on a server of its own rather than the shared service, and its stdout read from a file.
    export.run.assert_called_once_with(
        ["opencode", "session", "export", "--standalone", "--sanitize", "ses_1"],
        cwd=Path("/ws"),
        timeout=session_models.TIMEOUT_SECONDS,
        stdout_to_file=True,
    )


def test_each_variant_of_a_model_is_counted_on_its_own_as_canopy_spells_it() -> None:
    export = runner(
        exported(
            assistant("anthropic", "claude-opus", 0.5, variant="high", message="msg_2"),
            assistant("anthropic", "claude-opus", 0.25, message="msg_3"),
            assistant("anthropic", "claude-opus", 0.5, variant="high", message="msg_4"),
        ),
    )
    assert read(export) == SessionModels(
        "found",
        (ModelUse("anthropic/claude-opus@high", 2, 1.0), ModelUse("anthropic/claude-opus", 1, 0.25)),
        replies={
            "msg_2": "anthropic/claude-opus@high",
            "msg_3": "anthropic/claude-opus",
            "msg_4": "anthropic/claude-opus@high",
        },
        compactions=0,
    )


def test_each_reply_names_its_model_by_its_message_once_more_than_one_model_served() -> None:
    """The transcript names each call's model by the reply its `step_finish` names (`replies`)."""
    export = runner(
        exported(
            *OTHERS,
            assistant("anthropic", "claude-opus", 0.5, variant="high", message="msg_a"),
            assistant("openai", "gpt-5", 0.25, message="msg_b"),
            # An id canopy would not keep names no reply, and its model still counts.
            assistant("openai", "gpt-5", 0.25, message="msg b"),
        ),
    )
    found = read(export)
    assert found.replies == {"msg_a": "anthropic/claude-opus@high", "msg_b": "openai/gpt-5"}
    assert [(m.model, m.replies) for m in found.models] == [("anthropic/claude-opus@high", 1), ("openai/gpt-5", 2)]
    # One model names every reply: the session's models say it.
    one = exported(assistant("a", "x", 0.5, message="msg_a"), assistant("a", "x", 0.5, message="msg_b"))
    assert read(runner(one)).replies == {}


def test_the_version_of_opencode_that_made_the_session_is_read_where_the_export_names_it() -> None:
    session = {"id": "ses_1", "version": "2.1.2"}
    export = runner(json.dumps({"info": session, "messages": [assistant("a", "x", 0.5)]}))
    expected = SessionModels("found", (ModelUse("a/x", 1, 0.5),), runtime_version="2.1.2", compactions=0)
    assert read(export) == expected
    assert read(runner(exported(assistant("a", "x", 0.5)))).runtime_version is None
    export = runner(json.dumps({"info": {**session, "version": {"major": 2}}, "messages": [assistant("a", "x", 0.5)]}))
    assert read(export) == SessionModels("found", (ModelUse("a/x", 1, 0.5),), compactions=0)


def test_each_compaction_of_the_session_is_counted() -> None:
    """OpenCode leaves a `compaction` message each time it sums the session up in place of what it said."""
    compaction = {"id": "msg_c", "type": "compaction", "status": "completed", "reason": "auto", "summary": "[redacted]"}
    export = runner(
        exported(
            *OTHERS,
            assistant("a", "x", 0.5, message="msg_2"),
            compaction,
            assistant("a", "x", 0.5, message="msg_3"),
            {**compaction, "id": "msg_d"},
        ),
    )
    found = read(export)
    assert found.compactions == 2
    assert found.models == (ModelUse("a/x", 2, 1.0),)
    assert read(runner(exported(assistant("a", "x", 0.5)))).compactions == 0


def test_a_session_opencode_does_not_have_is_missing() -> None:
    assert read(runner(code=1, stderr="Session not found: ses_1\n")) == SessionModels("missing")


@pytest.mark.parametrize(
    ("export", "error"),
    [
        (runner(code=1, stderr="database is locked"), "`opencode session export --sanitize` exited 1"),
        (runner(timed_out=True, code=-9), "`opencode session export --sanitize` took over 60 seconds"),
        (runner("not json"), "`opencode session export --sanitize` printed what canopy cannot read"),
        (
            runner(exported(assistant("a", "b", -1))),
            "`opencode session export --sanitize` printed what canopy cannot read",
        ),
    ],
)
def test_a_read_that_cannot_be_trusted_fails_in_canopy_s_words(export: procs.Runner, error: str) -> None:
    assert read(export) == SessionModels("failed", error=error)


def test_the_export_is_read_from_among_what_else_was_printed() -> None:
    pretty = json.dumps(json.loads(exported(assistant("anthropic", "claude-haiku", 0.5))), indent=2)
    stdout = f'{{"level": "info", "msg": "corp-plugin up"}}\n{pretty}\n{{"messages": "not these"}}\n'
    assert read(runner(stdout)) == SessionModels(
        "found",
        (ModelUse("anthropic/claude-haiku", 1, 0.5),),
        compactions=0,
    )


def test_opencode_missing_from_path_fails() -> None:
    export = runner()
    export.run.side_effect = procs.CommandNotFoundError("opencode")
    assert read(export) == SessionModels("failed", error="opencode is not on PATH")


def test_a_model_name_is_made_printable_and_past_the_limit_counted_together() -> None:
    names = [assistant("p", f"m{i}", 1.0) for i in range(MAX_MODELS + 2)]
    found = read(runner(exported(assistant("evil", "x\x1b[2J y", 5.0), *names)))
    assert found.models[0] == ModelUse("evil/x[2Jy", 1, 5.0)
    assert len(found.models) == MAX_MODELS + 1
    assert ModelUse(OTHER_MODELS, 3, 3.0) in found.models


def test_a_session_id_opencode_would_read_as_an_option_is_never_passed() -> None:
    export = runner(exported())
    assert read(export, "--help") == SessionModels("failed", error="not a session id OpenCode names")
    export.run.assert_not_called()


def test_a_sandboxed_runs_session_is_read_from_its_roles_database(data_home: Path) -> None:
    """The operator's OpenCode does not have it, and is never pointed at a role's data, which a run writes."""
    path = data_home / "canopy" / "sandbox" / "review" / "opencode" / "opencode.db"
    path.parent.mkdir(parents=True)
    rows = [
        ("msg_1", "user", {"text": "hi"}),
        ("msg_2", "assistant", {k: v for k, v in assistant("anthropic", "claude-opus", 0.5).items() if k != "type"}),
        ("msg_3", "assistant", "not json"),
        ("msg_4", "assistant", {"model": {"providerID": "openai", "id": "gpt-5"}, "cost": 0.25, "type": "user"}),
        # A reply's content, however long, is left in the database: only its model and cost are read.
        (
            "msg_5",
            "assistant",
            {"model": {"providerID": "openai", "id": "gpt-5"}, "cost": 0.25, "content": "x" * 10**6},
        ),
        ("msg_6", "assistant", {"model": {"providerID": "openai", "id": "x" * 2_000}, "cost": 1}),
        # An id longer than canopy keeps names no reply, and its model and cost still count.
        ("m" * 101, "assistant", {"model": {"providerID": "openai", "id": "gpt-5"}, "cost": 0.25}),
        # A compaction names no model, and is counted.
        ("msg_7", "compaction", {"status": "completed", "reason": "auto", "summary": "so far"}),
    ]
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO session_v2 VALUES ('ses_1', '2.1.4')")
        conn.executemany(
            "INSERT INTO session_message VALUES (?, 'ses_1', ?, ?, ?)",
            [(i, kind, n, d if isinstance(d, str) else json.dumps(d)) for n, (i, kind, d) in enumerate(rows)],
        )

    found = read(runner(code=1, stderr="Session not found: ses_1\n"))

    assert found == SessionModels(
        "found",
        (ModelUse("openai/gpt-5", 3, 0.75), ModelUse("anthropic/claude-opus", 1, 0.5)),
        replies={"msg_2": "anthropic/claude-opus", "msg_4": "openai/gpt-5", "msg_5": "openai/gpt-5"},
        runtime_version="2.1.4",
        compactions=1,
    )


def test_two_real_launches_keep_the_same_session_and_only_their_own_priced_replies() -> None:
    # OpenCode 2.6.7 standalone, a local Messages provider, a normalized directory and shortened user turns.
    # Reopening through the actual result server, request three included "Baseline 91 recorded".
    first = (RECORDED.parent / "task1.jsonl").read_text()
    second = (RECORDED.parent / "task2.jsonl").read_text()
    history = (RECORDED.parent / "task1.json").read_text()
    both = (RECORDED.parent / "task2.json").read_text()
    session = json.loads(history)["info"]["id"]
    project = json.loads(history)["info"]["projectID"]

    def portion(printed: str, events: str, previous: tuple[str, ...] = ()) -> SessionModels | None:
        return session_models.segment(
            runner(printed),
            cwd=Path("/ws/task"),
            private={"OPENCODE_DB": "/ws/store/task.db"},
            session_id=session,
            project=project,
            stdout=events,
            model="lab/sonnet",
            prompt=json.loads(both if previous else history)["messages"][-4]["text"],
            previous=previous,
        )

    parent = portion(history, first)
    assert parent is not None
    child = portion(both, second, tuple(parent.replies))
    assert child is not None
    assert not set(parent.replies).intersection(child.replies)
    assert child.models == parent.models == (ModelUse("lab/sonnet", 2, 0.00630),)
    assert sum(m.cost_usd for m in [*parent.models, *child.models]) == pytest.approx(0.01260)
    assert portion(both, first) is None
    assert portion(history, first.rsplit("\n", 2)[0]) is None
    assert portion(history, first.replace('"cost":0.00315,', "")) is None
    assert portion(history.replace('"cost": 0.00315,', ""), first) is None
    assert portion(history.replace(session, "ses_other"), first) is None
    assert portion(history.replace(project, "other"), first) is None
    assert portion(history.replace("/ws/task", "/ws/elsewhere"), first) is None
    assert portion(both, second) is None
