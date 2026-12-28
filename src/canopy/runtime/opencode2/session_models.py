"""Which models served an OpenCode 2 session (DESIGN §13), read from `opencode session export` as 2.1.2 prints it.

`opencode session export ID --sanitize` prints the session and its messages as one JSON object, `{info, messages}`,
their text, reasoning, tool output, title, and paths redacted. Each assistant message names the model that wrote it,
`{providerID, id, variant}`, the variant only when not the model's default, and what it cost; only those, each
message's `id`, and the session's `version` where it names the OpenCode that made it, are read. A model run at a variant
is named as canopy's config spells it, `anthropic/claude-opus@high`, not as OpenCode 2 does, `#high`, so each variant
counts on its own and reads as the one asked for, under either runtime (`canopy.runtime.opencode2.sessions`). A
reply's `id` is the `messageID` its call's events name (`canopy.runtime.opencode2.transcript`), so a session more than
one model served says which wrote each call. Each time OpenCode compacted the session, a `compaction` message took the
place of what it had said, so those are counted too. OpenCode looks a session up by its id alone, in the one database
that holds every project's sessions, so any directory finds it. One it does not have it names on stderr, `Session not
found: ID`, and exits 1.

A sandboxed run's session is not there but in its role's own database (DESIGN §24), which the export is never pointed
at, so a session OpenCode does not have is looked for there, as OpenCode 1's reader looks
(`canopy.runtime.opencode.session_models`): each message's id, type, and data, as the export prints the message.

The export runs `--standalone`, as canopy's runs do (`canopy.runtime.opencode2.invocation`): a private server for the
one command, rather than starting the shared background service and leaving it running.

Its stdout is captured through a file, not a pipe: OpenCode 1's export stopped at what a pipe's buffer holds, and a
session's export is longer. Each line that starts with `{` is read as the start of one JSON value, and the first that
holds an export is the export, so that anything else printed before or after it is passed over.
"""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, ValidationError

