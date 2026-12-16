"""What an agent run reports, whatever runtime ran it (DESIGN §13): its text, session, cost, and tool calls.

The harness reads these and nothing else of a run's output. The runtime's implementation makes them from what it
printed (`canopy.runtime.stdout`); a template that asks for no events reports text alone. What holds whatever the
runtime is lives here, for the implementation to build on: a session id canopy prints, the sum of the model calls, and
the bounded rollup of the tool calls, and which models served a session, as the runtime's record of it says, and
which models it lists to run an agent on, and what each session the runtime keeps cost, canopy's or not.
"""

from __future__ import annotations

import itertools
import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import Field, StrictInt

from canopy.infra import text

#: Far above anything one model call reports, and low enough that no run's sums overflow a float or SQLite's integers.
MAX_TOKENS: Final = 10**12
MAX_COST_USD: Final = 10**6

#: A count of tokens a runtime reported, within `MAX_TOKENS`.
Count = Annotated[StrictInt, Field(ge=0, le=MAX_TOKENS)]

#: Printed by `canopy status` and pasted into a shell, so nothing a terminal or a shell would read as anything else.
SESSION_ID_RE: Final = re.compile(r"[A-Za-z0-9_-]{1,100}")

#: How many distinct tools one run's rollup keeps, and how long a tool's name may be: far more than a runtime offers,
#: and few enough that output no runtime printed cannot fill the journal. The calls of any tool past the first
#: `MAX_TOOLS` count under `OTHER_TOOLS`, which no runtime names a tool.
MAX_TOOLS: Final = 200
MAX_TOOL_NAME: Final = 200
OTHER_TOOLS: Final = "(other tools)"
#: How many of one run's tool calls are kept in the order they ended: far more than a run makes, and few enough that
#: output no runtime printed cannot fill the journal. A call past them still counts in its tool's rollup.
MAX_ORDERED_CALLS: Final = 10_000
#: What a call that loaded a skill is counted under, before the skill's name: `skill:tracker-jira`.
SKILL_PREFIX: Final = "skill:"
#: How many models one session's record keeps, and how long a model's name may be: far more than a run uses, and few
#: enough that a record no runtime wrote cannot fill the journal. The replies of any model past the first
#: `MAX_MODELS` count under `OTHER_MODELS`, which no runtime names a model.
MAX_MODELS: Final = 20
MAX_MODEL_NAME: Final = 200
#: How long a runtime's version, as a session's record names it, may be: `1.19.3` and its like are far shorter.
MAX_RUNTIME_VERSION: Final = 40
OTHER_MODELS: Final = "(other models)"
#: How much of the runtime's stderr a list of models it failed to print keeps: enough to say why, such as a provider's
#: error and the lines before it, and little enough for an attention item and a log line.
STDERR_LINES: Final = 20
STDERR_CHARS: Final = 2000
#: A message the runtime names in a session's record and on each event of a model call: the reply the call wrote, the
#: key that joins a call in the run's log to the model the record names for it. As a session id is shaped.
MESSAGE_ID_RE: Final = SESSION_ID_RE
#: How many replies' models one session's record keeps, each by its message: far more calls than a transcript shows.
MAX_REPLIES: Final = 10_000

#: How reading a session's models ended: they were read; the runtime keeps no session of that id, which reading again
#: would not change; or the runtime could not be asked, or said what canopy cannot read.
type ModelsRead = Literal["found", "missing", "failed"]


@dataclass(frozen=True)
class ToolUse:
    """What one tool's calls in a run put into its context.

    How many ended, how many of those in an error, and the characters of what they returned, output or error. The
    characters, not tokens: the runtime does not say which of a call's tokens a tool's result was. About four
    characters make a token, so `result_chars / 4` is an estimate, and only that.
    """

    tool: str
    calls: int
    errors: int
    result_chars: int


