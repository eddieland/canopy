"""Explorations in the journal (DESIGN §47): opening one, its budget, its advice, and the guards on each."""

import inspect
import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest

from canopy.core import conversation, db, exploration_budget, exploration_rounds, explorations, records
from canopy.core.vocab import Confidence, ExplorationStatus, RoundOutcome
from canopy.infra import resources
from tests.canopy.exploration_helpers import (
    FLAT,
    NOTES,
    QUESTION,
    a_round,
    a_version,
    advised,
    answered,
    legacy_open,
    legacy_round,
    opened,
)
from tests.canopy.helpers import in_run, in_tick, journal_at, present
from tests.conftest import Journals

REF: Final = conversation.Ref(conversation.EXPLORATION, "1")
#: A character that hides text from a person who reads it: a zero-width space.
HIDDEN: Final = "\u200b"


def stands(conn: sqlite3.Connection, exploration_id: int = 1) -> tuple[ExplorationStatus, str | None]:
    """Where an exploration stands, and why."""
    found = present(explorations.get(conn, exploration_id))
    return found.status, found.status_reason


def rows(conn: sqlite3.Connection) -> int:
    """How many rows the exploration tables hold, the operator's advice among them."""
    tables = (
        records.Exploration,
        records.ExplorationChange,
        records.ExplorationRound,
        records.ExplorationBrief,
        records.ExplorationRead,
        records.ExplorationAnswer,
    )
    advice = records.select(records.Message).where("subject_kind = ?", conversation.EXPLORATION).count(conn)
    return advice + sum(records.select(table).count(conn) for table in tables)


# Opening


def test_an_exploration_is_recorded_open_with_its_sources_pace_and_budget(conn: sqlite3.Connection) -> None:
    """Opening one records the operator's words, trimmed, and what they set, and starts nothing."""
    found = explorations.open_(
        conn,
        f"  {QUESTION}\n",
        sources=(NOTES, explorations.Source("tickets", "/srv/tickets.md")),
        every_minutes=90,
        max_rounds=5,
        max_cost_usd=2.5,
        until="A cause we can fix in a week.",
    )
    assert (found.id, found.question, found.until) == (1, QUESTION, "A cause we can fix in a week.")
    assert (found.every_minutes, found.max_rounds, found.max_cost_usd) == (90, 5, 2.5)
    assert (found.status, found.status_reason, found.channel) == (ExplorationStatus.OPEN, None, "cli")
    assert (found.seen_version, found.seen_at, found.status_at) == (0, None, found.opened_at)
    assert explorations.sources_of(found) == (NOTES, explorations.Source("tickets", "/srv/tickets.md"))
    assert explorations.every(conn) == [found]
    assert explorations.rounds_of(conn, 1) == []


def test_an_exploration_takes_the_defaults_the_operator_did_not_set(conn: sqlite3.Connection) -> None:
    """A round a day, twenty rounds, no limit in dollars, and no stopping rule."""
    found = explorations.open_(conn, QUESTION, sources=(NOTES,))
    assert (found.every_minutes, found.max_rounds, found.max_cost_usd, found.until) == (1440, 20, None, None)


def test_an_exploration_is_opened_from_the_shell_alone(conn: sqlite3.Connection) -> None:
    """It names paths on the operator's machine, so opening one takes no channel, and records the shell's (§47).

    A channel that reaches canopy over a network, the web UI behind its secret among them, must not open one: a
    parameter for it here is a change to that promise, in the design and TRUST_MODEL T1 first.
    """
    assert "channel" not in inspect.signature(explorations.open_).parameters
    assert opened(conn).channel == explorations.CHANNEL == "cli"


def test_explorations_are_listed_newest_first(conn: sqlite3.Connection) -> None:
    opened(conn, "The first question.")
    opened(conn, "The second question.")
    assert [e.question for e in explorations.every(conn)] == ["The second question.", "The first question."]
    assert explorations.get(conn, 3) is None


SOURCES: Final = tuple(explorations.Source(f"s{n}", f"/srv/{n}") for n in range(explorations.MAX_SOURCES + 1))


