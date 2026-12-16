"""canopy's read-only reports as an agent reads them, one JSON object each.

Health, spend, agent memory, the config's settings, and what each agent is offered: `canopy health --json`, `canopy
spend --json`, `canopy memory lessons`, `proposals`, and `list` with `--json`, `canopy config show --json`, and `canopy
agents --json` print them, and an agent reads them through tools of the same names, `canopy_reports_health` and so on,
which `canopy _mcp --reports` serves (DESIGN §27), beside the read-back of the journal as text that `loop.readback`
holds, a tick's decisions, a run, and a chore, and the report of what waits on the operator, which `loop.waiting`
holds. The server is named for what it serves, not for whom: a chore's run is
the one given it today. Both build a request here and call its function, in the style of the overseer's verbs
(`loop.tools`), so a tool and its command take the same bounds and say the same text. None of them writes to the
journal; `agents` writes the definitions snapshot a run would, for the runtime to read.

What a worker wrote, a memory's text, is printed with every character that hides text named, as the listings print it.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Final

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from canopy.core import (
    agent_models,
    bash_allows,
    config,
    conversation,
    db,
    definitions,
    health,
    memory,
    memory_manage,
    settings,
    spend,
)
from canopy.core.memory_text import quoted
from canopy.runtime import definitions as runtime_definitions
from canopy.runtime import offerings, servers

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from canopy.core import records
    from canopy.core.context import Context
    from canopy.runtime.agents import Offerings

#: The MCP server of these reports, as a run's inline config names it. The runtime joins it to each tool's name,
#: `canopy_reports_health`; no tool's own name holds an underscore, as none of canopy's tools do (DESIGN §27).
SERVER: Final = "canopy_reports"
#: How the runtime starts that server: this interpreter's canopy, which `-P` keeps off the working directory's modules
#: (TRUST_MODEL T7).
SERVER_COMMAND: Final = (sys.executable, "-P", "-m", "canopy", "_mcp", "--reports")
#: The tools it serves, by their own names: each command's, with hyphens for spaces.
HEALTH: Final = "health"
SPEND: Final = "spend"
MEMORY_LESSONS: Final = "memory-lessons"
MEMORY_PROPOSALS: Final = "memory-proposals"
MEMORY_LIST: Final = "memory-list"
DECISIONS: Final = "decisions"
SHOW_RUN: Final = "show-run"
SHOW_CHORE: Final = "show-chore"
CONFIG_SHOW: Final = "config-show"
AGENTS: Final = "agents"
WAITING: Final = "waiting"
TOOLS: Final = (
    HEALTH,
    SPEND,
    MEMORY_LESSONS,
    MEMORY_PROPOSALS,
    MEMORY_LIST,
    DECISIONS,
    SHOW_RUN,
    SHOW_CHORE,
    CONFIG_SHOW,
    AGENTS,
    WAITING,
)


class Refused(Exception):  # noqa: N818  (an outcome the caller is told about, not an error)
    """A report cannot say what was asked, such as a tick the journal does not hold. Its text is what both say."""


def _repo(value: str) -> str:
    if not config.REPO_NAME_RE.fullmatch(value):
        raise ValueError(f"invalid repository name {value!r}: must match {config.REPO_NAME_RE.pattern}")
    return value


def ticket_key(value: str) -> str:
    """Check a ticket key a request names.

    Returns:
        The key.

    Raises:
        ValueError: It is not one.
    """
    if not conversation.KEY_RE.fullmatch(value):
        raise ValueError(f"invalid ticket key {value!r}: must match {conversation.KEY_RE.pattern}")
    return value


#: How many local days a report reads, today's so far included.
Days = Annotated[
    StrictInt,
    Field(ge=1, le=spend.MAX_DAYS, description="How many local days to read, today's so far included."),
]


class Request(BaseModel):
    """What every report takes: an unknown field is refused, as the overseer's requests refuse one."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)


class Health(Request):
    """`health`: how the ticks and runs of the last days ended, the newest failures, and what the guards refused."""

    #: The days to read.
    days: Days = spend.DEFAULT_DAYS


class Spend(Request):
    """`spend`: what agent runs cost over the last days, by kind, ticket, tool, and model."""

    #: The days to read.
    days: Days = spend.DEFAULT_DAYS


class MemoryLessons(Request):
    """`memory-lessons`: the lessons the operator promoted, each with its reads, citations, and any wrong report."""

    #: Only the lessons a run in this repository is served.
    repo: Annotated[
        Annotated[StrictStr, AfterValidator(_repo)] | None,
        Field(
            max_length=64,
            description="Only the lessons a run in this repository is served: its own and every one's.",
        ),
    ] = None


