"""An exploration's rounds in the journal (DESIGN §47): which is due, what one starts from, and what it leaves.

A round is a chore's run (`chore_runs`, its `chore` named `exploration:<id>`) and an `exploration_rounds` row that
points at it. This module is every read and write a round needs: what is due (`due`), the round's row and what it
starts from (`begin`, `standing_of`), and `settle`, which holds what the round's agent reported to the rules once more
and records, in one transaction, what canopy keeps of it: the files read, the advice answered, the brief's next
version, how the round ended, and where the exploration stands now. Nothing a round reports is kept unless `settle`
took it, and where the exploration stands is derived here in code, from typed columns (TRUST_MODEL T1, T3).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from canopy.core import (
    chore_runs,
    db,
    exploration_brief,
    exploration_budget,
    exploration_result,
    explorations,
    records,
    sql,
)
from canopy.core.vocab import ChoreRunStatus, ExplorationStatus, RoundOutcome

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from canopy.core.exploration_brief import Brief
    from canopy.core.exploration_result import Decision, Duties, Report, Standing

#: How many rounds in a row may bring nothing new before the exploration is stuck.
FLAT_ROUNDS: Final = 3
#: How many times the leading idea may return to one it had left before the exploration is stuck.
FLIP_FLOPS: Final = 2
#: A round's summary when its run ended with no result and the harness has no more to say.
NO_RESULT: Final = "the round ended without reporting a result"
#: The outcomes of a round that brought nothing, whatever it read.
_NOTHING: Final = (RoundOutcome.REFUSED, RoundOutcome.FAILED)
#: The run status of a round by how it ended, unless the harness names another, a timeout or a crash.
_RUN_STATUS: Final = {
    RoundOutcome.REVISED: ChoreRunStatus.OK,
    RoundOutcome.UNCHANGED: ChoreRunStatus.OK,
    RoundOutcome.STUCK: ChoreRunStatus.OK,
    RoundOutcome.DONE: ChoreRunStatus.OK,
    RoundOutcome.FAILED: ChoreRunStatus.FAILED,
    RoundOutcome.REFUSED: ChoreRunStatus.UNKNOWN,
}


@dataclass(frozen=True)
class Turns:
    """Whose turn it is among the files of an exploration's sources, from what its earlier rounds were given."""

    #: How many rounds that left a report canopy kept were given each file as it is now, by source, path, and sha256.
    used: Mapping[tuple[str, str, str], int]
    #: The round each file, by source and path, has waited since: the last one given it, whatever it held then and
    #: however the round ended, or, for one no round was given, the round before the first that could have been.
    waited_since: Mapping[tuple[str, str], int]
    #: The last round there was, which a file no round saw has waited since; 0 for none.
    last: int
    #: First observation of these bytes at this path, including files that waited or a round never reported reading.
    first_seen: Mapping[tuple[str, str, str], tuple[int, str]] = field(default_factory=dict)

    def key(self, source: str, path: str, sha: str) -> tuple[int, int]:
        """Return what orders the file: used least as it is first, then waiting longest.

        By the wait, a file that changes every day, or a new one every day, cannot hold back one that never changes.
        """
        return self.used.get((source, path, sha), 0), self.waited_since.get((source, path), self.last)


class NotStarted(Exception):  # noqa: N818  (an outcome the tick logs, not an error)
    """No round of the exploration starts now: it is not open, or one of its rounds is running."""


@dataclass(frozen=True)
class Question:
    """A question waiting for the operator, kept apart from canopy's own account of where things stand."""

    #: The round asking, by number, or None when canopy asked for direction itself.
    round: int | None
    question: str
    decision: Decision | None


def decision_of(row: records.ExplorationRound) -> Decision | None:
    """Return the reason and likely answers with the round's question, absent on older questions."""
    if row.outcome is not RoundOutcome.STUCK or not row.decision_json:
        return None
    try:
        return exploration_result.Decision.model_validate_json(row.decision_json)
    except ValidationError:
        return None


def waiting_question(found: records.Exploration, last: records.ExplorationRound | None) -> Question | None:
    """Return just the active question. A later status change clears it even if no new round has started."""
    if found.status is not ExplorationStatus.STUCK or last is None or found.waiting_after != last.n:
        return None
    return question_after(last)