@pytest.mark.parametrize(
    ("given", "refusal"),
    [
        ({"question": " \n "}, "bad_question: the question is not one canopy keeps: its text is blank"),
        ({"question": "x" * 4001}, "bad_question: the question is not one canopy keeps: its text is 4001 characters"),
        ({"question": f"Why{HIDDEN} is it slow?"}, "bad_question: .* a character that hides text"),
        ({"question": "Why does password=hunter2hunter2 fail?"}, "bad_question: .* looks like it holds a secret"),
        ({"until": ""}, "bad_until: the stopping rule is not one canopy keeps: its text is blank"),
        ({"until": "x" * 601}, "bad_until: .* its text is 601 characters, over 600"),
        ({"sources": SOURCES}, "bad_source: an exploration reads at most 8 sources, not 9"),
        ({"sources": (explorations.Source("Notes", "/srv/notes"),)}, "bad_source: a source's name matches"),
        ({"sources": (explorations.Source("", "/srv/notes"),)}, "bad_source: a source's name matches"),
        ({"sources": (NOTES, NOTES)}, "bad_source: the source name 'notes' is given twice"),
        (
            {"sources": (explorations.Source("notes", "srv/notes"),)},
            "bad_source: the path of source 'notes' is not abs",
        ),
        ({"sources": (explorations.Source("notes", "/srv/\x1b[2J"),)}, "bad_source: .* is not plain text"),
        ({"sources": (explorations.Source("notes", "/" + "x" * 1000),)}, "bad_source: .* at most 1000 characters"),
        ({"every_minutes": 14}, "bad_cadence: a round runs every 15 minutes to every 366 days, not every 14 minutes"),
        ({"every_minutes": 366 * 24 * 60 + 1}, "bad_cadence"),
        ({"max_rounds": 0}, "bad_budget: a budget is 1 to 500 rounds, not 0"),
        ({"max_rounds": 501}, "bad_budget: a budget is 1 to 500 rounds, not 501"),
        ({"max_cost_usd": 0.0}, "bad_budget: a budget in dollars is a number above 0, not 0.0"),
        ({"max_cost_usd": -1.0}, "bad_budget"),
        ({"max_cost_usd": math.nan}, "bad_budget"),
        ({"max_cost_usd": math.inf}, "bad_budget"),
    ],
    ids=[
        "a blank question",
        "a question too long",
        "a hidden character",
        "a secret",
        "a blank stopping rule",
        "a stopping rule too long",
        "too many sources",
        "a name that is no slug",
        "no name",
        "a name twice",
        "a relative path",
        "a path that moves the cursor",
        "a path too long",
        "too often",
        "too seldom",
        "no rounds",
        "too many rounds",
        "no dollars",
        "dollars below zero",
        "dollars that are no number",
        "dollars without end",
    ],
)
def test_an_exploration_canopy_cannot_keep_is_refused_and_not_recorded(
    conn: sqlite3.Connection,
    given: Mapping[str, Any],
    refusal: str,
) -> None:
    """Each bound is held where the exploration is opened, whatever channel it comes through."""
    asked: dict[str, Any] = {"question": QUESTION, "sources": (NOTES,), **given}
    with pytest.raises(conversation.Refused, match=refusal):
        explorations.open_(conn, **asked)
    assert explorations.every(conn) == []
    if "question" in given or "until" in given:
        before = opened(conn)
        with pytest.raises(conversation.Refused, match=refusal):
            explorations.edit(conn, before.id, **given)
        assert explorations.every(conn) == [before]
        assert explorations.changes(before.id).all(conn) == []


def test_only_the_operator_opens_an_exploration(conn: sqlite3.Connection) -> None:
    """Inside a run, or a tick, opening one is refused: an agent cannot hand canopy a question (TRUST_MODEL T1)."""
    with in_run(7), pytest.raises(conversation.Refused, match="inside_run"):
        opened(conn)
    with in_tick(conn), pytest.raises(conversation.Refused, match="inside_run"):
        opened(conn)
    assert explorations.every(conn) == []


def test_only_the_operator_can_edit_and_a_stop_is_final(conn: sqlite3.Connection) -> None:
    before = opened(conn)
    assert "channel" not in inspect.signature(explorations.edit).parameters
    with in_run(7), pytest.raises(conversation.Refused, match="inside_run"):
        explorations.edit(conn, 1, question="What else?")
    with in_tick(conn), pytest.raises(conversation.Refused, match="inside_run"):
        explorations.edit(conn, 1, until="Now.")
    assert explorations.every(conn) == [before]
    stopped = explorations.stop(conn, 1)
    with pytest.raises(conversation.Refused, match="stopped"):
        explorations.edit(conn, 1, question="Why?")
    assert explorations.every(conn) == [stopped.exploration]
    assert explorations.changes(1).all(conn) == []


