"""`canopy epic`: work spanning several tickets (DESIGN §43), and how `show` and `stop` treat `epic:N`.

A submission, each change of membership, and a stop write through `canopy.core.epics`, each refusing inside canopy's
own ticks and runs (`inside_run`): only the operator submits an epic, says which tickets are its members, or stops
it. A member is worked only once a label or a start says so, as any ticket is.
"""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Final, assert_never

import click

from canopy.cli import attachments as attachments_cli
from canopy.cli.common import CliError, open_context
from canopy.cli.params import REPO
from canopy.core import conversation, epic_findings, epic_merges, epic_outline, epic_reviews, epics, outbox, plans
from canopy.core.items import age
from canopy.core.vocab import PlanStatus, RunStatus
from canopy.infra import logs
from canopy.infra.text import one_line, printable
from canopy.runs import ending, epic_runs

if TYPE_CHECKING:
    from collections.abc import Sequence
    from collections.abc import Set as AbstractSet

    from canopy.core import epic_changes, records
    from canopy.core.context import Context

CLI: Final = "cli"
#: How much of an epic's text `canopy epic list` shows on its line.
LIST_TEXT: Final = 80


@click.group("epic")
def epic_group() -> None:
    """Hand canopy work that spans several tickets, and say which tickets are its members (DESIGN §43)."""


@epic_group.command("submit")
@click.argument("text", metavar="TEXT")
@click.option(
    "--repo",
    "repos",
    type=REPO,
    multiple=True,
    help="A repository its plan reads; repeat for each. Required when the workspace has several.",
)
@click.option(
    "--project",
    metavar="KEY",
    help="The tracker project its tickets are filed in. By default the tracker epic's, or none without one.",
)
@click.option(
    "--tracker-epic",
    metavar="KEY",
    help="The epic in your tracker this one is for: its plan reads its title and description, and its tickets are put "
    "to you as suggestions, none a member until you add it.",
)
@click.option(
    "--member",
    "members",
    metavar="KEY",
    multiple=True,
    help="A ticket already in flight that becomes a member as the epic is recorded; repeat for each.",
)
@click.option(
    "--branch",
    "branches",
    metavar="[REPO:]BRANCH",
    multiple=True,
    help="A branch already pushed that its plan reads as work begun; repeat for each. REPO: may be left out when the "
    "epic reads one repository.",
)
@click.option(
    "--pr",
    "prs",
    metavar="URL",
    multiple=True,
    help="A merged PR its plan reads as work done; repeat for each.",
)
@click.pass_context
def cmd_epic_submit(  # noqa: PLR0917  (click passes each option)
    click_ctx: click.Context,
    text: str,
    repos: tuple[str, ...],
    project: str | None,
    tracker_epic: str | None,
    members: tuple[str, ...],
    branches: tuple[str, ...],
    prs: tuple[str, ...],
) -> int:
    """Submit TEXT, the epic's goal in your own words, or read it from stdin when TEXT is `-`.

    An epic may begin from work already under way: its tickets in flight (--member), which become its members, and the
    branches and merged PRs its plan reads (--branch, --pr), so its plan writes down the design that is there.
    `canopy epic add epic:N KEY` makes a ticket one of its members later. Membership authorizes no work on it: a member
    is worked once it is labeled or started, as any ticket is. A tracker's epic or parent link never makes a ticket a
    member. `canopy show epic:N` shows it and its members.
    """
    try:
        # Before stdin is read: inside a run, it would wait on whatever the agent left open.
        conversation.check_operator()
    except conversation.Refused as r:
        raise CliError(f"epic submit refused ({r.guard}): {r.reason}") from None
    body = sys.stdin.read() if text == "-" else text
    ctx = open_context(click_ctx)
    try:
        found = epics.submit(
            ctx.conn,
            ctx.workspace,
            body,
            repos=repos,
            project=project,
            tracker_epic=tracker_epic,
            channel=CLI,
            begun_from=epics.BegunFrom(
                members=members,
                bound=ctx.config.policy.max_epic_tickets,
                branches=[_branch(b) for b in branches],
                prs=prs,
            ),
        )
    except conversation.Refused as r:
        raise CliError(f"epic submit refused ({r.guard}): {r.reason}") from None
    names = epics.repos_of(ctx.conn, found.id)
    logs.for_tick(None).info("epic submitted", extra={"epic": found.id, "channel": CLI})
    click.echo(f"Submitted epic:{found.id}, over {', '.join(names)}.")
    held = [m.ticket_key for m in epics.members_of(ctx.conn, found.id)]
    if held:
        click.echo(f"Its members: {', '.join(held)}.")
    sources = epics.sources_of(ctx.conn, found.id)
    if sources:
        click.echo(
            f"Its plan reads {len(sources)} {'branch or PR' if len(sources) == 1 else 'branches and PRs'} begun.",
        )
    click.echo(f"`canopy epic add epic:{found.id} KEY` makes a ticket one of its members.")
    return 0