def question_after(last: records.ExplorationRound) -> Question | None:
    """Return a question for display while it waits or as data when the operator has answered it."""
    if last.outcome is RoundOutcome.STUCK and last.said:
        return Question(last.n, last.said, decision_of(last))
    if last.outcome not in (RoundOutcome.UNCHANGED, RoundOutcome.REVISED):
        return None
    if last.carried_hold:
        return Question(
            None,
            "What should I check next?",
            exploration_result.Decision(
                why=f"Round {last.n} relied on an earlier test of the leading idea. Further work needs your direction.",
                options=(
                    exploration_result.Option(
                        answer="I have another check in mind.",
                        effect="Describe the check in your reply for the next round.",
                    ),
                    exploration_result.Option(
                        answer="The current evidence is enough.",
                        effect="Leave this unanswered to spend no more, or stop the exploration.",
                    ),
                ),
            ),
        )
    return Question(
        None,
        "What new fact or change of scope would help?",
        exploration_result.Decision(
            why=f"Round {last.n} ended without a conclusion. Another pass over the same files could repeat the work.",
            options=(
                exploration_result.Option(
                    answer="I have more information.",
                    effect="Reply with the missing detail for the next round to consider.",
                ),
                exploration_result.Option(
                    answer="The question needs narrowing.",
                    effect="Edit the question or stopping rule to focus the next round.",
                ),
                exploration_result.Option(
                    answer="Nothing has changed.",
                    effect="Leave this unanswered and no more rounds will run.",
                ),
            ),
        ),
    )


def get(conn: sqlite3.Connection, round_id: int) -> records.ExplorationRound | None:
    """Return round `round_id`, or None if there is none."""
    return records.select(records.ExplorationRound).where("id = ?", round_id).one(conn)


def current(conn: sqlite3.Connection, exploration_id: int) -> tuple[int, Brief]:
    """Return the newest version of exploration `exploration_id`'s brief, with its number.

    Returns:
        The version and the brief; 0 and `exploration_brief.EMPTY` while no round has made one.
    """
    query = records.select(records.ExplorationBrief).where("exploration_id = ?", exploration_id)
    newest = query.order_by("version DESC").limit(1).one(conn)
    found = exploration_brief.parse(newest.brief_json) if newest is not None else None
    if newest is None or found is None:
        return (newest.version if newest is not None else 0), exploration_brief.EMPTY
    return newest.version, found


def ruled_out(conn: sqlite3.Connection, exploration_id: int) -> frozenset[str]:
    """Return the key of every dead end any version of exploration `exploration_id`'s brief held."""
    query = records.select(records.ExplorationBrief).where("exploration_id = ?", exploration_id)
    keys: set[str] = set()
    for row in query.all(conn):
        found = exploration_brief.parse(row.brief_json)
        if found is not None:
            keys.update(end.key for end in found.dead_ends)
    return frozenset(keys)


def reads_of(conn: sqlite3.Connection, exploration_id: int) -> list[records.ExplorationRead]:
    """Return every file exploration `exploration_id`'s rounds reported reading, the newest first."""
    query = records.select(records.ExplorationRead).where("exploration_id = ?", exploration_id)
    return query.order_by("id DESC").all(conn)


def hashes_of(found: records.ExplorationRound) -> dict[str, dict[str, str]]:
    """Return each source's files with their hashes as round `found`'s snapshot holds them, by the source's name."""
    return {str(s["name"]): dict(s.get("hashes") or {}) for s in json.loads(found.sources_json)}


def given_of(found: records.ExplorationRound) -> dict[str, dict[str, str]]:
    """Return the files whose text round `found` was given, with their hashes, by the source's name (DESIGN §47).

    Never more than its snapshot holds: the files past what one round's message holds were copied, and not given.
    """
    return _given(found.sources_json)


def _given(sources_json: str) -> dict[str, dict[str, str]]:
    """Return only the text delivered, independent of file order, dates and what waited outside the message."""
    result: dict[str, dict[str, str]] = {}
    for source in json.loads(sources_json):
        given = set(source.get("given") or ())
        hashes = source.get("hashes") or {}
        result[source["name"]] = {path: sha for path, sha in hashes.items() if path in given}
    return result


