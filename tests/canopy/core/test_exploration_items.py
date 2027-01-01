"""When an exploration speaks up (DESIGN §47): its attention items, read from the journal, and what they say."""

import sqlite3
from typing import Final
from unittest import mock

from canopy.core import db, exploration_items, exploration_versions, explorations, records
from canopy.core.exploration_items import CHANGED, ENDED, STUCK, Standing
from canopy.core.items import Item
from canopy.core.vocab import Confidence, ExplorationStatus, RoundOutcome
from tests.canopy.exploration_helpers import (
    FLAT,
    a_round,
    adopted,
    advised,
    answered,
    brief,
    candidate,
    dead_end,
    evidence,
    opened,
    question,
)
from tests.canopy.scenario_helpers import Scenario

REF: Final = "exploration:1"
#: A first round's brief: two ideas, none leading.
FIRST: Final = brief(candidates=[candidate("cache"), candidate("runners")])
#: The cache leads, and canopy is a little sure of it.
CACHE: Final = brief(leading="cache", confidence=Confidence.LOW, candidates=[candidate("cache"), candidate("runners")])
#: A word no text of canopy's own holds, for what an agent, a source, or the operator wrote.
MARKER: Final = "zzmarker"


def reasons(conn: sqlite3.Connection) -> list[tuple[str | None, str]]:
    """Each item the explorations raise now, as its subject and its reason."""
    return [(item.ticket_key, item.reason) for item in exploration_items.items(conn)]


def test_an_exploration_with_no_round_raises_nothing(conn: sqlite3.Connection) -> None:
    opened(conn)
    assert exploration_items.items(conn) == []


def test_a_round_that_changes_no_view_raises_nothing(conn: sqlite3.Connection) -> None:
    """Ideas with none leading, then evidence, a question, a dead end, and other words: the view is as it was."""
    opened(conn)
    adopted(conn, 1, FIRST)
    assert reasons(conn) == []
    adopted(conn, 1, CACHE)
    explorations.mark_read(conn, 1)
    more = brief(
        "We read more, and think the same.",
        leading="cache",
        candidates=[candidate("cache", supports=[evidence()], against=[evidence("a slow night without it")])],
        open_questions=[question("keys")],
        dead_ends=[dead_end("runners")],
    )
    adopted(conn, 1, more)
    a_round(conn, 1, outcome=RoundOutcome.UNCHANGED)
    assert reasons(conn) == []


def test_a_new_leading_idea_raises_an_item_until_the_operator_reads_the_brief(conn: sqlite3.Connection) -> None:
    opened(conn)
    adopted(conn, 1, FIRST)
    adopted(conn, 1, CACHE)
    version = exploration_versions.versions(conn, 1)[-1]
    assert exploration_items.items(conn) == [
        Item(
            REF,
            CHANGED,
            f"{REF}'s brief changed its view by version 2, and you have read none: it leads with an idea, where none "
            f"led. Read it with `canopy exploration brief {REF}`",
            version.created_at,
        ),
    ]
    assert explorations.mark_read(conn, 1) == 2
    assert reasons(conn) == []
    # Another idea leads since the version they read.
    adopted(conn, 1, brief(leading="runners", candidates=[candidate("cache"), candidate("runners")]))
    [item] = exploration_items.items(conn)
    assert "by version 3, and you have read version 2: it leads with another idea." in item.detail
    # No idea leads, and it is surer of that: both are said.
    explorations.mark_read(conn, 1)
    adopted(conn, 1, brief(confidence=Confidence.MEDIUM, candidates=[candidate("cache"), candidate("runners")]))
    [item] = exploration_items.items(conn)
    assert "version 3: no idea leads it now and its confidence went from low to medium. Read it" in item.detail


def test_a_leading_idea_under_another_title_is_another_view(conn: sqlite3.Connection) -> None:
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.mark_read(conn, 1)
    adopted(conn, 1, brief(leading="cache", candidates=[candidate("cache", "The runners after all")]))
    assert reasons(conn) == [(REF, CHANGED)]


def test_a_change_of_confidence_alone_raises_an_item(conn: sqlite3.Connection) -> None:
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.mark_read(conn, 1)
    adopted(conn, 1, CACHE.model_copy(update={"confidence": Confidence.HIGH}))
    [item] = exploration_items.items(conn)
    assert (item.ticket_key, item.reason) == (REF, CHANGED)
    assert "you have read version 1: its confidence went from low to high. Read it" in item.detail