@pytest.mark.parametrize("status", [ExplorationStatus.STUCK, ExplorationStatus.DONE])
def test_an_edit_reopens_within_budget_only(conn: sqlite3.Connection, status: ExplorationStatus) -> None:
    opened(conn, max_cost_usd=1)
    a_round(conn, 1, cost_usd=0.5)
    explorations.set_status(conn, 1, status, "ended")
    changed = explorations.edit(conn, 1, until="A cause is known.")
    assert (changed.status, changed.status_reason) == (ExplorationStatus.OPEN, None)
    assert exploration_rounds.due(conn, datetime.now(UTC)) == [changed]
    a_round(conn, 1, cost_usd=0.5)
    explorations.set_status(conn, 1, status, "ended")
    assert explorations.edit(conn, 1, clear_until=True).status is ExplorationStatus.SPENT
    assert explorations.edit(conn, 1, question="Which cause?").status is ExplorationStatus.SPENT
    assert exploration_rounds.due(conn, datetime.now(UTC)) == []
    raised = explorations.set_budget(conn, 1, max_cost_usd=2)
    assert exploration_rounds.due(conn, datetime.now(UTC)) == [raised.exploration]


def test_a_question_waiting_before_the_upgrade_keeps_its_place(journals: Journals, tmp_path: Path) -> None:
    conn = journal_at(journals, tmp_path, 66)
    legacy_open(conn, NOTES)
    legacy_round(conn, outcome=RoundOutcome.STUCK)
    records.update(records.ExplorationRound).set(said="Which cluster?").where("n = ?", 1).run(conn)
    waiting = records.update(records.Exploration).set(
        status=ExplorationStatus.STUCK,
        status_reason="round 1 asks you a question",
    )
    waiting.where("id = ?", 1).run(conn)
    db.migrate(conn, resources.migrations_dir())
    [upgraded] = explorations.every(conn)
    [last] = explorations.rounds_of(conn, 1)
    assert exploration_rounds.waiting_question(upgraded, last) == exploration_rounds.Question(1, "Which cluster?", None)
    assert exploration_rounds.due(conn, datetime.now(UTC)) == []
    message = advised(conn, 1, "The northern one.", question_id=last.id)
    assert present(explorations.latest_round(conn, 1)).reply_message_id == message


def test_an_open_exploration_keeps_its_schedule_across_the_upgrade(journals: Journals, tmp_path: Path) -> None:
    conn = journal_at(journals, tmp_path, 64)
    before = legacy_open(conn, NOTES)
    last = legacy_round(conn, outcome=RoundOutcome.REVISED)
    records.insert(
        records.ExplorationBrief,
        exploration_id=1,
        version=1,
        round_id=last,
        brief_json="{}",
        sha256="brief-1",
        confidence=Confidence.LOW,
        size=2,
        created_at=db.now(),
    ).run(conn)
    db.migrate(conn, resources.migrations_dir())
    assert explorations.every(conn) == [before]
    [accepted] = explorations.resources(conn, 1)
    assert (accepted.name, accepted.path, accepted.decided_at) == (NOTES.name, NOTES.path, before.opened_at)
    [upgraded] = explorations.rounds_of(conn, 1)
    assert (upgraded.id, upgraded.outcome, upgraded.version) == (last, RoundOutcome.REVISED, 1)
    assert upgraded.held_against is None
    assert explorations.newest_version(conn, 1) == 1
    assert exploration_rounds.due(conn, datetime.now(UTC)) == []
    assert explorations.changes(1).all(conn) == []
    changed = explorations.edit(conn, 1, question="Why now?")
    assert present(explorations.change_after(conn, 1, 1)).question_was == before.question
    assert exploration_rounds.due(conn, datetime.now(UTC)) == [changed]


@pytest.mark.parametrize(
    ("text", "source"),
    [
        ("notes=/srv/notes", explorations.Source("notes", "/srv/notes")),
        ("a-1=~/notes dir/x=y.md", explorations.Source("a-1", "~/notes dir/x=y.md")),
    ],
)
def test_a_source_is_named_as_a_name_and_a_path(text: str, source: explorations.Source) -> None:
    """The path is everything past the first `=`, as given: whoever opens the exploration resolves it."""
    assert explorations.parse_source(text) == source


@pytest.mark.parametrize("text", ["notes", "notes=", "=/srv/notes", "My Notes=/srv/notes", "notes /srv/notes"])
def test_a_source_that_is_not_a_name_and_a_path_is_refused(text: str) -> None:
    with pytest.raises(conversation.Refused, match="bad_source"):
        explorations.parse_source(text)


@pytest.mark.parametrize(
    ("text", "minutes", "said"),
    [("90m", 90, "90m"), ("12h", 720, "12h"), ("1d", 1440, "1d"), ("1w", 10080, "1w"), ("48h", 2880, "2d")],
)
def test_a_cadence_is_read_and_said_in_whole_units(text: str, minutes: int, said: str) -> None:
    """A cadence is said in the largest unit that holds it whole."""
    assert explorations.parse_every(text) == minutes
    assert explorations.cadence(minutes) == said