class MemoryProposals(Request):
    """`memory-proposals`: the lessons workers proposed that wait on the operator, each with where it came from."""


class MemoryList(Request):
    """`memory-list`: the ticket notes workers recorded, of one ticket or of every one."""

    #: Only this ticket's notes.
    key: Annotated[
        Annotated[StrictStr, AfterValidator(ticket_key)] | None,
        Field(max_length=100, description="Only this ticket's notes, by its key."),
    ] = None
    #: Superseded and invalid notes, and tombstones, too.
    all: Annotated[StrictBool, Field(description="Also list superseded and invalid notes, and tombstones.")] = False


class ConfigShow(Request):
    """`config-show`: each number, switch, and choice in the config, and `trust.trusted_reviewers`.

    Each with its default and the file that set it.
    """


class Agents(Request):
    """`agents`: the MCP servers, skills, and tools each of canopy's agents is offered, after the operator's config."""


def read_health(ctx: Context, request: Health, *, operator: Mapping[str, object] | None = None) -> str:
    """Report how the last `request.days` days' ticks and runs ended, as `canopy health --json` prints it.

    Args:
        ctx: The workspace's context.
        request: What to report.
        operator: Keys only the operator's command adds, such as where a git install stands, which no run's report
            holds.

    Returns:
        The report's JSON, with how long each sort of run took against its timeout.
    """
    now = datetime.now(UTC)
    with db.read_snapshot(ctx.conn):
        found = dataclasses.asdict(health.report(ctx.conn, now, request.days))
        durations = health.durations(ctx.conn, now, request.days, ctx.config)
    return report_json({**found, "durations": [dataclasses.asdict(d) for d in durations], **(operator or {})})


def read_spend(ctx: Context, request: Spend) -> str:
    """Report what the last `request.days` days' agent runs cost, as `canopy spend --json` prints it.

    Returns:
        The breakdown's JSON, with the local month against `spend.monthly_budget_usd`: None when none is set.
    """
    now = datetime.now(UTC)
    month = spend.budget_month(ctx.conn, now, ctx.config.spend, state_dir=ctx.state_dir)
    return report_json(spend_dict(spend.breakdown(ctx.conn, now, request.days, state_dir=ctx.state_dir), month))


def read_lessons(ctx: Context, request: MemoryLessons, *, every: bool = False) -> str:
    """List the lessons in force, of `request.repo` if it names one, as `canopy memory lessons --json` prints them.

    Args:
        ctx: The workspace's context.
        request: What to list.
        every: The lessons replaced and forgotten too, as `--all` lists them. The operator's alone: the report tool
            takes no such field, since a replaced lesson's words are served to no run.

    Returns:
        The tiers' modes and the lessons, as JSON.
    """
    found = memory.lessons(ctx.conn, every=every)
    lessons = [m for m in found if request.repo is None or m.repo in (None, request.repo)]
    seen = memory.reads(ctx.conn, [m.id for m in lessons])
    return report_json({"modes": _modes(ctx), "lessons": [_lesson_json(ctx, m, read_of(seen, m)) for m in lessons]})


def read_proposals(ctx: Context, request: MemoryProposals) -> str:  # noqa: ARG001  (a listing takes no field)
    """List the proposals that wait on the operator, as `canopy memory proposals --json` prints them.

    Returns:
        The tiers' modes and the proposals, as JSON.
    """
    waiting = memory.pending_proposals(ctx.conn)
    seconded = memory.seconds(ctx.conn, [p.id for p in waiting])
    proposals = [_proposal_json(ctx, p, seconded.get(p.id, [])) for p in waiting]
    return report_json({"modes": _modes(ctx), "proposals": proposals})


def read_notes(ctx: Context, request: MemoryList) -> str:
    """List the ticket notes, of `request.key` if it names one, as `canopy memory list --json` prints them.

    Returns:
        The tiers' modes and the notes, as JSON.
    """
    found = memory.notes(ctx.conn, request.key, every=request.all)
    seen = memory.reads(ctx.conn, [n.id for n in found])
    return report_json({"modes": _modes(ctx), "notes": [_note_json(n, read_of(seen, n)) for n in found]})


