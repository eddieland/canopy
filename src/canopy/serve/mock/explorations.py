"""The mock journal's explorations (DESIGN §47), for `python -m canopy.serve --mock`.

One in each state the page shows: open for three weeks with a brief at its sixth version and a change of view the
operator has not read, stuck on a question its last round asks, done, its budget spent, and opened today with
a scoping draft. Every version of a brief here passes the rules a round's revision is held to (`exploration_brief`).

A round is a chore's run, which the reports and the spend read, a year of them back. So that no other page of the
mock counts one, each round's run here is dated `_RUN_AGE` before its round, past every report's window, reports no
cost, keeps no session, and none runs: the rounds carry the times the explorations' pages show, and their runs' rows
alone are older than they would be in a real journal.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from canopy.core import exploration_brief, exploration_budget, exploration_result, exploration_rounds, records
from canopy.core.exploration_brief import Brief
from canopy.core.vocab import ChoreRunStatus, ExplorationSourceKind, ExplorationStatus, RoundOutcome, SourceState

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

#: The exploration whose brief changed its view since the operator last read it, and the versions it has.
OPEN: Final = 1
OPEN_VERSIONS: Final = 6
#: The others, by where each stands.
STUCK: Final = 2
DONE: Final = 3
SPENT: Final = 4
NEW: Final = 5
#: The home the sources' paths are under: no one's.
_HOME: Final = "/home/mock-operator"
_DAY: Final = 24 * 60
#: How long before its round each round's run is dated: past the year the monthly report reads.
_RUN_AGE: Final = 400 * _DAY

type _Evidence = tuple[str, str, str]


def _evidence(entries: Sequence[_Evidence]) -> list[dict[str, str]]:
    return [{"text": text, "source": source, "path": path} for text, source, path in entries]


def _candidate(
    key: str,
    title: str,
    claim: str,
    supports: Sequence[_Evidence] = (),
    against: Sequence[_Evidence] = (),
) -> dict[str, object]:
    return {
        "key": key,
        "title": title,
        "claim": claim,
        "supports": _evidence(supports),
        "against": _evidence(against),
    }


def _brief(
    thinking: str,
    leading: str | None,
    confidence: str,
    candidates: Sequence[Mapping[str, object]],
    questions: Mapping[str, str],
    *,
    dead_ends: Sequence[tuple[str, str, str]] = (),
) -> Brief:
    return Brief.model_validate(
        {
            "thinking": thinking,
            "leading": leading,
            "confidence": confidence,
            "candidates": list(candidates),
            "open_questions": [{"key": key, "text": text} for key, text in questions.items()],
            "dead_ends": [{"key": key, "title": title, "why": why} for key, title, why in dead_ends],
        },
    )


_FORM: Final = _candidate(
    "address-form",
    "The new address form loses mobile shoppers",
    "The September release replaced the one-page address form with a three-step one, and phones abandon at step two.",
    supports=[
        ("Abandonment at the address step rose from 18% to 31% on phones.", "notes", "funnel/2026-09-weekly.md"),
        ("Six support tickets in a week mention the postcode field clearing itself.", "tickets", "export-0926.md"),
    ],
)
_FORM_DOUBTED: Final = _candidate(
    "address-form",
    "The new address form loses mobile shoppers",
    "The September release replaced the one-page address form with a three-step one, and phones abandon at step two.",
    supports=[
        ("Abandonment at the address step rose from 18% to 31% on phones.", "notes", "funnel/2026-09-weekly.md"),
        ("Six support tickets in a week mention the postcode field clearing itself.", "tickets", "export-0926.md"),
    ],
    against=[
        ("Desktop conversion fell by the same share, and desktop kept the old form.", "notes", "funnel/by-device.md"),
    ],
)
_RETRIES: Final = _candidate(
    "payment-retries",
    "Declined cards are no longer retried",
    "The release moved payment to the new gateway client, which does not retry a soft decline as the old one did.",
    supports=[
        ("Soft declines that end an order went from 2% of attempts to 9%.", "notes", "payments/decline-codes.md"),
    ],
)
_RETRIES_LED: Final = _candidate(
    "payment-retries",
    "Declined cards are no longer retried",
    "The release moved payment to the new gateway client, which does not retry a soft decline as the old one did.",
    supports=[
        ("Soft declines that end an order went from 2% of attempts to 9%.", "notes", "payments/decline-codes.md"),
        ("The drop is the same on every device, as a payment fault would be.", "notes", "funnel/by-device.md"),
        ("The old client's retry is named in the migration notes as not ported.", "notes", "payments/migration.md"),
    ],
    against=[
        ("One week's tickets name the form four times as often as a declined card.", "tickets", "export-0926.md"),
    ],
)
_BUNDLE: Final = _candidate(
    "slow-bundle",
    "The checkout bundle got slower to load",
    "The release added the address lookup library to the checkout bundle, so the page is interactive later.",
    supports=[("Time to interactive on checkout went from 2.1 s to 3.4 s.", "notes", "perf/lighthouse-runs.md")],
    against=[("The sessions that leave do so after the page is interactive.", "notes", "funnel/2026-09-weekly.md")],
)
_BOTS: Final = ("bot-traffic", "A wave of bot traffic", "Sessions per visitor and the user agents are as in August.")
_PRICING: Final = ("pricing-change", "The shipping price change", "It went live two weeks after the drop began.")
_COUPON: Final = ("coupon-field", "The coupon field's new place", "Orders with and without a coupon fell alike.")
_Q_REGION: Final = {"by-region": "Is the drop the same in every region, or only where the gateway changed?"}
_Q_RETRY: Final = {"retry-count": "How many orders did the old client's retry save in an ordinary week?"}
_Q_STEP: Final = {"step-two": "What do phones do at the address step's second page before they leave?"}

#: Each version of the open exploration's brief, the oldest first.
_OPEN_BRIEFS: Final[tuple[Brief, ...]] = (
    _brief(
        "Conversion fell about four points the week of the September release. The first notes point at the new "
        "address form on phones, on one week's figures.",
        None,
        "low",
        [_FORM],
        _Q_STEP,
    ),
    _brief(
        "Two ideas now: the address form, and declined cards that are no longer retried. The form has more behind it.",
        "address-form",
        "low",
        [_FORM, _RETRIES],
        _Q_STEP | _Q_RETRY,
    ),
    _brief(
        "The address form still leads. The slower bundle is real but looks too small to explain four points.",
        "address-form",
        "medium",
        [_FORM, _RETRIES, _BUNDLE],
        _Q_STEP | _Q_RETRY,
        dead_ends=[_BOTS],
    ),
    _brief(
        "The address form leads on the phone figures. Bot traffic and the shipping price are ruled out.",
        "address-form",
        "medium",
        [_FORM, _RETRIES, _BUNDLE],
        _Q_STEP | _Q_RETRY,
        dead_ends=[_BOTS, _PRICING],
    ),
    _brief(
        "The form's lead is weaker than it looked: desktop kept the old form and fell as far. What the two share is "
        "the payment step.",
        "address-form",
        "low",
        [_FORM_DOUBTED, _RETRIES, _BUNDLE],
        _Q_RETRY | _Q_REGION,
        dead_ends=[_BOTS, _PRICING, _COUPON],
    ),
    _brief(
        "Declined cards that are no longer retried now explain the drop best: it is the same on every device, the "
        "decline figures moved the week of the release, and the migration notes say the retry was not ported. The "
        "address form is a real problem on phones, but a smaller one.\n\n"
        "What would change this: a region where the gateway did not change and conversion fell all the same.",
        "payment-retries",
        "medium",
        [_RETRIES_LED, _FORM_DOUBTED, _BUNDLE],
        _Q_RETRY | _Q_REGION,
        dead_ends=[_BOTS, _PRICING, _COUPON],
    ),
)
_STUCK_BRIEF: Final = _brief(
    "The nightly export's slow step is the join against the audit table; nothing read since says why it grew.",
    "audit-join",
    "low",
    [
        _candidate(
            "audit-join",
            "The join against the audit table",
            "The export joins every order to its audit rows, and the audit table tripled this year.",
            supports=[("The join's step takes 41 of the export's 58 minutes.", "runbooks", "export/timings.md")],
        ),
    ],
    {"audit-growth": "Which writer filled the audit table, and is it still writing?"},
)
_DONE_BRIEFS: Final[tuple[Brief, ...]] = (
    _brief(
        "Three flaky suites are named in the notes; the login suite fails most.",
        None,
        "low",
        [
            _candidate(
                "shared-db",
                "Suites share one test database",
                "The login and billing suites write the same rows when they run side by side.",
                supports=[("Both suites create the user `fixture-1`.", "ci-notes", "flaky/2026-09.md")],
            ),
        ],
        {"order": "Do the failures follow the order the suites start in?"},
    ),
    _brief(
        "The suites that fail are the ones that share the test database, and only when they run side by side.",
        "shared-db",
        "high",
        [
            _candidate(
                "shared-db",
                "Suites share one test database",
                "The login and billing suites write the same rows when they run side by side.",
                supports=[
                    ("Both suites create the user `fixture-1`.", "ci-notes", "flaky/2026-09.md"),
                    ("No run with one worker failed in 40 tries.", "ci-notes", "flaky/serial-runs.md"),
                ],
            ),
        ],
        {},
        dead_ends=[("slow-runner", "A slow CI runner", "The failures are spread over every runner alike.")],
    ),
)
_SPENT_BRIEF: Final = _brief(
    "Two vendors fit the search needs on paper; the notes do not yet say what either costs at our volume.",
    "hosted-index",
    "low",
    [
        _candidate(
            "hosted-index",
            "A hosted search index",
            "A hosted index covers the typo tolerance and the facets the notes ask for.",
            supports=[("The requirements list typo tolerance first.", "search-notes", "requirements.md")],
        ),
        _candidate(
            "own-cluster",
            "Run our own cluster",
            "Our own cluster costs less per query once past the volume the notes expect next year.",
        ),
    ],
    {"volume": "How many queries a month do the notes expect by next summer?"},
)


@dataclass(frozen=True)
class _Round:
    """A round as `seed` writes it."""

    #: Minutes after T0 it started; it ran for a quarter of an hour.
    started: int
    outcome: RoundOutcome
    step: tuple[str, str]
    summary: str
    #: The brief it made; None when it made none.
    brief: Brief | None = None
    refused: str | None = None
    #: What it asked the operator, ending stuck, or concluded, ending done; None for any other round.
    said: str | None = None
    decision: exploration_result.Decision | None = None
    #: The advice it answered, by its place in the exploration's advice, and each answer.
    answers: Mapping[int, str] | None = None
    held: str | None = None
    #: The operator's reply to a question canopy asked after this round, by its place in the advice.
    reply: int | None = None


@dataclass(frozen=True)
class _Exploration:
    """An exploration as `seed` writes it."""

    id: int
    question: str
    until: str | None
    sources: Mapping[str, str]
    #: Minutes after T0 it was opened.
    opened: int
    status: ExplorationStatus
    reason: str | None
    max_rounds: int
    rounds: Sequence[_Round]
    #: The operator's advice: minutes after T0, the channel, and their words.
    advice: Sequence[tuple[int, str, str]] = ()
    seen_version: int = 0
    #: Whether they read it after its last round; else after its first.
    seen_end: bool = True
    #: What each source's copy held in its newest round: files, files left out, and why it could not be read.
    copied: Mapping[str, tuple[int, int, str | None]] | None = None
    #: Of each source more than one round holds, how many files each round was given, and how many none can be: a source
    #: not named here was given whole.
    given: Mapping[str, tuple[int, int]] = field(default_factory=dict[str, tuple[int, int]])


_EXPLORATIONS: Final[tuple[_Exploration, ...]] = (
    _Exploration(
        id=OPEN,
        question="Why did checkout conversion drop after the September release, and what should we change first?",
        until="Done when one cause explains most of the drop and the notes hold nothing that contradicts it.",
        sources={"notes": f"{_HOME}/notes/checkout-drop", "tickets": f"{_HOME}/exports/support-tickets"},
        opened=-21 * _DAY,
        status=ExplorationStatus.OPEN,
        reason=None,
        max_rounds=20,
        rounds=(
            _Round(
                -21 * _DAY + 30,
                RoundOutcome.REVISED,
                ("read", "Nothing is read yet."),
                "Read the weekly funnel notes: phones abandon at the address step.",
                _OPEN_BRIEFS[0],
            ),
            _Round(
                -19 * _DAY,
                RoundOutcome.REVISED,
                ("read", "The payment notes are unread."),
                "Read the decline codes: soft declines end more orders since the release.",
                _OPEN_BRIEFS[1],
            ),
            _Round(
                -17 * _DAY,
                RoundOutcome.REVISED,
                ("compare", "Two ideas and no third."),
                "Added the slower bundle as a candidate and ruled out bot traffic.",
                _OPEN_BRIEFS[2],
            ),
            _Round(
                -15 * _DAY,
                RoundOutcome.UNCHANGED,
                ("read", "The ticket export is half read."),
                "Read the rest of the ticket export; nothing in it changes the brief.",
            ),
            _Round(
                -13 * _DAY,
                RoundOutcome.REVISED,
                ("answer", "The operator asked about the price change."),
                "The shipping price changed two weeks after the drop began: ruled out.",
                _OPEN_BRIEFS[3],
                answers={
                    0: "No: the shipping price went live on 28 September, two weeks after conversion fell, "
                    "and the weekly figures show no second step down then. It is now a dead end.",
                },
            ),
            _Round(
                -11 * _DAY,
                RoundOutcome.REFUSED,
                ("prune", "The brief repeats itself."),
                "Rewrote the candidates more briefly.",
                refused="the brief drops the candidate `slow-bundle`: keep it, or move it to the dead ends and say why",
            ),
            _Round(
                -8 * _DAY,
                RoundOutcome.REVISED,
                ("refute", "The address form has led for four rounds."),
                "Tried to refute the address form: desktop kept the old form and fell as far. It is weakened.",
                _OPEN_BRIEFS[4],
                answers={
                    1: "By device: phones fell 4.3 points and desktop 4.1, in funnel/by-device.md. The "
                    "address form changed on phones alone, so it cannot explain desktop.",
                },
            ),
            _Round(
                -5 * _DAY,
                RoundOutcome.UNCHANGED,
                ("read", "The migration notes are unread."),
                "Read the gateway migration notes once; a second reading is needed before the brief changes.",
            ),
            _Round(
                -2 * _DAY,
                RoundOutcome.REVISED,
                ("compare", "The form's lead is weak and payment explains both devices."),
                "The leading idea is now the retries the new gateway client does not make.",
                _OPEN_BRIEFS[5],
            ),
        ),
        advice=(
            (-14 * _DAY, "cli", "Could the shipping price change explain it? It went out around then."),
            (-9 * _DAY, "web", "Split the drop by device before you trust the address form."),
            (-2 * _DAY + 5, "web", "Check whether the drop is the same in the regions still on the old gateway."),
        ),
        # They read version 5 and advised while round 9 ran, which made version 6: that one they have not read.
        seen_version=OPEN_VERSIONS - 1,
        copied={"notes": (38, 2, None), "tickets": (4, 0, None)},
        given={"notes": (21, 1)},
    ),
    _Exploration(
        id=STUCK,
        question="What makes the nightly export take an hour, and what would halve it?",
        until=None,
        sources={"runbooks": f"{_HOME}/notes/runbooks", "dumps": f"{_HOME}/exports/query-plans"},
        opened=-10 * _DAY,
        status=ExplorationStatus.STUCK,
        reason="round 4 asks you a question",
        max_rounds=12,
        rounds=(
            _Round(
                -10 * _DAY + 20,
                RoundOutcome.REVISED,
                ("read", "Nothing is read yet."),
                "Read the export's timings: the audit join is most of the hour.",
                _STUCK_BRIEF,
            ),
            _Round(
                -9 * _DAY,
                RoundOutcome.UNCHANGED,
                ("read", "The runbooks may say who writes the audit table."),
                "The runbooks name no writer of the audit table.",
                held="audit-join",
            ),
            _Round(
                -8 * _DAY,
                RoundOutcome.REFUSED,
                ("compare", "A second idea is needed."),
                "Added the index rebuild as a candidate.",
                refused="the evidence of candidate `index-rebuild` cites "
                "`dumps: plans/rebuild.txt`, which no round has read",
            ),
            _Round(
                -7 * _DAY,
                RoundOutcome.STUCK,
                ("read", "The query plans are unread."),
                "The query plans could not be read, and the runbooks hold nothing new.",
                said="The query plans are not at the path you named for `dumps`. Where are they, or should I go on "
                "from the runbooks alone?",
                decision=exploration_result.Decision(
                    why="The runbooks show when the export slows down. Only a plan can show whether the audit "
                    "join scans the whole table.",
                    options=(
                        exploration_result.Option(
                            answer="I can supply the plans.",
                            effect="I can check the join before recommending an index.",
                        ),
                        exploration_result.Option(
                            answer="Use the runbooks alone.",
                            effect="I can rank the likely causes and leave the join unconfirmed.",
                        ),
                    ),
                ),
            ),
        ),
        seen_version=1,
        copied={"runbooks": (12, 0, None), "dumps": (0, 0, "nothing is at the path")},
    ),
    _Exploration(
        id=DONE,
        question="Why are the integration tests flaky on CI and never on a laptop?",
        until="Done when a cause is found that a test run can show.",
        sources={"ci-notes": f"{_HOME}/notes/ci"},
        opened=-16 * _DAY,
        status=ExplorationStatus.DONE,
        reason="round 3 reported its stopping rule met",
        max_rounds=10,
        rounds=(
            _Round(
                -16 * _DAY + 15,
                RoundOutcome.REVISED,
                ("read", "Nothing is read yet."),
                "Read September's flaky test notes: two suites share a fixture user.",
                _DONE_BRIEFS[0],
            ),
            _Round(
                -15 * _DAY,
                RoundOutcome.UNCHANGED,
                ("read", "The runner logs are unread."),
                "The runner notes show failures on every runner alike.",
                reply=0,
            ),
            _Round(
                -14 * _DAY,
                RoundOutcome.DONE,
                ("conclude", "Serial runs never fail."),
                "The suites share one "
                "test database and fail only side by side: 40 serial runs passed. Give each worker its own "
                "database.",
                _DONE_BRIEFS[1],
                said="The flakes come of two suites sharing one test database: give each CI worker its own.",
                answers={0: "All 40 runs with a single worker passed."},
            ),
        ),
        advice=((-15 * _DAY + 40, "web", "Look at the runs with a single worker in flaky/serial-runs.md."),),
        seen_version=2,
        copied={"ci-notes": (9, 1, None)},
    ),
    _Exploration(
        id=SPENT,
        question="Which search vendor fits us, on what the requirements notes ask for?",
        until=None,
        sources={"search-notes": f"{_HOME}/notes/search"},
        opened=-12 * _DAY,
        status=ExplorationStatus.SPENT,
        reason=None,
        max_rounds=3,
        rounds=(
            _Round(
                -12 * _DAY + 10,
                RoundOutcome.REVISED,
                ("read", "Nothing is read yet."),
                "Read the requirements: two kinds of vendor fit.",
                _SPENT_BRIEF,
            ),
            _Round(
                -11 * _DAY,
                RoundOutcome.UNCHANGED,
                ("read", "The pricing notes are unread."),
                "The notes hold no pricing for either.",
            ),
            _Round(
                -10 * _DAY,
                RoundOutcome.UNCHANGED,
                ("compare", "Costs decide between them."),
                "Without the expected volume the two cannot be told apart.",
            ),
        ),
        # Read before its budget ran out, and nothing in its brief changed since: that it ended is all that is new.
        seen_version=1,
        seen_end=False,
        copied={"search-notes": (6, 0, None)},
    ),
    _Exploration(
        id=NEW,
        question="What do the onboarding interviews say new teams get stuck on in their first week?",
        until=None,
        sources={"interviews": f"{_HOME}/notes/onboarding-interviews"},
        opened=-95,
        status=ExplorationStatus.OPEN,
        reason=None,
        max_rounds=20,
        rounds=(
            _Round(
                -90,
                RoundOutcome.UNCHANGED,
                ("compare", "Identify the evidence needed."),
                "Drafted a question and stopping rule.",
            ),
        ),
    ),
)


def briefs() -> dict[int, tuple[Brief, ...]]:
    """Return each exploration's versions of its brief, the oldest first, by the exploration's id."""
    return {e.id: tuple(r.brief for r in e.rounds if r.brief is not None) for e in _EXPLORATIONS}


def seed(conn: sqlite3.Connection, state_dir: Path, at: Callable[[int], str]) -> None:
    """Insert the explorations, each one's rounds with their runs, its brief's versions, its reads, and its advice."""
    for exploration in _EXPLORATIONS:
        _seed(conn, state_dir, at, exploration)
    records.insert(
        records.ExplorationChange,
        exploration_id=OPEN,
        after_round=1,
        question_was="Why did checkout conversion drop on phones?",
        until_was=None,
        changed_at=at(-20 * _DAY),
    ).run(conn)
    records.insert(
        records.ExplorationFreshness,
        exploration_id=STUCK,
        source="runbooks",
        days=30,
        set_at=at(-10 * _DAY),
    ).run(conn)


def _seed(conn: sqlite3.Connection, state_dir: Path, at: Callable[[int], str], e: _Exploration) -> None:
    last = e.rounds[-1].started + 15 if e.rounds else e.opened
    records.insert(
        records.Exploration,
        id=e.id,
        question=e.question,
        until=e.until,
        sources_json=json.dumps([{"name": name, "path": path} for name, path in e.sources.items()]),
        every_minutes=_DAY,
        max_rounds=e.max_rounds,
        max_cost_usd=None,
        status=e.status,
        status_reason=e.reason,
        waiting_after=len(e.rounds) if e.status is ExplorationStatus.STUCK else None,
        status_at=at(last if e.status is not ExplorationStatus.OPEN else e.opened),
        channel="cli",
        opened_at=at(e.opened),
        seen_version=e.seen_version,
        seen_at=at(last if e.seen_end else e.rounds[0].started + 15) if e.seen_version else None,
    ).run(conn)
    for name, path in e.sources.items():
        records.insert(
            records.ExplorationSource,
            exploration_id=e.id,
            name=name,
            path=path,
            kind=ExplorationSourceKind.DIRECTORY,
            origin="opening",
            proposer="operator",
            reason="Named at opening",
            proposed_at=at(e.opened),
            state=SourceState.PROPOSED if e.id == NEW else SourceState.ACCEPTED,
            decided_at=None if e.id == NEW else at(e.opened),
        ).run(conn)
    if e.id == DONE:
        text = "Allow two days to move the archive."
        digest = hashlib.sha256(text.encode()).hexdigest()
        [page] = records.insert(
            records.ExplorationSource,
            exploration_id=e.id,
            name="manual",
            kind=ExplorationSourceKind.PAGE,
            path="https://example.org/migration",
            state=SourceState.ACCEPTED,
            proposer="operator",
            origin="added",
            reason="Check the vendor's estimate",
            proposed_at=at(e.opened),
            decided_at=at(e.opened),
            fetched_at=at(last),
            page_text=text,
            sha256=digest,
            fetch_note="first copy",
        ).returned(conn)
        records.insert(
            records.ExplorationFetch,
            source_id=page.id,
            host="example.org",
            started_at=at(last),
            ended_at=at(last),
            after_sha=digest,
            note="first copy",
        ).run(conn)
    if e.id == NEW:
        for name, kind, path, state, proposer in (
            (
                "minutes",
                ExplorationSourceKind.FILE,
                "/home/mock-operator/notes/first-week.md",
                SourceState.PROPOSED,
                "agent",
            ),
            ("handbook", ExplorationSourceKind.PAGE, "https://example.org/start", SourceState.PROPOSED, "canopy"),
            ("old", ExplorationSourceKind.FILE, "/home/mock-operator/notes/old.md", SourceState.REJECTED, "operator"),
        ):
            records.insert(
                records.ExplorationSource,
                exploration_id=e.id,
                name=name,
                kind=kind,
                path=path,
                state=state,
                proposer=proposer,
                origin="unverified" if name == "handbook" else "added",
                reason="Compare setup advice with first week interviews",
                proposed_at=at(e.opened),
                decided_at=at(last) if state is SourceState.REJECTED else None,
            ).run(conn)
    messages = [_advise(conn, at, e, n, entry) for n, entry in enumerate(e.advice)]
    version, read = 0, set[tuple[str, str]]()
    for n, entry in enumerate(e.rounds, start=1):
        made = version + 1 if entry.brief is not None else None
        round_id = _round(conn, state_dir=state_dir, at=at, e=e, n=n, entry=entry, version=made, messages=messages)
        if e.id == NEW:
            records.insert(
                records.ExplorationScope,
                exploration_id=e.id,
                prompt=e.question,
                round_id=round_id,
                question="Which setup steps delay a new team in its first week?",
                until="Identify two delays reported independently by at least three teams each.",
                missing="Compare interview notes with the published setup instructions.",
            ).run(conn)
        if entry.brief is not None:
            version += 1
            _version(
                conn,
                exploration_id=e.id,
                round_id=round_id,
                version=version,
                brief=entry.brief,
                created=at(entry.started + 15),
            )
            _reads(
                conn,
                exploration_id=e.id,
                round_id=round_id,
                brief=entry.brief,
                read=read,
                when=at(entry.started + 10),
            )
        for place, answer in (entry.answers or {}).items():
            records.insert(
                records.ExplorationAnswer,
                exploration_id=e.id,
                round_id=round_id,
                message_id=messages[place],
                answer=answer,
                answered_at=at(entry.started + 15),
            ).run(conn)
    found = records.select(records.Exploration).where("id = ?", e.id).one(conn)
    if found is not None and e.status is ExplorationStatus.SPENT:
        # In canopy's own words, from the rounds as written.
        why = exploration_budget.over_budget(found, exploration_budget.spent(conn, e.id))
        records.update(records.Exploration).set(status_reason=why).where("id = ?", e.id).run(conn)


def _advise(
    conn: sqlite3.Connection,
    at: Callable[[int], str],
    e: _Exploration,
    n: int,
    entry: tuple[int, str, str],
) -> int:
    """Return the id of the message it inserts: one piece of the operator's advice to `e`."""
    sent, channel, body = entry
    insert = records.insert(
        records.Message,
        subject_kind="exploration",
        subject_id=str(e.id),
        at=at(sent),
        source="operator",
        kind="reply",
        channel=channel,
        body=body,
        submission=f"mock-advice-{e.id}-{n}",
    )
    [written] = insert.returned(conn)
    return written.id