@pytest.mark.parametrize("text", ["", "daily", "1.5h", "0d", "-1d", "1 d", "1y", "d"])
def test_a_cadence_in_no_such_form_is_refused(text: str) -> None:
    with pytest.raises(conversation.Refused, match=r"bad_cadence: .* is not a cadence such as 90m, 12h, 1d, or 1w"):
        explorations.parse_every(text)


# References


def test_an_exploration_is_named_by_its_reference() -> None:
    """`exploration:N` names one, its id in plain digits, and takes only the verbs an exploration does."""
    assert conversation.parse_ref("exploration:007") == conversation.Ref(conversation.EXPLORATION, "7")
    assert str(conversation.parse_ref("exploration:7")) == f"{explorations.PREFIX}7"
    for verb in ("stop", "reply", "show"):
        conversation.check_verb(REF, verb)
    for verb in ("start", "grant", "attach", "forget", "plan"):
        with pytest.raises(conversation.Refused, match=r"unsupported: exploration:1 .* takes only stop, reply, show"):
            conversation.check_verb(REF, verb)


@pytest.mark.parametrize(
    "text",
    ["exploration:", "exploration:0", "exploration:x", "exploration:-1", "exploration:1.5"],
)
def test_a_reference_to_no_exploration_is_refused(text: str) -> None:
    with pytest.raises(conversation.Refused, match=r"bad_ref: .* task:N, epic:N, or exploration:N"):
        conversation.parse_ref(text)


# Rounds and the budget


def test_an_exploration_s_rounds_are_read_oldest_first_and_its_running_one_found(conn: sqlite3.Connection) -> None:
    """A round with no outcome yet is the one that runs."""
    opened(conn)
    assert explorations.latest_round(conn, 1) is None
    assert explorations.running_round(conn, 1) is None
    first = a_round(conn, 1, outcome=RoundOutcome.REVISED)
    second = a_round(conn, 1, outcome=None)
    assert explorations.rounds_of(conn, 1) == [first, second]
    assert [r.n for r in (first, second)] == [1, 2]
    assert explorations.latest_round(conn, 1) == second
    assert explorations.running_round(conn, 1) == second
    assert explorations.rounds_of(conn, 2) == []


def test_what_an_exploration_spent_is_its_rounds_and_what_their_runs_cost(conn: sqlite3.Connection) -> None:
    """Every round counts, the running one too; a run that reported no cost adds none and is not counted as priced."""
    opened(conn)
    opened(conn, "Another question.")
    assert exploration_budget.spent(conn, 1) == exploration_budget.Spent(rounds=0, cost_usd=0.0, priced=0)
    a_round(conn, 1, cost_usd=0.25)
    a_round(conn, 1, cost_usd=None, outcome=RoundOutcome.FAILED)
    a_round(conn, 1, cost_usd=0.5, outcome=None)
    a_round(conn, 2, cost_usd=4.0)
    assert exploration_budget.spent(conn, 1) == exploration_budget.Spent(rounds=3, cost_usd=0.75, priced=2)
    assert exploration_budget.spent(conn, 2) == exploration_budget.Spent(rounds=1, cost_usd=4.0, priced=1)


@pytest.mark.parametrize(
    ("costs", "reason"),
    [
        ((), None),
        ((0.25, 0.25), None),
        ((0.25, None, None), "it has run 3 of the 3 rounds its budget allows"),
        ((0.75, 0.25), "its rounds cost $1.00 of the $1.00 its budget allows"),
        ((1.5,), "its rounds cost $1.50 of the $1.00 its budget allows"),
    ],
    ids=["no round", "within both", "its rounds run", "its dollars reached", "its dollars passed"],
)
def test_a_budget_is_spent_once_its_rounds_or_its_dollars_are_used(
    conn: sqlite3.Connection,
    costs: Sequence[float | None],
    reason: str | None,
) -> None:
    """A round with no cost still counts as a round, so the rounds bound what the dollars cannot."""
    found = opened(conn, max_rounds=3, max_cost_usd=1.0)
    for cost in costs:
        a_round(conn, 1, cost_usd=cost)
    assert exploration_budget.over_budget(found, exploration_budget.spent(conn, 1)) == reason


def test_a_budget_with_no_limit_in_dollars_is_spent_by_rounds_alone(conn: sqlite3.Connection) -> None:
    found = opened(conn, max_rounds=2)
    a_round(conn, 1, cost_usd=900.0)
    assert exploration_budget.over_budget(found, exploration_budget.spent(conn, 1)) is None


