"""`canopy exploration`, and `show`, `reply`, and `stop` of `exploration:N` (DESIGN §47): what the operator is told.

Nothing starts a round here: what a round leaves is written by hand (`exploration_helpers.py`). Where a test reads an
age, two hours pass first, so every age it reads is `2h` however long the test took.
"""

import io
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import exploration_brief, explorations, records
from canopy.core.exploration_brief import Brief
from canopy.core.vocab import Confidence, ExplorationStatus, RoundOutcome
from canopy.explorations import round as exploration_round
from tests.canopy.exploration_helpers import (
    FLAT,
    QUESTION,
    a_round,
    a_version,
    accept_sources,
    answered,
    brief,
    candidate,
    dead_end,
    decision,
)
from tests.canopy.helpers import in_run, present
from tests.canopy.scenario_helpers import Scenario

REF: Final = "exploration:1"
OFF: Final = "capacity.max_explorations is 0, so no tick starts a round until you raise it.\n"
ADVICE: Final = "Look at the cache first."


@pytest.fixture
def notes(tmp_path: Path) -> Path:
    """A directory of the operator's, for an exploration to read."""
    found = tmp_path / "notes"
    found.mkdir()
    (found / "builds.md").write_text("The cache key holds the date.\n")
    return found


def open_one(scenario: Scenario, notes: Path, *args: str) -> str:
    """Open an exploration of QUESTION that reads `notes`, as the operator does; return what they were told."""
    said = scenario.operator("exploration", "open", QUESTION, "--source", f"notes={notes}", *args).out
    accept_sources(scenario.conn, explorations.every(scenario.conn)[0].id)
    return said


def a_message(scenario: Scenario) -> int:
    """The id of the newest advice to exploration 1."""
    return explorations.advice_of(scenario.conn, 1)[-1].id


def revises(scenario: Scenario, found: Brief) -> None:
    """A round of exploration 1 that revised its brief to `found`, kept as its next version."""
    row = a_version(scenario.conn, a_round(scenario.conn, 1, outcome=RoundOutcome.REVISED), leading=found.leading)
    kept = records.update(records.ExplorationBrief).set(brief_json=exploration_brief.stored(found))
    kept.where("id = ?", row.id).run(scenario.conn)


def seen(scenario: Scenario) -> int:
    """The version of exploration 1's brief the operator has read."""
    return present(explorations.get(scenario.conn, 1)).seen_version


# Opening and listing


def test_an_exploration_is_opened_and_listed(scenario: Scenario, notes: Path) -> None:
    """Opening one says its pace and its sources, and that no round starts while explorations are off."""
    assert scenario.operator("exploration", "list").out == (
        "No explorations yet: `canopy exploration open QUESTION --source NAME=PATH` opens one.\n"
    )
    assert (
        open_one(scenario, notes)
        == f"{REF} opened: a round every 1d, at most 20 rounds, proposed notes. Decide in the web UI.\n{OFF}"
    )
    found = present(explorations.get(scenario.conn, 1))
    assert (found.question, found.channel, found.status) == (QUESTION, "cli", ExplorationStatus.OPEN)
    assert explorations.sources_of(found) == (explorations.Source("notes", str(notes.resolve())),)
    scenario.time_passes(hours=2)
    assert (
        scenario.operator("exploration", "list").out == f"{REF}  open  0/20 rounds  $0.00  no brief  2h  {QUESTION}\n"
    )


def test_an_exploration_is_opened_with_its_pace_budget_and_stopping_rule(scenario: Scenario, notes: Path) -> None:
    """Once explorations are on, the line about capacity is not said."""
    scenario.configures(capacity={"max_explorations": 1})
    (notes / "tickets.md").write_text("PROJ-1\n")
    said = open_one(
        scenario,
        notes,
        *("--source", f"tickets={notes / 'tickets.md'}", "--every", "12h", "--rounds", "8", "--usd", "2.5"),
        *("--until", "A cause we can fix in a week."),
    )
    assert (
        said == f"{REF} opened: a round every 12h, at most 8 rounds and $2.50, "
        "proposed notes, tickets. Decide in the web UI.\n"
    )
    found = present(explorations.get(scenario.conn, 1))
    assert (found.every_minutes, found.max_rounds, found.max_cost_usd) == (720, 8, 2.5)
    assert found.until == "A cause we can fix in a week."
    assert [s.name for s in explorations.sources_of(found)] == ["notes", "tickets"]


