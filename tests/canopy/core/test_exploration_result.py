"""A round's report: its contract, and the rules it is held to against what the round started from (DESIGN §47)."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Final
from unittest import mock

import canopy_mcp
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ConfigDict, ValidationError

from canopy.core import exploration_brief, exploration_result, run_result
from canopy.core.exploration_brief import EMPTY, Brief
from canopy.core.exploration_result import (
    CONTRACT,
    MAX_ANSWERS,
    STANDING_ENV,
    Duties,
    Report,
    Standing,
    check,
    duties,
    parse,
    refusal,
    rejected,
    stored,
)
from canopy.core.vocab import Confidence
from tests.canopy.exploration_helpers import (
    DOCS,
    SOURCE,
    all_read,
    brief,
    briefs,
    candidate,
    dead_end,
    decision,
    evidence,
    reads,
    refutation,
    report,
    revised,
    sound_briefs,
    standing,
    undescribed,
)

if TYPE_CHECKING:
    from pathlib import Path

#: The brief a first round reports: `a` leads on what `notes/a.md` shows, and `b` is in play.
FIRST: Final = brief(
    "We think a.",
    leading="a",
    candidates=[candidate("a", supports=[evidence("one run shows it", "notes/a.md")]), candidate("b")],
)
#: What the round after it starts from: `notes/a.md` is read, and the leading idea is to be refuted.
SECOND_ROUND: Final = standing(FIRST, read={(SOURCE, "notes/a.md")}, refute="a")
#: A revision of `FIRST` that changes its confidence and nothing a rule holds.
SURER: Final = FIRST.model_copy(update={"confidence": Confidence.MEDIUM})
STEP: Final = {"kind": "read", "why": "Nothing is read yet."}
SAME: Final = "`revised` carries a brief that differs from the last version"
HIDES: Final = "its text holds U+200B (ZERO WIDTH SPACE), a character that hides text"
LIKE_A_CREDENTIAL: Final = "its text looks like it holds a secret"


def test_the_tools_schema_describes_every_field_and_asks_only_for_a_status() -> None:
    """What `tests/canopy/loop/test_mcp.py` asks of every registered contract, asked here of this one."""
    schema = canopy_mcp.schema(CONTRACT.asked().input())
    assert undescribed(schema) == []
    assert (schema["required"], schema["additionalProperties"]) == (["status"], False)
    assert CONTRACT.description.endswith(run_result.REPORTING)
    assert CONTRACT.asked().env() == {run_result.ENV: "exploration"}
    assert run_result.asked_of("exploration", {CONTRACT.name: CONTRACT}) == CONTRACT.asked()


def test_a_first_round_reports_the_brief_it_wrote_from_what_it_read() -> None:
    assert refusal(revised(FIRST, reads=reads("notes/a.md")), standing()) is None


def test_a_later_round_revises_answers_and_refutes() -> None:
    told = revised(
        SURER,
        reads=reads("log.txt"),
        refutation=refutation("a"),
        answers=[{"advice": 12, "answer": "Looked at the log as you said: it agrees."}],
    )
    started = standing(FIRST, read={(SOURCE, "notes/a.md")}, advice=[12], refute="a")
    assert refusal(told, started) is None


@pytest.mark.parametrize(
    ("fields", "where", "problem"),
    [
        ({"summary": "It read\u200b the notes."}, "summary", HIDES),
        ({"step": {"kind": "read", "why": "password = hunter2hunter2"}}, "step.why", LIKE_A_CREDENTIAL),
        (
            {"reads": [*reads("notes/a.md"), {"source": SOURCE, "path": "log.txt", "gist": "x\u200by"}]},
            "reads[1].gist",
            HIDES,
        ),
        (
            {"refutation": {"target": "a", "attempt": "sk-proj-abcdefghijklmnopqrstuv", "outcome": "held"}},
            "refutation.attempt",
            LIKE_A_CREDENTIAL,
        ),
        ({"answers": [{"advice": 1, "answer": "Did\u200b it."}]}, "answers[0].answer", HIDES),
        ({"question": "Which\u200b one?"}, "question", HIDES),
        ({"decision": decision(why="x\u200by")}, "decision.why", HIDES),
        ({"decision": decision(answer="x\u200by")}, "decision.options[0].answer", HIDES),
        (
            {"decision": decision(effect="sk-proj-abcdefghijklmnopqrstuv")},
            "decision.options[0].effect",
            LIKE_A_CREDENTIAL,
        ),
        ({"conclusion": "It is a\u200b."}, "conclusion", HIDES),
    ],
)
def test_text_that_hides_or_looks_like_a_secret_is_refused_by_its_field(
    fields: dict[str, object],
    where: str,
    problem: str,
) -> None:
    """Whatever the status, a failed round's included: nothing canopy keeps of a report holds such text."""
    assert refusal(report("failed", **({"summary": "Could not."} | fields)), standing()) == (
        f"`{where}` cannot be kept: {problem}"
    )