@dataclass(frozen=True)
class CallEnded:
    """One tool call of a run as it ended, in its place among the run's calls: its tool, and whether it failed.

    `tool` is named as its `ToolUse` is, so a call joins its tool's rollup.
    """

    tool: str
    failed: bool
    #: The permission the run's rules refused it under, as the runtime's error names it; None for a call they did not
    #: refuse, or a runtime whose error does not name it. A refused call failed.
    refused: str | None = None


@dataclass(frozen=True)
class Usage:
    """What a run cost: dollars as the runtime priced them, tokens by kind, and the most one model call was sent.

    `first_call` is what its first model call was sent, from the cache or not, `first_cache_write` what that call wrote
    to the cache, and `first_cache_read` what it read from it. Each of these and the peak context is None for a run
    recorded before canopy kept it; the first call's are None too for a run that made no model call.
    """

    cost_usd: float
    input: int
    output: int
    reasoning: int
    cache_read: int
    cache_write: int
    peak_context: int | None = None
    first_call: int | None = None
    first_cache_write: int | None = None
    first_cache_read: int | None = None

    @property
    def new_tokens(self) -> int:
        """The tokens the model took in or wrote for the first time: every kind but cache reads.

        A cache read is context a call had already been sent, read again by each call after it, so summed over a run's
        calls it grows with their number and outweighs the rest; the peak context says how large that context got.
        """
        return self.input + self.cache_write + self.output + self.reasoning

    def describe(self) -> str:
        """What it cost for a person, as `$0.25, 12.3k tokens, 45.6k peak context`.

        Returns:
            The cost to the cent, the tokens (`new_tokens`), and the peak context when it is known, counts abbreviated
            with `k` or `M` from a thousand up.
        """
        peak = f", {count_text(self.peak_context)} peak context" if self.peak_context is not None else ""
        return f"${self.cost_usd:.2f}, {count_text(self.new_tokens)} tokens{peak}"

    def spent(self) -> dict[str, object]:
        """What it cost as a log line's fields.

        Returns:
            The cost in dollars, the tokens (`new_tokens`), and the peak context.
        """
        return {"cost_usd": self.cost_usd, "new_tokens": self.new_tokens, "peak_context": self.peak_context}


@dataclass(frozen=True)
class AgentOutput:
    """`text` is what a result contract is read from, and `last` the agent's final message, the end of `text`.

    `session_id` and `usage` are None when nothing reported them; `tools` is empty when no tool call was printed.
    """

    text: str
    last: str
    session_id: str | None = None
    usage: Usage | None = None
    tools: tuple[ToolUse, ...] = ()
    #: Each distinct error the runtime reported in the session, on one line, in the order it reported them.
    errors: tuple[str, ...] = ()
    #: Each tool call in the order it ended, within `MAX_ORDERED_CALLS`; empty when no tool call was printed.
    calls: tuple[CallEnded, ...] = ()


@dataclass(frozen=True)
class Call:
    """One model call, as the runtime reported it: what it cost, and its tokens by kind."""

    cost_usd: float
    input: int
    output: int
    reasoning: int
    cache_read: int
    cache_write: int

    @property
    def sent(self) -> int:
        """What the call was sent: its input, from the cache or not."""
        return self.input + self.cache_read + self.cache_write


@dataclass(frozen=True)
class ModelUse:
    """What one model did in a session: its replies, and what they cost."""

    #: The model, as `provider/model`, printable, with no space, and at most `MAX_MODEL_NAME` characters.
    model: str
    #: How many of the session's replies it wrote.
    replies: int
    #: What those cost, in US dollars, as the runtime priced them.
    cost_usd: float