def test_a_larger_budget_opens_a_spent_exploration_again(conn: sqlite3.Connection) -> None:
    """One whose budget was spent is open once what it used is within the new one, and not before."""
    opened(conn, max_rounds=2, max_cost_usd=1.0)
    a_round(conn, 1, cost_usd=0.75)
    a_round(conn, 1, cost_usd=0.75)
    assert explorations.set_status(conn, 1, ExplorationStatus.SPENT, "it has run 2 of the 2 rounds its budget allows")
    dollars = "its rounds cost $1.50 of the $1.00 its budget allows"
    still = explorations.set_budget(conn, 1, max_rounds=5)
    assert (still.reopened, still.exploration.max_rounds, still.exploration.max_cost_usd) == (False, 5, 1.0)
    assert (still.spent, stands(conn)) == (dollars, (ExplorationStatus.SPENT, dollars))
    again = explorations.set_budget(conn, 1, max_cost_usd=3.0)
    assert (again.reopened, again.exploration.max_rounds, again.exploration.max_cost_usd) == (True, 5, 3.0)
    assert (again.spent, stands(conn)) == (None, (ExplorationStatus.OPEN, None))


def test_a_budget_no_more_than_an_open_exploration_used_leaves_it_spent(conn: sqlite3.Connection) -> None:
    """Open means within budget: a budget lowered to what its rounds used is spent, and a larger one opens it again."""
    opened(conn)
    a_round(conn, 1)
    a_round(conn, 1)
    within = explorations.set_budget(conn, 1, max_rounds=3)
    assert (within.reopened, within.spent, stands(conn)) == (False, None, (ExplorationStatus.OPEN, None))
    rounds = "it has run 2 of the 2 rounds its budget allows"
    lowered = explorations.set_budget(conn, 1, max_rounds=2)
    assert (lowered.reopened, lowered.spent, lowered.exploration.status) == (False, rounds, ExplorationStatus.SPENT)
    assert stands(conn) == (ExplorationStatus.SPENT, rounds)
    assert explorations.set_budget(conn, 1, max_rounds=3).reopened
    assert stands(conn) == (ExplorationStatus.OPEN, None)


def test_a_budget_leaves_an_exploration_that_is_not_spent_where_it_stands(conn: sqlite3.Connection) -> None:
    """A budget moves only what the budget holds: one that is stuck stays stuck, whichever way the budget goes."""
    opened(conn)
    a_round(conn, 1)
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    assert not explorations.set_budget(conn, 1, max_rounds=40).reopened
    assert stands(conn) == (ExplorationStatus.STUCK, FLAT)
    assert explorations.set_budget(conn, 1, max_rounds=1).spent == "it has run 1 of the 1 rounds its budget allows"
    assert stands(conn) == (ExplorationStatus.STUCK, FLAT)


def test_a_budget_out_of_bounds_or_for_no_exploration_is_refused(conn: sqlite3.Connection) -> None:
    found = opened(conn, max_cost_usd=2.0)
    for rounds, dollars, refusal in (
        (None, None, "bad_budget: give a budget of rounds, of dollars, or both"),
        (0, None, "bad_budget: a budget is 1 to 500 rounds, not 0"),
        (501, 3.0, "bad_budget"),
        (None, 0.0, "bad_budget: a budget in dollars is a number above 0"),
    ):
        with pytest.raises(conversation.Refused, match=refusal):
            explorations.set_budget(conn, 1, max_rounds=rounds, max_cost_usd=dollars)
    with pytest.raises(conversation.Refused, match="unknown: canopy has no exploration:2"):
        explorations.set_budget(conn, 2, max_rounds=3)
    with in_run(7), pytest.raises(conversation.Refused, match="inside_run"):
        explorations.set_budget(conn, 1, max_rounds=400)
    assert explorations.get(conn, 1) == found


# Stopping


def test_a_stop_ends_an_exploration_and_deletes_nothing(conn: sqlite3.Connection) -> None:
    """A stopped exploration keeps its rounds, its brief, and its advice; its running round is named, and finishes."""
    opened(conn)
    a_version(conn, a_round(conn, 1, outcome=RoundOutcome.REVISED), leading="cold-cache")
    advised(conn, 1, "Look at the cache first.")
    running = a_round(conn, 1, outcome=None)
    held = rows(conn)
    stopped = explorations.stop(conn, 1)
    assert (stopped.already, stopped.running) == (False, running)
    assert (stopped.exploration.status, stopped.exploration.status_reason) == (ExplorationStatus.STOPPED, None)
    assert rows(conn) == held
    again = explorations.stop(conn, 1)
    assert (again.already, again.exploration) == (True, stopped.exploration)