def test_a_view_that_came_back_to_the_one_read_raises_nothing(conn: sqlite3.Connection) -> None:
    """What is compared is the version read and the newest, not each version between."""
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.mark_read(conn, 1)
    adopted(conn, 1, CACHE.model_copy(update={"confidence": Confidence.HIGH}))
    adopted(conn, 1, CACHE.model_copy(update={"thinking": "Low again."}))
    assert reasons(conn) == []


def test_a_changed_view_is_as_old_as_the_change_whatever_rounds_follow(scenario: Scenario) -> None:
    """A round that only adds evidence leaves the item's age alone: it is new to nobody again."""
    conn = scenario.conn
    opened(conn)
    adopted(conn, 1, CACHE)
    [first] = exploration_items.items(conn)
    scenario.time_passes(minutes=5)
    [waited] = exploration_items.items(conn)
    assert waited.since < first.since
    adopted(conn, 1, CACHE.model_copy(update={"candidates": (candidate("cache", supports=[evidence()]),)}))
    [item] = exploration_items.items(conn)
    assert item.since == waited.since
    assert "by version 2, and you have read none" in item.detail


def test_a_view_that_left_the_one_read_again_is_as_old_as_its_leaving(scenario: Scenario) -> None:
    """Back to the view they read, then away from it: the item opens when it left the second time."""
    conn = scenario.conn
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.mark_read(conn, 1)
    sure = CACHE.model_copy(update={"confidence": Confidence.HIGH})
    adopted(conn, 1, sure)
    adopted(conn, 1, CACHE)
    scenario.time_passes(minutes=5)
    adopted(conn, 1, sure)
    newest = exploration_versions.versions(conn, 1)[-1]
    [item] = exploration_items.items(conn)
    assert (newest.version, item.since) == (4, newest.created_at)


def test_a_newest_version_that_is_no_brief_raises_nothing(conn: sqlite3.Connection) -> None:
    """What cannot be read says nothing of the view: canopy does not say that no idea leads."""
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.mark_read(conn, 1)
    adopted(conn, 1, CACHE.model_copy(update={"confidence": Confidence.HIGH}))
    assert reasons(conn) == [(REF, CHANGED)]
    records.update(records.ExplorationBrief).set(brief_json="{").where("version = 2").run(conn)
    assert reasons(conn) == []


def test_a_stuck_exploration_raises_an_item_until_the_operator_advises_it(conn: sqlite3.Connection) -> None:
    opened(conn)
    a_round(conn, 1)
    assert explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    stuck = explorations.get(conn, 1)
    assert stuck is not None
    assert exploration_items.items(conn) == [
        Item(
            REF,
            STUCK,
            f"{REF} is stuck after 1 round, and starts none until you advise it: read why with `canopy show {REF}`, "
            f"then advise it with `canopy reply {REF}` or stop it with `canopy stop {REF}`",
            stuck.status_at,
        ),
    ]
    # Reading it answers nothing: it waits on their word.
    explorations.mark_read(conn, 1)
    assert reasons(conn) == [(REF, STUCK)]
    advised(conn, 1, "Look at the cache first.")
    assert reasons(conn) == []


def test_a_stuck_exploration_says_nothing_of_a_changed_view_beside(conn: sqlite3.Connection) -> None:
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    assert reasons(conn) == [(REF, STUCK)]


def test_an_exploration_that_concluded_raises_an_item_until_the_operator_reads_it(conn: sqlite3.Connection) -> None:
    opened(conn)
    adopted(conn, 1, CACHE)
    adopted(conn, 1, CACHE.model_copy(update={"confidence": Confidence.HIGH}))
    explorations.set_status(conn, 1, ExplorationStatus.DONE, "The cache key holds the date.")
    done = explorations.get(conn, 1)
    assert done is not None
    assert exploration_items.items(conn) == [
        Item(
            REF,
            ENDED,
            f"{REF} concluded after 2 rounds: read its brief with `canopy exploration brief {REF}`",
            done.status_at,
        ),
    ]
    explorations.mark_read(conn, 1)
    assert reasons(conn) == []


