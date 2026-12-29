"""Explorations written by hand, for the tests of what reads them (DESIGN §47).

The operator's side is played through canopy's own functions, as their commands call them: `opened` opens one and
`advised` sends it advice. What a round leaves is written as rows: `a_round` is a round with its run, `a_version` the
version of the brief it made, `adopted` the two at once for a brief given whole, and `answered` its answer to a word
of advice. Nothing here runs an agent.

**Briefs and reports.** Briefs and round reports written by hand, and generated, for the tests of the rules.

**The world.** An exploration reads one source, `docs`, which this round's snapshot holds as the three files of `DOCS`.
A brief is built a piece at a time, `brief(candidates=[candidate("cache")], leading="cache")`, each piece with text of
its own so a test names only what it is about. `standing(...)` is what a round starts from, and `report(...)` what its
agent reports, validated as the `result` tool validates it.

**Generated.** `briefs()` draws any brief the models take, whatever its text and keys; `sound_briefs()` draws only
briefs that keep every rule against themselves: keys of their own, a leading idea among the candidates, and plain text.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import TYPE_CHECKING, Final, Unpack

from hypothesis import strategies as st

from canopy.core import conversation, db, exploration_brief, explorations, records
from canopy.core.exploration_brief import Brief, Candidate, DeadEnd, Evidence, OpenQuestion
from canopy.core.exploration_result import Report, Standing
from canopy.core.vocab import ChoreRunStatus, Confidence, ExplorationStatus, RoundOutcome
from canopy.explorations import round as exploration_round
from canopy.explorations import start as exploration_start
from tests.canopy.helpers import present, reported, scripted

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Iterator, Mapping, Sequence
    from collections.abc import Set as AbstractSet
    from datetime import datetime
    from pathlib import Path

    from canopy.core.context import Context
    from tests.canopy.helpers import Behavior, Called

#: A question an operator might open an exploration of.
QUESTION: Final = "Why are the nightly builds slow, and what is the cheapest fix?"
#: The source the explorations opened here read: a name, and a path nothing reads.
NOTES: Final = explorations.Source("notes", "/srv/notes")
#: Why the harness found an exploration stuck, in the tests that need a reason.
FLAT: Final = "its last 3 rounds left the brief as it was"


def opened(
    conn: sqlite3.Connection,
    question: str = QUESTION,
    *sources: explorations.Source,
    max_rounds: int = explorations.DEFAULT_ROUNDS,
    max_cost_usd: float | None = None,
) -> records.Exploration:
    """An exploration of `question` the operator opened from the CLI, reading `sources`, `NOTES` if none."""
    found = explorations.open_(
        conn,
        question,
        sources=sources or (NOTES,),
        max_rounds=max_rounds,
        max_cost_usd=max_cost_usd,
    )
    accept_sources(conn, found.id)
    return found


def legacy_open(conn: sqlite3.Connection, source: explorations.Source) -> records.Exploration:
    """An opening as recorded before migration 0067."""
    before = records.Exploration(
        id=1,
        until=None,
        max_cost_usd=None,
        status_reason=None,
        seen_version=0,
        seen_at=None,
        question=QUESTION,
        sources_json=json.dumps([{"name": source.name, "path": source.path}]),
        every_minutes=1440,
        max_rounds=20,
        status=ExplorationStatus.OPEN,
        status_at=db.now(),
        channel="cli",
        opened_at=db.now(),
    )
    records.insert(
        records.Exploration,
        question=before.question,
        sources_json=before.sources_json,
        every_minutes=before.every_minutes,
        max_rounds=before.max_rounds,
        status=before.status,
        status_at=before.status_at,
        channel=before.channel,
        opened_at=before.opened_at,
    ).run(conn)
    return before


def legacy_round(conn: sqlite3.Connection, *, outcome: RoundOutcome, n: int = 1) -> int:
    """Record a round before migration 0071, without selecting the columns added later. Return its id."""
    now = db.now()
    run = records.insert(
        records.ChoreRun,
        chore="exploration:1",
        started_at=now,
        ended_at=now,
        status=ChoreRunStatus.FAILED if outcome is RoundOutcome.FAILED else ChoreRunStatus.OK,
        log_path="round.log",
        cost_usd=0.5,
    ).run(conn)
    made = records.insert(
        records.ExplorationRound,
        exploration_id=1,
        n=n,
        run_id=db.rowid(run),
        sources_json="[]",
        duties_json="{}",
        outcome=outcome,
        version=1 if outcome is RoundOutcome.REVISED else None,
        started_at=now,
        ended_at=now,
    ).run(conn)
    return db.rowid(made)


def accept_sources(conn: sqlite3.Connection, exploration_id: int = 1) -> None:
    """Play the operator saying Yes to each proposal before the rounds in a test."""
    for source in explorations.resources(conn, exploration_id):
        explorations.decide(conn, exploration_id, source.id, accept=True)


def advised(conn: sqlite3.Connection, exploration_id: int, text: str, *, question_id: int | None = None) -> int:
    """The operator's advice `text` to exploration `exploration_id`, as `canopy reply` records it: its message's id."""
    ref = conversation.Ref(conversation.EXPLORATION, str(exploration_id))
    return conversation.reply(conn, ref, text, channel="cli", question_id=question_id).message_id


def a_round(
    conn: sqlite3.Connection,
    exploration_id: int,
    *,
    outcome: RoundOutcome | None = RoundOutcome.UNCHANGED,
    cost_usd: float | None = None,
    summary: str | None = None,
    said: str | None = None,
) -> records.ExplorationRound:
    """The next round of exploration `exploration_id`, ended with `outcome`, or still running when it is None.

    Its run is a chore run named for the exploration, which cost `cost_usd`, or reported no cost when that is None.
    """
    now = db.now()
    ended = None if outcome is None else now
    run = records.insert(
        records.ChoreRun,
        chore=f"{explorations.PREFIX}{exploration_id}",
        started_at=now,
        ended_at=ended,
        status=ChoreRunStatus.RUNNING if outcome is None else ChoreRunStatus.OK,
        log_path="round.log",
        cost_usd=cost_usd,
    ).run(conn)
    [made] = records.insert(
        records.ExplorationRound,
        exploration_id=exploration_id,
        n=len(explorations.rounds_of(conn, exploration_id)) + 1,
        run_id=present(run.lastrowid),
        sources_json="[]",
        duties_json="{}",
        outcome=outcome,
        summary=summary,
        said=said,
        started_at=now,
        ended_at=ended,
    ).returned(conn)
    return made


def a_version(
    conn: sqlite3.Connection,
    made_by: records.ExplorationRound,
    *,
    leading: str | None = None,
    confidence: Confidence = Confidence.LOW,
) -> records.ExplorationBrief:
    """The next version of the brief of `made_by`'s exploration, which that round made, as its row names."""
    version = explorations.newest_version(conn, made_by.exploration_id) + 1
    [made] = records.insert(
        records.ExplorationBrief,
        exploration_id=made_by.exploration_id,
        version=version,
        round_id=made_by.id,
        brief_json="{}",
        sha256=f"brief-{version}",
        leading=leading,
        confidence=confidence,
        size=2,
        created_at=db.now(),
    ).returned(conn)
    records.update(records.ExplorationRound).set(version=version).where("id = ?", made_by.id).run(conn)
    return made