def read_config(ctx: Context, request: ConfigShow) -> str:  # noqa: ARG001  (a listing takes no field)
    """List the config's settings, as `canopy config show --json` prints them.

    A key that holds text, a command, a path, or a table of those is left out (`core.settings`), but for
    `settings.TEXT_LISTS`: it may name a host or carry a token.

    Returns:
        The config's files by layer, and its settings, as JSON.
    """
    files = config.config_files(ctx.ws.root)
    found = settings.settings(ctx.config, config.origins(ctx.ws.root, runner=ctx.runner), files)
    layers = {str(layer): str(path) for layer, path in zip(settings.Layer, files, strict=True)}
    return report_json({"files": layers, "settings": [dataclasses.asdict(s) for s in found]})


def read_agents(ctx: Context, request: Agents) -> str:  # noqa: ARG001  (a listing takes no field)
    """Say what each of canopy's agents is offered, as `canopy agents --json` prints it.

    Returns:
        What the runtime offers each agent, and the commands `runtime.allow_bash` gives each, as JSON; the runtime's
        error in it when it could not say.

    Raises:
        Refused: canopy's definitions could not be written for the runtime to read.
    """
    return agents_json(*offered(ctx))


def offered(ctx: Context) -> tuple[Offerings, dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """Ask the runtime what each of canopy's agents is offered, started as a run starts it, with canopy's definitions.

    It is started with every server `runtime.mcp_servers` turns off for any role, so none of them starts to answer; it
    is asked about every agent at once, so those turned off for only some roles are each agent's, from config.

    Returns:
        What it offers, the commands `runtime.allow_bash` gives each agent, and the servers `runtime.mcp_servers` turns
        off for an agent beyond those, each by the agent's name.

    Raises:
        Refused: canopy's definitions could not be written for the runtime to read.
    """
    try:
        snapshot = definitions.ensure(ctx.ws.state_dir, ctx.config)
    except definitions.DefinitionsError as e:
        raise Refused(f"agents: {e}") from None
    servers_off = ctx.config.runtime.mcp_servers
    found = offerings.offerings(
        ctx.runner,
        version=ctx.config.runtime.version,
        cwd=ctx.ws.root,
        definitions_dir=snapshot,
        agents=runtime_definitions.agent_names(),
        disabled=servers_off.named(),
    )
    # Started with every server some role keeps out, so none starts to answer; one only some roles keep out is
    # listed by agent, not as off for every agent.
    some = set(servers_off.named()) - set(servers_off.everywhere())
    found = dataclasses.replace(found, disabled_servers=tuple(s for s in found.disabled_servers if s not in some))
    return found, bash_allows.by_agent(ctx.config.runtime.allow_bash), _off_by_agent(servers_off)


def agents_json(found: Offerings, allows: Mapping[str, Sequence[str]], off: Mapping[str, Sequence[str]]) -> str:
    """What `offered` found, as `canopy agents --json` prints it.

    Returns:
        The JSON text.
    """
    return report_json(
        {
            **dataclasses.asdict(found),
            "allow_bash": {a: list(p) for a, p in allows.items()},
            "mcp_servers_off": {a: list(s) for a, s in off.items()},
        },
    )


# The servers each agent's runs keep out beyond those every role's do, by the agent's name; none for an agent with none.
def _off_by_agent(servers_off: config.McpServers) -> dict[str, tuple[str, ...]]:
    everywhere = servers_off.everywhere()
    return {
        agent: own
        for role, names in servers_off.by_role().items()
        if (own := tuple(s for s in names if s not in everywhere))
        for agent in agent_models.AGENTS[role]
    }


def tool_names() -> list[str]:
    """The names an agent, and the definitions' rules, know the reports by.

    Returns:
        Each tool's name as the runtime names it, such as `canopy_reports_health`.
    """
    return [servers.tool_name(SERVER, tool) for tool in TOOLS]


def report_json(report: dict[str, Any]) -> str:
    """A report as `--json` prints it: one JSON object, with each value on a line of its own.

    An agent reads a long report from the file its runtime saves it to, through file tools that cut a line at a few
    thousand characters, so a report on one line is cut short. A line for each value keeps all of it readable for about
    2% more than the compact form, where indenting by two costs a third to a half more.

    Returns:
        The JSON text, its keys sorted.
    """
    return json.dumps(report, sort_keys=True, indent=0)


def spend_dict(found: spend.Breakdown, month: spend.Month | None = None) -> dict[str, Any]:
    """A spend breakdown as JSON-ready values, each set of costs with its total, and the month against its budget.

    Returns:
        A dict `json.dumps` takes as it is; its `month` is None when no budget is set.
    """
    data = dataclasses.asdict(found)
    for day, row in zip(data["per_day"], found.per_day, strict=True):
        day["costs"]["total"] = row.costs.total
    data["totals"]["total"] = found.totals.total
    data["month"] = (
        dataclasses.asdict(month) | {"share": month.share, "percent": month.percent} if month is not None else None
    )
    return data


def read_of(seen: Mapping[int, memory.Reads], entry: records.Memory) -> memory.Reads:
    """What `memory.reads` found of `entry`, or no reads if it found none.

    Returns:
        Its reads.
    """
    return seen.get(entry.id, memory.Reads())


def _modes(ctx: Context) -> dict[str, str]:
    """Each tier's mode, by its key under `[memory]`, as the listings print it.

    Returns:
        `ticket_notes` and `proposals`, each `off`, `record`, or `use`.
    """
    settings = ctx.config.memory
    return {"ticket_notes": settings.ticket_notes, "proposals": settings.proposals}


def _lesson_json(ctx: Context, lesson: records.Memory, read: memory.Reads) -> dict[str, Any]:
    """A lesson as `memory lessons --json` prints it, with what it was made from.

    Its reads and citations are counted as a note's are (`_note_json`).

    Returns:
        The lesson's fields.
    """
    source = memory.origin(ctx.conn, lesson)
    return {
        "id": lesson.id,
        "key": lesson.key,
        "repo": lesson.repo,
        "status": lesson.status,
        "why": lesson.why,
        "made": "edited" if memory.edited(lesson) else "promoted",
        "renamed_from": _renamed_from(ctx, lesson),
        "approved_at": lesson.approved_at,
        "from": None
        if source is None
        else {"scope": source.scope, "id": source.id, "ticket": source.ticket_key, "run_id": source.run_id},
        "review_at": lesson.review_at,
        "pinned_at": lesson.pinned_at,
        "read_count": read.count,
        "last_read_at": read.last_at,
        "use_count": lesson.use_count,
        "last_used_at": lesson.last_used_at,
        "wrong_at": lesson.wrong_at,
        "wrong_run_id": lesson.wrong_run_id,
        "text": _text(lesson),
    }


def _renamed_from(ctx: Context, lesson: records.Memory) -> str | None:
    """The key a lesson had before the edit that made it, when that edit changed it.

    Returns:
        The earlier key, or None for a lesson promoted, or edited under the same key.
    """
    before = memory.get(ctx.conn, lesson.supersedes) if memory.edited(lesson) and lesson.supersedes else None
    return before.key if before is not None and before.key != lesson.key else None


def _text(entry: records.Memory) -> str | None:
    """A memory's text with every character that hides text named, or None once it is forgotten.

    Returns:
        The text, or None.
    """
    return quoted(entry.body, "") if entry.body is not None else None


def _proposal_json(ctx: Context, p: records.Memory, seconds: Iterable[records.ProposalSecond]) -> dict[str, Any]:
    """A proposal as `memory proposals --json` prints it, with its run, whether its ticket is done, and its seconds.

    Returns:
        The proposal's fields.
    """
    run = db.get_run(ctx.conn, p.run_id) if p.run_id is not None else None
    ticket = db.get_ticket(ctx.conn, p.ticket_key) if p.ticket_key is not None else None
    return {
        "id": p.id,
        "key": p.key,
        "repo": p.repo,
        "ticket": p.ticket_key,
        "run_id": p.run_id,
        "run_kind": run.kind.value if run is not None else None,
        "run_status": run.status.value if run is not None else None,
        "private": memory_manage.from_private_run(ctx.conn, p),
        "ticket_done": ticket is not None and ticket.done,
        "created_at": p.created_at,
        "seconds": [{"ticket": s.ticket_key, "run_id": s.run_id} for s in seconds],
        "text": _text(p),
    }


def _note_json(note: records.Memory, read: memory.Reads) -> dict[str, Any]:
    """A ticket note as `memory list --json` prints it: `run_id` null for one the operator wrote.

    `read_count` counts the runs whose prompts carried it; `use_count` only the runs that cited it in `memory_used`.

    Returns:
        The note's fields.
    """
    return {
        "id": note.id,
        "ticket": note.ticket_key,
        "key": note.key,
        "status": note.status,
        "why": note.why,
        "run_id": note.run_id,
        "created_at": note.created_at,
        "read_count": read.count,
        "last_read_at": read.last_at,
        "use_count": note.use_count,
        "last_used_at": note.last_used_at,
        "text": _text(note),
    }
