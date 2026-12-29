"""`canopy exploration`: the operator's explorations (DESIGN §47), and how `show`, `reply`, and `stop` treat one.

Opening one, editing it and setting its budget write through `canopy.core.explorations`, and advice through
`canopy.core.conversation`, each refusing inside canopy's own ticks and runs (`inside_run`): only the operator hands
canopy a question, its sources, its budget, or their advice on it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

import click

from canopy.cli.common import CliError, leave_the_tick, open_context
from canopy.core import (
    chore_runs,
    conversation,
    db,
    exploration_age,
    exploration_brief,
    exploration_budget,
    exploration_files,
    exploration_result,
    exploration_rounds,
    exploration_versions,
    explorations,
    run_spans,
)
from canopy.core.items import age
from canopy.core.vocab import ChoreRunStatus, ExplorationSourceKind, ExplorationStatus, RoundOutcome
from canopy.explorations import round as exploration_round
from canopy.infra import logs
from canopy.infra.text import one_line, printable

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from canopy.core import records
    from canopy.core.context import Context
    from canopy.core.exploration_result import Decision

#: How much of an exploration's question `canopy exploration list` shows on its line.
LIST_TEXT: Final = 80
#: Keep a large source short until the operator asks for all the names.
SAMPLE: Final = 3


@click.group("exploration")
def exploration_group() -> None:
    """Have canopy work on a question for weeks, from sources you name, and list what you asked (DESIGN §47)."""


@exploration_group.command("open")
@click.argument("question", metavar="PROMPT")
@click.option("--scope", is_flag=True, help="Draft the question and stopping rule first. Automatic without sources.")
@click.option(
    "--source",
    "sources",
    multiple=True,
    metavar="NAME=PATH",
    help="Propose a file, directory or HTTPS address under the name a round cites it by.",
)
@click.option(
    "--fresh",
    multiple=True,
    metavar="NAME=30d",
    help="Suggest an update when a file of this source is older than this many days. Repeat per source.",
)
@click.option(
    "--every",
    default=explorations.cadence(explorations.DEFAULT_EVERY_MINUTES),
    show_default=True,
    metavar="DURATION",
    help="Its cadence, such as 90m, 12h, 1d, or 1w: a round is due this long after the one before it started.",
)
@click.option(
    "--rounds",
    type=int,
    default=explorations.DEFAULT_ROUNDS,
    show_default=True,
    metavar="N",
    help="Its budget: the most rounds it runs.",
)
@click.option("--usd", type=float, metavar="DOLLARS", help="Its budget in dollars. No limit in dollars by default.")
@click.option("--until", metavar="TEXT", help="When it is done, in your words: its stopping rule.")
@click.pass_context
def cmd_exploration_open(  # noqa: PLR0917  (click passes each option)
    click_ctx: click.Context,
    question: str,
    scope: bool,  # noqa: FBT001  (click option)
    sources: tuple[str, ...],
    fresh: tuple[str, ...],
    every: str,
    rounds: int,
    usd: float | None,
    until: str | None,
) -> int:
    """Open an exploration from PROMPT, or read from stdin when PROMPT is `-`.

    Each round reads the sources as data, tests an idea against them, and revises a brief: what it thinks
    now, the candidates with the evidence for and against each, the open questions, and the dead ends. It writes
    nothing but that brief. `canopy show exploration:N` shows where it stands, and `canopy stop exploration:N` ends it.

    Advice (`canopy reply exploration:N TEXT`) makes the next round due now, or after the running round,
    without waiting for the --every interval. It takes the oldest 20 messages and counts against the budget.
    When a question waits, use the --question-id shown by `canopy show exploration:N`.
    """
    try:
        # Before stdin is read: inside a run, it would wait on whatever the agent left open.
        conversation.check_operator()
    except conversation.Refused as r:
        raise CliError(f"exploration open refused ({r.guard}): {r.reason}") from None
    asked = sys.stdin.read() if question == "-" else question
    ctx = open_context(click_ctx)
    try:
        opened = explorations.open_(
            ctx.conn,
            asked,
            scope=scope,
            sources=[_resolved(explorations.parse_source(s)) for s in sources],
            fresh=fresh,
            every_minutes=explorations.parse_every(every),
            max_rounds=rounds,
            max_cost_usd=usd,
            until=until,
        )
    except conversation.Refused as r:
        raise CliError(f"exploration open refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info("exploration opened", extra={"exploration": opened.id, "channel": opened.channel})
    names = ", ".join(s.name for s in explorations.sources_of(opened))
    next_step = f", proposed {names}. Decide in the web UI." if names else "."
    click.echo(f"{_ref(opened.id)} opened: {_pace(opened)}{next_step}")
    if scope or not names:
        click.echo("The first round drafts the question and stopping rule for you to accept in the web UI.")
    if ctx.config.capacity.max_explorations == 0:
        click.echo("capacity.max_explorations is 0, so no tick starts a round until you raise it.")
    return 0


@exploration_group.command("add")
@click.argument("ref")
@click.argument("source", metavar="NAME=PATH_OR_URL")
@click.option("--why", required=True, help="Why the exploration needs it.")
@click.pass_context
def cmd_exploration_add(click_ctx: click.Context, ref: str, source: str, why: str) -> None:
    """Propose one more source. Decide on it in the web UI."""
    try:
        conversation.check_operator()
        ctx = open_context(click_ctx)
        made = explorations.propose(
            ctx.conn,
            _exploration(ref, "add"),
            _resolved(explorations.parse_source(source)),
            reason=why,
        )
    except conversation.Refused as r:
        raise CliError(f"exploration add refused ({r.guard}): {r.reason}") from None
    click.echo(f"Proposed {made.name}. Decide in the web UI.")


@exploration_group.command("edit")
@click.argument("ref")
@click.option("--question", metavar="TEXT", help="Replace the question. Use - to read it from stdin.")
@click.option("--until", metavar="TEXT", help="Replace the stopping rule.")
@click.option("--clear-until", is_flag=True, help="Remove the stopping rule.")
@click.pass_context
def cmd_exploration_edit(
    click_ctx: click.Context,
    ref: str,
    question: str | None,
    until: str | None,
    *,
    clear_until: bool,
) -> int:
    """Change the question, stopping rule or both on exploration:N. Show keeps the earlier wording.

    Like advice, this makes a round due within the same budget and reopens stuck or done work. A running
    round finishes on its old wording. A stop is final.
    """
    exploration_id = _exploration(ref, "edit")
    try:
        conversation.check_operator()
        ctx = open_context(click_ctx)
        found = explorations.edit(
            ctx.conn,
            exploration_id,
            question=sys.stdin.read() if question == "-" else question,
            until=until,
            clear_until=clear_until,
        )
    except conversation.Refused as r:
        raise CliError(f"exploration edit refused ({r.guard}): {r.reason}") from None
    click.echo(f"{_ref(found.id)} edited. Its rounds, brief and budget stay.")
    if found.status is ExplorationStatus.SPENT:
        click.echo("Its budget is spent. The new wording waits until you raise the budget.")
    elif running := explorations.running_round(ctx.conn, found.id):
        click.echo(f"Round {running.n} finishes on the old wording. The next round is due right after it.")
    else:
        click.echo("A round is due now on the new wording.")
    return 0


@exploration_group.command("files")
@click.argument("ref")
@click.option("--round", "number", type=click.IntRange(1, explorations.MAX_ROUNDS), help="Round (default latest).")
@click.option("--source", help="Show only this named source.")
@click.option("--all", "all_files", is_flag=True, help="List every recorded path in each group.")
@click.pass_context
def cmd_exploration_files(
    click_ctx: click.Context,
    ref: str,
    number: int | None,
    source: str | None,
    *,
    all_files: bool,
) -> int:
    """Show which files a round of exploration:N was given, which it reported using and what was left out.

    Reads only the journal. It never marks the brief read. A skipped directory counts as one entry.
    """
    exploration_id = _exploration(ref, "files")
    conn = open_context(click_ctx).conn
    with db.read_snapshot(conn):
        if explorations.get(conn, exploration_id) is None:
            raise CliError(f"canopy has no {_ref(exploration_id)}")
        if number is None:
            found = explorations.latest_round(conn, exploration_id)
            if found is None:
                click.echo(f"{_ref(exploration_id)} has no round yet.")
                return 0
        else:
            found = exploration_files.by_number(conn, exploration_id, number)
            if found is None:
                raise CliError(f"{_ref(exploration_id)} has no round {number}")
        files = exploration_files.files_of(conn, found)
    if source is not None:
        files = [s for s in files if s.name == source]
        if not files:
            raise CliError(f"round {found.n} has no record of source {one_line(source)!r}")
    click.echo(f"{_ref(exploration_id)}  round {found.n}  {found.outcome or 'running'}")
    if not files:
        click.echo("No source snapshot recorded.")
    for group in files:
        _show_files(group, all_files=all_files)
    return 0


@exploration_group.command("list")
@click.pass_context
def cmd_exploration_list(click_ctx: click.Context) -> int:
    """List your explorations, the newest first: where each stands, what it has used, and its brief's version.

    A `*` after the version marks a brief with a version you have not read.
    """
    ctx = open_context(click_ctx)
    found = explorations.every(ctx.conn)
    for exploration in found:
        used = exploration_budget.spent(ctx.conn, exploration.id)
        version = explorations.newest_version(ctx.conn, exploration.id)
        brief = f"v{version}{'*' if version > exploration.seen_version else ''}" if version else "no brief"
        text = one_line(exploration.question)
        wait = explorations.waiting(ctx.conn, exploration.id)
        cut = f"{text[:LIST_TEXT]}..." if len(text) > LIST_TEXT else text
        click.echo(
            f"{_ref(exploration.id)}  {wait or exploration.status}  {used.rounds}/{exploration.max_rounds} rounds  "
            f"${used.cost_usd:.2f}  {brief}  {age(exploration.opened_at)}  {cut}",
        )
    if not found:
        click.echo("No explorations yet: `canopy exploration open QUESTION --source NAME=PATH` opens one.")
    return 0


@exploration_group.command("fresh")
@click.argument("ref", metavar="exploration:N")
@click.argument("settings", nargs=-1, required=True, metavar="NAME=30d|off ...")
@click.pass_context
def cmd_exploration_fresh(click_ctx: click.Context, ref: str, settings: tuple[str, ...]) -> int:
    """Set a source's reminder, e.g. notes=30d, or clear it with notes=off. No round starts for it."""
    return _reminders(click_ctx, ref, settings, snooze=False)