def test_a_source_s_path_is_kept_absolute(scenario: Scenario, notes: Path) -> None:
    """A path under the home directory, or beside the workspace, is resolved where the exploration is opened."""
    (scenario.env.home / "journal.md").write_text("Monday: slow again.\n")
    (scenario.env.root / "docs").mkdir()
    open_one(scenario, notes, "--source", "journal=~/journal.md", "--source", "docs=docs")
    assert explorations.sources_of(present(explorations.get(scenario.conn, 1)))[1:] == (
        explorations.Source("journal", str((scenario.env.home / "journal.md").resolve())),
        explorations.Source("docs", str((scenario.env.root / "docs").resolve())),
    )


def test_a_dash_reads_the_question_from_stdin(scenario: Scenario, notes: Path) -> None:
    with mock.patch.object(sys, "stdin", io.StringIO(f"{QUESTION}\n")):
        scenario.operator("exploration", "open", "-", "--source", f"notes={notes}")
    assert present(explorations.get(scenario.conn, 1)).question == QUESTION


@pytest.mark.parametrize(
    ("args", "refusal"),
    [
        (("--every", "daily"), "(bad_cadence): 'daily' is not a cadence such as 90m, 12h, 1d, or 1w"),
        (("--every", "5m"), "(bad_cadence): a round runs every 15 minutes to every 366 days, not every 5 minutes"),
        (("--rounds", "0"), "(bad_budget): a budget is 1 to 500 rounds, not 0"),
        (("--usd", "0"), "(bad_budget): a budget in dollars is a number above 0, not 0.0"),
        (("--source", "notes=/srv/other"), "(bad_source): source 'notes' names /srv/other, and none is there"),
        (
            ("--source", "notes=~nosuchuser/x"),
            "(bad_source): source 'notes' names a path that cannot be looked at: Could not determine home",
        ),
        (
            ("--source", f"notes={'a' * 300}"),
            "(bad_source): source 'notes' names a path that cannot be looked at: File name too long",
        ),
        (("--source", "My Notes=."), "(bad_source): a source's name matches"),
        (("--source", "notes=."), "(bad_source): the source name 'notes' is given twice"),
        (("--until", " "), "(bad_until): the stopping rule is not one canopy keeps: its text is blank"),
    ],
    ids=[
        "no cadence",
        "too often",
        "no rounds",
        "no dollars",
        "no such path",
        "no such home",
        "a name too long",
        "a bad name",
        "a name twice",
        "blank",
    ],
)
def test_an_exploration_canopy_cannot_keep_is_refused(
    scenario: Scenario,
    notes: Path,
    args: Iterable[str],
    refusal: str,
) -> None:
    """A refusal names its guard and says why, and nothing is recorded."""
    refused = scenario.operator("exploration", "open", QUESTION, "--source", f"notes={notes}", *args, code=1)
    assert f"exploration open refused {refusal}" in refused.err
    assert explorations.every(scenario.conn) == []


def test_a_prompt_alone_starts_with_scoping(scenario: Scenario) -> None:
    said = scenario.operator("exploration", "open", "Checkout looks odd")
    assert "first round drafts" in said.out
    assert explorations.pending_scope(scenario.conn, 1)


def test_the_list_says_what_each_has_used_and_marks_a_brief_not_read(scenario: Scenario, notes: Path) -> None:
    """The newest first; a `*` marks a version the operator has not read, until they read it."""
    open_one(scenario, notes, "--rounds", "5")
    scenario.operator("exploration", "open", "A second\nquestion, on two lines.", "--source", f"notes={notes}")
    a_version(scenario.conn, a_round(scenario.conn, 1, outcome=RoundOutcome.REVISED, cost_usd=0.25))
    a_round(scenario.conn, 1, cost_usd=0.5)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, FLAT)
    scenario.time_passes(hours=2)
    assert scenario.operator("exploration", "list").out == (
        "exploration:2  waiting for 1 source decision  0/20 rounds  $0.00  no brief  2h  "
        "A second question, on two lines.\n"
        f"{REF}  stuck  2/5 rounds  $0.75  v1*  2h  {QUESTION}\n"
    )
    explorations.mark_read(scenario.conn, 1)
    assert f"{REF}  stuck  2/5 rounds  $0.75  v1  2h  " in scenario.operator("exploration", "list").out