def test_nothing_takes_a_stop_back(conn: sqlite3.Connection) -> None:
    """Not the harness, when a round ends after the stop, nor a budget, nor advice."""
    opened(conn)
    stopped = explorations.stop(conn, 1).exploration
    assert not explorations.set_status(conn, 1, ExplorationStatus.OPEN, None)
    assert not explorations.set_status(conn, 1, ExplorationStatus.DONE, "its stopping rule is met")
    with pytest.raises(conversation.Refused, match="stopped: exploration:1 is stopped, and no budget starts it again"):
        explorations.set_budget(conn, 1, max_rounds=30)
    with pytest.raises(conversation.Refused, match="stopped: exploration:1 is stopped, and no round reads advice"):
        advised(conn, 1, "One more thing.")
    assert explorations.get(conn, 1) == stopped
    assert explorations.advice_of(conn, 1) == []


def test_only_the_operator_stops_an_exploration_and_only_one_canopy_has(conn: sqlite3.Connection) -> None:
    opened(conn)
    with in_run(7), pytest.raises(conversation.Refused, match="inside_run"):
        explorations.stop(conn, 1)
    with pytest.raises(conversation.Refused, match="unknown: canopy has no exploration:2"):
        explorations.stop(conn, 2)
    assert stands(conn) == (ExplorationStatus.OPEN, None)


def test_the_harness_records_where_an_exploration_stands_and_why(conn: sqlite3.Connection) -> None:
    opened(conn)
    assert explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    assert stands(conn) == (ExplorationStatus.STUCK, FLAT)
    assert not explorations.set_status(conn, 2, ExplorationStatus.STUCK, FLAT)


# Advice


def test_advice_waits_until_a_round_answers_it(conn: sqlite3.Connection) -> None:
    """A reply is a message of the operator's about the exploration, pending until a round's answer is recorded."""
    opened(conn)
    opened(conn, "Another question.")
    first = advised(conn, 1, "Look at the cache first.")
    second = advised(conn, 1, "Ignore the Windows builders.")
    other = advised(conn, 2, "Start with the oldest ticket.")
    said = explorations.advice_of(conn, 1)
    assert [(m.id, m.subject_kind, m.subject_id, m.source, m.kind, m.channel) for m in said] == [
        (first, "exploration", "1", "operator", "reply", "cli"),
        (second, "exploration", "1", "operator", "reply", "cli"),
    ]
    assert [m.body for m in explorations.pending_advice(conn, 1)] == [
        "Look at the cache first.",
        "Ignore the Windows builders.",
    ]
    assert explorations.answers_of(conn, 1) == {}
    answered(conn, a_round(conn, 1, outcome=RoundOutcome.REVISED), first, "Read: its key holds the date.")
    assert [m.id for m in explorations.pending_advice(conn, 1)] == [second]
    assert [m.id for m in explorations.advice_of(conn, 1)] == [first, second]
    assert {k: a.answer for k, a in explorations.answers_of(conn, 1).items()} == {
        first: "Read: its key holds the date.",
    }
    assert [m.id for m in explorations.pending_advice(conn, 2)] == [other]


@pytest.mark.parametrize(
    ("status", "reason"),
    [(ExplorationStatus.STUCK, FLAT), (ExplorationStatus.DONE, "its round reported the stopping rule met")],
)
def test_advice_opens_an_exploration_that_is_stuck_or_done(
    conn: sqlite3.Connection,
    status: ExplorationStatus,
    reason: str,
) -> None:
    """The operator's word is what a stuck or finished exploration waits on: a round is due again."""
    opened(conn)
    explorations.set_status(conn, 1, status, reason)
    advised(conn, 1, "Look at the cache first.")
    assert stands(conn) == (ExplorationStatus.OPEN, None)


def test_advice_to_a_spent_exploration_waits_for_its_budget(conn: sqlite3.Connection) -> None:
    """Advice is no budget: it is recorded, and pending, and the exploration stays spent."""
    opened(conn, max_rounds=1)
    a_round(conn, 1)
    spent = "it has run 1 of the 1 rounds its budget allows"
    explorations.set_status(conn, 1, ExplorationStatus.SPENT, spent)
    message = advised(conn, 1, "Look at the cache first.")
    assert stands(conn) == (ExplorationStatus.SPENT, spent)
    assert [m.id for m in explorations.pending_advice(conn, 1)] == [message]


def test_advice_to_a_stuck_or_done_exploration_whose_budget_is_used_leaves_it_spent(conn: sqlite3.Connection) -> None:
    """Advice opens nothing past the budget: it is recorded, and the exploration says what it waits on now."""
    opened(conn, max_rounds=1)
    a_round(conn, 1)
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    message = advised(conn, 1, "Look at the cache first.")
    assert stands(conn) == (ExplorationStatus.SPENT, "it has run 1 of the 1 rounds its budget allows")
    assert [m.id for m in explorations.pending_advice(conn, 1)] == [message]
    assert explorations.set_budget(conn, 1, max_rounds=2).reopened
    assert stands(conn) == (ExplorationStatus.OPEN, None)