def test_a_read_names_a_file_that_is_there() -> None:
    """So the record of reads holds only real files, and evidence can cite nothing else."""
    elsewhere = revised(FIRST, reads=[*reads("notes/a.md"), *reads("notes/a.md", source="wiki")])
    assert refusal(elsewhere, standing()) == "`reads[1].source` names none of this exploration's sources: `docs`"
    made_up = revised(FIRST, reads=reads("notes/a.md", "notes/made-up.md"))
    assert refusal(made_up, standing()) == (
        "`reads[1].path` names no file of the source `docs` this round was given: a read is a file whose text "
        "your message holds, by its path there"
    )
    # A failed round's reads are held to it too: what it read is recorded.
    assert refusal(report("failed", summary="Could not.", reads=reads("nope.md")), standing()) is not None
    nothing_there = standing(sources={})
    assert refusal(report("failed", summary="Could not.", reads=reads("log.txt")), nothing_there) == (
        "`reads[0].source` names none of this exploration's sources: it has none this round"
    )


def test_every_piece_of_advice_that_waits_is_answered_and_nothing_else_is() -> None:
    started = standing(advice=[12, 13])
    one = {"advice": 12, "answer": "Did that."}
    other = {"advice": 13, "answer": "That one does not hold: the log says otherwise."}
    assert refusal(report("unchanged", answers=[one, other]), started) is None
    assert refusal(report("unchanged", answers=[one]), started) == (
        "the operator's advice 13 has no answer: `answers` holds one for each piece that waits, saying what you did "
        "with it"
    )
    assert refusal(report("unchanged"), started) == (
        "the operator's advice 12, 13 has no answer: `answers` holds one for each piece that waits, saying what you "
        "did with it"
    )
    assert refusal(report("unchanged", answers=[one, {"advice": 99, "answer": "And this."}]), started) == (
        "`answers[1].advice` is no advice waiting for an answer: what waits is 12, 13"
    )
    assert refusal(report("unchanged", answers=[one, other, one]), started) == (
        "`answers[2]` answers advice 12 a second time: one answer for each"
    )
    assert refusal(report("unchanged", answers=[one]), standing()) == (
        "`answers[0].advice` is no advice waiting for an answer: what waits is none"
    )


def test_a_round_that_is_stuck_answers_its_advice_and_one_that_failed_need_not() -> None:
    started = standing(advice=[12])
    assert refusal(report("stuck", decision=decision(), question="Which log?"), started) is not None
    assert refusal(report("failed", summary="The source was empty."), started) is None
    # What a failed round does answer is still advice that waits.
    answered = report("failed", summary="Could not.", answers=[{"advice": 3, "answer": "Tried."}])
    assert refusal(answered, started) == "`answers[0].advice` is no advice waiting for an answer: what waits is 12"


@pytest.mark.parametrize(
    ("told", "reason"),
    [
        (report("revised", summary="Read.", step=STEP), "`revised` carries the whole revised brief in `brief`"),
        (
            report("revised", summary="Read.", brief=FIRST),
            "`revised` says in `step` which step the round took, and why",
        ),
        (revised(FIRST, summary="  "), "`revised` says in `summary` what the round did and what came of it"),
        (revised(EMPTY), f"{SAME}: this one is the same, so report `unchanged`"),
        (
            report("unchanged", brief=FIRST),
            "`unchanged` carries no brief that differs from the last: report `revised`, or leave `brief` out",
        ),
        (report("stuck"), "`stuck` asks the operator in `question` what you need to go on"),
        (report("stuck", question=" \n "), "`stuck` asks the operator in `question` what you need to go on"),
        (report("done", rule_met=True), "`done` gives the answer in `conclusion`"),
        (report("failed"), "`failed` says why in `summary`"),
    ],
)
def test_a_status_carries_what_it_needs(told: Report, reason: str) -> None:
    assert refusal(told, standing()) == reason