def _branch(value: str) -> tuple[str, str]:
    """Read `--branch`'s `REPO:BRANCH`, or a bare `BRANCH`, whose repository is then left for the epic's one.

    Returns:
        The repository, empty when left out, and the branch.
    """
    repo, colon, branch = value.partition(":")
    return (repo, branch) if colon else ("", value)


@epic_group.command("list")
@click.pass_context
def cmd_epic_list(click_ctx: click.Context) -> int:
    """List your epics, the newest first, each with how many members it has, and whether you stopped it."""
    ctx = open_context(click_ctx)
    found = epics.every(ctx.conn)
    for epic in found:
        text = one_line(epic.text)
        cut = f"{text[:LIST_TEXT]}..." if len(text) > LIST_TEXT else text
        held = len(epics.members_of(ctx.conn, epic.id))
        stopped = "  stopped" if epic.stopped_at is not None else ""
        click.echo(f"epic:{epic.id}  {held} members{stopped}  {age(epic.submitted_at)}  {cut}")
    if not found:
        click.echo("No epics yet: `canopy epic submit TEXT` hands canopy one.")
    return 0


@epic_group.command("add")
@click.argument("ref", metavar="epic:N")
@click.argument("keys", metavar="KEY...", nargs=-1, required=True)
@click.option(
    "--entry",
    "entries",
    metavar="B<n>",
    multiple=True,
    help="An entry of the approved plan's breakdown each KEY fulfils; repeat for each. Replaces their entries.",
)
@click.option("--no-entry", is_flag=True, help="Register each KEY against no entry: a ticket the plan did not foresee.")
@click.pass_context
def cmd_epic_add(
    click_ctx: click.Context,
    ref: str,
    keys: tuple[str, ...],
    entries: tuple[str, ...],
    *,
    no_entry: bool,
) -> int:
    """Make each ticket KEY a member of epic epic:N: every one, or none if one is refused.

    A ticket is a member of one epic at most, and an epic holds at most policy.max_epic_tickets.
    Membership authorizes no work: a member is worked once it is labeled or started, as any ticket is. With --entry,
    each KEY is registered against those entries of the approved plan's breakdown, in place of any it had: the plan
    is approved first, then its tickets filed and registered as you choose. Without it, a member keeps its entries.
    """
    if entries and no_entry:
        raise click.UsageError("--entry names the entries each KEY fulfils, and --no-entry none; pass one")
    epic_id = _epic(ref, "add")
    ctx = open_context(click_ctx)
    try:
        done = epics.add(
            ctx.conn,
            epic_id,
            keys,
            bound=ctx.config.policy.max_epic_tickets,
            channel=CLI,
            entries=entries if entries or no_entry else None,
            state_dir=ctx.state_dir,
        )
    except conversation.Refused as r:
        raise CliError(f"epic add refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "epic members added",
        extra={"epic": epic_id, "keys": list(done.added), "channel": CLI},
    )
    if done.added:
        click.echo(f"Added {', '.join(done.added)} to epic:{epic_id}.")
    if done.already:
        click.echo(f"Already members: {', '.join(done.already)}.")
    if done.entries is not None:
        named = ", ".join(sorted(done.entries, key=lambda e: int(e[1:]))) or "no entry"
        click.echo(f"Registered {', '.join(keys)} against {named}.")
    return 0


