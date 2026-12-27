"""MCP over stdio (DESIGN §27): `canopy _mcp` for the runs canopy starts, `canopy mcp` for the operator's session."""

from __future__ import annotations

import os
from pathlib import Path

import click

from canopy.cli.common import runner_of
from canopy.cli.params import CheckoutType
from canopy.core import git_tools
from canopy.infra import procs
from canopy.loop import mcp
from canopy.runtime import servers


@click.command("_mcp", hidden=True)
@click.option("--chore", is_flag=True, help="Serve a chore's run its own history alone, not the overseer's verbs.")
@click.option(
    "--reports",
    "serve_reports",
    is_flag=True,
    help="Serve canopy's read-only reports alone (health, spend, memory), not the overseer's verbs.",
)
@click.option(
    "--status",
    is_flag=True,
    help="Serve a worker's, planner's, reviewer's, or task's run its progress tool and, but for a review's, the "
    "operator's messages to it; neither writes anything.",
)
@click.option(
    "--git",
    "checkouts",
    type=CheckoutType(),
    multiple=True,
    help="Serve read-only git in the checkout PATH, named NAME, alone; repeat for each checkout the run reads.",
)
@click.pass_context
def cmd_mcp(
    click_ctx: click.Context,
    *,
    chore: bool,
    serve_reports: bool,
    status: bool,
    checkouts: tuple[tuple[str, Path], ...],
) -> int:
    """Serve the overseer's verbs as MCP tools over stdio, until stdin closes. Started by the runtime; not for people.

    With --chore, serve a chore's run the one tool that reads its own chore's history (DESIGN §19), and nothing else.
    With --reports, serve a chore's run canopy's read-only reports, what `canopy health`, `spend`, the memory listings,
    `config show`, and `agents` print with `--json`, and `canopy decisions` and `show` of a run or a chore print, and
    nothing else.
    With --git, serve a review's or a plan's run read-only git in the checkouts it names, and nothing else.
    With --status, serve a worker's, planner's, reviewer's, or task's run the `status` tool, which validates an update
    and writes nothing: canopy records the update from the call in the events the agent prints (DESIGN §41). Beside it,
    but for a review's run, serve `messages`, which reads the operator's messages to the run from its answers directory
    and writes nothing; canopy records the fetch from the call as it records an update (§44).

    A run a tool asks for is recorded, and the tick starts it once the overseer's run has ended (DESIGN §40), so no run
    is the server's descendant.
    """
    if chore + serve_reports + status + bool(checkouts) > 1:
        raise click.UsageError("--chore, --reports, --status, and --git each name what the server serves: give one")
    if status:
        # It opens no workspace and starts no process.
        return mcp.run_stdio(runner_of(click_ctx), status=True)
    runner = runner_of(click_ctx)
    # A test's fake runner is used as it is.
    if isinstance(runner, procs.SubprocessRunner):
        if checkouts:
            # git reads no variable the runtime passed down, such as one naming another repository or config.
            return mcp.run_stdio(
                procs.SubprocessRunner(unset={*runner.unset, *git_tools.inherited(os.environ)}),
                checkouts=dict(checkouts),
            )
        if serve_reports:
            # The runtime `agents` starts to ask what it offers is asked as a run would be, without the servers this
            # process's run was given in its inline config.
            return mcp.run_stdio(procs.SubprocessRunner(unset={*runner.unset, *servers.VARIABLES}), serve_reports=True)
        # The runtime started the server with the agent's whole environment, which names this server: nothing the server
        # runs, such as the runtime asked for its models at a dispatch's ask, inherits it (DESIGN §27).
        runner = procs.SubprocessRunner(unset={*runner.unset, *servers.VARIABLES})
    return mcp.run_stdio(runner, chore=chore, checkouts=dict(checkouts))


@click.command("mcp")
@click.option(
    "--workspace",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Serve the workspace this directory is in. Default: the one the current directory is in.",
)
@click.pass_context
def cmd_operator_mcp(click_ctx: click.Context, *, workspace: Path | None) -> int:
    """Serve what runs in canopy, its read-only reports, and your verbs to your own agent session, as MCP tools.

    Add it to your agent harness as a local (stdio) server, such as `claude mcp add canopy -- canopy mcp --workspace
    ~/work/acme`, so asking your agent "what is canopy running?" is one tool call. Its reads are what a command prints
    with `--json`: `status`, what runs now and ran lately; `waiting`, `health`, `spend`, `decisions`, `show-run`,
    `show-chore`, the memory listings, `config-show`, `agents`, and `explorations`. One tool acts, `act`, with
    `pause`, `resume`, `start`, `stop`, `reply`, and `explore`. Have your harness ask you before each call. Only
    the web UI decides on sources and drafts. Refresh contacts an accepted site through canopy's page reader.
    It serves until its stdin closes. Inside one of canopy's own ticks or runs it lists no tool and refuses every
    call, so none of canopy's agents is served it wherever it is configured.
    """
    runner = runner_of(click_ctx)
    # A test's fake runner is used as it is. `agents` starts the runtime as a run would, without a server of canopy's.
    if isinstance(runner, procs.SubprocessRunner):
        runner = procs.SubprocessRunner(unset={*runner.unset, *servers.VARIABLES})
    return mcp.run_stdio(runner, operator=True, workspace=workspace.resolve() if workspace else None)