from canopy.infra import procs
from canopy.runtime.opencode import sessions
from canopy.runtime.opencode2 import continuity, events
from canopy.runtime.opencode2.invocation import STANDALONE
from canopy.runtime.opencode2.sessions import VARIANT_MARK
from canopy.runtime.report import (
    MAX_COST_USD,
    MAX_MODEL_NAME,
    MAX_MODELS,
    MAX_REPLIES,
    MESSAGE_ID_RE,
    OTHER_MODELS,
    ModelUse,
    SessionModels,
    runtime_version,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence


#: How long one export may take: it starts OpenCode's server, which reads its config and plugins, then the session.
TIMEOUT_SECONDS: Final = 60
#: The command, as canopy's words for a failure name it.
COMMAND: Final = "opencode session export --sanitize"
#: What OpenCode prints on stderr for a session it does not have.
NOT_FOUND: Final = "Session not found"
#: The type of the message a compaction of the session leaves.
COMPACTION: Final = "compaction"
#: In a sandbox role's database, the version of OpenCode that made a session, by its id.
SESSION_SQL: Final = "SELECT version FROM session_v2 WHERE id = ?"
#: Its messages, by its id and at most how many, in the order OpenCode wrote them: each one's id and type, and of its
#: data, as JSON, only the fields `_Message` reads, which SQLite takes out of each, as OpenCode 1's reader does
#: (`canopy.runtime.opencode.session_models.MESSAGES_SQL`): a reply's data holds its content, which may be long. An id
#: longer than any canopy keeps (`MESSAGE_ID_RE`) is left out, and its message with its model and cost kept.
MESSAGES_SQL: Final = """
SELECT CASE WHEN length(id) <= 100 THEN id END, type, data FROM (
    SELECT id, type, seq, json_object(
        'model', json_object(
            'providerID', json_extract(data, '$.model.providerID'),
            'id', json_extract(data, '$.model.id'),
            'variant', json_extract(data, '$.model.variant')
        ),
        'cost', coalesce(json_extract(data, '$.cost'), 0)
    ) AS data
    FROM session_message
    WHERE session_id = ? AND json_valid(data)
)
WHERE length(type) <= 64 AND length(data) <= 1024
ORDER BY seq
LIMIT ?
"""
#: Where a JSON object starts a line.
_OBJECT_RE: Final = re.compile(r"^\{", re.MULTILINE)


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    provider: StrictStr = Field(alias="providerID")
    id: StrictStr
    # Left out for the model's default.
    variant: StrictStr | None = None


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    # Besides the replies, a session holds the prompts, agent and model switches, and its idle marks.
    type: StrictStr
    agent: object = None
    text: object = None
    #: A reply's is the `messageID` its call's `step_finish` event names.
    id: StrictStr | None = None
    model: _Model | None = None
    cost: Annotated[StrictFloat | StrictInt, Field(ge=0, le=MAX_COST_USD, allow_inf_nan=False)] = 0


class _Session(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    # The version of OpenCode that made the session, where the export names one: anything but a string is no version
    # canopy keeps, and fails no read of the models.
    version: object = None
    id: object = None
    location: object = None
    project: object = Field(default=None, alias="projectID")
    outcome: object = None
    agent: object = None


class _Export(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    info: _Session | None = None
    messages: tuple[_Message, ...]


def read(runner: procs.Runner, *, cwd: Path, session_id: str) -> SessionModels:
    """Export session `session_id` with OpenCode started in `cwd`, and read which models wrote its replies.

    A session OpenCode does not have is read from the sandbox role's database that holds it, if one does.

    Returns:
        Its models, the most costly first; `missing` when neither OpenCode nor a sandbox role has such a session;
        `failed`, with why, when OpenCode could not be run or printed what canopy cannot read.
    """
    try:
        printed = _export(runner, cwd, session_id)
    except _FailedError as e:
        return SessionModels("failed", error=str(e))
    if printed is None:
        return _from_sandbox(session_id)
    exported = _parse(printed)
    if exported is None:
        return SessionModels("failed", error=f"`{COMMAND}` printed what canopy cannot read")
    named = exported.info.version if exported.info is not None else None
    version = runtime_version(named if isinstance(named, str) else None)
    return _found(exported.messages, version, sum(m.type == COMPACTION for m in exported.messages))


class _FailedError(Exception):
    """The export could not be run, or failed for another reason than a session OpenCode does not have."""


# The session as a sandbox role's database holds it, read as its export would be, leaving out a message canopy cannot
# read.
def _from_sandbox(session_id: str) -> SessionModels:
    found = sessions.sandbox_session(session_id, SESSION_SQL, MESSAGES_SQL)
    if found is None:
        return SessionModels("missing")
    named, rows = found
    messages = tuple(m for row in rows if (m := _message(row)) is not None)
    # Counted from the rows, as a compaction names no model and so is no message `_message` reads.
    compactions = sum(row[1] == COMPACTION for row in rows)
    return _found(messages, runtime_version(named if isinstance(named, str) else None), compactions)


# The models that wrote `messages`, and, when more than one did, which wrote each reply, as OpenCode 1's reader says,
# with the session's `compactions`.
def _found(messages: tuple[_Message, ...], version: str | None, compactions: int) -> SessionModels:
    models, replies = _models(messages)
    return SessionModels(
        "found",
        models,
        replies=replies if len(models) > 1 else {},
        runtime_version=version,
        compactions=compactions,
    )


# A message's row, its id, type, and data as JSON, as the export prints the message; None for one canopy cannot read.
# An id that is not text reads as none: the message's model and cost still count.
def _message(row: Sequence[object]) -> _Message | None:
    message_id, kind, data = row
    if not isinstance(data, str):
        return None
    try:
        fields: object = json.loads(data)
    except (ValueError, RecursionError):
        return None
    if not isinstance(fields, dict):
        return None
    try:
        named = {"id": message_id} if isinstance(message_id, str) else {}
        return _Message.model_validate({**fields, **named, "type": kind})
    except ValidationError:
        return None


# What the export printed, or None for a session OpenCode does not have.
def _export(
    runner: procs.Runner,
    cwd: Path,
    session_id: str,
    *,
    private: Mapping[str, str] | None = None,
) -> str | None:
    if session_id.startswith("-"):
        # Read as an option, not the session: no session OpenCode names starts so.
        raise _FailedError("not a session id OpenCode names")
    try:
        argv = ["opencode", "session", "export", STANDALONE]
        if private is None:
            result = runner.run(
                [*argv, "--sanitize", session_id],
                cwd=cwd,
                timeout=TIMEOUT_SECONDS,
                stdout_to_file=True,
            )
        else:
            # Sanitization hides both the working directory and the user turn. Never log or retain this export.
            # Start outside the checkout the worker has just been allowed to edit.
            result = runner.run(
                [*argv, session_id],
                cwd=Path(private[continuity.DATABASE]).parent,
                env=private,
                timeout=TIMEOUT_SECONDS,
                stdout_to_file=True,
            )
    except procs.CommandNotFoundError:
        raise _FailedError("opencode is not on PATH") from None
    except procs.ProcError as e:
        raise _FailedError(f"`{COMMAND}` could not start: {e}") from None
    if result.timed_out:
        raise _FailedError(f"`{COMMAND}` took over {TIMEOUT_SECONDS} seconds")
    if result.ok:
        return result.stdout
    if NOT_FOUND in result.stderr:
        return None
    raise _FailedError(f"`{COMMAND}` exited {result.returncode}")


# The export among whatever else was printed, or None when none of it is one. Not the errors: they quote what was
# printed.
def _parse(printed: str) -> _Export | None:
    try:
        return _Export.model_validate_json(printed)
    except ValidationError:
        pass
    decoder = json.JSONDecoder()
    for start in _OBJECT_RE.finditer(printed):
        try:
            _, end = decoder.raw_decode(printed, start.start())
            return _Export.model_validate_json(printed[start.start() : end])
        except (json.JSONDecodeError, ValidationError):
            continue
    return None


# Each model's replies, the most costly first, and the model of each reply whose id is a message's, by its id.
def _models(messages: Iterable[_Message]) -> tuple[tuple[ModelUse, ...], dict[str, str]]:
    found: dict[str, ModelUse] = {}
    replies: dict[str, str] = {}
    for message in messages:
        model = message.model
        if message.type != "assistant" or model is None:
            continue
        variant = f"{VARIANT_MARK}{model.variant}" if model.variant else ""
        name = _name(f"{model.provider}/{model.id}{variant}")
        if name not in found and len(found) >= MAX_MODELS:
            name = OTHER_MODELS
        was = found.get(name, ModelUse(name, 0, 0.0))
        found[name] = ModelUse(name, was.replies + 1, was.cost_usd + float(message.cost))
        if message.id is not None and MESSAGE_ID_RE.fullmatch(message.id) and len(replies) < MAX_REPLIES:
            replies[message.id] = name
    return tuple(sorted(found.values(), key=lambda m: (-m.cost_usd, m.model))), replies


# Shown on a terminal, so printable, with no space in it; `?` when nothing is left.
def _name(model: str) -> str:
    return "".join(c for c in model if c.isprintable() and not c.isspace())[:MAX_MODEL_NAME] or "?"


def segment(
    runner: procs.Runner,
    *,
    cwd: Path,
    private: Mapping[str, str],
    session_id: str,
    project: str,
    stdout: str,
    model: str,
    prompt: str,
    previous: tuple[str, ...] = (),
    earlier: tuple[str, ...] = (),
) -> SessionModels | None:
    """Match a standalone launch to exactly its priced replies in the existing session export.

    A partial event stream, extra turn, compaction, ambiguous model or missing price cannot establish a boundary.

    Returns:
        The single model and stable reply ids for just this launch, or None.
    """
    exported = None
    with contextlib.suppress(_FailedError):
        exported = _parse(_export(runner, cwd, session_id, private=private) or "")
    if not exported or not _same_session(exported.info, session_id, project, cwd):
        return None
    messages = exported.messages
    for boundary in (earlier, previous):
        if not boundary:
            continue
        end = 1 + len(boundary)
        if (
            len(messages) <= end
            or messages[0].type != "user"
            or messages[end].type != "idle"
            or tuple(m.id for m in messages[1:end] if m.type == "assistant") != boundary
        ):
            return None
        messages = messages[end + 1 :]
    if not messages or messages[0].type != "user" or messages[0].text != prompt or messages[-1].type != "idle":
        return None
    replies = messages[1:-1]
    if not replies or any(
        m.type != "assistant" or m.agent != "canopy-worker-private" or "cost" not in m.model_fields_set for m in replies
    ):
        return None
    models, ids = _models(replies)
    if (
        len(models) != 1
        or models[0].model != model
        or len(ids) != len(replies)
        or set(earlier + previous).intersection(ids)
    ):
        return None
    return SessionModels("found", models, replies=ids, compactions=0) if _priced(stdout, session_id, replies) else None


def _same_session(info: _Session | None, session_id: str, project: str, cwd: Path) -> bool:
    if info is None or info.agent != "canopy-worker-private" or info.outcome != "succeeded":
        return False
    return (
        info.id == session_id
        and info.project == project
        and isinstance(info.location, dict)
        and info.location.get("directory") == str(cwd.resolve())
    )


def _priced(stdout: str, session_id: str, replies: Collection[_Message]) -> bool:
    opened = []
    closed = []
    for line in stdout.splitlines():
        event = events.parse_event(line)
        if event is None or event["sessionID"] != session_id:
            return False
        part = event.get("part")
        if not isinstance(part, dict):
            return False
        if event["type"] == events.STEP_START:
            opened.append(part.get("messageID"))
        elif event["type"] == events.STEP_FINISH:
            closed.append((part.get("messageID"), part.get("cost")))
    return opened == [m.id for m in replies] and closed == [(m.id, m.cost) for m in replies]
