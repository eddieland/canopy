"""`canopy brief`: `run`, `list`, and `show`: derisking briefs of a project the operator does not know (DESIGN §49).

A brief's text is an agent's, written from code, tickets, and documents nobody vouched for, so it is printed as plain
text with each character that hides text named. canopy's ticks and runs may neither start one nor read one here.
"""

from __future__ import annotations

import json
from pathlib import Path

import click

from canopy.briefs import kept, page
from canopy.briefs import run as briefs
from canopy.cli.common import CliError, open_context
from canopy.cli.params import REPO, TICKET_KEY, TextType
from canopy.core import conversation
from canopy.core.memory_text import visible


@click.group("brief")
def brief_group() -> None:
    """Learn a project you do not know: how it works, what it rests on, and what would settle its risks."""


@brief_group.command("run")
@click.option("--repo", type=REPO, help="The repository to brief you on. Default: the workspace's only one.")
@click.option("--about", type=TextType(), help="What you need the brief for, in your words.")
@click.option("--ticket", "tickets", type=TICKET_KEY, multiple=True, help="A ticket to read; give it again for each.")
@click.option(
    "--document",
    "documents",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    multiple=True,
    help="A design or other text file to read; give it again for each.",
)
@click.option("--dry-run", is_flag=True, help="Show what the brief would be written from; start nothing.")
@click.option("--json", "as_json", is_flag=True, help="Print the brief as one JSON object instead.")
@click.pass_context
def cmd_brief_run(
    click_ctx: click.Context,
    *,
    repo: str | None,
    about: str | None,
    tickets: tuple[str, ...],
    documents: tuple[Path, ...],
    dry_run: bool,
    as_json: bool,
) -> int:
    """Write a brief of a repository, at the head of its default branch, and print it.

    An agent that can only read does it, in the foreground, in a free slot of the repository's pool: it reads the code
    and its history, the tickets you name, and the documents you attach. canopy looks for every quote where the brief
    says it is. With `second_reader = true`, a second agent then checks every part of the brief, and what it objects to
    is shown beside it. It posts nothing and records nothing in the journal; the brief is kept in .canopy/briefs/. Off
    until `enabled = true`. Both keys are under [brief] in your private config.
    """
    _check_operator("run")
    ctx = open_context(click_ctx)
    try:
        wanted = briefs.order(ctx, repo=repo, about=about, tickets=tickets, documents=documents)
        if dry_run:
            click.echo("\n".join(visible(line) for line in briefs.planned(ctx, wanted)))
            return 0
        minutes = ctx.config.brief.timeout_minutes * (2 if ctx.config.brief.second_reader else 1)
        click.echo(f"reading {wanted.repo.name}, for up to {minutes} minutes", err=True)
        brief = briefs.run(ctx, wanted)
    except briefs.BriefError as e:
        raise CliError(f"brief refused: {e}") from None
    _print(brief, as_json=as_json)
    click.echo(f"kept as brief {brief.number}", err=True)
    return 0 if brief.status is kept.Status.DONE else 1


@brief_group.command("list")
@click.pass_context
def cmd_brief_list(click_ctx: click.Context) -> int:
    """List the briefs you have, newest first."""
    _check_operator("list")
    found = kept.listed(open_context(click_ctx).state_dir)
    for brief in found:
        about = f": {visible(brief.about)}" if brief.about else ""
        click.echo(
            f"{brief.number}  {brief.started_at[:10]}  {brief.repo} at {brief.commit[:12]}  {brief.status}{about}",
        )
    if not found:
        click.echo("no briefs yet")
    return 0


@brief_group.command("show")
@click.argument("number", type=click.IntRange(min=1))
@click.argument("item", required=False)
@click.option("--json", "as_json", is_flag=True, help="Print the brief as one JSON object instead.")
@click.pass_context
def cmd_brief_show(click_ctx: click.Context, number: int, item: str | None, *, as_json: bool) -> int:
    """Show brief NUMBER, or one ITEM of it in depth, such as A1, with every quote whole and what lies behind it."""
    _check_operator("show")
    brief = kept.load(open_context(click_ctx).state_dir, number)
    if brief is None:
        raise CliError(f"no brief {number}; `canopy brief list` lists them")
    if item is None:
        _print(brief, as_json=as_json)
        return 0
    if as_json:
        raise click.UsageError("--json prints the whole brief, so it takes no ITEM")
    lines = page.item(brief, item.upper())
    if lines is None:
        raise CliError(f"brief {number} has no item {item}")
    click.echo("\n".join(lines))
    return 0


def _check_operator(verb: str) -> None:
    try:
        conversation.check_operator()
    except conversation.Refused as r:
        raise CliError(f"brief {verb} refused ({r.guard}): {r.reason}") from None


def _print(brief: kept.Brief, *, as_json: bool) -> None:
    if as_json:
        marks = {ref: mark.value for ref, mark in brief.marks().items()}
        click.echo(json.dumps({**brief.model_dump(mode="json"), "marks": marks}, indent=2))
    else:
        click.echo("\n".join(page.page(brief)))