@exploration_group.command("snooze")
@click.argument("ref", metavar="exploration:N")
@click.argument("settings", nargs=-1, required=True, metavar="NAME=7d ...")
@click.pass_context
def cmd_exploration_snooze(click_ctx: click.Context, ref: str, settings: tuple[str, ...]) -> int:
    """Put off a source's reminder for this copy, e.g. notes=7d for one week."""
    return _reminders(click_ctx, ref, settings, snooze=True)


def _reminders(click_ctx: click.Context, ref: str, settings: tuple[str, ...], *, snooze: bool) -> int:
    verb = "snooze" if snooze else "fresh"
    exploration_id = _exploration(ref, verb)
    ctx = open_context(click_ctx)
    try:
        explorations.set_fresh(ctx.conn, exploration_id, settings, snooze=snooze)
    except conversation.Refused as r:
        raise CliError(f"exploration {verb} refused ({r.guard}): {r.reason}") from None
    action = "snoozed" if snooze else "set"
    click.echo(f"{ref} source reminders {action}: {', '.join(settings)}.")
    return 0


@exploration_group.command("budget")
@click.argument("ref", metavar="exploration:N")
@click.option("--rounds", type=int, metavar="N", help="The most rounds it runs, those it has run among them.")
@click.option("--usd", type=float, metavar="DOLLARS", help="The most dollars its rounds may cost, in all.")
@click.pass_context
def cmd_exploration_budget(click_ctx: click.Context, ref: str, rounds: int | None, usd: float | None) -> int:
    """Set exploration exploration:N's budget of rounds, of dollars, or both.

    One whose budget was spent is open again once the new budget is more than it has used, and an open one is spent
    once the new budget is no more than that.
    """
    exploration_id = _exploration(ref, "budget")
    ctx = open_context(click_ctx)
    try:
        budgeted = explorations.set_budget(ctx.conn, exploration_id, max_rounds=rounds, max_cost_usd=usd)
    except conversation.Refused as r:
        raise CliError(f"exploration budget refused ({r.guard}): {r.reason}") from None
    found = budgeted.exploration
    logs.for_tick(None).info(
        "exploration budget set",
        extra={"exploration": found.id, "max_rounds": found.max_rounds, "max_cost_usd": found.max_cost_usd},
    )
    click.echo(f"{_ref(found.id)}'s budget is {_budget(found, exploration_budget.spent(ctx.conn, found.id))}.")
    if budgeted.reopened:
        click.echo("It is open again.")
    elif budgeted.spent is not None:
        click.echo("That is spent: no round starts until the budget is more than it has used.")
    return 0