@pytest.mark.parametrize(
    "told",
    [
        report("unchanged"),
        report("unchanged", brief=EMPTY),
        report("stuck", decision=decision(), question="Which of the two logs is the real one?"),
        report("stuck", decision=decision(), question="Which log?", brief=FIRST, reads=reads("notes/a.md")),
        report("done", rule_met=True, conclusion="Nothing to find.", brief=brief("These sources hold nothing on it.")),
        report("done", rule_met=True, conclusion="It is a.", brief=FIRST, reads=reads("notes/a.md")),
        report("failed", summary="The source was empty."),
    ],
)
def test_a_status_with_what_it_needs_is_taken(told: Report) -> None:
    assert refusal(told, standing()) is None


def test_done_is_a_claim_that_the_stopping_rule_is_met_with_the_briefs_final_version() -> None:
    """A round that says the rule is not met, or leaves the brief saying so, does not end the exploration."""
    held = refutation("a")
    unsaid = "`done` needs `rule_met`: say in `rule_met` whether the operator's stopping rule is met"
    assert refusal(report("done", conclusion="It is a.", brief=SURER, refutation=held), SECOND_ROUND) == unsaid
    unmet = (
        "`done` is for a stopping rule that is met: report `revised` or `unchanged` and say in the brief what is "
        "still missing, or `stuck` with your question if only the operator can supply it. Advice to wrap up does "
        "not change the rule; the operator can stop the exploration themselves."
    )
    early = {"rule_met": False, "conclusion": "It is a; the experiment is not run.", "brief": SURER}
    assert refusal(report("done", refutation=held, **early), SECOND_ROUND) == unmet
    # The operator's advice to wrap up, answered, leaves the rule as they wrote it.
    wrap_up = [{"advice": 12, "answer": "The rollback plan is written; the experiment you asked for is not run."}]
    advised_to = standing(FIRST, read={(SOURCE, "notes/a.md")}, advice=[12], refute="a")
    assert refusal(report("done", refutation=held, answers=wrap_up, **early), advised_to) == unmet
    final = "a round that concludes writes the conclusion into the brief: send the whole brief with `done`"
    met = report("done", rule_met=True, conclusion="It is a.", refutation=held)
    assert refusal(met, SECOND_ROUND) == final
    same = "`done` carries a brief that differs from the one in force: put the conclusion at the top of `thinking`"
    assert refusal(met.model_copy(update={"brief": FIRST}), SECOND_ROUND) == same
    assert refusal(met.model_copy(update={"brief": SURER}), SECOND_ROUND) is None
    # The final version is held to the brief's rules as any revision is.
    dropped = brief("It is a.", leading="a", candidates=[candidate("a")])
    assert "`b`" in str(refusal(met.model_copy(update={"brief": dropped}), SECOND_ROUND))


def test_a_failed_round_carries_no_brief() -> None:
    """It would be kept with the report and held to no rule, its text unread: so every brief canopy keeps is checked."""
    no_brief = "`failed` carries no brief: leave `brief` out, and say in `summary` why the round could not be done"
    hides = {"thinking": "token = ghp_16C7e42F292c6912E7710c838347Ae178B4a \u202e hidden", "confidence": "low"}
    assert refusal(report("failed", summary="Could not.", brief=hides), standing()) == no_brief
    broken = brief(leading="nobody", candidates=[candidate("x", supports=[evidence(path="unread.md")])])
    assert refusal(report("failed", summary="Gave up half way.", brief=broken), SECOND_ROUND) == no_brief
    # Not the last version either: a round that failed revised nothing.
    assert refusal(report("failed", summary="Gave up half way.", brief=FIRST), SECOND_ROUND) == no_brief
    assert refusal(report("failed", brief=FIRST), SECOND_ROUND) == no_brief
    # Any other status's brief is held to the brief's rules, its text among them.
    assert refusal(
        report("stuck", decision=decision(), question="Which log?", brief=broken, refutation=refutation("a")),
        SECOND_ROUND,
    ) == ("the brief's `leading` is `nobody`, which is the key of none of its candidates")
    assert refusal(report("stuck", decision=decision(), question="Which log?", brief=hides), standing()) == (
        "the brief's `thinking` cannot be kept: its text holds U+202E (RIGHT-TO-LEFT OVERRIDE), a character that "
        "hides text"
    )


