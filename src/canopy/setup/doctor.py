"""`canopy doctor`'s checks: what a first tick depends on, each read on this machine, with what fixes it (DESIGN §12).

Each check reads files and runs local commands, each with a short timeout: it writes nothing of the operator's, neither
the journal nor a config file nor the workspace's snapshot of canopy's definitions, starts no agent, spends no model
call, and reaches no network. Where canopy already checks something, the check is that one: the git `git_too_old`
reads, the clone a tick raises `repo_missing` without, the push URL `canopy workspace sync` warns of, what
`canopy agents` asks the runtime, and where `canopy health` says the sandbox stands. A check that could not run is a
`fail` that says so, never a pass.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from canopy.core import agent_models, commit_hooks, config, definitions, hostgit, treehouse, workspace
from canopy.core.vocab import PoolKind
from canopy.infra import logs, procs
from canopy.runtime import definitions as runtime_definitions
from canopy.runtime import implementation, offerings, release
from canopy.setup import init, sandbox_health

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from canopy.core.config import Config
    from canopy.core.workspace import Workspace
    from canopy.runtime.agents import Offerings

#: How a check came out: `skip` when it does not apply here, and says why.
type Status = Literal["ok", "warn", "fail", "skip"]
#: README's step 1: treehouse at the commit canopy reads, built from source. The Makefile's `treehouse` names it too.
TREEHOUSE_INSTALL: Final = (
    "CGO_ENABLED=0 go install github.com/kunchenguid/treehouse@1185dc6cc50e1b66ef5c74b8ac677a6251258abc"
)
#: The roles whose agents call the tracker's MCP server: workers comment on a ticket, and a private worker and a
#: planner read it through its read tools (DESIGN §13, §22).
TRACKER_ROLES: Final[Sequence[agent_models.Role]] = ("worker", "planner")
#: What a check that needs the config says when it did not load.
_NO_CONFIG: Final = "the config did not load"
#: How many config keys that start a missing program are named before the rest are counted.
_KEYS_NAMED: Final = 2
#: The options of `env` that take their argument as the next word, so that word is not the program it runs.
_ENV_TAKES_A_WORD: Final = frozenset({"-u", "--unset", "-C", "--chdir"})


@dataclass(frozen=True)
class Finding:
    """One check's outcome: what it found, and for a `warn` or a `fail`, the command or config key that fixes it."""

    #: The check's name, such as `runtime` or `repo api`.
    check: str
    status: Status
    #: What it found, in a sentence.
    found: str
    #: What fixes it; None for `ok` and `skip`.
    fix: str | None = None


def run(start: Path, runner: procs.Runner) -> list[Finding]:
    """Run every check for the workspace `start` is in, the config's first: those that need it skip if it did not load.

    Returns:
        Each check's finding, in order: config, git, pools, runtime, agents, each repository, sinks, sources, sandbox.
    """
    loaded, found = _config(start, runner)
    cfg = loaded[0] if loaded is not None else None
    findings = [found, _git(runner, cfg)]
    if loaded is None:
        later = ("pools", "runtime", "agents", "repositories", "sinks", "sources", "sandbox")
        return [*findings, *(Finding(check, "skip", _NO_CONFIG) for check in later)]
    cfg, ws = loaded
    return [
        *findings,
        _pools(runner, cfg, ws),
        _runtime(runner, cfg),
        _agents(runner, cfg, ws),
        *_repositories(runner, ws),
        _commands("sinks", _sink_words(cfg)),
        _commands("sources", _source_words(cfg)),
        _sandbox(runner, cfg),
    ]


def failed(findings: Iterable[Finding]) -> bool:
    """Whether any check failed: a warning or a skip is no failure.

    Returns:
        True when one did.
    """
    return any(f.status == "fail" for f in findings)


def _config(start: Path, runner: procs.Runner) -> tuple[tuple[Config, Workspace] | None, Finding]:
    """Load the workspace's map and its merged config, and check its state directory is the operator's alone (D053).

    Returns:
        The config and the workspace, or None when either did not load, and the config check's finding.
    """
    root = workspace.find_root(start)
    if root is None:
        found = workspace.no_workspace_message(start)
        return None, Finding("config", "fail", found, "`canopy init --provider <tracker>` in an empty directory")
    try:
        ws = workspace.load(root)
        cfg = config.load(root, runner=runner)
    except config.ConfigError as e:
        return None, Finding("config", "fail", str(e), "correct the file or key the message names")
    state = ws.state_dir
    if state.exists() and not logs.private_dir(state):
        found = f"{state} is not private to you: it is a symlink, someone else's, or open to others (D053)"
        return None, Finding("config", "fail", found, f"remove {state}; canopy recreates it")
    where = "" if state.exists() else f"; {state} is made by the first command that needs it"
    return (cfg, ws), Finding("config", "ok", f"the config of {root} loads{where}")