@exploration_group.command("brief")
@click.argument("ref", metavar="exploration:N")
@click.option("--version", type=int, metavar="N", help="An earlier version of it, by its number. Marks nothing read.")
@click.option("--peek", is_flag=True, help="Read the newest version without marking it read.")
@click.pass_context
def cmd_exploration_brief(click_ctx: click.Context, ref: str, version: int | None, *, peek: bool) -> int:
    """Print exploration exploration:N's brief: what it thinks now, its candidates, open questions, and dead ends.

    Reading the newest version marks it read, so `canopy show` then says what changed since; `--peek` and
    `--version` mark nothing.
    """
    exploration_id = _exploration(ref, "brief")
    ctx = open_context(click_ctx)
    found = explorations.get(ctx.conn, exploration_id)
    if found is None:
        raise CliError(f"canopy has no {_ref(exploration_id)}")
    marks = version is None and not peek
    try:
        read = explorations.mark_read if marks else explorations.newest_version
        newest = read(ctx.conn, exploration_id)
    except conversation.Refused as r:
        raise CliError(f"exploration brief refused ({r.guard}): {r.reason}; --peek reads it") from None
    if not newest:
        open_ = found.status is ExplorationStatus.OPEN
        click.echo(f"{_ref(exploration_id)} has no brief{' yet: its first round writes one' if open_ else ''}.")
        return 0
    shown = newest if version is None else version
    brief = exploration_versions.at(ctx.conn, exploration_id, shown)
    if brief is None:
        raise CliError(f"{_ref(exploration_id)}'s brief has no version {shown}; its newest is version {newest}")
    marked = ", now marked read" if marks else ""
    click.echo(f"{_ref(exploration_id)}'s brief, version {shown} of {newest}{marked}\n")
    # The brief is a model's text, rendered as text; no character of it moves the cursor.
    ages = exploration_age.citations(ctx.conn, exploration_id, shown, brief, db.parse_time(db.now()).date())
    click.echo(printable(exploration_brief.render(brief, ages=ages)), nl=False)
    return 0