@dataclass(frozen=True)
class SessionModels:
    """Which models served a session, the most costly first, and how reading it ended."""

    outcome: ModelsRead
    #: Empty unless `found`, and for a session that made no model call.
    models: Sequence[ModelUse] = ()
    #: Why it `failed`, in canopy's words, never what the runtime printed.
    error: str | None = None
    #: The model that wrote each reply, as `models` names it, by the reply's message (`MESSAGE_ID_RE`), in order, at
    #: most `MAX_REPLIES`; empty unless more than one model wrote the session's replies, since one names them all.
    replies: Mapping[str, str] = field(default_factory=dict)
    #: The runtime's version the session's record names, as `runtime_version` keeps it; None where it names none.
    runtime_version: str | None = None
    #: How many times the runtime compacted the session, its summary taking the place of what it had said; None unless
    #: `found`, and where the runtime's record does not say.
    compactions: int | None = None


def runtime_version(named: str | None) -> str | None:
    """The runtime's version a session's record names, as canopy keeps it: printable, with no space, and short.

    Returns:
        It, or None for none, or one with nothing canopy keeps.
    """
    if named is None:
        return None
    kept = "".join(c for c in named if c.isprintable() and not c.isspace())[:MAX_RUNTIME_VERSION]
    return kept or None


#: Where a read of the runtime's sessions stopped, to start the next after: the last session's update, in
#: milliseconds since the epoch, and its id. Sessions are read in that order, so one updated since is read again.
type SessionCursor = tuple[int, str]
#: How reading the runtime's sessions ended: read; the runtime has kept none yet, which reading again may change; or
#: its record could not be read.
type SessionsRead = Literal["found", "missing", "failed"]
#: How many sessions one read returns at most: a page, so a long history is read a page at a time.
MAX_SESSIONS: Final = 500
#: How long a session's directory may be, as the record keeps it; a longer one is cut.
MAX_DIRECTORY: Final = 4096
#: How long a session's title may be, as the journal keeps it (`session_title`); a longer one is cut. The runtime makes
#: a title of a session's first words, and canopy names its runs' in a line, so a longer one is one written to fill.
MAX_TITLE: Final = 200


@dataclass(frozen=True)
class SessionSpend:
    """What one session the runtime keeps cost, whoever ran it: canopy, the operator, or a session it ran for."""

    session_id: str
    #: The session it ran for, as a subagent; None for a session of its own.
    parent_id: str | None
    #: Where it ran, printable, at most `MAX_DIRECTORY` characters.
    directory: str
    #: When it was made and last updated, in milliseconds since the epoch.
    created_ms: int
    updated_ms: int
    #: What its replies cost, in US dollars, as the runtime priced them, and their tokens by kind.
    cost_usd: float
    input: int
    output: int
    reasoning: int
    cache_read: int
    cache_write: int
    #: Each model's replies and their cost, the most costly first, at most `MAX_MODELS`.
    models: Sequence[ModelUse] = ()
    #: Its title, as `session_title` keeps it, when the read was asked for titles; None when not, or it has none.
    title: str | None = None
    #: When the runtime archived it, so its own list leaves it out, in milliseconds since the epoch; None when it did
    #: not, or the read was not asked for titles.
    archived_ms: int | None = None
    #: The model the session was set to run on, as `provider/model[@variant]`, where the runtime records one: what was
    #: asked for, which a router among the models, such as `github-copilot/auto`, is never named as by a reply. None
    #: when the runtime records none, as for a session whose agent's definition chose its model.
    asked: str | None = None


@dataclass(frozen=True)
class SessionPage:
    """The runtime's sessions updated after a cursor, in the order of their update, and how reading them ended."""

    outcome: SessionsRead
    #: At most `MAX_SESSIONS`, and the limit the read was given; empty unless `found`.
    sessions: Sequence[SessionSpend] = ()
    #: Where the next read starts: after the last session read, any skipped among them; None when none was read.
    cursor: SessionCursor | None = None
    #: How many sessions the read passed over as ones canopy cannot read.
    skipped: int = 0
    #: Why it `failed`, in canopy's words, never what the runtime wrote.
    error: str | None = None