def test_the_idea_that_led_is_put_to_a_refutation() -> None:
    """Each round tries to refute the assigned idea, unless it failed, or is stuck and leaves the brief as it was."""
    missing = "the assigned idea, `a`, has no `refutation`: say how you tested it and what you found"
    assert refusal(revised(SURER), SECOND_ROUND) == missing
    assert refusal(report("unchanged"), SECOND_ROUND) == missing
    assert refusal(report("done", rule_met=True, conclusion="It is a.", brief=SURER), SECOND_ROUND) == missing
    assert refusal(revised(SURER, refutation=refutation("b")), SECOND_ROUND) == (
        "`refutation.target` is `b`: try to refute the assigned idea, `a`"
    )
    assert refusal(revised(SURER, refutation=refutation("a", "weakened")), SECOND_ROUND) is None
    assert refusal(report("unchanged", refutation=refutation("a")), SECOND_ROUND) is None
    assert refusal(report("stuck", decision=decision(), question="Which log?"), SECOND_ROUND) is None
    # A stuck round that revises the brief owes what any revision does, or it could swap the idea that leads untested.
    assert refusal(report("stuck", decision=decision(), question="Which log?", brief=SURER), SECOND_ROUND) == missing
    assert (
        refusal(report("stuck", decision=decision(), question="Which log?", refutation=refutation("b")), SECOND_ROUND)
        is not None
    )
    assert refusal(report("failed", summary="Could not."), SECOND_ROUND) is None
    # With no idea leading, there is nothing to refute.
    assert refusal(report("unchanged"), standing(FIRST.model_copy(update={"leading": None}))) is None


def test_a_refuted_idea_no_longer_leads() -> None:
    still = (
        "`refutation` says `a` is refuted, and the brief still leads with it: a refuted idea no longer leads, so "
        "revise the brief"
    )
    refuted = refutation("a", "refuted")
    assert refusal(revised(SURER, refutation=refuted), SECOND_ROUND) == still
    assert (
        refusal(
            report("stuck", decision=decision(), question="Which log?", brief=SURER, refutation=refuted),
            SECOND_ROUND,
        )
        == still
    )
    assert refusal(report("unchanged", refutation=refuted), SECOND_ROUND) == still
    assert refusal(report("unchanged", refutation=refuted), standing(FIRST)) == still
    assert refusal(report("unchanged", refutation=refutation("unknown")), standing(FIRST)) is not None
    concluded = report("done", rule_met=True, conclusion="It is a.", brief=SURER, refutation=refuted)
    assert refusal(concluded, SECOND_ROUND) == still
    b_leads = FIRST.model_copy(update={"leading": "b"})
    assert refusal(revised(b_leads, refutation=refuted), SECOND_ROUND) is None
    ruled_out = brief("Not a.", candidates=[candidate("b")], dead_ends=[dead_end("a", why="the log contradicts it")])
    assert refusal(revised(ruled_out, refutation=refuted), SECOND_ROUND) is None


def test_a_reported_brief_is_held_to_the_briefs_own_rules() -> None:
    dropped = brief("Only a.", leading="a", candidates=[candidate("a")])
    assert refusal(revised(dropped, refutation=refutation("a")), SECOND_ROUND) == (
        "the brief drops the candidate `b`: a candidate stays, or moves to `dead_ends` with why"
    )