def test_the_same_advice_sent_again_before_a_round_records_nothing_new(conn: sqlite3.Connection) -> None:
    """A retry of a reply after an uncertain result is the reply it was."""
    opened(conn)
    first = advised(conn, 1, "Look at the cache first.")
    before = present(explorations.get(conn, 1))
    assert advised(conn, 1, "Look at the cache first.") == first
    assert [m.id for m in explorations.advice_of(conn, 1)] == [first]
    assert explorations.get(conn, 1) == before


def test_the_same_advice_sent_again_opens_an_exploration_found_stuck_since(conn: sqlite3.Connection) -> None:
    """Advice no round has answered is what a stuck exploration waits on, so saying it again is not lost."""
    opened(conn)
    first = advised(conn, 1, "Look at the cache first.")
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, "none of its sources could be read")
    assert advised(conn, 1, "Look at the cache first.") == first
    assert stands(conn) == (ExplorationStatus.OPEN, None)
    assert [m.id for m in explorations.pending_advice(conn, 1)] == [first]


def test_the_same_words_after_another_round_are_new_advice(conn: sqlite3.Connection) -> None:
    """A round has read what was sent before it started: the same words weeks later are advice it has not read."""
    opened(conn)
    first = advised(conn, 1, "Keep going.")
    answered(conn, a_round(conn, 1, outcome=RoundOutcome.REVISED), first, "Read on: nothing new in the cache.")
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    second = advised(conn, 1, "Keep going.")
    assert second != first
    assert stands(conn) == (ExplorationStatus.OPEN, None)
    assert [m.id for m in explorations.pending_advice(conn, 1)] == [second]
    assert advised(conn, 1, "Keep going.") == second


def test_a_form_sent_again_after_its_advice_was_answered_opens_nothing(conn: sqlite3.Connection) -> None:
    """A channel's own submission id names one message for good: sent again long after, it is the answered one."""
    opened(conn)
    sent = conversation.reply(conn, REF, "Keep going.", channel="web", submission="form-0001")
    answered(conn, a_round(conn, 1, outcome=RoundOutcome.REVISED), sent.message_id, "Read on.")
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    again = conversation.reply(conn, REF, "Keep going.", channel="web", submission="form-0001")
    assert (again.message_id, again.new) == (sent.message_id, False)
    assert stands(conn) == (ExplorationStatus.STUCK, FLAT)
    assert explorations.pending_advice(conn, 1) == []


@pytest.mark.parametrize("outcome", [RoundOutcome.STUCK, RoundOutcome.UNCHANGED, RoundOutcome.REVISED])
def test_only_the_displayed_question_id_can_take_the_reply(conn: sqlite3.Connection, outcome: RoundOutcome) -> None:
    """Every question has its own id, even when another exploration or round asks the same words."""
    opened(conn)
    opened(conn)
    said = "Which cluster?" if outcome is RoundOutcome.STUCK else None
    other = a_round(conn, 2, outcome=outcome, said=said)
    explorations.set_status(conn, 2, ExplorationStatus.STUCK, FLAT, waiting_after=other.n)
    text = "The second one."
    stale = [None, other.id]
    for n in range(3):
        asked = a_round(conn, 1, outcome=outcome, said=said)
        explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT, waiting_after=asked.n)
        waiting = present(explorations.get(conn, 1))
        assert explorations.latest_round(conn, 1) == asked
        for wrong in [*stale, asked.id + 1]:
            with pytest.raises(conversation.Refused, match="stale"):
                conversation.reply(
                    conn,
                    REF,
                    text,
                    channel="cli",
                    question_id=wrong,
                    event=lambda _: pytest.fail("stale answer built an event"),
                )
        assert explorations.get(conn, 1) == waiting
        assert explorations.latest_round(conn, 1) == asked
        assert len(explorations.advice_of(conn, 1)) == n
        message = advised(conn, 1, text, question_id=asked.id)
        assert advised(conn, 1, text, question_id=asked.id) == message
        assert present(explorations.latest_round(conn, 1)).reply_message_id == message
        with pytest.raises(conversation.Refused, match="stale"):
            advised(conn, 1, "A different answer.", question_id=asked.id)
        stale.append(asked.id)
    assert [r.reply_message_id for r in explorations.rounds_of(conn, 1)] == [
        m.id for m in explorations.advice_of(conn, 1)
    ]
    assert explorations.latest_round(conn, 2) == other