#: The parts of the text the runtime keeps of a session (ROADMAP M72): its title; what it was sent, a prompt, or a
#: message the runtime or a skill put in; what its agent wrote, and its reasoning; what its tool calls and shell
#: commands were given, and what they returned; and the summaries that took the place of what it said before.
type TextPart = Literal["title", "sent", "wrote", "reasoning", "given", "returned", "summary"]
#: Every part, in the order `canopy sessions --sizes` lists them.
TEXT_PARTS: Final[tuple[TextPart, ...]] = ("title", "sent", "wrote", "reasoning", "given", "returned", "summary")
#: How measuring the runtime's record ended: read; the runtime has kept no session yet; its record could not be read;
#: or the runtime canopy runs keeps its sessions where this measurement does not read.
type RecordRead = Literal["found", "missing", "failed", "unsupported"]


@dataclass(frozen=True)
class KeptSession:
    """A session the runtime keeps, as `canopy sessions --sizes` counts it: whose it is, and where it ran."""

    session_id: str
    #: The session it ran for, as a subagent; None for a session of its own.
    parent_id: str | None
    #: Where it ran, printable, at most `MAX_DIRECTORY` characters.
    directory: str
    #: Whether the runtime archived it, so its own list leaves it out.
    archived: bool


@dataclass(frozen=True)
class SessionRecord:
    """Every session the runtime keeps, read whole, and what its record is: how large, and what it could not read."""

    outcome: RecordRead
    #: Every session canopy could read, in its databases' order; empty unless `found`.
    sessions: Sequence[KeptSession] = ()
    #: How many databases the record is, the operator's and each sandbox role's that could be read, and their size.
    databases: int = 0
    size_bytes: int = 0
    #: How many sessions only the runtime's earlier version's tables hold, which no reader of the text reads.
    earlier_only: int = 0
    #: How many sessions canopy passed over as ones it cannot read.
    skipped: int = 0
    #: How many sandbox roles' databases canopy could not read, and passed over whole.
    passed_over: int = 0
    #: Why it `failed` or is `unsupported`, in canopy's words, never what the runtime wrote.
    error: str | None = None


@dataclass(frozen=True)
class TextRow:
    """One part of one session's text, as the runtime's record keeps it: a title, or one message's part."""

    session_id: str
    part: TextPart
    text: str


@dataclass(frozen=True)
class SessionHead:
    """A session as an index of the runtime's text reads it before its messages (ROADMAP M72, stage 2)."""

    session_id: str
    #: The session it ran for, as a subagent; None for a session of its own.
    parent_id: str | None
    #: Where it ran, printable, at most `MAX_DIRECTORY` characters.
    directory: str
    #: Its title, as `session_title` keeps it; None when it has none.
    title: str | None
    #: When the runtime last updated it, in milliseconds since the epoch.
    updated_ms: int
    #: Which of the runtime's records keeps it, the operator's or a sandbox role's, as the implementation names it: the
    #: name its messages and a snippet are read back by.
    record: str


@dataclass(frozen=True)
class HeadPage:
    """The sessions updated after, or before, a cursor, in the order read, and how reading them ended."""

    outcome: SessionsRead
    #: Each row read, where it sorts and the session, or None for a row canopy cannot read, which the cursor passes;
    #: empty unless `found`.
    rows: Sequence[tuple[SessionCursor, SessionHead | None]] = ()
    #: How many sandbox roles' records canopy could not read, and passed over whole.
    passed_over: int = 0
    #: Why it `failed`, in canopy's words, never what the runtime wrote.
    error: str | None = None


@dataclass(frozen=True)
class MessageText:
    """One part of one of a session's messages, as an index reads it: its message, which part, and its text."""

    message_id: str
    part: TextPart
    #: The text, cut to the bound the read was given.
    text: str
    #: Whether the part held more than `text`.
    cut: bool = False


#: How reading a session's text ended: read; its record no longer keeps it; or its record could not be read.
type TextRead = Literal["found", "missing", "failed"]