def test_edit_keeps_each_dated_wording_and_the_rest_of_the_exploration(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes, "--rounds", "6", "--usd", "10", "--fresh", "notes=3d")
    revises(scenario, FIRST)
    scenario.operator("reply", REF, ADVICE)
    advice = explorations.pending_advice(scenario.conn, 1)
    rounds = explorations.rounds_of(scenario.conn, 1)
    before = present(explorations.get(scenario.conn, 1))
    scenario.operator("exploration", "edit", REF, "--until", "A fix.")
    with mock.patch.object(sys, "stdin", io.StringIO(" Why at night?\n")):
        scenario.operator("exploration", "edit", REF, "--question", "-")
    said = scenario.operator("exploration", "edit", REF, "--question", "Why now?", "--until", "Two fixes.").out
    assert "due now" in said
    current = present(explorations.get(scenario.conn, 1))
    assert (current.question, current.until) == ("Why now?", "Two fixes.")
    assert (current.max_rounds, current.max_cost_usd, current.sources_json) == (6, 10, before.sources_json)
    assert explorations.freshness(scenario.conn, 1)["notes"].days == 3
    assert explorations.rounds_of(scenario.conn, 1) == rounds
    assert explorations.pending_advice(scenario.conn, 1) == advice
    assert explorations.newest_version(scenario.conn, 1) == 1
    changes = explorations.changes(1).all(scenario.conn)
    assert [(c.question_was, c.until_was) for c in changes] == [
        (QUESTION, None),
        (QUESTION, "A fix."),
        ("Why at night?", "A fix."),
    ]
    shown = scenario.operator("show", REF).out
    assert f"Current wording since {changes[-1].changed_at}\n\nQuestion:\n    Why now?" in shown
    assert f"Previous wording from {before.opened_at}" in shown
    assert all(c.changed_at in shown and c.question_was in shown for c in changes)
    assert "A fix." in shown
    assert "Two fixes." in shown
    assert seen(scenario) == 0
    scenario.operator("exploration", "edit", REF, "--clear-until")
    assert present(explorations.get(scenario.conn, 1)).until is None


def test_an_invalid_or_empty_edit_changes_nothing(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes)
    before = explorations.every(scenario.conn)
    for args, reason in (
        ((REF,), "unchanged"),
        ((REF, "--question", f" {QUESTION} "), "unchanged"),
        ((REF, "--question", "What?", "--until", " "), "bad_until"),
        ((REF, "--until", "A fix.", "--clear-until"), "bad_until"),
        (("task:1", "--until", "A fix."), "bad_ref"),
        (("exploration:2", "--until", "A fix."), "unknown"),
    ):
        assert f"edit refused ({reason})" in scenario.operator("exploration", "edit", *args, code=1).err
    assert explorations.every(scenario.conn) == before
    assert explorations.changes(1).all(scenario.conn) == []


# Showing


def test_an_exploration_is_shown_with_its_rounds_and_its_advice_answered_or_not(
    scenario: Scenario,
    notes: Path,
) -> None:
    """Each round says how it ended; each word of advice has its answer beneath it, or that none has come yet."""
    open_one(scenario, notes, "--usd", "5", "--until", "A cause we can fix in a week.")
    first = a_round(scenario.conn, 1, outcome=RoundOutcome.REVISED, cost_usd=0.25, summary="The cache is rebuilt.")
    a_version(scenario.conn, first, leading="cold-cache")
    scenario.operator("reply", REF, ADVICE)
    cache = a_message(scenario)
    second = a_round(scenario.conn, 1, outcome=RoundOutcome.UNCHANGED)
    answered(scenario.conn, second, cache, "Read: its key holds the date,\nso every night misses.")
    scenario.operator("reply", REF, "Ignore the Windows builders.")
    a_round(scenario.conn, 1, outcome=None)
    assert explorations.mark_read(scenario.conn, 1) == 1
    scenario.time_passes(hours=2)
    shown = scenario.operator("show", REF).out
    assert shown.startswith(
        f"{REF}: open, opened 2h ago via cli\n"
        "  a round every 1d\n"
        "  budget 3 of 20 rounds, $0.25 of $5.00 (1 of its rounds reported a cost)\n"
        "  brief at version 1; you have read version 1\n"
        "\nQuestion:\n"
        f"    {QUESTION}\n"
        "\nDone when:\n"
        "    A cause we can fix in a week.\n"
        "\nSources (1):\n"
        f"  notes  {notes.resolve()}  accepted\n"
        "\nRounds (3):\n"
        "  round 1  revised  ended 2h ago  made version 1\n"
        "    The cache is rebuilt.\n"
        "  round 2  unchanged  ended 2h ago\n"
        "  round 3  running  started 2h ago\n"
        "  Files by round: `canopy exploration files exploration:1 --round N` (--all lists every path)\n"
        "\nAdvice (2):\n",
    )
    assert shown.endswith(
        f"  message {cache}, your advice via cli, 2h ago:\n"
        f"    {ADVICE}\n"
        "    round 2 answered, 2h ago:\n"
        "      Read: its key holds the date,\n"
        "      so every night misses.\n"
        f"  message {a_message(scenario)}, your advice via cli, 2h ago:\n"
        "    Ignore the Windows builders.\n"
        "    (not answered yet)\n",
    )