def material_digest(sources_json: str) -> str:
    """Return the digest of the source names, paths and hashes of just the files given, in stable order."""
    material = {name: files for name, files in _given(sources_json).items() if files}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def _held(conn: sqlite3.Connection, exploration_id: int, sources_json: str) -> set[str]:
    query = (
        sql.select("duties_json")
        .from_("exploration_rounds")
        .where(
            "exploration_id = ? AND held_against = ? AND n > "
            "(SELECT coalesce(max(after_round), 0) FROM exploration_changes WHERE exploration_id = ?)",
            exploration_id,
            material_digest(sources_json),
            exploration_id,
        )
    )
    return {json.loads(duties)["refute"] for duties in records.fetch_values(conn, str, query)}


def _same_inputs(
    conn: sqlite3.Connection,
    exploration: records.Exploration,
    last: records.ExplorationRound,
    sources_json: str,
    duties: Duties,
) -> bool:
    # A failed or refused attempt is no verdict on the material. Its retries still count towards FLAT_ROUNDS.
    if last.outcome not in (RoundOutcome.UNCHANGED, RoundOutcome.REVISED) or brought_new(conn, last):
        return False
    change = explorations.change_after(conn, last.exploration_id, last.n)
    if change and (change.question_was, change.until_was) != (exploration.question, exploration.until):
        return False
    # A new assignment is work. Having no further candidate to test is not.
    previous = json.loads(last.duties_json)
    if duties.refute is not None and duties.refute != previous.get("refute"):
        return False
    if duties.prune and not previous.get("prune"):
        return False
    return material_digest(sources_json) == material_digest(last.sources_json)


def turns_of(conn: sqlite3.Connection, exploration_id: int) -> Turns:
    """Return which files exploration `exploration_id`'s rounds were given, which decides whose turn is next (§47)."""
    used: Counter[tuple[str, str, str]] = Counter()
    waited_since: dict[tuple[str, str], int] = {}
    first_seen: dict[tuple[str, str, str], tuple[int, str]] = {}
    n = 0
    query = records.select(records.ExplorationRound).where("exploration_id = ?", exploration_id).order_by("n")
    for found in records.fetch_each(conn, records.ExplorationRound, query):
        for source, copied in explorations.snapshot_of(found).items():
            hashes = copied.get("hashes")
            if not isinstance(hashes, dict):
                continue
            paths = copied.get("given")
            given = set(paths) if isinstance(paths, list) else set()
            for path, sha in hashes.items():
                first_seen.setdefault((source, path, sha), (found.n, found.started_at))
                if path in given:
                    waited_since[source, path] = found.n
                    # A report that relied on an earlier test cannot change which files a later round can see.
                    if found.outcome not in _NOTHING and not found.carried_hold:
                        used[source, path, sha] += 1
                else:
                    waited_since.setdefault((source, path), n)
        n = found.n
    return Turns(used, waited_since, n, first_seen)


def due(conn: sqlite3.Connection, now: datetime) -> list[records.Exploration]:
    """Return the explorations a round of is due at `now`, by id (DESIGN §47).

    One that is open, with no round running, and either no round yet, its time between rounds gone since the last
    one started, or advice or wording newer than that round saw.

    Returns:
        The explorations, lowest id first.
    """
    return [e for e in _waiting(conn) if (at := _due_at(conn, e)) is None or at <= now]


def next_due(conn: sqlite3.Connection, now: datetime) -> datetime | None:
    """Return when the next round of an open exploration falls due after `now`, or None when none is ahead."""
    ahead = [at for e in _waiting(conn) if (at := _due_at(conn, e)) is not None and at > now]
    return min(ahead, default=None)


def asked_after(conn: sqlite3.Connection, since: str) -> bool:
    """Whether the operator's act after `since`, a time the journal wrote, made a round due that has not begun (§47).

    Opening, editing or advising one does. A budget that opens one again does when advice or an edit waited for it, and
    else not: its next round is due when the time between rounds has passed. Only the operator opens one again, so
    `status_at` of an open one is their act. A round that began since took what they asked for with it.

    Returns:
        True if one did: it ends the loop's wait (§6), so the round starts at the next tick, not the one after it.
    """
    for waiting in _waiting(conn):
        if _due_at(conn, waiting) is None:
            asked = [
                waiting.opened_at,
                *(s.fetched_at for s in explorations.resources(conn, waiting.id) if s.fetched_at),
                *(s.decided_at for s in explorations.resources(conn, waiting.id) if s.decided_at),
                waiting.status_at,
                *(m.at for m in explorations.pending_advice(conn, waiting.id)),
            ]
            if any(at > since for at in asked) or explorations.changes(waiting.id).where(
                "changed_at > ?",
                since,
            ).exists(conn):
                return True
    return False


