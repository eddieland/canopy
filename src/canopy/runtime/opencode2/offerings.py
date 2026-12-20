"""What OpenCode 2 offers canopy's agents (DESIGN §13), asked of a private server of its own.

OpenCode merges the operator's config into canopy's definitions, so what an agent is offered is not what canopy's
definitions say alone. canopy asks a server it starts for the questions (`canopy.runtime.opencode2.serve`):
`agent.list` until the agents have loaded, then `skill.list`, and `config.get` for the MCP servers, of which only their
names, `type`, `disabled`, and `codemode` are read, since the rest may hold a secret.

From those this applies OpenCode's own rules, read from its source at 2.1.2: an agent's rules are `{action, resource,
effect}`, the last whose action and resource both match decides, and only a deny with the resource `*` keeps a tool from
the agent; a skill is offered unless the skill tool is kept so, or the last `skill` rule matching its id denies it.
OpenCode 2 lists no agent's tools, so its built-in tools are judged by the permissions they ask under (`_BUILTIN`).

An MCP server's tools are not listed without connecting to it, so a server is judged by a name none of its tools has,
`<server>_` and a NUL: a rule that matches that name matches every tool of the server. A later rule that could match
only some of them makes its reach `some`. A server in code mode, as every server is unless its config says otherwise,
is reached only through the `execute` tool, so an agent whose rules take `execute` away reaches none of it.

What one run is offered is asked with the words its own command starts OpenCode with, `opencode run` and what follows it
swapped for `serve`: the server loads the plugins of the config where it starts, so it runs inside whatever wraps the
agent, a sandbox among them, and with the config directory the command points OpenCode at.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

from canopy.runtime.agents import AgentOffer, Offerings, Reach, ServerOffer, SkillFile, Skills
from canopy.runtime.opencode2 import servers
from canopy.runtime.opencode2.invocation import CONFIG_DIR_ENV
from canopy.runtime.opencode2.serve import OPENCODE, Client, FailedError, Serve, read

if TYPE_CHECKING:
    from collections.abc import Collection
    from collections.abc import Set as AbstractSet

    from canopy.infra import procs

#: How long the server's plugins may take to load, and how long to wait between asking whether they have.
LOADED_SECONDS: Final = 30
POLL_SECONDS: Final = 0.25
#: OpenCode's tool that loads a skill, the permission its rules name, and the tool that runs code calling other tools.
SKILL: Final = "skill"
EXECUTE: Final = "execute"
#: The file a skill of its own directory is read from.
SKILL_FILE: Final = "SKILL.md"
#: Each built-in tool OpenCode 2.1.2 sends a primary agent, and the permission it asks under: the file tools that
#: write share `edit`. `patch` stands in for `edit` on some models only, and `todowrite` is an experiment off by
#: default.
_BUILTIN: Final = {
    "shell": "shell",
    "read": "read",
    "edit": "edit",
    "write": "edit",
    "glob": "glob",
    "grep": "grep",
    "webfetch": "webfetch",
    "websearch": "websearch",
    SKILL: SKILL,
    "question": "question",
    "subagent": "subagent",
    EXECUTE: EXECUTE,
}
#: An agent's name, as one path component could hold it.
_AGENT_RE: Final = re.compile(r"[a-z][a-z0-9-]*")
#: What OpenCode makes of a server's name in its tools' names: anything but a letter, a digit, `_`, or `-` is `_`.
_UNSAFE_RE: Final = re.compile(r"[^a-zA-Z0-9_-]")
#: The regex characters OpenCode escapes in a pattern before it reads `*` and `?` as wildcards.
_SPECIAL_RE: Final = re.compile(r"[.+^${}()|\[\]\\]")


class _Rule(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    action: StrictStr
    resource: StrictStr
    effect: Literal["allow", "deny", "ask"]


class _Agent(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    id: StrictStr
    permissions: tuple[_Rule, ...]


class _Agents(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    data: tuple[_Agent, ...]


class _Skill(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    # What its rules match; its `name` is what its file calls it, which the id is made from.
    id: StrictStr
    description: StrictStr | None = None
    path: StrictStr = ""
    content: StrictStr = ""


class _Skills(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    data: tuple[_Skill, ...]


class _McpServer(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    #: None for an entry that is no definition, which OpenCode ignores (`_merged`).
    type: StrictStr | None = None
    disabled: StrictBool = False
    codemode: StrictBool = True


class _Mcp(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    servers: Mapping[str, _McpServer] = {}


class _Info(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    mcp: _Mcp | None = None


class _Entry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    # A directory entry holds no config of its own; a document's, as OpenCode normalized it.
    info: _Info | None = None


@dataclass(frozen=True)
class _Loaded:
    """What the server has loaded: canopy's agents' rules, the skills, and the MCP servers, in config's order."""

    agents: Mapping[str, Sequence[_Rule]]
    #: Each skill as the server read it, sorted by id.
    skill_files: Sequence[SkillFile]
    servers: Mapping[str, _McpServer]

    @property
    def skills(self) -> tuple[str, ...]:
        """The skills' ids, sorted."""
        return tuple(f.name for f in self.skill_files)