@dataclass(frozen=True)
class SessionTexts:
    """The text of one session's messages, in their order, within the bounds the read was given."""

    outcome: TextRead
    #: Each part of each message, a message's parts together; empty unless `found`.
    parts: Sequence[MessageText] = ()
    #: Whether the session held more than was read: more messages, or more text, than the bounds, or more than its
    #: read's time allowed.
    cut: bool = False


@dataclass(frozen=True)
class KeptIds:
    """Every session the runtime's records keep, by record, for an index to drop the sessions they no longer keep."""

    outcome: SessionsRead
    #: Each record read, by its name, and the sessions it keeps.
    records: Mapping[str, AbstractSet[str]] = field(default_factory=dict)
    #: The records that could not be read, by name: what an index holds of them is kept.
    unread: AbstractSet[str] = frozenset()


@dataclass(frozen=True)
class ModelList:
    """The models the runtime lists to run an agent on, the list it looks a run's model up in, or why it listed none."""

    #: Each model, as `provider/model`; empty when the list could not be read, and when the runtime lists none.
    models: AbstractSet[str] = frozenset()
    #: The variants each model lists, by model, in the runtime's order, when they were asked for; a model with none
    #: maps to an empty sequence.
    variants: Mapping[str, Sequence[str]] = field(default_factory=dict)
    #: Why the list could not be read, in canopy's words, never what the runtime printed; None when it was read.
    error: str | None = None
    #: The window of each model the runtime lists one for, by model, whether or not variants were asked for; empty
    #: where the runtime's list says none.
    limits: Mapping[str, ModelLimits] = field(default_factory=dict)
    #: Whether asking again may read it: the runtime's command ran, then exited non-zero or timed out, as it does for a
    #: cause that passes (a slow provider, a network blip). False when the list was read, or the command could not
    #: start, or printed what canopy cannot read, which asking again would not change.
    transient: bool = False
    #: The end of what the runtime printed on stderr when it failed `transient`, as `failed` keeps it; empty otherwise.
    #: The runtime's own words, untrusted: it may name the operator's paths and config.
    stderr: str = ""

    @classmethod
    def failed(cls, error: str, stderr: str) -> ModelList:
        """A list whose command ran and exited non-zero or timed out, `error` saying which, which asking again may read.

        Returns:
            None of the models, `transient`, with `error` and the end of `stderr`: its last `STDERR_LINES` lines, at
            most `STDERR_CHARS` characters, control characters dropped.
        """
        return cls(error=error, transient=True, stderr=text.tail(stderr, lines=STDERR_LINES, chars=STDERR_CHARS))


@dataclass(frozen=True)
class ModelLimits:
    """A model's window as the runtime lists it, in tokens: what a call may send it, and its whole context."""

    #: The input a call may send; None where the runtime lists only the whole context.
    input: int | None
    #: The context, input and output together; None where the runtime lists none.
    context: int | None


@dataclass(frozen=True)
class Printed:
    """What one line a running agent printed was, of what a running run's row records (`canopy.runtime.watch`)."""

    #: The line ended a model call, so what the run has spent may have changed.
    ended_call: bool
    #: The tool call the line ended: its tool, and what it did, on one line each.
    did: tuple[str, str] | None
    #: The same call as the agent made it, its tool's name and input as printed, for the harness to read a call of a
    #: tool of canopy's own from (DESIGN §41); None where `did` is.
    call: Called | None = None
    #: When the runtime printed the line, in milliseconds since the epoch; None when it did not say.
    at_ms: int | None = None
    #: The line started a model call.
    started_call: bool = False
    #: The model call the line ended, what it took in and cost; None for any other line, or one canopy cannot read.
    step: Call | None = None
    #: The tool call the line ended, as its span records it; None for any other line.
    tool: ToolEnded | None = None
    #: What the tool call the line ended returned; None where `call` is.
    returned: Returned | None = None