def _show_draft(ctx: Context, found: records.Exploration) -> None:
    draft = explorations.pending_scope(ctx.conn, found.id)
    if draft and draft.round_id:
        click.echo(f"  Draft: {one_line(draft.question or '')}")
        click.echo(f"  Stop when: {one_line(draft.until or '')}")
        click.echo(f"  Missing: {one_line(draft.missing or '')}")


def show(ctx: Context, exploration_id: int) -> None:
    """Print exploration `exploration_id`: where it stands, its question, its sources, each round, and its advice.

    What its brief changed since the version the operator last read is said beneath its question, while one is
    newer. Each word of the operator's advice is shown with the answer a round gave it beneath, or that none has yet.

    Raises:
        CliError: canopy has no such exploration.
    """
    with db.read_snapshot(ctx.conn):
        found = explorations.get(ctx.conn, exploration_id)
        changes = explorations.changes(exploration_id).all(ctx.conn)
        rounds = explorations.rounds_of(ctx.conn, exploration_id)
    if found is None:
        raise CliError(f"canopy has no {_ref(exploration_id)}")
    click.echo(f"{_ref(found.id)}: {found.status}, opened {age(found.opened_at)} ago via {found.channel}")
    if found.status is not ExplorationStatus.OPEN:
        why = f": {one_line(found.status_reason)}" if found.status_reason else ""
        click.echo(f"  {found.status} {age(found.status_at)} ago{why}")
    click.echo(f"  a round every {explorations.cadence(found.every_minutes)}")
    click.echo(f"  budget {_budget(found, exploration_budget.spent(ctx.conn, found.id))}")
    version = explorations.newest_version(ctx.conn, found.id)
    read = f"you have read version {found.seen_version}" if found.seen_version else "you have read none"
    click.echo(f"  brief at version {version}; {read}" if version else "  no brief yet")
    _show_wording(found, changes)
    waiting = exploration_rounds.waiting_question(found, rounds[-1] if rounds else None)
    if waiting is not None:
        who = f"Round {waiting.round}" if waiting.round is not None else "canopy"
        click.echo(f"\n{who} asks: {_whole(waiting.question)}")
        _show_decision(waiting.decision)
        click.echo(f"  Reply with `canopy reply {_ref(found.id)} --question-id {rounds[-1].id} TEXT`.")
    _show_digest(ctx, found)
    if wait := explorations.waiting(ctx.conn, found.id):
        click.echo(f"  {wait} in the web UI")
    _show_draft(ctx, found)
    sources = explorations.resources(ctx.conn, found.id)
    click.echo(f"\nSources ({len(sources)}):")
    summaries = exploration_age.summaries(ctx.conn, found.id, rounds[-1] if rounds else None, db.parse_time(db.now()))
    for source in sources:
        note = f"  {summaries[source.name]}" if source.name in summaries else ""
        click.echo(f"  {source.name}  {printable(source.path)}{note}  {source.state}")
        if source.fetch_note:
            click.echo(f"    {source.fetch_note}  {source.fetched_at or 'never fetched'}  {source.sha256 or ''}")
    click.echo(f"\nRounds ({len(rounds)}):")
    for entry in rounds:
        _show_round(entry, shown=waiting is not None and waiting.round == entry.n)
    if not rounds:
        click.echo("  none yet")
    else:
        click.echo(f"  Files by round: `canopy exploration files {_ref(found.id)} --round N` (--all lists every path)")
    _show_advice(ctx, found, rounds)