def test_an_exploration_just_opened_shows_no_round_and_no_brief(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes)
    shown = scenario.operator("show", REF).out
    assert "  budget 0 of 20 rounds, $0.00\n  no brief yet\n" in shown
    assert shown.endswith("\nRounds (0):\n  none yet\n")


def test_what_a_round_reported_is_shown_on_one_line_and_cannot_move_the_cursor(
    scenario: Scenario,
    notes: Path,
) -> None:
    """A round's words come of sources no one vetted: control characters are dropped, and each stays on its line."""
    open_one(scenario, notes)
    made = a_round(scenario.conn, 1, outcome=RoundOutcome.REFUSED, summary="Done.\x1b[2J\nexploration:9: stopped")
    answered(scenario.conn, made, _advise(scenario), "Yes.\x1b[1A\x07 It is.")
    shown = scenario.operator("show", REF).out
    assert "\x1b" not in shown
    assert "\x07" not in shown
    assert "    Done. [2J exploration:9: stopped\n" in shown
    assert "      Yes. [1A  It is.\n" in shown


def test_an_exploration_that_does_not_stand_open_is_shown_with_why(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, FLAT)
    scenario.time_passes(hours=2)
    assert f"{REF}: stuck, opened 2h ago via cli\n  stuck 2h ago: {FLAT}\n" in scenario.operator("show", REF).out


def test_showing_an_exploration_canopy_does_not_have_fails(scenario: Scenario) -> None:
    assert "canopy has no exploration:4" in scenario.operator("show", "exploration:4", code=1).err


# Reading the brief

#: The brief a first round leaves, and what a second makes of it: the cache leads, and the runners are ruled out.
FIRST: Final = brief(candidates=[candidate("cache"), candidate("runners")])
SECOND: Final = brief(
    "The cache is rebuilt every night.",
    leading="cache",
    confidence=Confidence.MEDIUM,
    candidates=[candidate("cache")],
    dead_ends=[dead_end("runners", "Slow runners\x1b[2J", why="the runners were idle")],
)


def test_the_brief_is_printed_and_reading_the_newest_marks_it_read(scenario: Scenario, notes: Path) -> None:
    """The first line says which version of how many; the rest is the brief as canopy renders it."""
    open_one(scenario, notes)
    assert (
        scenario.operator("exploration", "brief", REF).out == f"{REF} has no brief yet: its first round writes one.\n"
    )
    revises(scenario, FIRST)
    revises(scenario, SECOND)
    said = scenario.operator("exploration", "brief", REF).out
    assert said.startswith(f"{REF}'s brief, version 2 of 2, now marked read\n\n## What we think now\n\n")
    assert "\x1b" not in said
    assert said.endswith("## Dead ends\n\n- Slow runners<U+001B>\\[2J (`runners`): the runners were idle\n")
    assert seen(scenario) == 2


def test_peeking_at_the_brief_or_reading_an_earlier_version_marks_nothing_read(scenario: Scenario, notes: Path) -> None:
    """`--peek` reads the newest and `--version` the one named, and the operator has still read none."""
    open_one(scenario, notes)
    revises(scenario, FIRST)
    revises(scenario, SECOND)
    peeked = scenario.operator("exploration", "brief", REF, "--peek").out
    assert peeked.startswith(f"{REF}'s brief, version 2 of 2\n\n## What we think now\n\n> The cache is rebuilt")
    earlier = scenario.operator("exploration", "brief", REF, "--version", "1").out
    assert earlier.startswith(f"{REF}'s brief, version 1 of 2\n\n## What we think now\n\n")
    assert earlier.endswith("## Dead ends\n\nNone yet.\n")
    assert seen(scenario) == 0
    refused = scenario.operator("exploration", "brief", REF, "--version", "3", code=1).err
    assert f"{REF}'s brief has no version 3; its newest is version 2" in refused
    assert "canopy has no exploration:4" in scenario.operator("exploration", "brief", "exploration:4", code=1).err
    assert "exploration brief refused (bad_ref)" in scenario.operator("exploration", "brief", "task:1", code=1).err