@dataclass(frozen=True)
class ToolEnded:
    """A tool call a running agent's line ended: which tool, whether it failed, and when it ran, for its span."""

    #: The tool's name, as `Tools` rolls it up: `skill:<name>` for a skill's.
    tool: str
    failed: bool
    #: When it started and ended, in milliseconds since the epoch, as the runtime printed them; None when it did not.
    start_ms: int | None
    end_ms: int | None


@dataclass(frozen=True)
class Called:
    """A tool call a running agent's line ended, as the agent made it."""

    #: The tool's name, as the runtime names it: `<server>_<tool>` for an MCP server's.
    tool: str
    #: Whether it completed; else it ended in an error, a server's refusal among them.
    completed: bool
    #: What the agent called it with, unvalidated: the reader holds it to the tool's own input.
    input: Mapping[str, object]
    #: When the runtime started it, as it printed it; None when it did not (DESIGN §44).
    started_at: datetime | None = None


@dataclass(frozen=True)
class Returned:
    """What a tool call a running agent's line ended returned into its context, as the runtime printed it."""

    #: The characters of its output, or of its error for one that failed.
    chars: int
    #: Whether the runtime said it cut the result, so the agent saw less than the whole; None when the call did not say
    #: (ROADMAP M71).
    cut: bool | None = None
    #: The permission the run's rules refused the call under, as the runtime's error names it; None for a call they
    #: did not refuse, or a runtime whose error does not name it.
    refused: str | None = None


#: What a tool call did to the repository's files, as the outline's measurement counts it (ROADMAP M70): read a file,
#: edited some, searched for them by name or text, or anything else.
type Act = Literal["read", "edit", "search", "other"]

#: The programs a shell command searches files with, by name or by text, when one starts a stage of its pipeline.
_SEARCH_PROGRAMS: Final = frozenset({"ack", "ag", "fd", "find", "grep", "egrep", "fgrep", "rg"})
#: The commands of two words that do the same, git's searches.
_TWO_WORD_SEARCHES: Final = frozenset({"git grep", "git ls-files", "git ls-tree"})
#: The shell's tokens that start a new stage of a pipeline or a list of commands, as `shlex` splits them out.
_SEPARATORS: Final = frozenset({"|", "||", "&&", ";", "&", ";;", "|&"})
#: A variable set for the command a stage runs, before its program: `LC_ALL=C grep`.
_ASSIGNMENT_RE: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=\S*")


@dataclass(frozen=True)
class Touch:
    """What one tool call did to files: its act, and the files a read or an edit named, as the agent named them."""

    act: Act
    #: Absolute or relative, as the agent gave them; none for a search or anything else.
    paths: Sequence[str] = ()


def shell_searches(command: str) -> bool:
    """Whether a shell `command` searches files: a stage of it starts with a search program or `git grep` and its like.

    A stage is read by its first word, past any `VAR=value` before it, so `cd src && rg x` counts by its `rg`, and
    `xargs grep x` does not count by itself. Words are split as the shell splits them, so a separator inside quotes
    starts no stage; a line whose quotes do not close counts as no search. Only a measurement reads this, never a guard.

    Returns:
        True when any stage of the command starts a search.
    """
    return any(_line_searches(line) for line in command.splitlines())


def shell_stages(command: str) -> list[list[str]]:
    """The stages of a shell `command`, each the words it runs, past any `VAR=value` before its program.

    Words are split as the shell splits them, line by line, so a separator inside quotes starts no stage; a line whose
    quotes do not close has none, and nor does a stage of assignments alone. The program is the first word, as given,
    path and all. Only a measurement reads this, never a guard.

    Returns:
        Each stage's words, in order.
    """
    return [stage for line in command.splitlines() for stage in _line_stages(line)]


def _line_searches(line: str) -> bool:
    """Whether a stage of one line of a shell command starts a search, as `shell_searches` reads it.

    Returns:
        True when one does; False also when the line's quotes do not close.
    """
    for words in _line_stages(line):
        program = words[0].rsplit("/", 1)[-1]
        if program in _SEARCH_PROGRAMS or " ".join([program, *words[1:2]]) in _TWO_WORD_SEARCHES:
            return True
    return False