def offerings(
    runner: procs.Runner,
    *,
    cwd: Path,
    definitions_dir: Path,
    agents: Sequence[str],
    env: Mapping[str, str] | None = None,
) -> Offerings:
    """Ask OpenCode what it offers each of `agents`, started in `cwd` with canopy's definitions in `definitions_dir`.

    It is started with `env` too, when given, as a run is given its servers (`canopy.runtime.servers`).

    Returns:
        The servers and skills OpenCode has, and what each agent is offered of them; with `error` set, and nothing
        else, when they could not be listed, and an agent's `error` set when OpenCode has no such agent.
    """
    try:
        loaded = _load(runner, OPENCODE, cwd, {**(env or {}), CONFIG_DIR_ENV: str(definitions_dir)}, agents)
    except FailedError as e:
        return Offerings(error=str(e))
    return Offerings(
        servers=tuple(loaded.servers),
        disabled_servers=tuple(name for name, server in loaded.servers.items() if server.disabled),
        code_mode=tuple(name for name, server in loaded.servers.items() if server.codemode and not server.disabled),
        skills=loaded.skills,
        agents=tuple(_offer(loaded, agent) for agent in agents),
    )


def skills(
    runner: procs.Runner,
    *,
    cwd: Path,
    definitions_dir: Path,
    agents: Collection[str],
    env: Mapping[str, str] | None = None,
) -> Skills:
    """Ask OpenCode every skill it finds, started in `cwd` with canopy's definitions in `definitions_dir`.

    The server is asked once `agents`, canopy's, have loaded, which says its plugins have loaded the definitions. It is
    started with `env` too, when given.

    Returns:
        Each skill as the server read it; only `error` when it could not list them.
    """
    try:
        loaded = _load(runner, OPENCODE, cwd, {**(env or {}), CONFIG_DIR_ENV: str(definitions_dir)}, agents)
    except FailedError as e:
        return Skills(error=str(e))
    return Skills(loaded.skill_files)


def offered(runner: procs.Runner, argv: Sequence[str], *, cwd: Path, env: Mapping[str, str]) -> AgentOffer:
    """Ask OpenCode what the agent `argv` runs is offered, started as `argv` starts it, in `cwd` with `env`.

    Returns:
        The servers its config turns on, each with the agent's reach, and the skills it is offered; with `error` set,
        and nothing else, when `argv` runs no `opencode run` with an agent, or OpenCode could not say.
    """
    words = tuple(argv)
    start = next((i for i, w in enumerate(words[:-1]) if Path(w).name == "opencode" and words[i + 1] == "run"), None)
    if start is None:
        return AgentOffer("", error="its command runs no `opencode run`")
    agent = _agent(words[start + 2 :])
    if agent is None:
        return AgentOffer("", error="its command names no agent")
    try:
        loaded = _load(runner, words[: start + 1], cwd, env, (agent,))
    except FailedError as e:
        return AgentOffer(agent, error=str(e))
    on = {name: server for name, server in loaded.servers.items() if not server.disabled}
    return _offer(_Loaded(agents=loaded.agents, skill_files=loaded.skill_files, servers=on), agent)