def _snapshot(e: _Exploration, name: str, *, newest: bool) -> dict[str, object]:
    """Return a copy with every cited path among the files given, with room for files no round has read."""
    count, left_out, problem = (e.copied or {}).get(name, (0, 0, None))
    given, large = e.given.get(name, (count, 0))
    cited = sorted(
        {
            evidence.path
            for entry in e.rounds
            if entry.brief
            for candidate in entry.brief.candidates
            for evidence in (*candidate.supports, *candidate.against)
            if evidence.source == name
        },
    )
    paths = [*cited, *(f"file-{i}.md" for i in range(len(cited), count - large))]
    too_large = [f"large-{i}.md" for i in range(large)]
    source: dict[str, object] = {
        "name": name,
        "digest": f"{e.id:02x}" * 32,
        "files": count,
        "bytes": count * 2100,
        "left_out": left_out,
        # Only the newest round's copy met the source that is gone.
        "problem": problem if newest else None,
        "given": paths[:given],
        "too_large": too_large,
    }
    if e.id == OPEN:
        source["hashes"] = {path: f"{i:02x}" * 32 for i, path in enumerate([*paths, *too_large], 1)}
        source["skipped"] = {"hidden": 1, "not_text": 1} if left_out else {}
    return source


def _round(
    conn: sqlite3.Connection,
    *,
    state_dir: Path,
    at: Callable[[int], str],
    e: _Exploration,
    n: int,
    entry: _Round,
    version: int | None,
    messages: Sequence[int],
) -> int:
    """Return the id of the round it inserts, round `n` of `e`, with the chore run that did it."""
    newest = n == len(e.rounds)
    run = records.insert(
        records.ChoreRun,
        tick_id=None,
        chore=f"exploration:{e.id}",
        started_at=at(entry.started - _RUN_AGE),
        ended_at=at(entry.started - _RUN_AGE + 15),
        status=ChoreRunStatus.OK,
        result_json=json.dumps({"status": entry.outcome.value, "summary": entry.summary}),
        log_path=str(state_dir / "explorations" / str(e.id) / "rounds" / f"{n}.log"),
        session_id=None,
        cost_usd=None,
    )
    [ran] = run.returned(conn)
    sources = [] if e.id == NEW else [_snapshot(e, name, newest=newest) for name in e.sources]
    # The runbooks carry dates as well.
    if e.id == STUCK:
        seen = at(e.rounds[0].started)[:10]
        paths = ["export/timings.md", *(f"file-{i}.md" for i in range(1, 12))]
        sources[0].update(
            given=paths,
            hashes={path: f"{i:02x}" * 32 for i, path in enumerate(paths, 1)},
            dates={path: {"first": 1, "modified": seen, "fetched": at(-42 * _DAY)[:10]} for path in paths},
            digest="ab" * 32,
        )
    answers = tuple(messages[place] for place in entry.answers or ())
    duties = exploration_result.Duties(answer=answers, refute=entry.held, prune=False)
    snapshot = json.dumps(sources)
    insert = records.insert(
        records.ExplorationRound,
        exploration_id=e.id,
        n=n,
        run_id=ran.id,
        tick_id=None,
        message_id=None,
        sources_json=snapshot,
        duties_json=duties.to_json(scoping=e.id == NEW),
        held_against=exploration_rounds.material_digest(snapshot) if entry.held else None,
        early_pause=entry.reply is not None,
        reply_message_id=messages[entry.reply] if entry.reply is not None else None,
        outcome=entry.outcome,
        step_kind=entry.step[0],
        step_why=entry.step[1],
        summary=entry.summary,
        refused_reason=entry.refused,
        said=entry.said,
        decision_json=entry.decision.model_dump_json() if entry.decision else None,
        version=version,
        started_at=at(entry.started),
        ended_at=at(entry.started + 15),
    )
    [written] = insert.returned(conn)
    return written.id