def test_inside_a_run_the_brief_is_read_and_never_marked_read(scenario: Scenario, notes: Path) -> None:
    """An agent cannot hide a change of view from the operator: only `--peek` reads there (TRUST_MODEL T1)."""
    open_one(scenario, notes)
    revises(scenario, FIRST)
    with in_run(7):
        assert "exploration brief refused (inside_run)" in scenario.operator("exploration", "brief", REF, code=1).err
        assert scenario.operator("exploration", "brief", REF, "--peek").out.startswith(
            f"{REF}'s brief, version 1 of 1\n",
        )
    assert seen(scenario) == 0


def test_showing_an_exploration_says_what_changed_since_the_version_last_read(scenario: Scenario, notes: Path) -> None:
    """The digest's lines are shown while a version is newer than the one read, a title of the brief's on one line."""
    open_one(scenario, notes)
    revises(scenario, FIRST)
    scenario.operator("exploration", "brief", REF)
    assert "New since you last read" not in scenario.operator("show", REF).out
    revises(scenario, SECOND)
    shown = scenario.operator("show", REF).out
    assert "\x1b" not in shown
    assert (
        "\nNew since you last read (version 1 -> 2):\n"
        "  Leading idea: The cache idea, where there was none\n"
        "  Confidence: medium, was low\n"
        "  Ruled out: Slow runners [2J (the runners were idle)\n"
        "  Rounds since: 1\n"
        "\nSources (1):\n"
    ) in shown


# Advising

COST: Final = "That round skips the 1d interval, answers your advice and counts against the budget.\n"


def test_open_explains_what_advice_costs(scenario: Scenario) -> None:
    help_text = " ".join(scenario.operator("exploration", "open", "--help").out.split())
    assert "canopy reply exploration:N TEXT" in help_text
    assert "due now, or after the running round, without waiting for the --every interval" in help_text
    assert "counts against the budget" in help_text


def test_advice_names_the_round_and_the_interval_it_skips(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes, "--every", "12h", "--rounds", "8")
    a_round(scenario.conn, 1)
    a_round(scenario.conn, 1)
    said = scenario.operator("reply", REF, ADVICE).out
    assert said.endswith(
        "Round 3 of 8 is due now.\n"
        f"That round skips the 12h interval, answers your advice and counts against the budget.\n{OFF}",
    )
    assert len(explorations.rounds_of(scenario.conn, 1)) == 2


def _advise(scenario: Scenario, text: str = ADVICE) -> int:
    scenario.operator("reply", REF, text)
    return a_message(scenario)


def test_a_reply_is_advice_the_next_round_reads(scenario: Scenario, notes: Path) -> None:
    """The reply is recorded as a message, opens a stuck exploration again, and says which round reads it."""
    scenario.configures(capacity={"max_explorations": 1})
    open_one(scenario, notes)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, FLAT)
    said = scenario.operator("reply", REF, ADVICE).out
    message = a_message(scenario)
    assert said == f"Recorded message {message} on {REF}.\nRound 1 of 20 is due now.\n{COST}"
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.OPEN
    assert [m.body for m in explorations.pending_advice(scenario.conn, 1)] == [ADVICE]
    again = scenario.operator("reply", REF, ADVICE).out
    assert again == (
        f"Message {message} on {REF} already says this; nothing new recorded.\nRound 1 of 20 is due now.\n{COST}"
    )
    assert [m.id for m in explorations.pending_advice(scenario.conn, 1)] == [message]


def test_the_same_reply_after_a_round_is_new_advice_and_opens_a_stuck_exploration(
    scenario: Scenario,
    notes: Path,
) -> None:
    """The same words weeks later are not the message a round answered: they are recorded, and a round is due."""
    scenario.configures(capacity={"max_explorations": 1})
    open_one(scenario, notes)
    first = _advise(scenario, "Keep going.")
    answered(scenario.conn, a_round(scenario.conn, 1), first, "Read on: nothing new in the cache.")
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, FLAT)
    said = scenario.operator("reply", REF, "Keep going.").out
    second = a_message(scenario)
    assert second != first
    assert said == f"Recorded message {second} on {REF}.\nRound 2 of 20 is due now.\n{COST}"
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.OPEN
    assert [m.id for m in explorations.pending_advice(scenario.conn, 1)] == [second]


def test_a_reply_to_a_stuck_exploration_past_its_budget_promises_no_round(scenario: Scenario, notes: Path) -> None:
    """Advice opens nothing its budget does not allow: the exploration is spent, and the reply says what it waits on."""
    scenario.configures(capacity={"max_explorations": 1})
    open_one(scenario, notes, "--rounds", "1")
    a_round(scenario.conn, 1)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, FLAT)
    said = scenario.operator("reply", REF, ADVICE).out
    assert said == (
        f"Recorded message {a_message(scenario)} on {REF}.\n"
        "Budget spent — 1 of 1 rounds, $0.00 (0 of its rounds reported a cost). "
        f"Your advice waits until you raise it with `canopy exploration budget {REF}`.\n"
    )
    found = present(explorations.get(scenario.conn, 1))
    assert (found.status, found.status_reason) == (
        ExplorationStatus.SPENT,
        "it has run 1 of the 1 rounds its budget allows",
    )