def _git(runner: procs.Runner, cfg: Config | None) -> Finding:
    """Check git is on PATH and as new as canopy's commit hooks need, the check behind `git_too_old`.

    An older git is a `fail` while canopy marks workers' commits, or when the config did not say, else a `warn`.

    Returns:
        The finding.
    """
    least = ".".join(map(str, commit_hooks.MIN_GIT))
    fix = f"install git {least} or later"
    try:
        found = commit_hooks.git_version(runner)
    except procs.CommandNotFoundError:
        return Finding(hostgit.PROGRAM, "fail", "git is not on PATH", fix)
    except procs.ProcError as e:
        return Finding(hostgit.PROGRAM, "fail", f"git could not be run: {e}", fix)
    if found is None:
        return Finding(hostgit.PROGRAM, "fail", "`git --version` said no version", fix)
    version = ".".join(map(str, found))
    if found >= commit_hooks.MIN_GIT:
        return Finding(hostgit.PROGRAM, "ok", f"git {version}")
    said = f"git {version} on PATH is older than {least}, which canopy's commit hooks need to mark workers' commits"
    marks = cfg is None or bool(cfg.trust.commit_trailer or cfg.trust.commit_prefix)
    return Finding(hostgit.PROGRAM, "fail" if marks else "warn", said, fix)


def _pools(runner: procs.Runner, cfg: Config, ws: Workspace) -> Finding:
    """Check treehouse is on PATH and answers `status --json` for one cloned repository in the shape canopy reads.

    Returns:
        The finding; a `skip` under canopy's own pools.
    """
    if cfg.pools.backend == PoolKind.CANOPY:
        return Finding("pools", "skip", "pools.backend is canopy: treehouse is not used")
    path = shutil.which("treehouse")
    if path is None:
        return Finding("pools", "fail", "treehouse is not on PATH", TREEHOUSE_INSTALL)
    repo = next((r for r in ws.repos if r.cloned), None)
    if repo is None:
        return Finding("pools", "ok", f"treehouse is {path}; no repository is cloned to ask its pool of")
    try:
        slots = treehouse.status(runner, pool=ws.treehouse_pool(repo.name))
    except treehouse.TreehouseError as e:
        said = f"treehouse at {path} did not answer as canopy reads it: {e}"
        return Finding("pools", "fail", said, TREEHOUSE_INSTALL)
    return Finding("pools", "ok", f"treehouse is {path}; {repo.name}'s pool has {len(slots)} slots")


def _runtime(runner: procs.Runner, cfg: Config) -> Finding:
    """Check each command's program is on PATH, and the runtime's release is one canopy runs.

    The release is that of the runtime canopy's own questions start, as `canopy agents` does, not of each template's
    program: a template may start a wrapper, such as the sandbox, which prints no runtime's release.

    Returns:
        The finding: a `fail` for a program missing or a release too old or unread, a `warn` for a deprecated version.
    """
    missing: dict[str, list[str]] = {}
    for _, key, words in sandbox_health.commands(cfg):
        if (word := _program(words)) is not None and not _on_path(word):
            missing.setdefault(word, []).append(key)
    problems = [f"`{word}`, which {_keys(keys)}, is not on PATH" for word, keys in missing.items()]
    fixes = ["install it, or correct the template that names it"] if missing else []
    version = cfg.runtime.version
    found = release.installed(runner, version=version)
    if found.problem is not None:
        problems.append(f"the runtime's release could not be read: {found.problem}")
        fixes.append(found.upgrade)
    elif found.too_old:
        said = f"the runtime is {found.found}, older than {found.least}, the oldest runtime.version {version} runs"
        problems.append(said)
        fixes.append(found.upgrade)
    if problems:
        return Finding("runtime", "fail", "; ".join(problems), "; ".join(fixes))
    said = f"runtime.version {version}, release {found.found}; every command's program is on PATH"
    deprecated = implementation.deprecation(version)
    if deprecated is not None:
        return Finding("runtime", "warn", f"{said}; {deprecated.said}", deprecated.fix)
    return Finding("runtime", "ok", said)