def test_a_reported_brief_takes_up_nothing_canopy_remembers_as_ruled_out() -> None:
    """Though the dead end has left the brief: what the round starts from names every key ever ruled out."""
    back = brief(
        "Perhaps c after all.",
        leading="a",
        candidates=[
            candidate("a", supports=[evidence("one run shows it", "notes/a.md")]),
            candidate("b"),
            candidate("c"),
        ],
    )
    told = revised(back, refutation=refutation("a"))
    assert refusal(told, SECOND_ROUND) is None
    remembers = standing(FIRST, read={(SOURCE, "notes/a.md")}, refute="a", ruled_out={"c"})
    assert refusal(told, remembers) == (
        "the brief has the candidate `c`, the key of an idea that was ruled out: what is ruled out stays so, and an "
        "idea worth a second look comes back under a new key"
    )


def test_a_round_that_must_prune_may_let_a_dead_end_leave_the_brief() -> None:
    last = FIRST.model_copy(update={"dead_ends": (dead_end("gone"), dead_end("older"))})
    pruned = last.model_copy(update={"dead_ends": (dead_end("gone"),)})
    told = revised(pruned, refutation=refutation("a"))
    started = standing(last, read={(SOURCE, "notes/a.md")}, refute="a", ruled_out={"gone", "older"})
    assert refusal(told, started) == (
        "the brief drops the dead end `older`: a dead end leaves only to make room, when `dead_ends` is full or the "
        "round must prune"
    )
    must_prune = standing(last, read={(SOURCE, "notes/a.md")}, refute="a", ruled_out={"gone", "older"}, prune=True)
    assert refusal(told, must_prune) is None


def test_evidence_cites_a_file_some_round_read() -> None:
    """This round, with the file among its reads, or an earlier one: a brief claims nothing of a file nobody read."""
    assert refusal(revised(FIRST), standing()) == (
        "1 of the brief's pieces of evidence cites a file no round has read, the first under candidate `a`: read the "
        "file this round and list it in `reads`, or drop the evidence"
    )
    more = brief(
        leading="a",
        candidates=[
            candidate("a", supports=[evidence("one run shows it", "notes/a.md")]),
            candidate("b", supports=[evidence(path="notes/b.md")], against=[evidence(path="log.txt")]),
        ],
    )
    assert refusal(revised(more, refutation=refutation("a")), SECOND_ROUND) == (
        "2 of the brief's pieces of evidence cite a file no round has read, the first under candidate `b`: read the "
        "file this round and list it in `reads`, or drop the evidence"
    )
    read_now = revised(more, refutation=refutation("a"), reads=reads("notes/b.md", "log.txt"))
    assert refusal(read_now, SECOND_ROUND) is None
    # A file an earlier round read may be cited though it is gone from the source since.
    gone = standing(FIRST, sources={SOURCE: {}}, read={(SOURCE, "notes/a.md")}, refute="a")
    assert refusal(revised(SURER, refutation=refutation("a")), gone) is None


def test_a_round_that_must_prune_leaves_the_brief_smaller() -> None:
    must_prune = standing(FIRST, read={(SOURCE, "notes/a.md")}, refute="a", prune=True)
    was = exploration_brief.size(FIRST)
    grown = FIRST.model_copy(update={"thinking": "We think a, and here is more about why."})
    assert refusal(revised(grown, refutation=refutation("a")), must_prune) == (
        f"the brief is {exploration_brief.size(grown):,} characters as canopy renders it, and the last version was "
        f"{was:,}: it is past 80% of the 16,000 a brief may be, so this round leaves it smaller"
    )
    # The same size is no smaller.
    assert refusal(revised(SURER, refutation=refutation("a")), must_prune) is not None
    pruned = FIRST.model_copy(update={"thinking": "a."})
    assert refusal(revised(pruned, refutation=refutation("a")), must_prune) is None
    assert refusal(revised(grown, refutation=refutation("a")), SECOND_ROUND) is None
    # A round that leaves the brief as it is has not made it larger.
    assert refusal(report("unchanged", refutation=refutation("a")), must_prune) is None
    assert refusal(report("unchanged", brief=FIRST, refutation=refutation("a")), must_prune) is None