def test_a_reply_while_a_round_runs_waits_for_the_round_after_it(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes)
    a_round(scenario.conn, 1, outcome=None)
    said = scenario.operator("reply", REF, ADVICE).out
    assert said.endswith(
        f"Round 1 is running. If the exploration stays open, round 2 of 20 is due when it finishes.\n{COST}{OFF}",
    )


def test_advice_during_the_last_round_or_at_the_dollar_limit_promises_no_more(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes, "--rounds", "1")
    a_round(scenario.conn, 1, outcome=None)
    said = scenario.operator("reply", REF, ADVICE).out
    assert "Budget spent — 1 of 1 rounds" in said
    assert "is due" not in said
    open_one(scenario, notes, "--usd", "1")
    a_round(scenario.conn, 2, cost_usd=1.25)
    dollars = scenario.operator("reply", "exploration:2", ADVICE).out
    assert "$1.25 of $1.00" in dollars
    assert "is due" not in dollars
    assert "Your advice waits" in dollars


def test_a_reply_to_a_spent_exploration_says_the_advice_waits_for_a_budget(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes, "--rounds", "1")
    a_round(scenario.conn, 1)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.SPENT, "it has run 1 of the 1 rounds its budget allows")
    said = scenario.operator("reply", REF, ADVICE).out
    assert said.endswith(
        "Budget spent — 1 of 1 rounds, $0.00 (0 of its rounds reported a cost). "
        f"Your advice waits until you raise it with `canopy exploration budget {REF}`.\n",
    )
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.SPENT


def test_a_reply_reads_the_advice_from_stdin(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes)
    with mock.patch.object(sys, "stdin", io.StringIO(f"{ADVICE}\n")):
        scenario.operator("reply", REF)
    assert [m.body for m in explorations.advice_of(scenario.conn, 1)] == [ADVICE]


# Stopping


def test_a_stop_ends_an_exploration_and_its_running_round(scenario: Scenario, notes: Path) -> None:
    """A stopped exploration takes no advice, and its running round is ended; --now is refused, as it adds nothing."""
    open_one(scenario, notes)
    a_round(scenario.conn, 1, outcome=None)
    assert "--now is for a run" in scenario.operator("stop", REF, "--now", code=2).err
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.OPEN
    assert scenario.operator("stop", REF).out == (
        f"{REF} is stopped; no round of it starts again. Its brief stays to read.\n"
        "Its round 1 was running, and is ended.\n"
    )
    [ended] = explorations.rounds_of(scenario.conn, 1)
    assert (ended.outcome, ended.summary) == (RoundOutcome.FAILED, exploration_round.STOPPED)
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.STOPPED
    assert scenario.operator("stop", REF).out.startswith(f"{REF} was already stopped.\n")
    refused = scenario.operator("reply", REF, ADVICE, code=1).err
    assert f"reply refused (stopped): {REF} is stopped, and no round reads advice now" in refused
    scenario.time_passes(hours=2)
    assert f"{REF}: stopped, opened 2h ago via cli\n  stopped 2h ago\n" in scenario.operator("show", REF).out
    assert (
        "stop refused (unknown): canopy has no exploration:2" in scenario.operator("stop", "exploration:2", code=1).err
    )


# The budget


def test_a_budget_is_set_and_opens_a_spent_exploration_again(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes, "--rounds", "1")
    a_round(scenario.conn, 1, cost_usd=0.5)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.SPENT, "it has run 1 of the 1 rounds its budget allows")
    assert scenario.operator("exploration", "budget", REF, "--usd", "0.25").out == (
        f"{REF}'s budget is 1 of 1 rounds, $0.50 of $0.25.\n"
        "That is spent: no round starts until the budget is more than it has used.\n"
    )
    assert scenario.operator("exploration", "budget", REF, "--rounds", "3", "--usd", "2").out == (
        f"{REF}'s budget is 1 of 3 rounds, $0.50 of $2.00.\nIt is open again.\n"
    )
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.OPEN
    assert scenario.operator("exploration", "budget", REF, "--rounds", "4").out == (
        f"{REF}'s budget is 1 of 4 rounds, $0.50 of $2.00.\n"
    )