def _version(
    conn: sqlite3.Connection,
    *,
    exploration_id: int,
    round_id: int,
    version: int,
    brief: Brief,
    created: str,
) -> None:
    records.insert(
        records.ExplorationBrief,
        exploration_id=exploration_id,
        version=version,
        round_id=round_id,
        brief_json=exploration_brief.stored(brief),
        sha256=exploration_brief.sha256(brief),
        leading=brief.leading,
        confidence=brief.confidence,
        size=exploration_brief.size(brief),
        created_at=created,
    ).run(conn)


def _reads(
    conn: sqlite3.Connection,
    *,
    exploration_id: int,
    round_id: int,
    brief: Brief,
    read: set[tuple[str, str]],
    when: str,
) -> None:
    """Record a read for each file `brief`'s evidence cites that no earlier round read: evidence cites a read."""
    for candidate in brief.candidates:
        for evidence in (*candidate.supports, *candidate.against):
            cited = (evidence.source, evidence.path)
            if cited in read:
                continue
            read.add(cited)
            records.insert(
                records.ExplorationRead,
                exploration_id=exploration_id,
                round_id=round_id,
                source=evidence.source,
                path=evidence.path,
                sha256=f"{len(read):02x}" * 32,
                gist=evidence.text[:200],
                repeat=False,
                read_at=when,
            ).run(conn)