def _line_stages(line: str) -> list[list[str]]:
    """The stages of one line of a shell command, as `shell_stages` reads them.

    Returns:
        Each stage's words past its assignments, none empty; none at all when the line's quotes do not close.
    """
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return []
    found: list[list[str]] = []
    stage: list[str] = []
    for token in [*tokens, ";"]:
        if token not in _SEPARATORS:
            stage.append(token)
            continue
        words = list(itertools.dropwhile(_ASSIGNMENT_RE.fullmatch, stage))
        stage = []
        if words:
            found.append(words)
    return found


def session_id(value: object) -> str | None:
    """Return `value` if it is a session id canopy prints (`SESSION_ID_RE`), else None."""
    return value if isinstance(value, str) and SESSION_ID_RE.fullmatch(value) else None


def session_title(value: object) -> str | None:
    """Return a session's title as canopy keeps it: one line, nothing hidden, at most `MAX_TITLE` characters.

    A title is whatever the runtime made of a session's first words, or what a run named it, so it is data (TRUST_MODEL
    T1): every run of whitespace, a line break's among them, is one space, and every character that is not printable, a
    control, a zero-width or bidi mark, or a tag, is dropped, so what is shown is what is kept.

    Returns:
        The title; None when `value` is not text, or nothing is left of it.
    """
    if not isinstance(value, str):
        return None
    flat = "".join(c for c in " ".join(value.split()) if c.isprintable()).strip()
    return flat[:MAX_TITLE].rstrip() or None


def model_name(value: str) -> str:
    """Return a model's name as canopy keeps one: printable, with no space, cut to `MAX_MODEL_NAME`.

    Returns:
        The name, or `?` when nothing is left of it.
    """
    return "".join(c for c in value if c.isprintable() and not c.isspace())[:MAX_MODEL_NAME] or "?"


def model_uses(replies: Iterable[tuple[str, int, float]]) -> tuple[ModelUse, ...]:
    """Each model's replies and their cost, from rows of a model's name, its replies, and their cost.

    A name is kept printable, with no space, cut to `MAX_MODEL_NAME`, or `?` when nothing is left; past `MAX_MODELS`
    models, a new one counts under `OTHER_MODELS`.

    Returns:
        The models, the most costly first.
    """
    found: dict[str, ModelUse] = {}
    for model, count, cost in replies:
        name = model_name(model)
        if name not in found and len(found) >= MAX_MODELS:
            name = OTHER_MODELS
        was = found.get(name, ModelUse(name, 0, 0.0))
        found[name] = ModelUse(name, was.replies + count, was.cost_usd + cost)
    return tuple(sorted(found.values(), key=lambda m: (-m.cost_usd, m.model)))


def total(calls: Sequence[Call]) -> Usage:
    """What a run's model calls cost together.

    Returns:
        Their summed cost and tokens, the most one call was sent as the peak context, and what the first call was sent,
        wrote to the cache, and read from it; those three None when there was no call.
    """
    first = calls[0] if calls else None
    return Usage(
        cost_usd=sum(c.cost_usd for c in calls),
        input=sum(c.input for c in calls),
        output=sum(c.output for c in calls),
        reasoning=sum(c.reasoning for c in calls),
        cache_read=sum(c.cache_read for c in calls),
        cache_write=sum(c.cache_write for c in calls),
        peak_context=max((c.sent for c in calls), default=0),
        first_call=first.sent if first is not None else None,
        first_cache_write=first.cache_write if first is not None else None,
        first_cache_read=first.cache_read if first is not None else None,
    )


def kept_name(tool: str) -> str:
    """A tool's name as canopy keeps it: without control characters, on one line, and at most `MAX_TOOL_NAME` long.

    Returns:
        The name, or `?` when nothing is left of it.
    """
    return " ".join("".join(c for c in tool if c.isprintable()).split())[:MAX_TOOL_NAME] or "?"