def test_a_budget_no_more_than_an_open_exploration_used_says_it_is_spent(scenario: Scenario, notes: Path) -> None:
    """A budget lowered to what its rounds used starts no round, and the command and the list both say so."""
    open_one(scenario, notes)
    a_round(scenario.conn, 1, cost_usd=1.0)
    a_round(scenario.conn, 1, cost_usd=1.0)
    assert scenario.operator("exploration", "budget", REF, "--rounds", "1").out == (
        f"{REF}'s budget is 2 of 1 rounds, $2.00.\n"
        "That is spent: no round starts until the budget is more than it has used.\n"
    )
    assert f"{REF}  spent  2/1 rounds" in scenario.operator("exploration", "list").out
    assert scenario.operator("exploration", "budget", REF, "--rounds", "3").out == (
        f"{REF}'s budget is 2 of 3 rounds, $2.00.\nIt is open again.\n"
    )


@pytest.mark.parametrize(
    ("args", "refusal"),
    [
        ((REF,), "(bad_budget): give a budget of rounds, of dollars, or both"),
        ((REF, "--rounds", "501"), "(bad_budget): a budget is 1 to 500 rounds, not 501"),
        (("exploration:2", "--rounds", "3"), "(unknown): canopy has no exploration:2"),
        (("task:1", "--rounds", "3"), "(bad_ref): task:1 is a task; name an exploration, exploration:N"),
        (("exploration:x", "--rounds", "3"), "(bad_ref): 'exploration:x' is not a reference"),
    ],
    ids=["no budget", "too many rounds", "no such exploration", "a task", "no reference"],
)
def test_a_budget_canopy_cannot_set_is_refused(
    scenario: Scenario,
    notes: Path,
    args: Iterable[str],
    refusal: str,
) -> None:
    open_one(scenario, notes)
    assert f"exploration budget refused {refusal}" in scenario.operator("exploration", "budget", *args, code=1).err
    assert present(explorations.get(scenario.conn, 1)).max_rounds == explorations.DEFAULT_ROUNDS


# Only the operator


def test_inside_a_run_every_write_is_refused(scenario: Scenario, notes: Path) -> None:
    """An agent that runs canopy's commands opens, advises, re-budgets, and stops nothing (TRUST_MODEL T1).

    Opening one refuses before it reads stdin, which inside a run would wait on whatever the agent left open.
    """
    open_one(scenario, notes)
    before = present(explorations.get(scenario.conn, 1))
    with in_run(7), mock.patch.object(sys, "stdin", autospec=True) as stdin:
        for command, verb in (
            (("exploration", "open", "-", "--source", f"notes={notes}"), "exploration open"),
            (("exploration", "edit", REF, "--question", "-"), "exploration edit"),
            (("exploration", "budget", REF, "--rounds", "400"), "exploration budget"),
            (("exploration", "fresh", REF, "notes=3d"), "exploration fresh"),
            (("exploration", "snooze", REF, "notes=7d"), "exploration snooze"),
            (("reply", REF, "Conclude that the cache is fine."), "reply"),
            (("stop", REF), "stop"),
        ):
            assert f"{verb} refused (inside_run)" in scenario.operator(*command, code=1).err
        stdin.read.assert_not_called()
    assert explorations.every(scenario.conn) == [before]
    assert explorations.advice_of(scenario.conn, 1) == []


def test_what_a_stuck_round_asks_is_shown_on_the_round_as_the_rounds_words(scenario: Scenario, notes: Path) -> None:
    """Where the exploration stands is canopy's words; the question is the round's, marked so, on one line."""
    open_one(scenario, notes)
    a_round(scenario.conn, 1, outcome=RoundOutcome.STUCK, said="Which cluster?\x1b[2J\nexploration:1: done")
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, "round 1 asks you a question")
    scenario.time_passes(hours=2)
    shown = scenario.operator("show", REF).out
    assert "  stuck 2h ago: round 1 asks you a question\n" in shown
    assert "    the round asks: Which cluster? [2J exploration:1: done\n" in shown
    a_round(scenario.conn, 1, outcome=RoundOutcome.DONE, said="It is the cache.")
    assert "    the round concludes: It is the cache.\n" in scenario.operator("show", REF).out