def adopted(
    conn: sqlite3.Connection,
    exploration_id: int,
    found: Brief,
    *,
    cost_usd: float | None = None,
) -> records.ExplorationRound:
    """A round of exploration `exploration_id` that revised its brief to `found`, kept as its next version."""
    made_by = a_round(conn, exploration_id, outcome=RoundOutcome.REVISED, cost_usd=cost_usd)
    row = a_version(conn, made_by, leading=found.leading, confidence=found.confidence)
    kept = records.update(records.ExplorationBrief).set(
        brief_json=exploration_brief.stored(found),
        sha256=exploration_brief.sha256(found),
        size=exploration_brief.size(found),
    )
    kept.where("id = ?", row.id).run(conn)
    return made_by


def answered(conn: sqlite3.Connection, by: records.ExplorationRound, message_id: int, answer: str) -> None:
    """Round `by`'s answer to the operator's advice `message_id`."""
    records.insert(
        records.ExplorationAnswer,
        exploration_id=by.exploration_id,
        round_id=by.id,
        message_id=message_id,
        answer=answer,
        answered_at=db.now(),
    ).run(conn)


#: The source every helper names, and its files as a round's snapshot holds them, each with its hash.
SOURCE: Final = "docs"
DOCS: Final[Mapping[str, str]] = {"notes/a.md": "a" * 64, "notes/b.md": "b" * 64, "log.txt": "c" * 64}
#: Text no rule refuses: no word of it can be taken for a secret, and it spells no credential's name.
_PLAIN: Final = "adehilmnotu ."