def running(conn: sqlite3.Connection) -> int:
    """Return how many rounds run now, over every exploration: those with no outcome yet."""
    return records.select(records.ExplorationRound).where("outcome IS NULL").count(conn)


def begin(
    conn: sqlite3.Connection,
    exploration_id: int,
    *,
    logs_dir: Path,
    model: str | None,
    tick_id: int | None,
    proposals: Sequence[records.ExplorationSource],
    sources_json: str,
    started_at: str,
) -> tuple[records.Exploration, records.ExplorationRound] | None:
    """Record the next round and its chore run, or leave the exploration stuck before spending another round.

    Its duties are derived here from where the exploration stands: the advice that waits, the next idea to test, and
    whether the brief must shrink. In one transaction with the checks, so the operator's stop and this cannot both win.

    Returns:
        The exploration and its running round, or None if there is nothing new to give it.

    Raises:
        NotStarted: the exploration is not open, or a round of it is running.
    """
    with db.transaction(conn):
        exploration = explorations.get(conn, exploration_id)
        if exploration is None or exploration.status is not ExplorationStatus.OPEN:
            raise NotStarted(f"{explorations.PREFIX}{exploration_id} is not open")
        if explorations.awaiting_copy(conn, exploration_id) or proposals != explorations.resources(
            conn,
            exploration_id,
        ):
            raise NotStarted("sources changed during preparation")
        if reason := explorations.waiting(conn, exploration_id):
            raise NotStarted(reason)
        if explorations.running_round(conn, exploration_id) is not None:
            raise NotStarted(f"a round of {explorations.PREFIX}{exploration_id} is running")
        last = explorations.latest_round(conn, exploration_id)
        advice = explorations.pending_advice(conn, exploration_id)
        message_id = max((m.id for m in advice), default=last.message_id if last is not None else None)
        _, brief = current(conn, exploration_id)
        duties = exploration_result.duties(
            brief,
            (m.id for m in advice),
            held=_held(conn, exploration_id, sources_json),
        )
        if last and not advice and _same_inputs(conn, exploration, last, sources_json, duties):
            reason = (
                f"round {last.n} found nothing new. The same files would be read again. Advise or edit to continue."
            )
            _pause(conn, last, reason)
            return None
        run_id = chore_runs.insert_chore_run(
            conn,
            tick_id=tick_id,
            chore=f"{explorations.PREFIX}{exploration_id}",
            logs_dir=logs_dir,
            model=model,
        )
        [made] = records.insert(
            records.ExplorationRound,
            exploration_id=exploration_id,
            n=(last.n if last is not None else 0) + 1,
            run_id=run_id,
            tick_id=tick_id,
            message_id=message_id,
            sources_json=sources_json,
            duties_json=duties.to_json(
                scoping=explorations.pending_scope(conn, exploration_id) is not None,
            ),
            started_at=started_at,
        ).returned(conn)
    return exploration, made


def standing_of(conn: sqlite3.Connection, found: records.ExplorationRound) -> Standing:
    """Return what the running round `found` starts from, read from what canopy itself recorded (DESIGN §47).

    The brief's newest version, every key ruled out, the files whose text the round was given, the files earlier
    rounds read, and the duties its row holds. `settle` holds the round's report to this, never to a file an agent could
    reach.
    """
    duties = json.loads(found.duties_json)
    _, brief = current(conn, found.exploration_id)
    earlier = [r for r in reads_of(conn, found.exploration_id) if r.round_id != found.id]
    return exploration_result.Standing(
        brief=brief,
        sources=given_of(found),
        read=frozenset((r.source, r.path) for r in earlier),
        advice=tuple(int(i) for i in duties.get("answer", ())),
        refute=duties.get("refute"),
        prune=bool(duties.get("prune", False)),
        ruled_out=ruled_out(conn, found.exploration_id),
        scoping=bool(duties.get("scoping")),
    )