def matches(text: str, pattern: str) -> bool:
    """Whether `text` matches one of OpenCode's permission patterns, as OpenCode's `Wildcard.match` decides it.

    `*` matches anything and `?` one character, and a pattern ending ` *` matches without the space too.

    Returns:
        True when the whole of `text` matches.
    """
    text, pattern = text.replace("\\", "/"), pattern.replace("\\", "/")
    escaped = _SPECIAL_RE.sub(lambda m: "\\" + m[0], pattern).replace("*", ".*").replace("?", ".")
    if escaped.endswith(" .*"):
        escaped = escaped[:-3] + "( .*)?"
    return re.fullmatch(escaped, text, re.DOTALL) is not None


# The agent `opencode run`'s arguments name, read word by word: the prompt is one word, so its text names none.
def _agent(args: Sequence[str]) -> str | None:
    for i, word in enumerate(args):
        if word == "--agent" or word.startswith("--agent="):
            name = word.removeprefix("--agent=") if "=" in word else (args[i + 1] if i + 1 < len(args) else "")
            return name if _AGENT_RE.fullmatch(name) else None
    return None


def _load(
    runner: procs.Runner,
    launcher: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    agents: Collection[str],
) -> _Loaded:
    """Start a server with `launcher`, the words that start OpenCode, in `cwd` with `env`, and ask what it loaded.

    It waits for `agents`, the ones asked about, to load.

    Returns:
        canopy's agents' rules, the skills, and the MCP servers, as the server loaded them.

    Raises:
        FailedError: The server could not be started, did not load in time, or said what canopy cannot read.
    """
    off = servers.turned_off(env)
    return Serve(runner, launcher, cwd, env).ask(lambda client: _loaded(client, agents, off))


def _loaded(client: Client, wanted: Collection[str], off: AbstractSet[str]) -> _Loaded:
    """Ask the server for its agents once its plugins have loaded `wanted`, then its skills and its MCP servers.

    OpenCode lists its own agents before the plugins have loaded the definitions, canopy's among them, so it waits for
    the agents asked about, at most `LOADED_SECONDS`; one still missing then is one whose definition did not load.

    A server `off` names, which the inline config turned off, is no server unless another document defines it too:
    the definition that turns it off stands for the operator's, and alone is canopy's, not theirs.

    Returns:
        Each agent's rules by its name, the skills sorted by id, the first of an id kept, and the MCP servers in
        config's order.

    Raises:
        FailedError: An answer could not be read, or no agent had loaded within `LOADED_SECONDS`.
    """
    deadline = time.monotonic() + LOADED_SECONDS
    while True:
        agents = read(client.get("agent.list"), _Agents.model_validate_json, "agent.list").data
        if set(wanted) <= {agent.id for agent in agents}:
            break
        if time.monotonic() >= deadline:
            if not agents:
                raise FailedError(f"`opencode serve` had loaded no agent after {LOADED_SECONDS} seconds")
            break
        time.sleep(POLL_SECONDS)
    skills = read(client.get("skill.list"), _Skills.model_validate_json, "skill.list").data
    entries = read(client.get("config.get"), _entries, "config.get")
    found: dict[str, _McpServer] = {}
    defined: Counter[str] = Counter()
    for entry in entries:
        mcp = entry.info.mcp if entry.info is not None else None
        for name, server in (mcp.servers if mcp is not None else {}).items():
            defined[name] += server.type is not None
            merged = _merged(found.get(name), server)
            if merged is not None:
                found[name] = merged
    # canopy's definition is one of them; with no other, the operator has no such server.
    for name in off:
        if defined[name] <= 1:
            found.pop(name, None)
    files = {s.id: SkillFile(s.id, s.description, s.path, s.content) for s in reversed(skills)}
    return _Loaded(
        agents={agent.id: agent.permissions for agent in agents},
        skill_files=tuple(files[name] for name in sorted(files)),
        servers=found,
    )


