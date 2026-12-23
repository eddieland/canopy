"""A run that reads one commit of a repository and changes nothing: a review, a revision, an eval's review (DESIGN §21).

The commit is checked out detached in a leased slot, with every tracked link that leads out of it removed. The checkout
holds code the loop did not write, and an agent runtime reads its configuration from its working directory, so the
agent works in a directory of canopy's, where a link leads to the checkout. It runs as the reviewer, which has no tool
that writes, and reads the checkout's history through canopy's read-only git tools, over that checkout alone (§27). The
harness runs nothing from the checkout.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.core import agent_env, cards, conversation, definitions, git_tools, hostgit, pools, run_result, sandboxing
from canopy.core.config import render_command
from canopy.infra import procs
from canopy.runtime import project_config, servers

if TYPE_CHECKING:
    from canopy.core.context import Context
    from canopy.infra import logs
    from canopy.runtime.agents import Model

#: The link in the agent's own directory that leads to the checkout, which names it to the agent and its git tools.
CHECKOUT_LINK: Final = "checkout"
_GIT_TIMEOUT_SECONDS: Final = 300


class Unreadable(Exception):  # noqa: N818  (a run that ends `failed`, with a note)
    """The commit could not be checked out, so the agent never ran."""


class SetupError(Exception):
    """Something before the agent ran failed: the run is `crashed`."""


class NoSlot(Exception):  # noqa: N818  (a run that is refused, with a reason)
    """The repository's pool has no free slot to read in."""


@dataclass(frozen=True)
class Reader:
    """The agent's process as a run starts it: argv, stdin, environment, and the definitions it loads."""

    argv: Sequence[str]
    #: The prompt, when the command template places none in `argv`.
    stdin: str | None
    env: Mapping[str, str]
    #: The snapshot of canopy's agent definitions the command names (D040).
    snapshot: Path


def lease_free(ctx: Context, repo: str, holder: str) -> pools.Lease:
    """Lease a slot of `repo`'s pool as `holder`, only when one is free, so the run makes no slot the pool lacks.

    It is for a run the journal does not know, started by the operator. `holder` is not a `canopy:` holder, so a tick's
    reconcile leaves the slot alone, and what leased it returns it: `give_back`, or `return_left` the next time.

    Returns:
        The lease.

    Raises:
        NoSlot: none is free, or the pool could not be read or leased from.
    """
    pool = ctx.pool(repo)
    try:
        if not any(s.status == pools.AVAILABLE for s in pool.status()):
            raise NoSlot(f"no slot of {repo}'s pool is available")
        return pool.lease_as(holder)
    except pools.PoolError as e:
        raise NoSlot(str(e)) from e


def give_back(ctx: Context, repo: str, lease: pools.Lease, log: logs.TickAdapter) -> None:
    """Return a slot `lease_free` leased; one that cannot be is logged, for `return_left`."""
    try:
        ctx.pool(repo).return_slot(lease.path, lease_id=lease.lease_id, lease_holder=lease.lease_holder)
    except pools.PoolError as e:
        fields = {"slot": str(lease.path), "holder": lease.lease_holder, "error": str(e)}
        log.error("slot not returned", extra=fields)  # noqa: TRY400


def return_left(ctx: Context, repos: Iterable[str], holder: str, log: logs.TickAdapter) -> None:
    """Return the slots of `repos`' pools that a run that died left leased as `holder`, which no run holds now."""
    for repo in sorted(repos):
        if ctx.workspace.repo(repo) is None:
            continue
        pool = ctx.pool(repo)
        try:
            for slot in pool.status():
                if slot.lease_holder == holder and slot.lease_id:
                    outcome = pool.return_slot(slot.path, lease_id=slot.lease_id, lease_holder=slot.lease_holder)
                    fields = {"slot": str(slot.path), "repo": repo, "holder": holder, "returned": outcome.value}
                    log.warning("slot left leased; returned", extra=fields)
        except pools.PoolError as e:
            log.warning("slots not read", extra={"repo": repo, "holder": holder, "error": str(e)})


def check_out(runner: procs.Runner, slot: Path, sha: str) -> list[str]:
    """Check `sha` out in `slot`, detached, and remove the commit's links that resolve outside the checkout.

    Returns:
        The removed links' paths, relative to the checkout.

    Raises:
        Unreadable: git could not fetch or check out `sha`.
        SetupError: git could not be run.
    """
    _check_out(runner, slot, sha)
    return _drop_escaping_links(runner, slot)


def own_dir(ctx: Context, cwd: Path, slot: Path, what: str) -> None:
    """Make `cwd`, the agent's own directory outside the checkout, private, with a link to the checkout in `slot`.

    `what` names the run in a refusal, as `a review`.

    Raises:
        SetupError: a git checkout encloses `cwd`, or the runtime would read config of its own from `cwd` or above it,
            in the workspace.
    """
    checkout = project_config.enclosing_checkout(cwd)
    if checkout is not None:
        raise SetupError(project_config.enclosed_message(cwd, checkout, what))
    cwd.mkdir(mode=0o700)
    (cwd / CHECKOUT_LINK).symlink_to(slot, target_is_directory=True)
    # The agent's own directory is canopy's, but the runtime may read config above it, as in a workspace's checkout.
    refused = project_config.refusal((cwd, ctx.workspace.root), version=ctx.config.runtime.version)
    if refused is not None:
        raise SetupError(refused)