def settle(
    conn: sqlite3.Connection,
    round_id: int,
    report: Report | None,
    *,
    note: str = "",
    status: ChoreRunStatus | None = None,
) -> records.ExplorationRound:
    """Record how round `round_id` ended and what canopy keeps of `report`, in one transaction (DESIGN §47).

    `report` is what its agent reported, None for a run that reported nothing canopy could read. It is held to
    `exploration_result.refusal` here, whatever the `result` tool held it to: one refused leaves nothing but the
    reason. One taken leaves its reads, its answers to the operator's advice, and its brief as the next version. Then
    where the exploration stands is derived, in this order: the operator's stop stays; `done` and `stuck` as reported;
    `FLAT_ROUNDS` rounds in a row that brought nothing new, or a leading idea that went back and forth, leave it
    stuck; a budget reached leaves it spent. Last, the round's chore run is closed.

    Args:
        conn: The journal.
        round_id: The round.
        report: What its agent reported; None for none.
        note: The harness's word on how the run ended, kept as the summary of a round with no report.
        status: How the run ended when the harness decided it, a timeout or a crash; None to derive it from the round.

    Returns:
        The round as recorded: unchanged when it was settled already.

    Raises:
        LookupError: there is no such round.
    """
    with db.transaction(conn):
        found = get(conn, round_id)
        if found is None:
            raise LookupError(f"no exploration round {round_id}")
        if found.outcome is not None:
            return found
        if report is None:
            note = note or NO_RESULT
        standing = standing_of(conn, found)
        # New wording or source input means even a terminal report cannot end the work. Do not carry
        # a hold across that boundary and change the brief the next automatic round will be judged on.
        check = standing
        if standing.refute != standing.brief.leading and explorations.new_input(conn, found.exploration_id, found.n):
            check = replace(standing, refute=standing.brief.leading)
        refused = exploration_result.refusal(report, check) if report is not None else None
        if refused is None and report is not None and report.draft is not None:
            refused = explorations.save_draft(conn, found, report.draft)
        taken = report if refused is None else None
        now = db.now()
        version: int | None = None
        if taken is None:
            outcome = RoundOutcome.FAILED if report is None else RoundOutcome.REFUSED
        else:
            outcome = RoundOutcome(taken.status)
            _keep(conn, found, taken, standing, now)
            version = _adopt(conn, found, taken, standing, now)
        summary = (taken.summary or None) if taken is not None else (note if report is None else None)
        step = taken.step if taken is not None else None
        carried = _carried_hold(standing, taken)
        records.update(records.ExplorationRound).set(
            outcome=outcome,
            step_kind=step.kind if step is not None else None,
            step_why=step.why if step is not None else None,
            summary=summary,
            refused_reason=refused,
            version=version,
            ended_at=now,
            said=_said(outcome, taken),
            decision_json=taken.decision.model_dump_json() if taken and taken.decision else None,
            held_against=_held_against(found, standing, taken),
            carried_hold=carried,
            early_pause=carried and outcome in (RoundOutcome.STUCK, RoundOutcome.DONE),
        ).where("id = ?", round_id).run(conn)
        said = f"canopy refused the round's result: {refused}" if refused is not None else note
        stored: dict[str, object] = {}
        if taken is not None:
            stored = {"status": _RUN_STATUS[outcome].value, "summary": taken.summary, "findings": []}
        if said:
            stored["harness"] = said
        closed = status if status is not None else _RUN_STATUS[outcome]
        db.finish_run(conn, "chore_runs", found.run_id, closed, json.dumps(stored), event=None)
        # After the run is closed: a flat run of rounds reads the harness's note from it.
        settled = get(conn, round_id) or found
        _stand(conn, settled, outcome, answered=bool(taken and taken.answers))
        return get(conn, round_id) or settled


def dead(conn: sqlite3.Connection) -> list[records.ExplorationRound]:
    """Return the rounds with no outcome whose chore run is no longer running: their process is gone."""
    query = records.select(records.ExplorationRound).where(
        "outcome IS NULL AND EXISTS (SELECT 1 FROM chore_runs c WHERE c.id = exploration_rounds.run_id "
        "AND c.status != ?)",
        ChoreRunStatus.RUNNING,
    )
    return query.order_by("id").all(conn)