def _agents(runner: procs.Runner, cfg: Config, ws: Workspace) -> Finding:
    """Ask the runtime what each of canopy's agents is offered, as `canopy agents` does, and check what a run needs.

    canopy's definitions are written for it to a directory of its own, removed after, not to the workspace's snapshot.

    Returns:
        The finding: a `fail` when the runtime could not say, a definition did not load, or an agent that needs the
        tracker's server is offered none of it; a `warn` for each server such an agent needs left in code mode.
    """
    disabled = cfg.runtime.mcp_servers.named()
    with tempfile.TemporaryDirectory(prefix="canopy-doctor-") as scratch:
        try:
            snapshot = definitions.ensure(Path(scratch), cfg)
        except (definitions.DefinitionsError, OSError) as e:
            return Finding("agents", "fail", f"canopy's definitions could not be written: {e}", "`canopy agents`")
        found = offerings.offerings(
            runner,
            version=cfg.runtime.version,
            cwd=ws.root,
            definitions_dir=snapshot,
            agents=runtime_definitions.agent_names(),
            disabled=disabled,
        )
    if found.error is not None:
        return Finding("agents", "fail", f"the runtime could not say what it offers: {found.error}", "`canopy agents`")
    failures = [f"{a.agent}: {a.error}" for a in found.agents if a.error is not None]
    if failures:
        fix = "the runtime's release (the runtime check), then `canopy agents`"
        return Finding("agents", "fail", "; ".join(failures), fix)
    tools = cfg.tracker.tools()
    if tools is not None and (refused := _tracker_refused(cfg, found, tools.server)) is not None:
        return Finding("agents", "fail", *refused)
    needed = [s for s in _needed(tools.server if tools is not None else None) if s in found.code_mode]
    if needed:
        said = f"{', '.join(needed)} still in code mode, which canopy's agents are denied (D077)"
        fix = f'`"codemode": false` on {", ".join(needed)} in your runtime config'
        return Finding("agents", "warn", said, fix)
    tracker = f"; the tracker's {tools.server} reaches its agents" if tools is not None else ""
    servers = f"{len(found.servers)} server{'s' if len(found.servers) != 1 else ''}"
    return Finding("agents", "ok", f"{len(found.agents)} agents load, with {servers}{tracker}")


def _tracker_refused(cfg: Config, found: Offerings, server: str) -> tuple[str, str] | None:
    """Say why an agent that needs the tracker's MCP server `server` is offered none of it, if one is.

    A server in code mode is left to its warning: no agent reaches it, and turning code mode off is the fix.

    Returns:
        What was found and what fixes it, or None when every such agent reaches it.
    """
    servers_off = cfg.runtime.mcp_servers
    for role in TRACKER_ROLES:
        if server in servers_off.disabled_for(role):
            return f"runtime.mcp_servers keeps the tracker's {server} out of the {role}'s runs", "runtime.mcp_servers"
    connect = f"connect {server} in your runtime config (README, Install step 3)"
    if server not in found.servers:
        return f"the tracker's server, {server}, is not in your runtime config", connect
    if server in found.disabled_servers and server not in servers_off.named():
        return f"your runtime config turns the tracker's {server} off", connect
    # Off only because another role's runs keep it out: the runtime was asked with it off, so its reach is not read.
    if server in found.disabled_servers or server in found.code_mode:
        return None
    agents = {agent for role in TRACKER_ROLES for agent in agent_models.AGENTS[role]}
    for offer in found.agents:
        reach = next((s.reach for s in offer.servers if s.server == server), "none")
        if offer.agent in agents and reach == "none":
            return f"{offer.agent} is offered none of the tracker's {server}", f"allow {server} to it: `canopy agents`"
    return None


def _needed(tracker: str | None) -> list[str]:
    """The MCP servers canopy's agents call: the tracker's, and GitHub's, which PRs go through.

    Returns:
        Each once, the tracker's first.
    """
    github = config.DEFAULT_TRACKER_TOOLS["github"].server
    return list(dict.fromkeys(s for s in (tracker, github) if s is not None))


def _repositories(runner: procs.Runner, ws: Workspace) -> list[Finding]:
    """Check each mapped repository has its clone, and that its clone pushes over HTTPS, as `workspace sync` warns.

    Returns:
        A finding for each repository, or one `warn` when the map lists none.
    """
    if not ws.repos:
        fix = f"`canopy workspace add <HTTPS URL>`, or a [repos.<name>] table in {ws.map_file}"
        return [Finding("repositories", "warn", "the map lists no repository", fix)]
    findings: list[Finding] = []
    for repo in ws.repos:
        check = f"repo {repo.name}"
        if not repo.cloned:
            findings.append(Finding(check, "fail", f"{repo.path} has no clone", "`canopy workspace sync`"))
        elif urls := init.ssh_push_urls(runner, repo.path):
            said = f"origin pushes over SSH ({', '.join(urls)}); canopy recommends HTTPS"
            fix = f"`git -C {repo.path} remote set-url origin <HTTPS URL>`, with a credential helper"
            findings.append(Finding(check, "warn", said, fix))
        else:
            findings.append(Finding(check, "ok", f"cloned at {repo.path}, pushing over no SSH URL"))
    return findings