def test_a_read_only_clears_an_earlier_ending_even_when_the_clock_goes_back(conn: sqlite3.Connection) -> None:
    opened(conn)
    adopted(conn, 1, CACHE)
    assert explorations.mark_read(conn, 1) == 1
    with mock.patch.object(db, "now", autospec=True, return_value="2020-01-02T00:00:00Z"):
        explorations.set_status(conn, 1, ExplorationStatus.SPENT, "its 1 round is used")
    assert reasons(conn) == [(REF, ENDED)]
    with mock.patch.object(db, "now", autospec=True, return_value="2020-01-01T00:00:00Z"):
        assert explorations.mark_read(conn, 1) == 1
    assert reasons(conn) == []


def test_an_exploration_whose_budget_is_spent_raises_an_item_until_the_operator_reads_it(
    conn: sqlite3.Connection,
) -> None:
    opened(conn, max_rounds=1)
    adopted(conn, 1, CACHE)
    explorations.set_status(conn, 1, ExplorationStatus.SPENT, "its 1 round is used")
    [item] = exploration_items.items(conn)
    assert (item.ticket_key, item.reason) == (REF, ENDED)
    assert item.detail == (
        f"{REF} spent its budget after 1 round: read its brief with `canopy exploration brief {REF}`; "
        f"`canopy exploration budget {REF}` gives it more"
    )
    explorations.mark_read(conn, 1)
    assert reasons(conn) == []


def test_advice_that_leaves_an_exploration_spent_does_not_read_how_it_ended(conn: sqlite3.Connection) -> None:
    """Stuck with its budget used, then advised: it is spent with their word waiting, and says so until read."""
    opened(conn, max_rounds=1)
    adopted(conn, 1, CACHE)
    explorations.set_status(conn, 1, ExplorationStatus.STUCK, FLAT)
    advised(conn, 1, "Look at the cache first.")
    found = explorations.get(conn, 1)
    assert found is not None
    assert (found.status, found.seen_version, found.seen_at) == (ExplorationStatus.SPENT, 0, None)
    assert reasons(conn) == [(REF, ENDED)]
    explorations.mark_read(conn, 1)
    assert reasons(conn) == []


def test_a_version_a_running_round_makes_after_the_end_was_read_is_told(scenario: Scenario) -> None:
    """The budget is lowered under a running round: they read that it is spent, then the round changes the view."""
    conn = scenario.conn
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.set_status(conn, 1, ExplorationStatus.SPENT, "it has run 2 of the 1 rounds its budget allows")
    explorations.mark_read(conn, 1)
    assert reasons(conn) == []
    scenario.time_passes(minutes=5)
    adopted(conn, 1, CACHE.model_copy(update={"confidence": Confidence.HIGH}))
    [item] = exploration_items.items(conn)
    newest = records.select(records.ExplorationBrief).where("version = 2").one(conn)
    assert newest is not None
    assert (item.reason, item.since) == (ENDED, newest.created_at)
    assert exploration_items.standing(conn).unread == 1
    explorations.mark_read(conn, 1)
    assert reasons(conn) == []


def test_an_exploration_that_ended_without_a_brief_says_so_until_the_operator_looks(conn: sqlite3.Connection) -> None:
    opened(conn, max_rounds=1)
    a_round(conn, 1)
    explorations.set_status(conn, 1, ExplorationStatus.SPENT, "its 1 round is used")
    [item] = exploration_items.items(conn)
    assert item.detail == (
        f"{REF} spent its budget after 1 round: it made no brief, and `canopy exploration brief {REF}` marks that "
        f"read; `canopy exploration budget {REF}` gives it more"
    )
    explorations.mark_read(conn, 1)
    assert reasons(conn) == []


def test_a_budget_that_leaves_a_read_exploration_spent_says_nothing_again(scenario: Scenario) -> None:
    """Spent under another bound is spent since when it was: only what holds it is named anew."""
    conn = scenario.conn
    opened(conn, max_rounds=1, max_cost_usd=1.0)
    a_round(conn, 1, cost_usd=2.0)
    explorations.set_status(conn, 1, ExplorationStatus.SPENT, "it has run 1 of the 1 rounds its budget allows")
    explorations.mark_read(conn, 1)
    before = explorations.get(conn, 1)
    scenario.time_passes(minutes=5)
    budgeted = explorations.set_budget(conn, 1, max_rounds=5)
    assert budgeted.spent == "its rounds cost $2.00 of the $1.00 its budget allows"
    after = budgeted.exploration
    assert (after.status, after.status_reason) == (ExplorationStatus.SPENT, budgeted.spent)
    assert before is not None
    assert db.parse_time(after.status_at) < db.parse_time(before.status_at)
    assert reasons(conn) == []