def brought_new(conn: sqlite3.Connection, found: records.ExplorationRound) -> bool:
    """Whether the ended round `found` brought something new (DESIGN §47).

    A round that failed or was refused brought nothing. A draft counts, as does reading a file no round read as it is
    now, or made a version of the brief that differs in more than its wording: its leading idea, its confidence, a
    candidate added or ruled out, evidence added, or a question opened or closed.

    Returns:
        True when it did.
    """
    if found.outcome is None or found.outcome in _NOTHING:
        return False
    fresh = records.select(records.ExplorationRead).where("round_id = ? AND repeat = 0", found.id)
    if fresh.exists(conn) or records.select(records.ExplorationScope).where("round_id = ?", found.id).exists(conn):
        return True
    if found.version is None:
        return False
    changed = exploration_brief.changes(_at(conn, found, found.version - 1), _at(conn, found, found.version))
    return bool(
        changed.leading is not None
        or changed.confidence is not None
        or changed.added
        or changed.ruled_out
        or changed.supports_added
        or changed.against_added
        or changed.questions_opened
        or changed.questions_closed,
    )


def _waiting(conn: sqlite3.Connection) -> list[records.Exploration]:
    """Return the open explorations with no round running, lowest id first."""
    query = records.select(records.Exploration).where(
        "status = ? AND NOT EXISTS (SELECT 1 FROM exploration_rounds r WHERE r.exploration_id = explorations.id "
        "AND r.outcome IS NULL)",
        ExplorationStatus.OPEN,
    )
    return [
        e
        for e in query.order_by("id").all(conn)
        if not explorations.waiting(conn, e.id) and not explorations.awaiting_copy(conn, e.id)
    ]


def _due_at(conn: sqlite3.Connection, exploration: records.Exploration) -> datetime | None:
    """Return when the next round of `exploration` is due, or None when one is due whatever the time.

    Due at once if no round has started or the operator has advised or edited since the last start.
    """
    last = explorations.latest_round(conn, exploration.id)
    if last is None or explorations.new_input(conn, exploration.id, last.n):
        return None
    seen = last.message_id or 0
    if any(m.id > seen for m in explorations.pending_advice(conn, exploration.id)):
        return None
    return db.parse_time(last.started_at) + timedelta(minutes=exploration.every_minutes)


def _keep(
    conn: sqlite3.Connection,
    found: records.ExplorationRound,
    report: Report,
    standing: Standing,
    now: str,
) -> None:
    """Record the files a taken report read, and its answers to the operator's advice."""
    for read in report.reads:
        sha = standing.sources[read.source][read.path]
        before = records.select(records.ExplorationRead).where(
            "exploration_id = ? AND source = ? AND path = ? AND sha256 = ?",
            found.exploration_id,
            read.source,
            read.path,
            sha,
        )
        records.insert(
            records.ExplorationRead,
            exploration_id=found.exploration_id,
            round_id=found.id,
            source=read.source,
            path=read.path,
            sha256=sha,
            gist=read.gist,
            repeat=before.exists(conn),
            read_at=now,
        ).run(conn)
    for answer in report.answers:
        records.insert(
            records.ExplorationAnswer,
            exploration_id=found.exploration_id,
            round_id=found.id,
            message_id=answer.advice,
            answer=answer.answer,
            answered_at=now,
        ).run(conn)


def _adopt(
    conn: sqlite3.Connection,
    found: records.ExplorationRound,
    report: Report,
    standing: Standing,
    now: str,
) -> int | None:
    """Record a taken report's brief as the next version, when it carries one that differs from the last.

    Returns:
        The new version's number, or None when the report made none.
    """
    brief = report.brief
    if brief is None or brief == standing.brief:
        return None
    version = explorations.newest_version(conn, found.exploration_id) + 1
    records.insert(
        records.ExplorationBrief,
        exploration_id=found.exploration_id,
        version=version,
        round_id=found.id,
        brief_json=exploration_brief.stored(brief),
        sha256=exploration_brief.sha256(brief),
        leading=brief.leading,
        confidence=brief.confidence,
        size=exploration_brief.size(brief),
        created_at=now,
    ).run(conn)
    return version


def _carried_hold(standing: Standing, taken: Report | None) -> bool:
    """Return whether the old duty to test the leader would have refused this accepted report."""
    if taken is None or standing.refute == standing.brief.leading:
        return False
    return exploration_result.refusal(taken, replace(standing, refute=standing.brief.leading)) is not None