@epic_group.command("remove")
@click.argument("ref", metavar="epic:N")
@click.argument("keys", metavar="KEY...", nargs=-1, required=True)
@click.pass_context
def cmd_epic_remove(click_ctx: click.Context, ref: str, keys: tuple[str, ...]) -> int:
    """End each ticket KEY's membership of epic epic:N: every one, or none if one is not a member.

    The ticket and its work are left as they are.
    """
    epic_id = _epic(ref, "remove")
    ctx = open_context(click_ctx)
    try:
        removed = epics.remove(ctx.conn, epic_id, keys, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"epic remove refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "epic members removed",
        extra={"epic": epic_id, "keys": removed, "channel": CLI},
    )
    click.echo(f"Removed {', '.join(removed)} from epic:{epic_id}.")
    return 0


@epic_group.command("revise")
@click.argument("ref", metavar="epic:N")
@click.pass_context
def cmd_epic_revise(click_ctx: click.Context, ref: str) -> int:
    """Ask epic epic:N's planner to bring its plan up to date with what merged and what was found (DESIGN §43).

    Writes your message to the epic for you, naming each member's PR merged since you approved its plan and the
    findings still open: the next tick starts its plan run, which reads the merged work and proposes a revision where
    the plan is behind it. The revision waits on your approval, as any plan does.
    """
    epic_id = _epic(ref, "revise")
    ctx = open_context(click_ctx)
    if epics.get(ctx.conn, epic_id) is None:
        raise CliError(f"epic revise refused (unknown_epic): canopy has no epic:{epic_id}")
    asked = epic_merges.revision_ask(ctx.conn, epic_id)
    if asked is None:
        raise CliError(
            f"epic revise refused (nothing_new): nothing merged since you approved epic:{epic_id}'s plan, and no "
            f"finding is open; `canopy reply epic:{epic_id}` asks for any other change",
        )
    subject = conversation.Ref(conversation.EPIC, str(epic_id))
    try:
        recorded = conversation.reply(ctx.conn, subject, asked, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"epic revise refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("epic revision asked", extra={"epic": epic_id, "message_id": recorded.message_id})
    click.echo(f"Recorded message {recorded.message_id} on epic:{epic_id}, asking for a revision:")
    for line in asked.splitlines():
        click.echo(f"    {line}" if line else "")
    replied(ctx, epic_id)
    return 0


@epic_group.command("review")
@click.argument("ref", metavar="epic:N")
@click.option("--notes", metavar="TEXT", help="What the reviewer should look at most, your words to it.")
@click.option("--withdraw", is_flag=True, help="Withdraw the ask.")
@click.pass_context
def cmd_epic_review(click_ctx: click.Context, ref: str, notes: str | None, *, withdraw: bool) -> int:
    """Ask for one review of every member's merged PRs together, read with epic epic:N's plan (DESIGN §43).

    It looks for defects at the seams between members that no PR's own review saw. Asked only once every member's
    PRs have merged. The ask is recorded and no tick starts a review for it yet: the review run is not built (ROADMAP,
    deferred). Its findings will stay in canopy, on the epic, and nothing is posted.
    """
    epic_id = _epic(ref, "review")
    if withdraw and notes is not None:
        raise CliError("epic review refused (bad_option): --withdraw takes no --notes")
    ctx = open_context(click_ctx)
    if withdraw:
        try:
            ended = epic_reviews.withdraw(ctx.conn, epic_id)
        except conversation.Refused as r:
            raise CliError(f"epic review refused ({r.guard}): {r.reason}") from None
        logs.for_tick(None).info("epic review withdrawn", extra={"epic": epic_id, "request": ended.id})
        click.echo(f"Withdrew the close-out review of epic:{epic_id}.")
        return 0
    try:
        asked = epic_reviews.ask(ctx.conn, epic_id, notes=notes, channel=CLI)
    except conversation.Refused as r:
        raise CliError(f"epic review refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "epic review asked",
        extra={"epic": epic_id, "request": asked.id, "channel": CLI},
    )
    click.echo(f"Asked for a close-out review of epic:{epic_id}: recorded, and no tick starts it yet (not built).")
    return 0


def show(ctx: Context, epic_id: int) -> None:
    """Print epic `epic_id`: its text, repositories, project, tracker epic, members, attachments, and plan.

    Raises:
        CliError: canopy has no such epic.
    """
    found = epics.get(ctx.conn, epic_id)
    if found is None:
        raise CliError(f"canopy has no epic:{epic_id}")
    click.echo(f"epic:{found.id}: submitted {age(found.submitted_at)} ago via {found.channel}")
    if found.stopped_at is not None:
        click.echo(f"  stopped {age(found.stopped_at)} ago: no plan run of it starts again")
    click.echo(f"  repositories {', '.join(epics.repos_of(ctx.conn, found.id))}")
    click.echo(f"  project {found.project}" if found.project else "  no project: it files no tickets")
    if found.tracker_epic:
        click.echo(f"  tracker epic {found.tracker_epic}: its tickets are suggestions, none a member until you add it")
        read = epics.tracker_epic_text(ctx.state_dir, found.id) is not None
        click.echo(f"    {'its plan runs read its text' if read else 'its text not read yet: the next plan run asks'}")
    click.echo("\nText:")
    for line in printable(found.text).splitlines():
        click.echo(f"    {line}")
    members = epics.members_of(ctx.conn, found.id)
    bound = ctx.config.policy.max_epic_tickets
    click.echo(f"\nMembers ({len(members)} of at most {bound}):")
    for member in members:
        fulfils = ", ".join(epics.entries_of(ctx.conn, member.id)) or "no entry"
        # The ids changes of the plan reached it by, which its work has not taken in yet (DESIGN §43).
        changed = f"  changed since: {', '.join(member.changed_ids.split())}" if member.changed_ids else ""
        click.echo(
            f"  {member.ticket_key}  {fulfils}  added {age(member.added_at)} ago via {member.added_channel}{changed}",
        )
    if not members:
        click.echo(f"  none yet: `canopy epic add epic:{found.id} KEY` adds one")
    sources = epics.sources_of(ctx.conn, found.id)
    if sources:
        # Read by its plan runs as work begun, data (DESIGN §43).
        click.echo("\nBegun from:")
        for source in sources:
            where = f"{source.repo}:" if source.repo is not None else ""
            click.echo(f"  {source.kind} {where}{printable(source.ref)}")
    # Read by its plan runs and every run of its members (DESIGN §22, §43).
    attachments_cli.listed(ctx, conversation.Ref(conversation.EPIC, str(found.id)))
    _show_plan(ctx, found)
    _show_findings(ctx, found.id)
    _show_close_out(ctx, found.id)


def _show_plan(ctx: Context, epic: records.Epic) -> None:
    """Print the epic's plan runs, each with how it ended, and its current plan's status and file (DESIGN §43)."""
    epic_id = epic.id
    runs = epic_runs.runs_of(ctx.conn, epic_id)
    click.echo(f"\nPlan runs ({len(runs)} of at most {epic_runs.limit(ctx.conn, ctx.config, epic_id)}):")
    for run in runs:
        said = ""
        if run.result_json:
            result = json.loads(run.result_json)
            said = one_line(str(result.get("harness") or result.get("question") or result.get("summary") or ""))
        click.echo(f"  {run.id}  {run.status}  {age(run.started_at)} ago" + (f"  {printable(said)}" if said else ""))
    if not runs:
        click.echo("  none yet: the next tick starts one" if epic.stopped_at is None else "  none")
    plan = epics.current_plan(ctx.conn, epic_id)
    if plan is None:
        return
    path = epics.plan_path(ctx.state_dir, epic_id, plan.run_id)
    reading = plans.read(path)
    where = path if reading.text is not None else f"{path} ({reading.problem})"
    click.echo(f"\nPlan: {plan.status}, written {age(plan.created_at)} ago by run {plan.run_id}\n  {where}")
    if plan.status is PlanStatus.PROPOSED and epic.stopped_at is None:
        click.echo(
            f"  `canopy plan epic:{epic_id} --approve` approves it; `canopy reply epic:{epic_id}` asks",
        )
        click.echo("  for changes.")
    _show_breakdown(ctx, epic_id)


def _show_findings(ctx: Context, epic_id: int) -> None:
    """Print what its members' runs found its approved plan could not hold, until a revision is approved (§43)."""
    found = epic_findings.open_of(ctx.conn, epic_id)
    if not found:
        return
    click.echo(f"\nFindings against the approved plan ({len(found)}), which its next plan run reads:")
    for f in found:
        mark = " (provisional)" if f.provisional else ""
        click.echo(f"  {f.ref}{mark}  {f.ticket_key} run {f.run_id}  {age(f.at)} ago: {printable(f.why)}")
    click.echo(f"  `canopy reply epic:{epic_id}` asks for a revised plan; approving one settles them.")


def _show_close_out(ctx: Context, epic_id: int) -> None:
    """Print the operator's latest ask for the epic's close-out review, if they made one (DESIGN §43)."""
    asked = epic_reviews.requests_of(ctx.conn, epic_id)
    if not asked:
        return
    latest = asked[0]
    click.echo(f"\nClose-out review: asked {age(latest.asked_at)} ago via {latest.asked_channel}")
    if latest.withdrawn_at is not None:
        click.echo(f"  withdrawn {age(latest.withdrawn_at)} ago")
    elif latest.run_id is None:
        click.echo(f"  recorded, no tick starts it yet; `canopy epic review epic:{epic_id} --withdraw` withdraws it")
    else:
        click.echo(f"  run {latest.run_id}")
    if latest.notes:
        click.echo("  Notes:")
        for line in printable(latest.notes).splitlines():
            click.echo(f"    {line}")


def _show_breakdown(ctx: Context, epic_id: int) -> None:
    """Print each entry of the approved plan's breakdown with the members that fulfil it, or none yet (DESIGN §43)."""
    try:
        outline = epics.approved_outline(ctx.conn, ctx.state_dir, epic_id)
    except conversation.Refused as r:
        click.echo(f"\nBreakdown: cannot be read ({r.reason})")
        return
    if outline is None:
        return
    fulfilling: dict[str, list[str]] = {}
    for member in epics.members_of(ctx.conn, epic_id):
        for entry in epics.entries_of(ctx.conn, member.id):
            fulfilling.setdefault(entry, []).append(member.ticket_key)
    left = sum(1 for e in outline.entries if e not in fulfilling)
    click.echo(f"\nBreakdown of the approved plan ({left} of {len(outline.entries)} with no member yet):")
    for entry in outline.entries.values():
        members = ", ".join(fulfilling.get(entry.id, [])) or "none yet"
        trivial = "  trivial" if entry.trivial is not None else ""
        sketched = "  not yet designed" if not entry.designed else ""
        click.echo(f"  {entry.id}. {printable(one_line(entry.title))}  {members}{trivial}{sketched}")
    if outline.provisional:
        # A finding against one is expected news, as the work teaches it (DESIGN §43).
        click.echo(f"  Provisional contracts: {', '.join(epic_outline.ordered(outline.provisional))}")
    # A registration names the plan approved when it was made; a later approval may have dropped its entry.
    gone = sorted(
        f"{key} ({entry})" for entry, keys in fulfilling.items() if entry not in outline.entries for key in keys
    )
    if gone:
        click.echo(f"  Registered against entries the approved plan no longer holds: {', '.join(gone)}")


def stop(ctx: Context, epic_id: int, *, now: bool) -> int:
    """Stop epic `epic_id`: no tick plans it again, its members are left alone, and `now` ends its running plan run.

    Returns:
        0, once it has said what it did.

    Raises:
        CliError: the stop was refused.
    """
    try:
        stopped = epics.stop(ctx.conn, epic_id)
    except conversation.Refused as r:
        raise CliError(f"stop refused ({r.guard}): {r.reason}") from None
    log = logs.for_tick(None)
    log.info("epic stopped", extra={"epic": epic_id, "now": now, "channel": CLI})
    if stopped.already:
        click.echo(f"epic:{epic_id} was already stopped.")
    else:
        click.echo(f"epic:{epic_id} is stopped; no plan run of it starts again. Its members are left as they are.")
    run = stopped.running
    if run is None:
        return 0
    if not now:
        click.echo(f"Its plan run {run.id} is still working and will finish; --now ends it.")
    else:
        match epic_runs.stop_now(ctx, run, log):
            case ending.Ending.ENDED:
                click.echo(f"Its plan run {run.id} was ended and its slots returned.")
            case ending.Ending.KEPT:
                click.echo(f"Its plan run {run.id} was ended, but a slot it held was not returned; {ending.KEPT_NOTE}")
            case ending.Ending.GONE:
                click.echo(f"Its plan run {run.id} had already ended.")
            case _ as unreachable:
                assert_never(unreachable)
    return 0


def replied(ctx: Context, epic_id: int) -> None:
    """Say what a reply to epic `epic_id` starts: its next plan run, at the next tick or after its run."""
    runs = epic_runs.runs_of(ctx.conn, epic_id)
    if len(runs) >= epic_runs.limit(ctx.conn, ctx.config, epic_id):
        click.echo(
            f"It has had {len(runs)} plan runs, its limit; none starts for this reply until you allow another with "
            f"{epic_runs.grant_hint(epic_id)}.",
        )
    elif any(r.status is RunStatus.RUNNING for r in runs):
        click.echo("Its plan run is still working; the first tick after it ends starts the next, with your reply.")
    else:
        click.echo("The next tick starts its next plan run, which reads your reply.")


def grant(ctx: Context, epic_id: int, *, runs: int) -> None:
    """Allow epic `epic_id` `runs` more plan runs, and say its limit now and what starts the next (DESIGN §22, §43).

    Raises:
        CliError: the grant was refused.
    """
    try:
        granted = epic_runs.grant(ctx.conn, ctx.config, epic_id, runs=runs)
    except conversation.Refused as r:
        raise CliError(f"grant refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("epic plan runs granted", extra={"epic": epic_id, "runs": runs, "channel": CLI})
    click.echo(f"epic:{epic_id} has had {granted.runs} plan runs, and may now have {granted.limit}.")
    if any(e.id == epic_id for e in epic_runs.due(ctx.conn, ctx.config.policy.max_plan_attempts)):
        click.echo("The next tick starts its next plan run.")
    elif any(r.status is RunStatus.RUNNING for r in epic_runs.runs_of(ctx.conn, epic_id)):
        click.echo("Its plan run is still working; a reply newer than it starts the next once it ends.")
    else:
        click.echo(f"`canopy reply epic:{epic_id}` asks for its next plan run; a grant alone starts none.")


def approve(ctx: Context, epic_id: int, *, keep: AbstractSet[str] | None = frozenset()) -> None:
    """Approve epic `epic_id`'s waiting plan as its file stands, and say what it changed and why (DESIGN §43).

    Each id it changed is shown with the findings against it that the approval settles. `keep` names the members whose
    approved plans it keeps as they are, None for every one the change holds.

    Raises:
        CliError: canopy has no such epic, or refused the approval.
    """
    if epics.get(ctx.conn, epic_id) is None:
        raise CliError(f"canopy has no epic:{epic_id}")
    repos = frozenset(epics.repos_of(ctx.conn, epic_id))
    # Read before the approval, which settles them.
    found = epic_findings.open_of(ctx.conn, epic_id)
    try:
        done = epics.approve(
            ctx.conn,
            ctx.state_dir,
            epic_id,
            repos=repos,
            channel=CLI,
            dispatch_lock=ctx.dispatch_lock_path,
            event=outbox.epic_changed(ctx.config),
            keep=keep,
        )
    except conversation.Refused as r:
        raise CliError(f"plan refused ({r.guard}): {r.reason}") from None
    except plans.PlanFileError as e:
        raise CliError(f"plan refused (unwritable): {e}") from None
    logs.for_tick(None).info("epic plan approved", extra={"epic": epic_id, "plan": done.plan.id})
    click.echo(f"Approved epic:{epic_id}'s plan, written by run {done.plan.run_id}.")
    if done.change is not None:
        _show_change(done.change, found)
    if found:
        click.echo(f"Settled {len(found)} {'finding' if len(found) == 1 else 'findings'} against the plan before.")
    _show_reached(done.reached, kept=done.kept)
    unmatched = sorted(k for k in keep or () if k not in done.kept)
    if unmatched:
        click.echo(f"Kept nothing for {', '.join(unmatched)}: the change held no approved plan of it.")
    for key, entries in done.registered.items():
        click.echo(f"Registered {key} against {', '.join(epic_outline.ordered(entries))}, as the plan names it.")


def _show_change(change: epic_outline.Change, found: Sequence[records.EpicFinding]) -> None:
    """Print what an approval changed by id, and for each id the findings against it, `found`, that it answers."""
    for word, ids in (("added", change.added), ("removed", change.removed), ("changed", change.changed)):
        if ids:
            click.echo(f"  {word}: {', '.join(epic_outline.ordered(ids))}")
    for ref in epic_outline.ordered(change.ids()):
        causes = [f"{f.ticket_key} run {f.run_id}" for f in found if f.ref == ref]
        if causes:
            click.echo(f"  {ref} answers the findings of {', '.join(causes)}")


def _show_reached(reached: epic_changes.Reached, *, kept: Sequence[str] = ()) -> None:
    """Print the members a change of the epic's plan reached, each way, and those whose plans it kept (§43)."""
    held = [k for k in reached.held if k not in kept]
    for what, keys in (
        ("Plans superseded as stale, to be planned again", reached.stale),
        ("Implements held until you approve the plan again or ask for a new one (epic_changed)", held),
        (
            "Approved plans kept, approved again as `canopy plan KEY --approve` does, their implements free",
            kept,
        ),
        ("Left as they are, each told at its next run", reached.told),
    ):
        if keys:
            click.echo(f"{what}: {', '.join(keys)}")


def _epic(ref: str, verb: str) -> int:
    """The epic `ref` names, `epic:N`.

    Returns:
        Its id.

    Raises:
        CliError: `ref` is not an epic's reference.
    """
    try:
        subject = conversation.parse_ref(ref)
    except conversation.Refused as r:
        raise CliError(f"epic {verb} refused ({r.guard}): {r.reason}") from None
    if subject.kind != conversation.EPIC:
        raise CliError(f"epic {verb} refused (bad_ref): {ref} is a {subject.kind}; name an epic, epic:N")
    return int(subject.id)