def test_a_brief_read_before_its_exploration_ended_is_not_read_since(scenario: Scenario) -> None:
    """What they read then is not how it ended: the item waits on a read after it."""
    conn = scenario.conn
    opened(conn)
    adopted(conn, 1, CACHE)
    explorations.mark_read(conn, 1)
    scenario.time_passes(minutes=5)
    explorations.set_status(conn, 1, ExplorationStatus.DONE, None)
    assert reasons(conn) == [(REF, ENDED)]
    explorations.mark_read(conn, 1)
    assert reasons(conn) == []


def test_a_stopped_exploration_raises_nothing(conn: sqlite3.Connection) -> None:
    """A stop clears what each raised, whatever it was."""
    changed, stuck, done = opened(conn), opened(conn), opened(conn)
    adopted(conn, changed.id, CACHE)
    explorations.set_status(conn, stuck.id, ExplorationStatus.STUCK, FLAT)
    explorations.set_status(conn, done.id, ExplorationStatus.DONE, None)
    assert reasons(conn) == [("exploration:1", CHANGED), ("exploration:2", STUCK), ("exploration:3", ENDED)]
    for found in (changed, stuck, done):
        explorations.stop(conn, found.id)
    assert reasons(conn) == []


def test_an_item_holds_no_word_an_agent_a_source_or_the_operator_wrote(scenario: Scenario) -> None:
    """Whatever the question, the brief, a round, and the advice say, an item says only what canopy counted."""
    conn = scenario.conn
    opened(conn, f"{MARKER} why?", explorations.Source(MARKER, f"/srv/{MARKER}"))
    said = brief(
        f"{MARKER} thinking",
        leading=MARKER,
        confidence=Confidence.HIGH,
        candidates=[
            candidate(
                MARKER,
                f"{MARKER} title",
                claim=f"{MARKER} claim",
                supports=[evidence(f"{MARKER} for", f"{MARKER}.md", MARKER)],
                against=[evidence(f"{MARKER} against", f"{MARKER}.md", MARKER)],
            ),
        ],
        open_questions=[question(f"{MARKER}-q", f"{MARKER} asks")],
        dead_ends=[dead_end(f"{MARKER}-dead", f"{MARKER} gone", why=f"{MARKER} why")],
    )
    made_by = adopted(conn, 1, said)
    answered(conn, made_by, advised(conn, 1, f"{MARKER} advice"), f"{MARKER} answer")
    # The operator reads the brief as it stood: what follows comes after.
    scenario.time_passes(minutes=5)
    adopted(conn, 1, said.model_copy(update={"confidence": Confidence.LOW, "thinking": f"{MARKER} again"}))
    a_round(conn, 1, summary=f"{MARKER} summary")
    seen: list[Item] = []
    seen += exploration_items.items(conn)
    for status in (ExplorationStatus.STUCK, ExplorationStatus.DONE, ExplorationStatus.SPENT):
        explorations.set_status(conn, 1, status, f"{MARKER} reason")
        seen += exploration_items.items(conn)
    assert [item.reason for item in seen] == [CHANGED, STUCK, ENDED, ENDED]
    assert not [item for item in seen if MARKER in f"{item.ticket_key} {item.reason} {item.detail} {item.repo}"]


def test_the_explorations_are_counted_by_where_they_stand(conn: sqlite3.Connection) -> None:
    assert exploration_items.standing(conn) == Standing(open=0, stuck=0, ended=0, unread=0)
    assert not exploration_items.standing(conn).any
    for _ in range(5):
        opened(conn)
    explorations.set_status(conn, 2, ExplorationStatus.STUCK, FLAT)
    explorations.set_status(conn, 3, ExplorationStatus.DONE, None)
    explorations.set_status(conn, 4, ExplorationStatus.SPENT, None)
    explorations.mark_read(conn, 4)
    explorations.stop(conn, 5)
    assert exploration_items.standing(conn) == Standing(open=1, stuck=1, ended=2, unread=1)
    assert exploration_items.standing(conn).any