def together(usages: Sequence[Usage]) -> Usage | None:
    """What several runs cost together, as one tick's runs of the overseer do (DESIGN §40).

    Returns:
        Their summed cost and tokens, the largest peak context any reported, and what the first run's first call was
        sent, wrote to the cache, and read from it; None when there were none.
    """
    if not usages:
        return None
    first = usages[0]
    peaks = [u.peak_context for u in usages if u.peak_context is not None]
    return Usage(
        cost_usd=sum(u.cost_usd for u in usages),
        input=sum(u.input for u in usages),
        output=sum(u.output for u in usages),
        reasoning=sum(u.reasoning for u in usages),
        cache_read=sum(u.cache_read for u in usages),
        cache_write=sum(u.cache_write for u in usages),
        peak_context=max(peaks) if peaks else None,
        first_call=first.first_call,
        first_cache_write=first.first_cache_write,
        first_cache_read=first.first_cache_read,
    )


def tools_together(runs: Iterable[Sequence[ToolUse]]) -> tuple[ToolUse, ...]:
    """Several runs' tool calls, each rolled up by tool, rolled up by tool together.

    Returns:
        A use per tool, in the order each tool was first called.
    """
    found: dict[str, ToolUse] = {}
    for run in runs:
        for t in run:
            was = found.get(t.tool, ToolUse(t.tool, 0, 0, 0))
            found[t.tool] = ToolUse(
                t.tool,
                was.calls + t.calls,
                was.errors + t.errors,
                was.result_chars + t.result_chars,
            )
    return tuple(found.values())


class Tools:
    """A run's tool calls rolled up by tool as they end, within `MAX_TOOLS` tools whose names are `MAX_TOOL_NAME`.

    And each call in the order it ended, within `MAX_ORDERED_CALLS`.
    """

    def __init__(self) -> None:
        """Start with no tool called."""
        self._tools: dict[str, ToolUse] = {}
        self._calls: list[CallEnded] = []

    def add(self, tool: str, *, error: bool, said: str | None, refused: str | None = None) -> None:
        """Count one call of `tool` that ended, in an error if `error`, having returned `said`, its output or error.

        The tool's name is kept as the runtime gave it but for control characters, on one line and cut to
        `MAX_TOOL_NAME`, or `?` when nothing is left; past `MAX_TOOLS` tools, a new one counts under `OTHER_TOOLS`.
        `refused` is the permission the run's rules refused it under, kept as a tool's name is; it counts only for a
        call that ended in an error.
        """
        name = kept_name(tool)
        if name not in self._tools and len(self._tools) >= MAX_TOOLS:
            name = OTHER_TOOLS
        was = self._tools.get(name, ToolUse(name, 0, 0, 0))
        self._tools[name] = ToolUse(
            tool=name,
            calls=was.calls + 1,
            errors=was.errors + int(error),
            result_chars=was.result_chars + len(said or ""),
        )
        if len(self._calls) < MAX_ORDERED_CALLS:
            permission = kept_name(refused) if error and refused is not None else None
            self._calls.append(CallEnded(name, failed=error, refused=permission))

    @property
    def rolled_up(self) -> tuple[ToolUse, ...]:
        """The calls so far by tool, in the order each tool was first called."""
        return tuple(self._tools.values())

    @property
    def ordered(self) -> tuple[CallEnded, ...]:
        """Return the calls so far, each in the order it ended, within `MAX_ORDERED_CALLS`."""
        return tuple(self._calls)


def count_text(n: int) -> str:
    """A count for a person, abbreviated from a thousand up: `950`, `12.3k`, `4.5M`.

    Returns:
        The count, with one decimal and `k` or `M` from a thousand up.
    """
    for size, suffix in ((1_000_000, "M"), (1_000, "k")):
        if n >= size:
            return f"{n / size:.1f}{suffix}"
    return str(n)