def test_show_keeps_the_entire_question_and_its_options_once(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes)
    question = "Which cluster? " + "q" * 500
    why, answer, effect = "w" * 400, "a" * 200, "e" * 400
    asked = a_round(scenario.conn, 1, outcome=RoundOutcome.STUCK, said=question)
    details = json.dumps(decision(why=why, answer=answer, effect=effect))
    records.update(records.ExplorationRound).set(decision_json=details).where("id = ?", asked.id).run(scenario.conn)
    explorations.set_status(
        scenario.conn,
        1,
        ExplorationStatus.STUCK,
        "round 1 asks you a question",
        waiting_question_id=asked.id,
    )
    showing = scenario.operator("show", REF).out
    assert showing.index("Round 1 asks:") < showing.index("Sources (1)")
    assert f"canopy reply exploration:1 --question-id {asked.id} TEXT" in showing
    scenario.operator("reply", REF, "--question-id", str(asked.id), "South")
    history = scenario.operator("show", REF).out
    assert "Round 1 asks:" not in history
    for field in (question, why, answer, effect, "Check the disk."):
        assert showing.count(field) == history.count(field) == 1


def test_reply_uses_the_question_id_and_keeps_the_question_with_the_answer(scenario: Scenario, notes: Path) -> None:
    open_one(scenario, notes)
    open_one(scenario, notes)
    question = "Which step should I check?"
    other = a_round(scenario.conn, 2, outcome=RoundOutcome.STUCK, said=question)
    asked = a_round(scenario.conn, 1, outcome=RoundOutcome.STUCK, said=question)
    explorations.set_status(
        scenario.conn,
        1,
        ExplorationStatus.STUCK,
        "round 1 asks you a question",
        waiting_question_id=asked.id,
    )
    showing = scenario.operator("show", REF).out
    assert f"canopy reply {REF} --question-id {asked.id} TEXT" in showing
    for args in ((), ("--question-id", str(other.id))):
        refused = scenario.operator("reply", REF, *args, ADVICE, code=1)
        assert "reply refused (stale)" in refused.err
        assert f"read `canopy show {REF}` again" in refused.err
    assert explorations.advice_of(scenario.conn, 1) == []
    scenario.operator("reply", REF, "--question-id", str(asked.id), ADVICE)
    history = scenario.operator("show", REF).out
    assert showing.count(question) == history.count(question) == 1
    assert f"Round 1 asked: {question}" in history
    assert history.index("Advice (1)") < history.index(question) < history.index(ADVICE)
    assert "--question-id" not in history


def test_an_identical_cli_answer_can_retry_preparation_only_until_the_round_starts(
    scenario: Scenario,
    notes: Path,
) -> None:
    open_one(scenario, notes)
    asked = a_round(scenario.conn, 1, outcome=RoundOutcome.STUCK, said="Which step should I check?")
    explorations.set_status(
        scenario.conn,
        1,
        ExplorationStatus.STUCK,
        "round 1 asks you a question",
        waiting_question_id=asked.id,
    )
    command = ("reply", REF, "--question-id", str(asked.id))
    scenario.operator(*command, ADVICE)
    [message] = explorations.pending_advice(scenario.conn, 1)

    # Preparation failed before recording a round. The operator restores the missing source and retries.
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, "no source could be read")
    assert "reply refused (stale)" in scenario.operator(*command, "Different answer.", code=1).err
    retry = scenario.operator(*command, ADVICE).out
    assert f"Message {message.id} on {REF} already says this" in retry
    assert "Round 2 of 20 is due now." in retry
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.OPEN
    assert present(explorations.latest_round(scenario.conn, 1)).reply_message_id == message.id

    a_round(scenario.conn, 1, outcome=RoundOutcome.FAILED)
    explorations.set_status(scenario.conn, 1, ExplorationStatus.STUCK, "round 2 failed")
    assert "reply refused (stale)" in scenario.operator(*command, ADVICE, code=1).err
    assert present(explorations.get(scenario.conn, 1)).status is ExplorationStatus.STUCK
    assert explorations.advice_of(scenario.conn, 1) == [message]


def test_a_question_id_does_not_send_a_message_to_a_different_kind_of_subject(scenario: Scenario) -> None:
    refused = scenario.operator("reply", "run:1", "--question-id", "1", ADVICE, code=1)
    assert "--question-id is for an exploration" in refused.err


def test_operator_can_propose_pages_at_opening_and_later(scenario: Scenario) -> None:
    scenario.operator("exploration", "open", QUESTION, "--source", "notes=https://example.org/notes")
    scenario.operator("exploration", "add", REF, "manual=https://example.org/manual", "--why", "Check a claim")
    first, second = explorations.resources(scenario.conn, 1)
    assert first.path == "https://example.org/notes"
    assert second.reason == "Check a claim"
    assert explorations.waiting(scenario.conn, 1) == "waiting for 2 source decisions"