def test_the_first_rule_broken_is_the_one_named() -> None:
    """A report that breaks every rule is told of one at a time, in the rules' order, as it puts each right."""
    started = standing(FIRST, read={(SOURCE, "notes/a.md")}, advice=[12], refute="a", prune=True)
    dropped = brief("We think a. " * 10, leading="a", candidates=[candidate("a")])
    longer = brief("We think a. " * 10, leading="a", candidates=[candidate("a"), candidate("b")])
    shorter = brief("a.", leading="a", candidates=[candidate("a"), candidate("b")])
    too_long = (
        f"the brief is {exploration_brief.size(longer):,} characters as canopy renders it, and the last version was "
        f"{exploration_brief.size(FIRST):,}"
    )
    story: list[tuple[dict[str, object], str | None]] = [
        ({"summary": "x\u200by", "reads": reads("nope.md"), "brief": dropped}, "`summary` cannot be kept"),
        ({"summary": "Read."}, "`reads[0].path` names no file of the source `docs` this round was given"),
        ({"reads": reads("log.txt")}, "the operator's advice 12 has no answer"),
        (
            {"answers": [{"advice": 12, "answer": "Did it."}]},
            "`revised` says in `step` which step the round took, and why",
        ),
        ({"step": {"kind": "read", "why": "First."}}, "the assigned idea, `a`, has no `refutation`"),
        ({"refutation": refutation("a")}, "the brief drops the candidate `b`"),
        ({"brief": longer}, too_long),
        ({"brief": shorter}, None),
    ]
    fields: dict[str, object] = {}
    for put_right, named in story:
        fields |= put_right
        refused = refusal(report("revised", **fields), started)
        assert (refused.split(":")[0] if refused is not None else None) == named


def test_what_a_round_starts_from_is_written_and_read_back() -> None:
    read = {(SOURCE, "notes/a.md"), (SOURCE, "log.txt")}
    started = standing(FIRST, read=read, advice=[12, 13], refute="a", prune=True, ruled_out={"older", "gone"})
    written = started.to_json()
    assert "\n" not in written
    assert Standing.from_json(written) == started
    assert Standing.from_json(standing().to_json()) == standing()
    assert json.loads(written)["sources"] == {SOURCE: dict(DOCS)}
    assert json.loads(written)["ruled_out"] == ["gone", "older"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        "{}",
        '{"brief": {}}',
        json.dumps(json.loads(standing().to_json()) | {"more": 1}),
        json.dumps({name: value for name, value in json.loads(standing().to_json()).items() if name != "ruled_out"}),
    ],
)
def test_text_that_is_not_what_a_round_starts_from_reads_as_none(text: str) -> None:
    assert Standing.from_json(text) is None


def test_a_rounds_duties_are_derived_from_the_last_version() -> None:
    assert duties(EMPTY, []) == Duties(answer=(), refute=None, prune=False)
    assert duties(FIRST, [], held={"a"}).refute == "b"
    assert duties(FIRST, [], held={"b"}).refute == "a"
    assert duties(FIRST, [], held={"a", "b"}).refute is None
    assert duties(FIRST, [3, 5]) == Duties(answer=(3, 5), refute="a", prune=False)
    assert duties(FIRST, [3, 5]).to_json() == '{"answer": [3, 5], "refute": "a", "prune": false}'
    # More advice than one round can answer waits for the next, the oldest first.
    assert duties(EMPTY, range(1, 30)).answer == tuple(range(1, MAX_ANSWERS + 1))


def test_a_round_must_prune_once_the_brief_is_past_four_fifths_of_its_bound() -> None:
    size = exploration_brief.size(FIRST)
    with mock.patch.object(exploration_brief, "MAX_BRIEF_CHARS", size):
        assert duties(FIRST, []).prune
    with mock.patch.object(exploration_brief, "MAX_BRIEF_CHARS", int(size / exploration_brief.PRUNE_AT) - 1):
        assert duties(FIRST, []).prune
    with mock.patch.object(exploration_brief, "MAX_BRIEF_CHARS", int(size / exploration_brief.PRUNE_AT) + 1):
        assert not duties(FIRST, []).prune