def _held_against(found: records.ExplorationRound, standing: Standing, taken: Report | None) -> str | None:
    if taken is None or taken.status == "failed" or standing.scoping or standing.refute is None:
        return None
    if taken.refutation is None or taken.refutation.target != standing.refute or taken.refutation.outcome != "held":
        return None
    return material_digest(found.sources_json)


def _said(outcome: RoundOutcome, taken: Report | None) -> str | None:
    """Return what a round that ended `outcome` asked the operator or concluded, its own words; None for any other."""
    if taken is None:
        return None
    if outcome is RoundOutcome.STUCK:
        return taken.question or None
    if outcome is RoundOutcome.DONE:
        return taken.conclusion or None
    return None


def _pause(conn: sqlite3.Connection, found: records.ExplorationRound, reason: str) -> None:
    """Stop early without giving a later reply, edit or page change three fresh attempts."""
    records.update(records.ExplorationRound).set(early_pause=True).where("id = ?", found.id).run(conn)
    waiting = None if found.outcome in _NOTHING else found.n
    explorations.set_status(conn, found.exploration_id, ExplorationStatus.STUCK, reason, waiting_after=waiting)


def paused_early(conn: sqlite3.Connection, exploration_id: int) -> bool:
    """Return whether an early pause left further rounds of this exploration up to the operator."""
    query = records.select(records.ExplorationRound).where(
        "exploration_id = ? AND early_pause = 1",
        exploration_id,
    )
    return query.exists(conn)


def _needs_direction(conn: sqlite3.Connection, found: records.ExplorationRound, *, answered: bool) -> bool:
    """Return whether to stop before a difference in accepted work could extend automatic spending."""
    # A quiet test can pass the duty on within the original flat limit. With a new brief, read or
    # answer, the next round would be judged on different evidence than under the fresh-leader rule.
    if found.carried_hold and (answered or found.version is not None or brought_new(conn, found)):
        _pause(
            conn,
            found,
            f"round {found.n} relied on an earlier test of the leading idea. Reply or edit to continue.",
        )
        return True
    # An early pause may have skipped the last attempt before the flat limit. Allow the requested
    # follow-up, but never turn that pause into a fresh automatic run on a different history.
    # A concurrent edit or changed page can intervene between the pause and the round on its inputs.
    if not paused_early(conn, found.exploration_id):
        return False
    reason = f"round {found.n} finished the requested check. Reply or edit to continue."
    if found.outcome in _NOTHING:
        reason = f"round {found.n} failed or was refused: {_why_nothing(conn, found)}"
    _pause(conn, found, reason)
    return True


def _conclusion(conn: sqlite3.Connection, found: records.ExplorationRound) -> None:
    """Keep the conclusion, but leave work with outstanding advice for the operator to continue."""
    if explorations.pending_advice(conn, found.exploration_id):
        # Advice beyond the limit or sent while this round ran still waits. Do not buy another round.
        explorations.set_status(
            conn,
            found.exploration_id,
            ExplorationStatus.STUCK,
            f"round {found.n} reported done but advice still waits. Reply or edit to continue.",
        )
    else:
        explorations.set_status(
            conn,
            found.exploration_id,
            ExplorationStatus.DONE,
            f"round {found.n} reported that it is done",
        )


def _stand(conn: sqlite3.Connection, found: records.ExplorationRound, outcome: RoundOutcome, *, answered: bool) -> None:
    """Record where the exploration of round `found` stands after it ended `outcome`, in the module's order.

    The reason is canopy's words whatever the round ended as: what a round asked or concluded stays on its own row
    (`said`), where it is read as the round's.
    """
    exploration_id = found.exploration_id
    exploration = explorations.get(conn, exploration_id)
    # The operator's stop stays, and so does a standing the operator's budget gave it while the round ran.
    if exploration is None or exploration.status is not ExplorationStatus.OPEN:
        return
    scope = explorations.pending_scope(conn, exploration_id)
    if scope and not scope.round_id and not explorations.new_input(conn, exploration_id, found.n):
        over = exploration_budget.over_budget(exploration, exploration_budget.spent(conn, exploration_id))
        set_to = ExplorationStatus.SPENT if over else ExplorationStatus.STUCK
        explorations.set_status(
            conn,
            exploration_id,
            set_to,
            over or "no usable draft, advise or edit to retry scoping",
        )
        return
    # A round on the old wording keeps its result and costs a round, but cannot end work on the new question.
    if not explorations.new_input(conn, exploration_id, found.n):
        if outcome is RoundOutcome.DONE:
            _conclusion(conn, found)
            return
        if outcome is RoundOutcome.STUCK:
            explorations.set_status(
                conn,
                exploration_id,
                ExplorationStatus.STUCK,
                f"round {found.n} asks you a question",
                waiting_after=found.n,
            )
            return
        if _needs_direction(conn, found, answered=answered):
            return
        stuck, waiting = _flat(conn, exploration)
        if not stuck and found.version is not None:
            stuck = _flip_flop(conn, exploration_id)
        if stuck is not None:
            explorations.set_status(conn, exploration_id, ExplorationStatus.STUCK, stuck, waiting_after=waiting)
            return
    over = exploration_budget.over_budget(exploration, exploration_budget.spent(conn, exploration_id))
    if over is not None:
        explorations.set_status(conn, exploration_id, ExplorationStatus.SPENT, over)