def _merged(earlier: _McpServer | None, later: _McpServer) -> _McpServer | None:
    """The server that a later document's entry `later` leaves, over `earlier`, as OpenCode merges them.

    A definition, with its type, replaces an earlier one whole, as the one a run's inline config turns off a server of
    the operator's with replaces theirs. An entry without a type is no definition: OpenCode ignores it, and what came
    before it stands.

    Returns:
        The server as merged, or None when there is still none.
    """
    return later if later.type is not None else earlier


def _entries(printed: str) -> tuple[_Entry, ...]:
    return tuple(_Entry.model_validate(entry) for entry in json.loads(printed))


def _offer(loaded: _Loaded, agent: str) -> AgentOffer:
    rules = loaded.agents.get(agent)
    if rules is None:
        return AgentOffer(agent, error=f"OpenCode has no agent {agent}: its definition did not load")
    offered = () if _hidden(SKILL, rules) else tuple(s for s in loaded.skills if _action(SKILL, s, rules) != "deny")
    executes = not _hidden(EXECUTE, rules)
    return AgentOffer(
        agent,
        servers=tuple(_server(name, server, rules, executes=executes) for name, server in loaded.servers.items()),
        skills=offered,
        denied_skills=tuple(s for s in loaded.skills if s not in offered),
        listing_chars={f.name: _listed(f) for f in loaded.skill_files if f.name in offered},
        skill_dirs={f.name: str(Path(f.path).parent) for f in loaded.skill_files if f.name in offered and _on_disk(f)},
        tools=tuple(sorted(tool for tool, permission in _BUILTIN.items() if not _hidden(permission, rules))),
    )


# OpenCode's `whollyDisabled` for one tool: the last rule matching its permission denies it with the resource `*`.
def _hidden(permission: str, rules: Sequence[_Rule]) -> bool:
    deciding = next((r for r in reversed(rules) if matches(permission, r.action)), None)
    return deciding is not None and _denies(deciding)


def _denies(rule: _Rule) -> bool:
    return rule.resource == "*" and rule.effect == "deny"


# OpenCode's `Permission.evaluate`: the last rule matching both, or `ask` when none does.
def _action(permission: str, resource: str, rules: Sequence[_Rule]) -> str:
    for rule in reversed(rules):
        if matches(permission, rule.action) and matches(resource, rule.resource):
            return rule.effect
    return "ask"


def _server(name: str, server: _McpServer, rules: Sequence[_Rule], *, executes: bool) -> ServerOffer:
    if server.codemode and not executes:
        return ServerOffer(name, "none", (f"deny {EXECUTE}, which its tools are called through",))
    prefix = _UNSAFE_RE.sub("_", name) + "_"
    probe = prefix + "\x00"
    last = max((i for i, r in enumerate(rules) if matches(probe, r.action)), default=-1)
    offered = last < 0 or not _denies(rules[last])
    exceptions = tuple(
        f"{'deny' if _denies(r) else 'offer'} {r.action}"
        for r in rules[last + 1 :]
        if _may_match(prefix, r.action) and _denies(r) == offered
    )
    reach: Reach = "some" if exceptions else "all" if offered else "none"
    return ServerOffer(name, reach, exceptions)


# Whether `pattern` could match a tool whose name starts `prefix`: its text before its first wildcard and the prefix
# agree as far as both go.
def _may_match(prefix: str, pattern: str) -> bool:
    literal = re.split(r"[*?]", pattern, maxsplit=1)[0]
    return literal.startswith(prefix) or prefix.startswith(literal)


# Whether a skill was read from a `SKILL.md` on disk: OpenCode 2 names a skill an MCP server or a plugin adds by a
# `skill://` address, and reads a `.md` file of another name beside the skills it holds, as a skill of its own.
def _on_disk(file: SkillFile) -> bool:
    path = Path(file.path)
    return path.is_absolute() and path.name == SKILL_FILE


# The characters of a skill's entry in the list OpenCode 2 writes into the system prompt of every model call: its id,
# name, and description, each in a tag, one to a line. Its name is counted as its id, which is made from it.
def _listed(file: SkillFile) -> int:
    return len(
        "  <skill>\n"
        f"    <id>{file.name}</id>\n"
        f"    <name>{file.name}</name>\n"
        f"    <description>{file.description or ''}</description>\n"
        "  </skill>\n",
    )