def test_the_tool_refuses_a_report_while_the_agent_can_still_put_it_right(tmp_path: Path) -> None:
    """The same rules the harness holds the result to, from the file canopy wrote for the round."""
    file = tmp_path / "standing.json"
    file.write_text(SECOND_ROUND.to_json())
    env = {STANDING_ENV: str(file)}
    # As the server validates a call: the tool's input is the contract's model, with nothing else taken.
    called = CONTRACT.asked().input()
    told = called.model_validate({"status": "unchanged"})
    assert check(told, env) == refusal(report("unchanged"), SECOND_ROUND)
    assert check(told, env) is not None
    assert check(called.model_validate({"status": "unchanged", "refutation": refutation("a")}), env) is None


def test_the_tool_refuses_nothing_where_it_cannot_read_what_the_round_started_from(tmp_path: Path) -> None:
    """The harness checks again once the run ends, so a file that is not canopy's own is passed over, never trusted."""
    told = report("unchanged")
    file = tmp_path / "standing.json"
    assert check(told, {}) is None
    assert check(told, {STANDING_ENV: ""}) is None
    assert check(told, {STANDING_ENV: str(file)}) is None
    file.write_text("not what canopy wrote")
    assert check(told, {STANDING_ENV: str(file)}) is None
    file.write_bytes(b"\xff\xfe")
    assert check(told, {STANDING_ENV: str(file)}) is None
    assert check(told, {STANDING_ENV: str(tmp_path)}) is None
    file.write_text(SECOND_ROUND.to_json())
    assert check(told, {STANDING_ENV: str(file)}) is not None
    # Never through a link, and never more than the bound.
    link = tmp_path / "link.json"
    link.symlink_to(file)
    assert check(told, {STANDING_ENV: str(link)}) is None
    with mock.patch.object(exploration_result, "MAX_STANDING_BYTES", len(SECOND_ROUND.to_json()) - 1):
        assert check(told, {STANDING_ENV: str(file)}) is None
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    assert check(told, {STANDING_ENV: str(pipe)}) is None


def test_only_a_rounds_report_is_checked(tmp_path: Path) -> None:
    class Other(BaseModel):
        model_config = ConfigDict(defer_build=True)

        status: str

    file = tmp_path / "standing.json"
    file.write_text(SECOND_ROUND.to_json())
    assert check(Other(status="unchanged"), {STANDING_ENV: str(file)}) is None


def test_a_report_is_read_from_the_result_a_run_reported() -> None:
    sent = json.dumps({"status": "revised", "summary": "Read.", "brief": FIRST.model_dump(mode="json")})
    read = parse(f"working\n{sent}\n[plugin] a notice\n")
    assert read is not None
    assert (read.status, read.brief) == ("revised", FIRST)
    assert stored(sent) == read
    assert rejected(sent) is None
    assert (parse("no result"), stored(None), stored(""), rejected("no result")) == (None, None, None, None)


@pytest.mark.parametrize(
    ("sent", "why"),
    [
        ({}, "status: Field required"),
        ({"status": "finished"}, "status: Input should be 'revised', 'unchanged', 'stuck', 'done' or 'failed'"),
        ({"status": "done", "notes": []}, "?: Extra inputs are not permitted"),
        ({"reads": reads("log.txt") * 21}, "reads: Tuple should have at most 20 items"),
        ({"step": {"kind": "wander", "why": "x"}}, "step.kind: Input should be 'read', 'refute'"),
        ({"reads": [{"source": SOURCE, "path": "/etc/passwd", "gist": "x"}]}, "reads[0].path: must be"),
        ({"reads": [{"source": SOURCE, "path": "a.md", "gist": " "}]}, "reads[0].gist: is blank"),
        ({"refutation": refutation("A")}, "refutation.target: is not a key"),
        ({"answers": [{"advice": "12", "answer": "x"}]}, "answers[0].advice: Input should be a valid integer"),
        (
            {"brief": {"thinking": "", "confidence": "low", "candidates": [{"key": "a b"}]}},
            "brief.candidates[0].key: is not a key",
        ),
    ],
)
def test_a_report_out_of_shape_is_no_report_and_why_names_the_field(sent: dict[str, object], why: str) -> None:
    whole = sent if "status" in sent or not sent else {"status": "done"} | sent
    line = json.dumps(whole)
    assert parse(line) is None
    assert (rejected(line) or "").startswith(why)
    with pytest.raises(ValidationError):
        CONTRACT.asked().input().model_validate(whole)


