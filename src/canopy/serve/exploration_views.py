"""Explorations as the API sends them (DESIGN §47): the list, one's page, and a version of its brief.

Reads only. An exploration's question and advice are the operator's; its brief and what its rounds reported are a
model's reading of sources no one vetted: control characters are dropped from all of it, and the UI renders it as
text. A brief is rendered here from the structure canopy checked and stored, so nothing in it is markup of the
model's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from canopy.core import (
    conversation,
    db,
    exploration_age,
    exploration_brief,
    exploration_budget,
    exploration_items,
    exploration_rounds,
    exploration_versions,
    explorations,
    records,
)
from canopy.core.vocab import ExplorationSourceKind, ExplorationStatus
from canopy.serve.schema.exploration import (
    ExplorationAdvice,
    ExplorationAnswer,
    ExplorationBrief,
    ExplorationDecision,
    ExplorationDetail,
    ExplorationDigest,
    ExplorationDraft,
    ExplorationList,
    ExplorationOption,
    ExplorationQuestion,
    ExplorationRound,
    ExplorationSource,
    ExplorationSummary,
    ExplorationVersion,
)
from canopy.serve.views import lines

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping
    from datetime import datetime

    from canopy.core.context import Context
    from canopy.core.exploration_result import Decision


def explorations_list(ctx: Context) -> ExplorationList:
    """Every exploration, the newest first, as `canopy exploration list` lists them: none is ever deleted.

    Returns:
        The list, and whether `capacity.max_explorations` lets any round start.
    """
    return ExplorationList(
        enabled=ctx.config.capacity.max_explorations > 0,
        explorations=[_summary(ctx.conn, found) for found in explorations.every(ctx.conn)],
    )


def exploration_detail(ctx: Context, exploration_id: int, now: datetime) -> ExplorationDetail | None:
    """Exploration `exploration_id`, as `canopy show exploration:N` prints it, or None if canopy has none such.

    Returns:
        Its summary, its sources, the brief in force, the digest, and its versions, rounds, and advice.
    """
    found = explorations.get(ctx.conn, exploration_id)
    if found is None:
        return None
    rounds = explorations.rounds_of(ctx.conn, exploration_id)
    numbers = {r.id: r.n for r in rounds}
    costs = _costs(ctx.conn, exploration_id)
    versions = exploration_versions.versions(ctx.conn, exploration_id)
    digest = exploration_versions.digest(ctx.conn, exploration_id)
    answers = explorations.answers_of(ctx.conn, exploration_id)
    latest = rounds[-1] if rounds else None
    scope = explorations.pending_scope(ctx.conn, exploration_id)
    draft = None
    if scope and scope.round_id and scope.question and scope.until and scope.missing:
        draft = ExplorationDraft(
            round_id=scope.round_id,
            question=scope.question,
            until=scope.until,
            missing=scope.missing,
        )
    waiting = exploration_rounds.waiting_question(found, latest)
    # A quiet round alone does not establish that canopy ever asked for help. Only an actual reply does.
    questions = {
        row.reply_message_id: _question(row, asked)
        for row in rounds
        if row.reply_message_id is not None
        and (asked := exploration_rounds.question_after(row)) is not None
        and asked.round is None
    }
    return ExplorationDetail(
        waiting=_question(latest, waiting) if latest and waiting else None,
        draft=draft,
        exploration=_summary(ctx.conn, found),
        question=lines(found.question),
        until=lines(found.until) if found.until is not None else None,
        cadence=explorations.cadence(found.every_minutes),
        status_reason=_flat(found.status_reason) if found.status_reason else None,
        sources=_sources(ctx.conn, found, latest, exploration_age.summaries(ctx.conn, exploration_id, latest, now)),
        brief=_brief(ctx.conn, versions[-1], now) if versions else None,
        digest=ExplorationDigest(
            since=digest.since,
            version=digest.version,
            lines=[_flat(line) for line in digest.lines] if digest.version > digest.since else [],
        ),
        ended_unread=exploration_items.unread_since(ctx.conn, found) is not None,
        versions=[_version(v, numbers) for v in reversed(versions)],
        rounds=[_round(r, costs.get(r.run_id)) for r in reversed(rounds)],
        advice=[
            _advice(m, answers.get(m.id), numbers, questions.get(m.id))
            for m in explorations.advice_of(ctx.conn, exploration_id)
        ],
    )


def exploration_brief_at(ctx: Context, exploration_id: int, version: int, now: datetime) -> ExplorationBrief | None:
    """Version `version` of exploration `exploration_id`'s brief, rendered, or None if it has none such.

    Returns:
        The version as the API sends it.
    """
    query = records.select(records.ExplorationBrief).where(
        "exploration_id = ? AND version = ?",
        exploration_id,
        version,
    )
    found = query.one(ctx.conn)
    # A stored version that no longer reads as a brief is none, as `canopy exploration brief --version` says of it:
    # never an empty brief under its number.
    if found is None or exploration_brief.parse(found.brief_json) is None:
        return None
    return _brief(ctx.conn, found, now)


def _summary(conn: sqlite3.Connection, found: records.Exploration) -> ExplorationSummary:
    # Four small reads and one brief parsed for each exploration, so the list's cost grows with how many the operator
    # opened by hand, a handful: read them in grouped queries here if that ever stops being so.
    used = exploration_budget.spent(conn, found.id)
    query = records.select(records.ExplorationBrief).where("exploration_id = ?", found.id)
    newest = query.order_by("version DESC").limit(1).one(conn)
    ended = records.select(records.ExplorationRound).where("exploration_id = ? AND ended_at IS NOT NULL", found.id)
    last = ended.order_by("n DESC").limit(1).one(conn)
    return ExplorationSummary(
        id=found.id,
        question=_flat(found.question),
        standing=found.status.value,
        waiting=explorations.waiting(conn, found.id) if found.status is not ExplorationStatus.STOPPED else None,
        running=explorations.running_round(conn, found.id) is not None,
        rounds=used.rounds,
        max_rounds=found.max_rounds,
        cost_usd=used.cost_usd,
        max_cost_usd=found.max_cost_usd,
        version=newest.version if newest is not None else 0,
        leading=_leading(newest) if newest is not None else None,
        confidence=newest.confidence.value if newest is not None else None,
        unread=newest is not None and newest.version > found.seen_version,
        opened_at=db.parse_time(found.opened_at),
        last_round_at=db.parse_time(last.ended_at) if last is not None and last.ended_at else None,
    )


def _leading(row: records.ExplorationBrief) -> str | None:
    """Return the title of the leading idea of the brief `row` holds; None when it names none or is no brief."""
    brief = exploration_brief.parse(row.brief_json)
    if brief is None or brief.leading is None:
        return None
    return next((_flat(c.title) for c in brief.candidates if c.key == brief.leading), None)


def _brief(conn: sqlite3.Connection, row: records.ExplorationBrief, now: datetime) -> ExplorationBrief:
    brief = exploration_brief.parse(row.brief_json) or exploration_brief.EMPTY
    ages = exploration_age.citations(conn, row.exploration_id, row.version, brief, now.date())
    return ExplorationBrief(
        version=row.version,
        created_at=db.parse_time(row.created_at),
        markdown=conversation.printable(exploration_brief.render(brief, ages=ages)),
        size=row.size,
        max_size=exploration_brief.MAX_BRIEF_CHARS,
    )


def _version(row: records.ExplorationBrief, numbers: Mapping[int, int]) -> ExplorationVersion:
    # The leading idea's title is in the brief alone, so each version's is parsed for it: at most a budget's rounds
    # (explorations.MAX_ROUNDS) of briefs no longer than exploration_brief.MAX_BRIEF_CHARS each.
    return ExplorationVersion(
        version=row.version,
        round=numbers.get(row.round_id),
        at=db.parse_time(row.created_at),
        leading=_leading(row),
        confidence=row.confidence.value,
        size=row.size,
    )


def _decision(decision: Decision | None) -> ExplorationDecision | None:
    if decision is None:
        return None
    return ExplorationDecision(
        why=_flat(decision.why),
        options=[ExplorationOption(answer=_flat(o.answer), effect=_flat(o.effect)) for o in decision.options],
    )


def _question(row: records.ExplorationRound, asked: exploration_rounds.Question) -> ExplorationQuestion:
    return ExplorationQuestion(
        question_id=row.id,
        round=asked.round,
        question=_flat(asked.question),
        decision=_decision(asked.decision),
    )


def _round(row: records.ExplorationRound, cost: float | None) -> ExplorationRound:
    return ExplorationRound(
        n=row.n,
        outcome=row.outcome.value if row.outcome is not None else None,
        step_kind=_flat(row.step_kind) if row.step_kind else None,
        step_why=_flat(row.step_why) if row.step_why else None,
        summary=lines(row.summary) if row.summary else None,
        said=_flat(row.said or "") or None,
        decision=_decision(exploration_rounds.decision_of(row)),
        refused_reason=_flat(row.refused_reason) if row.refused_reason else None,
        version=row.version,
        started_at=db.parse_time(row.started_at),
        ended_at=db.parse_time(row.ended_at) if row.ended_at else None,
        cost_usd=cost,
        run_id=row.run_id,
    )


def _advice(
    row: records.Message,
    answer: records.ExplorationAnswer | None,
    numbers: Mapping[int, int],
    canopy_question: ExplorationQuestion | None,
) -> ExplorationAdvice:
    return ExplorationAdvice(
        message_id=row.id,
        canopy_question=canopy_question,
        at=db.parse_time(row.at),
        channel=row.channel or "",
        text=lines(row.body),
        answer=None
        if answer is None
        else ExplorationAnswer(
            round=numbers.get(answer.round_id),
            at=db.parse_time(answer.answered_at),
            text=lines(answer.answer),
        ),
    )


def _sources(
    conn: sqlite3.Connection,
    found: records.Exploration,
    latest: records.ExplorationRound | None,
    summaries: Mapping[str, str],
) -> list[ExplorationSource]:
    """Return the sources the operator named for `found`, each with what `latest`, its newest round, copied."""
    copied = explorations.snapshot_of(latest)
    shown: list[ExplorationSource] = []
    for source in explorations.resources(conn, found.id):
        copy = copied.get(source.name, {})
        problem = copy.get("problem")
        shown.append(
            ExplorationSource(
                id=source.id,
                fetched_at=db.parse_time(source.fetched_at) if source.fetched_at else None,
                sha256=source.sha256,
                fetch_note=source.fetch_note,
                refresh_at=db.parse_time(source.refresh_at) if source.refresh_at else None,
                name=source.name,
                kind=source.kind,
                state=source.state,
                reason=source.reason,
                origin=source.origin,
                proposer=source.proposer,
                host=urlsplit(source.path).hostname if source.kind is ExplorationSourceKind.PAGE else None,
                path=conversation.printable(source.path),
                age=summaries.get(source.name),
                files=_count(copy.get("files")),
                left_out=_count(copy.get("left_out")),
                given=_length(copy.get("given")),
                too_large=_length(copy.get("too_large")),
                problem=_flat(problem) if isinstance(problem, str) and problem else None,
            ),
        )
    return shown


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _length(value: object) -> int | None:
    return len(value) if isinstance(value, list) else None


def _costs(conn: sqlite3.Connection, exploration_id: int) -> dict[int, float | None]:
    """Return what each round's run of exploration `exploration_id` cost, by the run's id."""
    runs = records.select(records.ChoreRun).where(
        "id IN (SELECT run_id FROM exploration_rounds WHERE exploration_id = ?)",
        exploration_id,
    )
    return {run.id: run.cost_usd for run in runs.all(conn)}


def _flat(text: str) -> str:
    """Return `text` on one line: control characters dropped and whitespace collapsed, whole."""
    return " ".join(conversation.printable(text).split())