def reader(
    ctx: Context,
    prompt: str,
    slot: Path,
    *,
    models: Mapping[str, Model] | None,
    title: str,
    repo: str | None,
    run: str,
    reports: run_result.Asked,
) -> Reader:
    """The reviewer's process, for a run named `run` to it, reading the checkout in `slot` on `models`.

    Makes a review run's answers directory, where the operator's answer to its card's question reaches it (DESIGN §41).
    `reports` is what it reports with canopy's `result` tool, such as a review or a draft's new version (DESIGN §13).

    Returns:
        Its argv behind the sandbox, if `repo` is sandboxed, its stdin, its environment, and its definitions.
    """
    # The prompt's fixed instructions are the reviewer's body, in a snapshot every review shares (DESIGN §13).
    bodies, message = definitions.run_prompt(prompt, ctx.config.runtime.review_cmd)
    snapshot = definitions.ensure(ctx.state_dir, ctx.config, models, bodies)
    command = render_command(ctx.config.runtime.review_cmd, message, snapshot, title)
    argv = sandboxing.wrap(ctx.config.runtime, [repo], "review", command.argv, snapshot)
    # The operator's commands refuse inside canopy's own runs (DESIGN §22). The reviewer reads its checkout's history
    # through canopy's read-only git tools, over that checkout alone, named as its link is (DESIGN §27), and says
    # where its review stands through the `status` tool (§41).
    served = {git_tools.SERVER: git_tools.command({CHECKOUT_LINK: slot}), cards.SERVER: cards.SERVER_COMMAND}
    # It runs without a prompt or the operator's editor and terminal, as every agent does (TRUST_MODEL T4).
    env = {
        **agent_env.ENV,
        conversation.RUN_ID_ENV: run,
        **servers.env(
            served,
            version=ctx.config.runtime.version,
            cwd=ctx.ws.root.absolute(),
            disabled=ctx.config.runtime.mcp_servers.disabled_for("reviewer"),
            cache_ttl=ctx.config.runtime.cache_ttl,
        ),
        **reports.env(),
    }
    # An eval's review keeps no card, so it is asked nothing (DESIGN §21).
    if cards.may_ask(run):
        answers = cards.answers_dir(ctx.state_dir, run)
        cards.make_answers(answers)
        env[cards.ANSWERS_ENV] = str(answers)
        env |= cards.hold_env(ctx.config.runtime.question_hold_minutes)
    return Reader(argv, command.stdin, env, snapshot)


def reported(ctx: Context, done: procs.Result, reports: run_result.Asked) -> str:
    """The result a finished process reported: its last `result` call its server took (DESIGN §13).

    `reports` is what it was told to report.

    Returns:
        The result as one line of JSON; "" when it reported none.
    """
    return run_result.reported(done.stdout, reports, server=cards.SERVER, version=ctx.config.runtime.version)


def git(runner: procs.Runner, slot: Path, *args: str) -> str:
    """Run `git <args>` in `slot`, as the harness runs git (`hostgit`).

    Returns:
        Its stdout, stripped.

    Raises:
        Unreadable: git exited nonzero.
        SetupError: git could not be run.
    """
    try:
        done = runner.run(hostgit.argv(*args), cwd=slot, env=hostgit.ENV, timeout=_GIT_TIMEOUT_SECONDS)
    except procs.ProcError as e:
        raise SetupError(f"git {args[0]}: {e}") from e
    if not done.ok:
        detail = (done.stderr.strip() or done.stdout.strip())[:500]
        # A PR of another repository fails here: its commit is not on this origin (DESIGN §21).
        raise Unreadable(f"git {args[0]} failed: {detail}")
    return done.stdout.strip()


def _check_out(runner: procs.Runner, slot: Path, sha: str) -> None:
    """Fetch `sha` from origin and check it out, detached. A commit origin does not have fails the run.

    Raises:
        Unreadable: git failed to fetch or check out `sha`, or HEAD is not `sha` afterwards.
    """
    for args in (("fetch", "--quiet", "origin", sha), ("checkout", "--quiet", "--detach", sha)):
        git(runner, slot, *args)
    head = git(runner, slot, "rev-parse", "HEAD")
    if head != sha:
        raise Unreadable(f"HEAD is {head} after checking out {sha}")


def _drop_escaping_links(runner: procs.Runner, slot: Path) -> list[str]:
    """Remove the commit's symlinks that resolve outside the checkout, and return their paths (DESIGN §21).

    A PR can commit a link to any path, such as one of the operator's files, and the reviewer reads through links.

    Returns:
        The removed links' paths, relative to the checkout.
    """
    root = slot.resolve()
    dropped: list[str] = []
    for entry in git(runner, slot, "ls-files", "--stage", "-z").split("\0"):
        mode, _, name = entry.partition("\t")
        if not mode.startswith("120000 "):
            continue
        link = slot / name
        if not link.resolve().is_relative_to(root):
            link.unlink(missing_ok=True)
            dropped.append(name)
    return dropped