@pytest.mark.parametrize(
    "bad",
    [
        decision(why=" "),
        decision(answer=""),
        decision(effect=" "),
        decision(answer="A" * 201),
        decision(effect="A" * 401),
        decision(why="A" * 401),
        {"why": "Only one log.", "options": [{"answer": "Only.", "effect": "Done."}]},
        {**decision(), "source": "/elsewhere"},
    ],
)
def test_a_partial_or_oversized_decision_is_rejected_whole(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        report("stuck", question="Which log?", decision=bad)


def test_only_stuck_asks_and_gives_distinct_answers_with_consequences() -> None:
    assert report("stuck", question="q" * 601, decision=decision()).question == "q" * 597 + "..."
    for status in ("revised", "unchanged", "failed", "done"):
        assert refusal(report(status, decision=decision()), standing()) == ("only `stuck` carries a `decision`")
    assert refusal(report("stuck", question="Which log?"), standing()) is None
    for bad in (decision(answer=" south "), decision(effect="Check the disk.")):
        assert refusal(report("stuck", question="Which log?", decision=bad), standing()) is not None


def test_a_reports_text_is_bounded() -> None:
    told = report(
        "done",
        summary="s" * 700,
        conclusion=" " + "c" * 1300,
        question="q" * 600,
        step={"kind": "read", "why": "two\nlines " + "w" * 300},
        reads=[{"source": SOURCE, "path": "log.txt", "gist": "g" * 250}],
        answers=[{"advice": 1, "answer": "a" * 700}],
        refutation={"target": "a", "attempt": "t" * 700, "outcome": "held"},
    )
    assert told.step is not None
    assert told.refutation is not None
    assert told.conclusion is not None
    assert told.question is not None
    assert [
        len(told.summary),
        len(told.conclusion),
        len(told.question),
        len(told.step.why),
        len(told.reads[0].gist),
        len(told.answers[0].answer),
        len(told.refutation.attempt),
    ] == [600, 1200, 600, 300, 200, 600, 600]
    assert told.step.why.startswith("two lines ")
    assert told.conclusion.startswith("c")


@given(
    briefs(),
    st.dictionaries(st.sampled_from(["docs", "wiki"]), st.dictionaries(st.text(max_size=8), st.text(max_size=8))),
    st.frozensets(st.tuples(st.text(max_size=8), st.text(max_size=8)), max_size=4),
    st.lists(st.integers(min_value=1), max_size=4),
    st.none() | st.text(max_size=8),
    st.booleans(),
    st.frozensets(st.text(max_size=8), max_size=4),
)
@settings(deadline=None)
def test_whatever_a_round_starts_from_is_read_back_the_same(
    last: Brief,
    sources: dict[str, dict[str, str]],
    read: frozenset[tuple[str, str]],
    advice: list[int],
    refute: str | None,
    prune: bool,  # noqa: FBT001  (drawn)
    ruled_out: frozenset[str],
) -> None:
    started = standing(
        last,
        sources=sources,
        read=read,
        advice=advice,
        refute=refute,
        prune=prune,
        ruled_out=ruled_out,
    )
    assert Standing.from_json(started.to_json()) == started


@given(sound_briefs())
@settings(deadline=None)
def test_a_sound_brief_whose_every_cited_file_was_read_this_round_is_taken(drawn: Brief) -> None:
    assume(drawn != EMPTY)
    cited = sorted(path for _, path in all_read(drawn))
    started = standing(sources={SOURCE: dict.fromkeys(cited, "0" * 64)})
    assert refusal(revised(drawn, reads=reads(*cited)), started) is None
    # Without the reads, the same brief cites files nobody read.
    assert (refusal(revised(drawn), started) is None) == (not cited)


@given(briefs(), st.sampled_from(["revised", "stuck", "done"]))
@settings(deadline=None)
def test_no_status_carries_evidence_of_a_file_nobody_read(drawn: Brief, status: str) -> None:
    assume(all_read(drawn))
    told = report(
        status,
        summary="Read.",
        step={"kind": "read", "why": "First."},
        question="Which?" if status == "stuck" else None,
        decision=decision() if status == "stuck" else None,
        conclusion="It is.",
        rule_met=True,
        brief=drawn,
    )
    assert refusal(told, standing()) is not None