def replied(ctx: Context, exploration_id: int) -> None:
    """Say what advice to exploration `exploration_id` does: the round that reads it, or why none does yet.

    It promises a round only to one that is open and within its budget, whatever the reply recorded.
    """
    with db.read_snapshot(ctx.conn):
        found = explorations.get(ctx.conn, exploration_id)
        if found is None:
            return
        used = exploration_budget.spent(ctx.conn, found.id)
        running = explorations.running_round(ctx.conn, found.id)
        pending = len(explorations.pending_advice(ctx.conn, found.id))
    if found.status is ExplorationStatus.SPENT or exploration_budget.over_budget(found, used) is not None:
        click.echo(
            f"Budget spent — {_budget(found, used)}. Your advice waits until you raise it with "
            f"`canopy exploration budget {_ref(found.id)}`.",
        )
        return
    if found.status is not ExplorationStatus.OPEN:
        # Stuck or done still: a reply opens either again, but for a submission sent again once a round answered it.
        return
    if wait := explorations.waiting(ctx.conn, found.id):
        click.echo(f"Advice saved, {wait} in the web UI.")
        return
    number = f"{used.rounds + 1} of {found.max_rounds}"
    if running is None:
        click.echo(f"Round {number} is due now.")
    else:
        click.echo(
            f"Round {running.n} is running. If the exploration stays open, round {number} is due when it finishes.",
        )
    action = "answers your advice"
    if pending > exploration_result.MAX_ANSWERS:
        action = f"takes the oldest {exploration_result.MAX_ANSWERS} messages"
    click.echo(
        f"That round skips the {explorations.cadence(found.every_minutes)} interval, {action} "
        "and counts against the budget.",
    )
    if ctx.config.capacity.max_explorations == 0:
        click.echo("capacity.max_explorations is 0, so no tick starts a round until you raise it.")


def stop(ctx: Context, exploration_id: int, *, now: bool) -> int:
    """Stop exploration `exploration_id`: no round of it starts again, and it takes no advice.

    Returns:
        0, once it has said what it did.

    Raises:
        UsageError: `now` was asked: a stop ends a round that is running as it is.
        CliError: the stop was refused.
    """
    if now:
        raise click.UsageError("--now is for a run; a stop ends an exploration's running round as it is")
    try:
        stopped = explorations.stop(ctx.conn, exploration_id)
    except conversation.Refused as r:
        raise CliError(f"stop refused ({r.guard}): {r.reason}") from None
    logs.for_tick(None).info(
        "exploration stopped",
        extra={"exploration": exploration_id, "channel": explorations.CHANNEL},
    )
    if stopped.already:
        click.echo(f"{_ref(exploration_id)} was already stopped.")
    else:
        click.echo(f"{_ref(exploration_id)} is stopped; no round of it starts again. Its brief stays to read.")
    if stopped.running is not None and exploration_round.stop_running(ctx, exploration_id) is not None:
        click.echo(f"Its round {stopped.running.n} was running, and is ended.")
    return 0


