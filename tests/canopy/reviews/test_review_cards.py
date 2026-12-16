"""A running reviewer's card: shown on its review run while it runs, and kept once it ends (DESIGN §41)."""

import json
import re
from typing import Final

from canopy.core import cards
from tests.canopy.helpers import agent_runs, calls, with_events
from tests.canopy.review_helpers import CLEAN, head, reviewer_reports
from tests.canopy.scenario_helpers import Scenario, reviews
from tests.conftest import CanopyEnv, GitPool

CARD: Final = {
    "summary": "Read the diff; checking the retry loop's exit.",
    "now": "reading retry.py",
    "done": [{"step": "read the diff", "proof": "3 files, 40 lines"}],
    "next": ["check the tests", "write the findings"],
}


def test_a_reviewer_shows_its_card_while_it_runs_and_keeps_it(
    reviewing: CanopyEnv,
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    with_events(reviewing, "canopy-reviewer")
    reviewer = reviewer_reports(CLEAN, tools=[calls(cards.tool_name(), **CARD)])
    held = scenario.starts_review(reviews(head(git_pool)), reviewer=reviewer).has_called(1)
    standing = cards.of(held.row)
    assert (standing.card, standing.calls_since) == (cards.Card.model_validate(CARD), 0)
    assert held.row.tool_calls == 1
    status = scenario.operator("status").out
    assert re.search(
        r"\n  review  \S+  .*\n    now: reading retry\.py  updated \d+[sm] ago, 0 calls since\n",
        status,
    ), status
    shown = scenario.operator("review", "show", str(held.id)).out
    assert "\n    now: reading retry.py\n    done: read the diff (3 files, 40 lines)\n" in shown
    done = held.finishes()
    assert cards.of(done.row).card == standing.card
    assert "\n  last progress, updated " in scenario.operator("review", "show", str(done.id)).out


def test_the_operator_answers_a_running_reviewers_question_and_a_reply_once_it_ends_notes_its_draft(
    reviewing: CanopyEnv,
    scenario: Scenario,
    git_pool: GitPool,
) -> None:
    with_events(reviewing, "canopy-reviewer")
    question = {"ask": "Review the generated client too?", "options": ["yes", "no, skip it"], "recommend": "B"}
    reviewer = reviewer_reports(CLEAN, tools=[calls(cards.tool_name(), **CARD, question=question)])
    held = scenario.starts_review(reviews(head(git_pool)), reviewer=reviewer).has_called(1)
    ref = f"review:{held.id}"
    status = scenario.operator("status").out
    assert re.search(rf"\n    asks you, \d+[sm]: Review the generated .+  canopy reply {ref} A-B", status), status
    assert "Answered A: yes.\nIts agent hears it" in scenario.operator("reply", ref, "a").out
    answers = cards.answers_dir(reviewing.state_dir, f"review-{held.id}")
    assert json.loads((answers / cards.ANSWER_FILE).read_text())["letter"] == "A"
    assert "      answered A, " in scenario.operator("review", "show", str(held.id)).out
    held.finishes()
    assert not answers.exists()
    # It was told how long to wait for an answer as it ends its turn, as a worker is.
    assert agent_runs(scenario.agent_log)[-1]["env"][cards.HOLD_ENV] == "300"
    # Once it has ended, a lone letter is refused, meant as an answer it can no longer hear; anything else is a note on
    # its draft, as before, which a clean review of an owned PR has none of.
    assert "(ended)" in scenario.operator("reply", ref, "A", code=1).err
    assert "(no_draft)" in scenario.operator("reply", ref, "Check the retry loop too.", code=1).err