def _sink_words(cfg: Config) -> list[tuple[str, list[str]]]:
    """Each notification sink's command, by the key that sets it.

    Returns:
        The key and the command's words, for each sink.
    """
    return [
        ("notify.cmd" if name == config.DEFAULT_SINK and cfg.notify.cmd else f"notify.sinks.{name}.cmd", words)
        for name, sink in cfg.notify.all_sinks().items()
        if (words := config.notify_words(sink.cmd))
    ]


def _source_words(cfg: Config) -> list[tuple[str, list[str]]]:
    """Each connector's command that reads a source or posts to it, by its key, canopy's own GitHub ones too.

    Returns:
        The key and the command's words, for each.
    """
    sources = {**cfg.connect.sources, **cfg.connect.named()}
    return [
        (f"connect.sources.{name}.{key}", words)
        for name, source in sources.items()
        for key, command in (("cmd", source.cmd), ("post_cmd", source.post_cmd))
        if (words := config.notify_words(command))
    ]


def _commands(check: str, commands: Sequence[tuple[str, Sequence[str]]]) -> Finding:
    """Check the program of each of `commands`, by its key, is on PATH.

    Returns:
        The finding: a `fail` naming each missing program and its key.
    """
    missing = [(key, words[0]) for key, words in commands if not _on_path(words[0])]
    if missing:
        said = "; ".join(f"`{word}`, which {key} runs, is not on PATH" for key, word in missing)
        return Finding(check, "fail", said, "install it, or correct the key that names it")
    if not commands:
        return Finding(check, "ok", "none is configured")
    return Finding(check, "ok", f"{len(commands)} command{'s' if len(commands) != 1 else ''}, each on PATH")


def _sandbox(runner: procs.Runner, cfg: Config) -> Finding:
    """Say where the sandbox stands, as `canopy health` does: off is no fault, since it is opt-in.

    Returns:
        The finding: a `fail` for an srt other than the pinned one or a template that would not load, a `warn` for a
        command outside it when another starts in it, as `canopy health` flags it.
    """
    found = sandbox_health.standing(cfg, runner)
    if not found.sandboxed:
        return Finding("sandbox", "ok", "no command starts in canopy-sandbox; it is opt-in (docs/SANDBOX.md)")
    problems = [found.srt] if found.srt is not None else []
    problems += [f"{role}.json: {problem}" for role, problem in found.templates.items() if problem is not None]
    if problems:
        return Finding("sandbox", "fail", "; ".join(problems), "`canopy sandbox setup`")
    outside = [c for c in found.commands if c.role is None]
    if outside:
        said = f"{', '.join(c.what for c in outside)} start outside canopy-sandbox"
        fix = f"prefix {', '.join(c.key for c in outside)} as docs/SANDBOX.md step 5 shows"
        return Finding("sandbox", "warn", said, fix)
    return Finding("sandbox", "ok", f"every command starts in canopy-sandbox; srt {found.pinned}, as pinned")


def _program(words: Sequence[str]) -> str | None:
    """The program a command's `words` run: the first, or, after `env`, the first not an option, its value, or NAME=X.

    Returns:
        The program's word, or None when `env` names none. A template is never empty: `command_words` refuses one.
    """
    if Path(words[0]).name != "env":
        return words[0]
    rest = iter(words[1:])
    for word in rest:
        if word in _ENV_TAKES_A_WORD:
            next(rest, None)
        elif not word.startswith("-") and "=" not in word:
            return word
    return None


def _keys(keys: Sequence[str]) -> str:
    """Name the config keys that start one program: each of two or fewer, or the first and how many more.

    Returns:
        The keys and the verb that follows them, such as `chores.a.cmd and 7 more start`.
    """
    if len(keys) == 1:
        return f"{keys[0]} starts"
    if len(keys) <= _KEYS_NAMED:
        return f"{' and '.join(keys)} start"
    return f"{keys[0]} and {len(keys) - 1} more start"


def _on_path(word: str) -> bool:
    """Whether `word` names a program that would run: on PATH, or a path to one.

    Returns:
        True when it does.
    """
    return shutil.which(word) is not None