def _flat(conn: sqlite3.Connection, exploration: records.Exploration) -> tuple[str | None, int | None]:
    """Say why `exploration` is stuck when its last `FLAT_ROUNDS` rounds brought nothing new, or None.

    Only the rounds started since it last became open count, so the operator's reply buys it that many again.

    Returns:
        The reason, if any, and the round number for a question only when all those rounds succeeded.
    """
    query = records.select(records.ExplorationRound).where(
        "exploration_id = ? AND outcome IS NOT NULL AND started_at >= ?",
        exploration.id,
        exploration.status_at,
    )
    last = query.order_by("n DESC").limit(FLAT_ROUNDS).all(conn)
    if len(last) < FLAT_ROUNDS or any(brought_new(conn, r) for r in last):
        return None, None
    failed = [r for r in last if r.outcome in _NOTHING]
    if not failed:
        return f"{FLAT_ROUNDS} rounds in a row found nothing new", last[0].n
    why = _why_nothing(conn, failed[0])
    if len(failed) == FLAT_ROUNDS:
        return f"{FLAT_ROUNDS} rounds in a row failed or were refused: {why}", None
    # A broken setup is never heard as quiet, though the rounds before it were.
    return f"{FLAT_ROUNDS} rounds in a row brought nothing new, {len(failed)} of them failed or refused: {why}", None


def _why_nothing(conn: sqlite3.Connection, found: records.ExplorationRound) -> str:
    """Say why `found`, a round that failed or was refused, brought nothing.

    Returns:
        Canopy's words, never a round's: a refusal's reason, the harness's note, or that the round said it failed.
    """
    if found.outcome is RoundOutcome.REFUSED and found.refused_reason:
        return found.refused_reason
    run = records.select(records.ChoreRun).where("id = ?", found.run_id).one(conn)
    harness = json.loads(run.result_json or "{}").get("harness") if run is not None else None
    return harness or "the round reported that it failed"


def _flip_flop(conn: sqlite3.Connection, exploration_id: int) -> str | None:
    """Say why the exploration is stuck when its leading idea went back to one it had left, or None.

    Read over the brief's versions by their `leading` key, a typed column: the newest version returned to a key that
    led before, and that is the `FLIP_FLOPS`th such return.

    Returns:
        The reason, in canopy's words, or None.
    """
    query = records.select(records.ExplorationBrief).where("exploration_id = ?", exploration_id).order_by("version")
    led: list[str] = []
    returns = 0
    returned = False
    for row in query.all(conn):
        returned = False
        if row.leading is None or (led and led[-1] == row.leading):
            continue
        returned = row.leading in led
        returns += returned
        led.append(row.leading)
    if not returned or returns < FLIP_FLOPS:
        return None
    return f"the leading idea went back and forth between `{led[-2]}` and `{led[-1]}`"


def _at(conn: sqlite3.Connection, found: records.ExplorationRound, version: int) -> Brief:
    """Return version `version` of the brief of `found`'s exploration; `EMPTY` for 0, or one canopy cannot read."""
    query = records.select(records.ExplorationBrief).where(
        "exploration_id = ? AND version = ?",
        found.exploration_id,
        version,
    )
    row = query.one(conn)
    parsed = exploration_brief.parse(row.brief_json) if row is not None else None
    return parsed if parsed is not None else exploration_brief.EMPTY