def evidence(text: str = "the log shows it", path: str = "notes/a.md", source: str = SOURCE) -> Evidence:
    """One piece of evidence from a file of `docs`."""
    return Evidence(text=text, source=source, path=path)


def candidate(
    key: str,
    title: str | None = None,
    *,
    claim: str | None = None,
    supports: Sequence[Evidence] = (),
    against: Sequence[Evidence] = (),
) -> Candidate:
    """A candidate whose title and claim say its key, unless given."""
    return Candidate(
        key=key,
        title=title if title is not None else f"The {key} idea",
        claim=claim if claim is not None else f"What {key} claims.",
        supports=tuple(supports),
        against=tuple(against),
    )


def dead_end(key: str, title: str | None = None, why: str = "the logs rule it out") -> DeadEnd:
    """A dead end whose title says its key, unless given."""
    return DeadEnd(key=key, title=title if title is not None else f"The {key} idea", why=why)


def question(key: str, text: str | None = None) -> OpenQuestion:
    """An open question whose text says its key, unless given."""
    return OpenQuestion(key=key, text=text if text is not None else f"What about {key}?")


def brief(
    thinking: str = "We think this.",
    *,
    leading: str | None = None,
    confidence: Confidence = Confidence.LOW,
    candidates: Sequence[Candidate] = (),
    open_questions: Sequence[OpenQuestion] = (),
    dead_ends: Sequence[DeadEnd] = (),
) -> Brief:
    """A brief of the pieces given."""
    return Brief(
        thinking=thinking,
        leading=leading,
        confidence=confidence,
        candidates=tuple(candidates),
        open_questions=tuple(open_questions),
        dead_ends=tuple(dead_ends),
    )


def standing(
    last: Brief = exploration_brief.EMPTY,
    *,
    sources: Mapping[str, Mapping[str, str]] | None = None,
    read: AbstractSet[tuple[str, str]] = frozenset(),
    advice: Sequence[int] = (),
    refute: str | None = None,
    prune: bool = False,
    ruled_out: AbstractSet[str] = frozenset(),
) -> Standing:
    """What a round starts from: the brief `last`, `docs` as `DOCS` unless `sources` says otherwise, and its duties."""
    return Standing(
        brief=last,
        sources={SOURCE: DOCS} if sources is None else sources,
        read=read,
        advice=tuple(advice),
        refute=refute,
        prune=prune,
        ruled_out=ruled_out,
    )


def decision(
    *,
    why: str = "The logs describe different clusters.",
    answer: str = "North",
    effect: str = "Check the cache.",
) -> dict[str, object]:
    """What would change with the answer to a round's question."""
    return {
        "why": why,
        "options": [{"answer": answer, "effect": effect}, {"answer": "South", "effect": "Check the disk."}],
    }


def report(status: str, **fields: object) -> Report:
    """A round's report, read from the fields a `result` call carries: a model among them is sent as its JSON."""
    return Report.model_validate(
        {"status": status} | {name: _sent(value) for name, value in fields.items()},
    )


def revised(new: Brief, **fields: object) -> Report:
    """A `revised` report of the brief `new`, with a step and a summary unless `fields` gives them."""
    said: dict[str, object] = {"summary": "Read the notes.", "step": {"kind": "read", "why": "Nothing is read yet."}}
    return report("revised", **(said | {"brief": new} | fields))


def reads(*paths: str, source: str = SOURCE) -> list[dict[str, str]]:
    """A report's `reads`: each of `paths` in `docs`, with a gist."""
    return [{"source": source, "path": path, "gist": "what it holds"} for path in paths]


def refutation(target: str, outcome: str = "held") -> dict[str, str]:
    """A report's `refutation` of `target`."""
    return {"target": target, "attempt": "Looked for a run where it fails, and found none.", "outcome": outcome}


def undescribed(schema: object, at: str = "") -> list[str]:
    """Find each field of a tool's input `schema`, at any depth, that has no description.

    The walk `tests/canopy/loop/test_mcp.py` holds every registered contract to; the exploration's is held to it
    here until it is registered.

    Returns:
        Each such field's path.
    """
    if isinstance(schema, list):
        return [path for item in schema for path in undescribed(item, at)]
    if not isinstance(schema, dict):
        return []
    found: list[str] = []
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict):
            for name, field in value.items():
                if not (isinstance(field, dict) and field.get("description")):
                    found.append(f"{at}{name}")
                found += undescribed(field, f"{at}{name}.")
        else:
            found += undescribed(value, at)
    return found