@click.command("_explore", hidden=True)
@click.argument("round_id", type=click.IntRange(min=1))
@click.pass_context
def cmd_explore_process(click_ctx: click.Context, round_id: int) -> int:
    """Do one round of an exploration. Started by a tick, detached; not for people or agents."""
    leave_the_tick()
    ctx = open_context(click_ctx)
    found = exploration_rounds.get(ctx.conn, round_id)
    if found is None:
        raise CliError(f"no exploration round {round_id}")
    try:
        with run_spans.span(ctx, "chore_runs", found.run_id) as traced:
            settled = exploration_round.explore(ctx, round_id, out=sys.stdout)
            run = chore_runs.get_chore_run(ctx.conn, found.run_id)
            traced.ended(run.status if run is not None else ChoreRunStatus.CRASHED)
    except exploration_round.RoundError as e:
        raise CliError(str(e)) from None
    click.echo(f"exploration round {round_id}: {settled.outcome}")
    return 0


def _resolved(source: explorations.Source) -> explorations.Source:
    """Return `source` with its path made absolute, as the journal keeps it: `~` expanded, links followed.

    Raises:
        CliError: nothing is at the path, or it cannot be looked at.
    """
    if source.kind is ExplorationSourceKind.PAGE:
        return source
    try:
        path = Path(source.path).expanduser().resolve()
        there = path.exists()
    except (OSError, RuntimeError) as e:
        said = e.strerror if isinstance(e, OSError) else e
        why = f"source {source.name!r} names a path that cannot be looked at: {said}"
        raise CliError(f"exploration open refused (bad_source): {why}") from None
    if not there:
        raise CliError(f"exploration open refused (bad_source): source {source.name!r} names {path}, and none is there")
    return explorations.Source(source.name, str(path))


def _exploration(ref: str, verb: str) -> int:
    """The exploration `ref` names, `exploration:N`.

    Returns:
        Its id.

    Raises:
        CliError: `ref` is not an exploration's reference.
    """
    try:
        subject = conversation.parse_ref(ref)
    except conversation.Refused as r:
        raise CliError(f"exploration {verb} refused ({r.guard}): {r.reason}") from None
    if subject.kind != conversation.EXPLORATION:
        raise CliError(
            f"exploration {verb} refused (bad_ref): {ref} is a {subject.kind}; name an exploration, exploration:N",
        )
    return int(subject.id)


def _ref(exploration_id: int) -> str:
    return f"{explorations.PREFIX}{exploration_id}"


def _pace(found: records.Exploration) -> str:
    """An exploration's cadence and budget, as the line that opens it says them."""
    dollars = f" and ${found.max_cost_usd:.2f}" if found.max_cost_usd is not None else ""
    return f"a round every {explorations.cadence(found.every_minutes)}, at most {found.max_rounds} rounds{dollars}"


def _budget(found: records.Exploration, used: exploration_budget.Spent) -> str:
    """An exploration's budget and what its rounds have used of it: `3 of 20 rounds, $0.42 of $5.00`."""
    said = f"{used.rounds} of {found.max_rounds} rounds, ${used.cost_usd:.2f}"
    if found.max_cost_usd is not None:
        said += f" of ${found.max_cost_usd:.2f}"
    if used.priced < used.rounds:
        said += f" ({used.priced} of its rounds reported a cost)"
    return said


def _show_wording(found: records.Exploration, changes: Sequence[records.ExplorationChange]) -> None:
    if changes:
        click.echo(f"\nCurrent wording since {changes[-1].changed_at}")
    _show_text("Question", found.question)
    if found.until is not None:
        _show_text("Done when", found.until)
    elif changes:
        _show_text("Done when", "(no stopping rule)")
    since = found.opened_at
    for change in changes:
        when = f"after round {change.after_round} started" if change.after_round else "before the first round"
        click.echo(f"\nPrevious wording from {since} to {change.changed_at} (changed {when})")
        _show_text("Question", change.question_was)
        _show_text("Done when", change.until_was or "(no stopping rule)")
        since = change.changed_at