def test_a_form_is_bound_to_one_question_and_one_answer(conn: sqlite3.Connection) -> None:
    opened(conn)
    text = "The second one."
    conversation.reply(conn, REF, text, channel="web", submission="ordinary")
    first = a_round(conn, 1, outcome=RoundOutcome.STUCK, said="Which cluster?")
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT, waiting_after=first.n)
    with pytest.raises(conversation.Refused, match="stale"):
        conversation.reply(conn, REF, text, channel="web", submission="ordinary", question_id=first.id)
    answer = conversation.reply(conn, REF, text, channel="web", submission="form-0001", question_id=first.id)
    retry = conversation.reply(conn, REF, text, channel="web", submission="form-0001", question_id=first.id)
    assert (retry.message_id, retry.new) == (answer.message_id, False)
    for changed, question_id in ((text, None), ("A third.", first.id)):
        with pytest.raises(conversation.Refused, match="stale"):
            conversation.reply(conn, REF, changed, channel="web", submission="form-0001", question_id=question_id)
    second = a_round(conn, 1, outcome=RoundOutcome.STUCK, said="Which time?")
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT, waiting_after=second.n)
    for wrong in (first.id, second.id):
        with pytest.raises(conversation.Refused, match="stale"):
            conversation.reply(conn, REF, text, channel="web", submission="form-0001", question_id=wrong)
    assert explorations.latest_round(conn, 1) == second
    assert stands(conn) == (ExplorationStatus.STUCK, FLAT)
    assert len(explorations.advice_of(conn, 1)) == 2


def test_editing_the_exploration_invalidates_an_unanswered_form(conn: sqlite3.Connection) -> None:
    opened(conn)
    asked = a_round(conn, 1, outcome=RoundOutcome.STUCK, said="Which cluster?")
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT, waiting_after=asked.n)
    explorations.edit(conn, 1, question="Which jobs use the cache?")
    with pytest.raises(conversation.Refused, match="stale"):
        advised(conn, 1, "The second one.", question_id=asked.id)
    assert explorations.advice_of(conn, 1) == []
    assert explorations.latest_round(conn, 1) == asked


def test_advice_marks_no_version_of_the_brief_read(conn: sqlite3.Connection) -> None:
    """The operator may advise without having seen the newest version, whose change of view they must still be told."""
    opened(conn)
    a_version(conn, a_round(conn, 1, outcome=RoundOutcome.REVISED))
    a_version(conn, a_round(conn, 1, outcome=RoundOutcome.REVISED))
    assert present(explorations.get(conn, 1)).seen_version == 0
    advised(conn, 1, "Look at the cache first.")
    found = present(explorations.get(conn, 1))
    assert (found.seen_version, found.seen_at) == (0, None)


def test_only_the_operator_advises_and_only_an_exploration_canopy_has(conn: sqlite3.Connection) -> None:
    """Inside a run, or a tick, a reply is refused, as it is to no exploration: advice is what a round follows."""
    opened(conn)
    with in_run(7), pytest.raises(conversation.Refused, match="inside_run"):
        advised(conn, 1, "Conclude that the cache is fine.")
    with in_tick(conn), pytest.raises(conversation.Refused, match="inside_run"):
        advised(conn, 1, "Conclude that the cache is fine.")
    with pytest.raises(conversation.Refused, match="unknown: canopy has no exploration:2 to reply to"):
        advised(conn, 2, "Look at the cache first.")
    with pytest.raises(conversation.Refused, match="bad_body: the reply is empty"):
        advised(conn, 1, "  ")
    assert explorations.advice_of(conn, 1) == []


# What the operator has read


def test_marking_a_brief_read_records_its_newest_version(conn: sqlite3.Connection) -> None:
    """Only the operator marks one read: what canopy tells them is what changed since the version they read."""
    opened(conn)
    assert explorations.newest_version(conn, 1) == 0
    assert explorations.mark_read(conn, 1) == 0
    assert present(explorations.get(conn, 1)).seen_at is not None, "they looked, though there is none to read yet"
    made = a_round(conn, 1, outcome=RoundOutcome.REVISED)
    assert a_version(conn, made, leading="cold-cache").version == 1
    assert present(explorations.latest_round(conn, 1)).version == 1
    assert explorations.newest_version(conn, 1) == 1
    with in_run(7), pytest.raises(conversation.Refused, match="inside_run"):
        explorations.mark_read(conn, 1)
    assert present(explorations.get(conn, 1)).seen_version == 0
    assert explorations.mark_read(conn, 1) == 1
    assert present(explorations.get(conn, 1)).seen_version == 1
    with pytest.raises(conversation.Refused, match="unknown: canopy has no exploration:2"):
        explorations.mark_read(conn, 2)