def briefs(text: st.SearchStrategy[str] | None = None) -> st.SearchStrategy[Brief]:
    """Any brief the models take: its keys may repeat, its leading idea may be no candidate, its text is `text`."""
    said = st.text(max_size=40) if text is None else text
    filled = said.filter(lambda value: bool(value.split()))
    key = st.from_regex(exploration_brief.KEY_RE, fullmatch=True)
    path = st.from_regex(r"[a-z]{1,6}(/[a-z]{1,6}){0,2}\.md", fullmatch=True)
    cited = st.lists(st.builds(Evidence, text=filled, source=st.just(SOURCE), path=path), max_size=2).map(tuple)
    return st.builds(
        Brief,
        thinking=said,
        leading=st.none() | key,
        confidence=st.sampled_from(Confidence),
        candidates=st.lists(
            st.builds(Candidate, key=key, title=filled, claim=filled, supports=cited, against=cited),
            max_size=3,
        ).map(tuple),
        open_questions=st.lists(st.builds(OpenQuestion, key=key, text=filled), max_size=3).map(tuple),
        dead_ends=st.lists(st.builds(DeadEnd, key=key, title=filled, why=filled), max_size=3).map(tuple),
    )


def sound_briefs() -> st.SearchStrategy[Brief]:
    """Briefs that keep every rule against themselves, so `exploration_brief.refusal(b, b)` is None."""
    plain = st.text(alphabet=_PLAIN, max_size=40)
    return briefs(plain).map(_sound)


def all_read(found: Brief) -> frozenset[tuple[str, str]]:
    """The `(source, path)` of every file `found`'s evidence cites: a record of reads under which all of it is cited."""
    return frozenset((e.source, e.path) for c in found.candidates for e in (*c.supports, *c.against))


def _sent(value: object) -> object:
    return value.model_dump(mode="json") if isinstance(value, Brief) else value


def _sound(drawn: Brief) -> Brief:
    """`drawn` with each key kept by its first holder alone, leading with its first candidate when it leads at all."""
    ideas = _keyed([*drawn.candidates, *drawn.dead_ends])
    candidates = [idea for idea in ideas if isinstance(idea, Candidate)]
    return brief(
        drawn.thinking,
        leading=candidates[0].key if drawn.leading is not None and candidates else None,
        confidence=drawn.confidence,
        candidates=candidates,
        open_questions=_keyed(drawn.open_questions),
        dead_ends=[idea for idea in ideas if isinstance(idea, DeadEnd)],
    )


def _keyed[T: (Candidate | DeadEnd, OpenQuestion)](items: Sequence[T]) -> list[T]:
    """The first of `items` under each key, in their order."""
    first: dict[str, T] = {}
    for item in items:
        first.setdefault(item.key, item)
    return list(first.values())


# Rounds run for real, against a source on disk (`canopy.explorations`).


def sourced(root: Path, files: Mapping[str, str], name: str = SOURCE) -> explorations.Source:
    """A source `name`, a directory under `root` holding `files`, each path with its text, over what is there."""
    for path, text in files.items():
        target = root / name / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return explorations.Source(name, str(root / name))


def run_round(
    ctx: Context,
    exploration_id: int,
    reports: Report | Callable[[exploration_start.Prepared], Report | None] | None,
    *,
    now: datetime | None = None,
    note: str = "",
) -> records.ExplorationRound:
    """The next round of exploration `exploration_id`, prepared and settled here, with no agent's process between.

    `reports` is what its agent reported, None for a run that reported nothing, or a function of the round as
    prepared, for a report that depends on what the round was given.
    """
    exploration = present(explorations.get(ctx.conn, exploration_id))
    prepared = exploration_start.prepare(ctx, exploration, tick_id=None, now=now)
    sent = reports(prepared) if callable(reports) else reports
    return exploration_round.settle(ctx, prepared.round.id, sent, note=note)


@contextmanager
def round_reports(
    sent: Report | None,
    *commands: list[str],
    tools: Sequence[Called] = (),
    **behavior: Unpack[Behavior],
) -> Iterator[None]:
    """Until the block ends, the fake agent a round runs reports `sent` with its `result` tool, or nothing if None.

    It makes the calls `tools` names first. The fake holds no permission: what it could call here, the runtime refuses.
    """
    report = "" if sent is None else sent.model_dump(mode="json", exclude_none=True)
    with scripted("EXPLORATION", reported(report, commands, tools), behavior):
        yield