def _show_text(heading: str, text: str) -> None:
    click.echo(f"\n{heading}:")
    for line in printable(text).splitlines():
        click.echo(f"    {line}")


def _show_files(files: exploration_files.SourceFiles, *, all_files: bool) -> None:
    click.echo(f"\n{files.name}  {files.summary}")
    for label, paths in (
        ("Reported as used", files.used),
        ("Given", files.given),
        ("Waiting for a later round", files.waiting),
        ("Too large for a round", files.too_large),
    ):
        if paths is None:
            click.echo(f"  {label} — not recorded")
            continue
        click.echo(f"  {label} ({len(paths)})")
        shown = paths if all_files else paths[:SAMPLE]
        for path in shown:
            click.echo(f"    {path if all_files else one_line(path)}")
        if len(shown) < len(paths):
            click.echo(f"    … {len(paths) - len(shown)} more (--all)")


def _show_digest(ctx: Context, found: records.Exploration) -> None:
    digest = exploration_versions.digest(ctx.conn, found.id)
    if digest.version > digest.since and digest.lines:
        click.echo(f"\nNew since you last read (version {digest.since} -> {digest.version}):")
        for line in digest.lines:
            # Titles in a line are the brief's, a model's text.
            click.echo(f"  {one_line(line)}")


def _whole(text: str) -> str:
    """Return model text on one printable line, without cutting off part of a question or an option."""
    return " ".join(printable(text).split())


def _show_decision(decision: Decision | None) -> None:
    if decision is not None:
        click.echo(f"    Why it matters: {_whole(decision.why)}")
        for option in decision.options:
            click.echo(f"    - {_whole(option.answer)}  →  {_whole(option.effect)}")


def _show_round(entry: records.ExplorationRound, *, shown: bool) -> None:
    # The active question appears once, above the history.
    when = f"ended {age(entry.ended_at)} ago" if entry.ended_at else f"started {age(entry.started_at)} ago"
    made = f"  made version {entry.version}" if entry.version is not None else ""
    click.echo(f"  round {entry.n}  {entry.outcome or 'running'}  {when}{made}")
    if entry.step_kind is not None:
        why = f": {one_line(entry.step_why)}" if entry.step_why else ""
        click.echo(f"    step {one_line(entry.step_kind)}{why}")
    if entry.summary:
        click.echo(f"    {one_line(entry.summary)}")
    if entry.said and not shown:
        # The round's words, marked as its own: where the exploration stands, above, is told in canopy's.
        asks = entry.outcome is RoundOutcome.STUCK
        if asks:
            click.echo(f"    the round asks: {_whole(entry.said)}")
            _show_decision(exploration_rounds.decision_of(entry))
        else:
            click.echo(f"    the round concludes: {one_line(entry.said)}")
    if entry.refused_reason:
        click.echo(f"    refused: {one_line(entry.refused_reason)}")


def _show_advice(ctx: Context, found: records.Exploration, rounds: Collection[records.ExplorationRound]) -> None:
    advice = explorations.advice_of(ctx.conn, found.id)
    if not advice:
        return
    answers = explorations.answers_of(ctx.conn, found.id)
    numbers = {r.id: r.n for r in rounds}
    # A round's own question appears with the round. Keep canopy's with the message that answered it.
    asked = {
        r.reply_message_id: exploration_rounds.question_after(r)
        for r in rounds
        if r.reply_message_id is not None and r.outcome is not RoundOutcome.STUCK
    }
    click.echo(f"\nAdvice ({len(advice)}):")
    for message in advice:
        if question := asked.get(message.id):
            click.echo(f"  canopy asked: {_whole(question.question)}")
            _show_decision(question.decision)
        click.echo(f"  message {message.id}, your advice via {message.channel}, {age(message.at)} ago:")
        for line in printable(message.body).splitlines() or [""]:
            click.echo(f"    {line}")
        answer = answers.get(message.id)
        if answer is None:
            click.echo("    (not answered yet)")
            continue
        click.echo(f"    round {numbers.get(answer.round_id, '?')} answered, {age(answer.answered_at)} ago:")
        for line in printable(answer.answer).splitlines() or [""]:
            click.echo(f"      {line}")
