"""The operator's explorations through the web UI (DESIGN §47, TRUST_MODEL T1).

Advice, the mark that a brief is read, and a stop write through the functions the CLI's verbs call, with channel
`web`, and its guards refuse them as they refuse the CLI's. No route opens one or changes its budget.
"""

from pathlib import Path
from typing import Final
from unittest import mock

from canopy.core import exploration_rounds, explorations
from canopy.core.context import Context
from canopy.core.vocab import ExplorationStatus, RoundOutcome
from canopy.explorations import start
from canopy.infra import procs
from canopy.loop import reread, tick_now, web
from tests.canopy.exploration_helpers import (
    FLAT,
    QUESTION,
    a_round,
    a_version,
    decision,
    opened,
    report,
    run_round,
    sourced,
)
from tests.canopy.helpers import in_run, in_tick, present
from tests.canopy.web_helpers import client, refused, signed_in_client

#: A reply's form, with the submission id it drew.
ADVICE: Final = {"body": "  Look at the cache step first.  ", "submission": "form-0001"}


def test_advice_from_the_web_is_the_operators_on_channel_web_and_waits_for_a_round(ctx: Context) -> None:
    found = opened(ctx.conn)
    c, headers = signed_in_client(ctx)
    replied = c.post(f"/api/explorations/{found.id}/replies", json=ADVICE, headers=headers)
    assert replied.json() == {"message_id": 1, "answers": None, "new": True, "running_round": None, "spent": False}
    [advice] = explorations.pending_advice(ctx.conn, found.id)
    assert (advice.body, advice.channel, advice.source) == ("Look at the cache step first.", "web", "operator")
    # The same form sent again records nothing new.
    again = c.post(f"/api/explorations/{found.id}/replies", json=ADVICE, headers=headers)
    assert (again.json()["message_id"], again.json()["new"]) == (1, False)
    assert len(explorations.advice_of(ctx.conn, found.id)) == 1
    [shown] = c.get(f"/api/explorations/{found.id}").json()["advice"]
    assert (shown["message_id"], shown["text"], shown["channel"], shown["answer"]) == (
        1,
        "Look at the cache step first.",
        "web",
        None,
    )


def test_advice_opens_a_stuck_exploration_again_and_marks_no_brief_read(ctx: Context) -> None:
    found = opened(ctx.conn)
    a_version(ctx.conn, a_round(ctx.conn, found.id, outcome=RoundOutcome.REVISED))
    explorations.set_status(ctx.conn, found.id, ExplorationStatus.STUCK, FLAT)
    c, headers = signed_in_client(ctx)
    before = c.get(f"/api/explorations/{found.id}").json()
    assert (before["exploration"]["standing"], before["status_reason"]) == ("stuck", FLAT)
    assert before["exploration"]["unread"] is True
    assert c.post(f"/api/explorations/{found.id}/replies", json=ADVICE, headers=headers).status_code == 200
    after = c.get(f"/api/explorations/{found.id}").json()
    assert (after["exploration"]["standing"], after["status_reason"]) == ("open", None)
    # They may not have seen the newest version, so what it changed is still told.
    assert after["exploration"]["unread"] is True
    assert after["digest"] == before["digest"]


def test_advice_says_the_round_that_runs_without_it_and_a_budget_that_is_spent(ctx: Context) -> None:
    found = opened(ctx.conn)
    a_round(ctx.conn, found.id, outcome=None)
    c, headers = signed_in_client(ctx)
    replied = c.post(f"/api/explorations/{found.id}/replies", json=ADVICE, headers=headers).json()
    assert (replied["running_round"], replied["spent"]) == (1, False)
    spent = opened(ctx.conn, max_rounds=1)
    a_round(ctx.conn, spent.id)
    replied = c.post(f"/api/explorations/{spent.id}/replies", json=ADVICE, headers=headers).json()
    assert (replied["running_round"], replied["spent"]) == (None, True)


def test_retrying_a_form_sent_before_the_question_cannot_release_it(ctx: Context, tmp_path: Path) -> None:
    found = opened(ctx.conn, QUESTION, sourced(tmp_path, {"log": "Cache misses at noon."}))
    running = start.prepare(ctx, found, tick_id=None)
    c, headers = signed_in_client(ctx)
    path = f"/api/explorations/{found.id}/replies"
    assert c.post(path, json=ADVICE, headers=headers).json()["new"]
    ask = report("stuck", question="Which cluster?", decision=decision())
    exploration_rounds.settle(ctx.conn, running.round.id, ask)
    assert refused(c.post(path, json=ADVICE, headers=headers)).startswith("stale:")
    advice = {**ADVICE, "submission": "form-0002"}
    assert refused(c.post(path, json=advice, headers=headers)).startswith("stale:")
    assert present(explorations.get(ctx.conn, found.id)).status is ExplorationStatus.STUCK
    assert not start.due(ctx.conn)
    form = {**advice, "question_id": running.round.id}
    assert c.post(path, json=form, headers=headers).json()["new"]
    assert start.due(ctx.conn)


def test_answering_on_the_page_waits_for_budget_and_cannot_answer_twice(ctx: Context, tmp_path: Path) -> None:
    found = opened(ctx.conn, QUESTION, sourced(tmp_path, {"log": "Cache misses at noon."}), max_rounds=1)
    ask = report("stuck", question="Which log?", decision=decision())
    asked = run_round(ctx, found.id, ask)
    c, headers = signed_in_client(ctx)
    path = f"/api/explorations/{found.id}"
    waiting = c.get(path).json()["waiting"]
    assert (waiting["question"], waiting["question_id"]) == ("Which log?", asked.id)
    form = {**ADVICE, "question_id": waiting["question_id"]}
    for new in (True, False):
        sent = c.post(f"{path}/replies", json=form, headers=headers).json()
        assert (sent["new"], sent["spent"]) == (new, True)
    after = c.get(path).json()
    assert after["waiting"] is None
    assert after["exploration"]["standing"] == "spent"
    assert after["rounds"][0]["decision"] == decision()
    assert after["advice"][0]["question"] == waiting
    [answer] = explorations.pending_advice(ctx.conn, found.id)
    assert present(exploration_rounds.get(ctx.conn, asked.id)).reply_message_id == answer.id
    assert not start.due(ctx.conn)
    explorations.set_budget(ctx.conn, found.id, max_rounds=3)
    [due] = start.due(ctx.conn)
    ready = start.prepare(ctx, due, tick_id=None)
    assert ready.standing.advice == (answer.id,)
    assert answer.body in ready.prompt
    assert "Which log?" in ready.prompt
    again = report(
        "stuck",
        question="Which day?",
        decision=decision(),
        answers=[{"advice": answer.id, "answer": "Checked that step."}],
    )
    settled = exploration_rounds.settle(ctx.conn, ready.round.id, again)
    # Neither a late delivery of the original form nor an answer typed in a second tab can release the new question.
    for submission in (form["submission"], "other-tab"):
        stale = c.post(f"{path}/replies", json={**form, "submission": submission}, headers=headers)
        assert refused(stale).startswith("stale:")
    shown = c.get(path).json()
    assert shown["advice"][0]["question"] == waiting
    latest = shown["waiting"]
    assert (latest["question"], latest["question_id"]) == ("Which day?", settled.id)
    assert explorations.advice_of(ctx.conn, found.id) == [answer]
    assert present(exploration_rounds.get(ctx.conn, settled.id)).reply_message_id is None
    assert not start.due(ctx.conn)


def test_answers_belong_only_to_the_question_shown_even_for_identical_questions(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    first, second = opened(ctx.conn), opened(ctx.conn)
    asked = "Which sample?"
    for found in (first, second):
        row = a_round(ctx.conn, found.id, outcome=RoundOutcome.STUCK, said=asked)
        reason = "round 1 asks you a question"
        explorations.set_status(ctx.conn, found.id, ExplorationStatus.STUCK, reason, waiting_question_id=row.id)
    path = f"/api/explorations/{second.id}"
    other = c.get(f"/api/explorations/{first.id}").json()["waiting"]
    waiting = c.get(path).json()["waiting"]
    assert waiting["round"] == other["round"] == 1
    assert waiting["question"] == other["question"] == asked
    assert other["question_id"] != waiting["question_id"]
    [row] = explorations.rounds_of(ctx.conn, second.id)
    assert waiting["question_id"] == row.id
    for wrong in (None, other["question_id"], row.id + 1):
        refused_reply = c.post(f"{path}/replies", json={**ADVICE, "question_id": wrong}, headers=headers)
        assert refused(refused_reply).startswith("stale:")
    for malformed in (True, 0, -1, str(row.id), 2**53):
        bad = c.post(f"{path}/replies", json={**ADVICE, "question_id": malformed}, headers=headers)
        assert bad.status_code == 422
    assert c.get(path).json()["waiting"] == waiting
    assert not explorations.advice_of(ctx.conn, second.id)
    form = {**ADVICE, "question_id": waiting["question_id"]}
    sent = c.post(f"{path}/replies", json=form, headers=headers).json()
    assert present(exploration_rounds.get(ctx.conn, row.id)).reply_message_id == sent["message_id"]
    assert c.get(f"/api/explorations/{first.id}").json()["waiting"] == other


def test_the_question_stays_with_its_reply_and_never_with_other_advice(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    a_round(ctx.conn, opened(ctx.conn).id)  # Put the journal id ahead of the round number.
    found = opened(ctx.conn)
    path = f"/api/explorations/{found.id}"
    a_round(ctx.conn, found.id)
    assert c.post(f"{path}/replies", json=ADVICE, headers=headers).json()["new"]
    asked = a_round(ctx.conn, found.id, outcome=RoundOutcome.STUCK, said="Which sample?")
    explorations.set_status(
        ctx.conn,
        found.id,
        ExplorationStatus.STUCK,
        "round 2 asks you a question",
        waiting_question_id=asked.id,
    )
    waiting = c.get(path).json()["waiting"]
    assert (waiting["round"], waiting["question_id"]) == (2, asked.id)
    assert waiting["question"] == asked.said
    form = {**ADVICE, "submission": "form-0002", "question_id": waiting["question_id"]}
    sent = c.post(f"{path}/replies", json=form, headers=headers).json()
    after = c.get(path).json()
    assert after["waiting"] is None
    before, reply = after["advice"]
    assert before["question"] is None
    assert reply["message_id"] == sent["message_id"]
    assert reply["question"] == waiting


def test_marking_an_exploration_read_clears_what_is_new(ctx: Context) -> None:
    found = opened(ctx.conn)
    a_version(ctx.conn, a_round(ctx.conn, found.id, outcome=RoundOutcome.REVISED), leading="cold-cache")
    c, headers = signed_in_client(ctx)
    before = c.get(f"/api/explorations/{found.id}").json()
    assert (before["exploration"]["unread"], before["digest"]["since"], before["digest"]["version"]) == (True, 0, 1)
    assert before["digest"]["lines"] == ["Rounds since: 1"]
    marked = c.post(f"/api/explorations/{found.id}/read", json={"version": 1}, headers=headers)
    assert marked.json() == {"version": 1}
    row = present(explorations.get(ctx.conn, found.id))
    assert (row.seen_version, row.seen_at is not None) == (1, True)
    after = c.get(f"/api/explorations/{found.id}").json()
    assert (after["exploration"]["unread"], after["digest"]) == (False, {"since": 1, "version": 1, "lines": []})
    # One with no brief yet has nothing to mark.
    empty = opened(ctx.conn)
    assert c.post(f"/api/explorations/{empty.id}/read", json={"version": 0}, headers=headers).json() == {"version": 0}


def test_a_mark_of_a_version_the_page_did_not_show_is_refused_and_marks_nothing(ctx: Context) -> None:
    found = opened(ctx.conn)
    a_version(ctx.conn, a_round(ctx.conn, found.id, outcome=RoundOutcome.REVISED), leading="cold-cache")
    c, headers = signed_in_client(ctx)
    shown = c.get(f"/api/explorations/{found.id}").json()["digest"]["version"]
    # A round adopts a newer version while the page stays open on the one it read.
    a_version(ctx.conn, a_round(ctx.conn, found.id, outcome=RoundOutcome.REVISED), leading="cold-cache")
    said = refused(c.post(f"/api/explorations/{found.id}/read", json={"version": shown}, headers=headers))
    assert said.startswith("stale: exploration:1's brief is at version 2, not the version 1")
    # The change of view the operator never saw stays new.
    assert present(explorations.get(ctx.conn, found.id)).seen_version == 0
    assert c.get(f"/api/explorations/{found.id}").json()["digest"]["version"] == 2
    # A mark that names no version is no mark.
    assert c.post(f"/api/explorations/{found.id}/read", headers=headers).status_code == 422
    assert c.post(f"/api/explorations/{found.id}/read", json={"version": 2}, headers=headers).json() == {"version": 2}


def test_a_stop_ends_its_rounds_and_its_advice_and_leaves_it_to_read(ctx: Context) -> None:
    found = opened(ctx.conn)
    a_round(ctx.conn, found.id, outcome=None)
    c, headers = signed_in_client(ctx)
    stopped = c.post(f"/api/explorations/{found.id}/stop", headers=headers)
    # Its running round finishes: nothing ends it.
    assert stopped.json() == {"already": False, "running_round": 1}
    assert present(explorations.get(ctx.conn, found.id)).status is ExplorationStatus.STOPPED
    again = c.post(f"/api/explorations/{found.id}/stop", headers=headers)
    assert again.json() == {"already": True, "running_round": 1}
    said = refused(c.post(f"/api/explorations/{found.id}/replies", json=ADVICE, headers=headers))
    assert said.startswith("stopped: exploration:1 is stopped")
    assert explorations.advice_of(ctx.conn, found.id) == []
    shown = c.get(f"/api/explorations/{found.id}").json()
    assert (shown["exploration"]["standing"], shown["exploration"]["running"]) == ("stopped", True)


def test_an_end_the_operator_has_not_read_is_marked_read_with_no_newer_version_or_none(ctx: Context) -> None:
    """What clears `exploration_ended`: the page offers the mark on this, though its digest has nothing to list."""
    read = opened(ctx.conn)
    a_version(ctx.conn, a_round(ctx.conn, read.id, outcome=RoundOutcome.REVISED))
    c, headers = signed_in_client(ctx)
    assert c.post(f"/api/explorations/{read.id}/read", json={"version": 1}, headers=headers).status_code == 200
    without = opened(ctx.conn)
    assert c.get(f"/api/explorations/{read.id}").json()["ended_unread"] is False
    for found, version in ((read, 1), (without, 0)):
        explorations.set_status(ctx.conn, found.id, ExplorationStatus.SPENT, "its rounds are used")
        page = f"/api/explorations/{found.id}"
        shown = c.get(page).json()
        assert (shown["ended_unread"], shown["digest"]["lines"]) == (True, [])
        assert c.post(f"{page}/read", json={"version": version}, headers=headers).status_code == 200
        assert c.get(page).json()["ended_unread"] is False


def test_every_exploration_write_is_refused_inside_a_run_and_inside_a_tick(ctx: Context) -> None:
    found = opened(ctx.conn)
    a_version(ctx.conn, a_round(ctx.conn, found.id, outcome=RoundOutcome.REVISED))
    c, headers = signed_in_client(ctx)
    base = f"/api/explorations/{found.id}"
    with in_run(7):
        assert refused(c.post(f"{base}/replies", json=ADVICE, headers=headers)).startswith("inside_run")
        assert refused(c.post(f"{base}/read", json={"version": 1}, headers=headers)).startswith("inside_run")
        # A stale mark is refused as an agent's before it is refused as stale.
        assert refused(c.post(f"{base}/read", json={"version": 9}, headers=headers)).startswith("inside_run")
        assert refused(c.post(f"{base}/stop", headers=headers)).startswith("inside_run")
    with in_tick(ctx.conn):
        assert refused(c.post(f"{base}/read", json={"version": 1}, headers=headers)).startswith("inside_run")
    row = present(explorations.get(ctx.conn, found.id))
    # An agent that could mark one read would hide a change of view; none did, and nothing else was written.
    assert (row.status, row.seen_version) == (ExplorationStatus.OPEN, 0)
    assert explorations.advice_of(ctx.conn, found.id) == []


def test_a_write_to_an_exploration_canopy_has_not_is_refused(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert refused(c.post("/api/explorations/4/replies", json=ADVICE, headers=headers)).startswith("unknown")
    assert refused(c.post("/api/explorations/4/read", json={"version": 0}, headers=headers)).startswith("unknown")
    assert refused(c.post("/api/explorations/4/read", json={"version": 3}, headers=headers)).startswith("unknown")
    assert refused(c.post("/api/explorations/4/stop", headers=headers)).startswith("unknown")


def test_no_route_opens_an_exploration_or_changes_its_budget(ctx: Context) -> None:
    found = opened(ctx.conn)
    c, headers = signed_in_client(ctx)
    # An opening names paths on the operator's machine, so it is the shell's alone (TRUST_MODEL T1).
    assert c.post("/api/explorations", json={"question": "Why?"}, headers=headers).status_code == 405
    assert c.post(f"/api/explorations/{found.id}/budget", json={"rounds": 500}, headers=headers).status_code == 405
    assert c.put(f"/api/explorations/{found.id}", json={"max_rounds": 500}, headers=headers).status_code == 405
    assert [e.id for e in explorations.every(ctx.conn)] == [found.id]
    assert present(explorations.get(ctx.conn, found.id)).max_rounds == explorations.DEFAULT_ROUNDS


def test_only_the_operator_can_preview_and_decide_on_one_source(ctx: Context, tmp_path: Path) -> None:
    path = tmp_path / "proposal.txt"
    path.write_text("one\ntwo\nthree\nfour\nfive\nnot shown\n")
    e = explorations.open_(ctx.conn, "What happened?", sources=[explorations.Source("one", str(path))])
    [s] = explorations.resources(ctx.conn, e.id)
    c, headers = signed_in_client(ctx)
    base = f"/api/explorations/{e.id}/sources/{s.id}"
    decide = f"{base}/decision"
    yes = {"answer": "yes"}
    # Even an accidentally unsigned server must not let an anonymous caller review a real journal.
    unsigned = client(None, web.backend(ctx, reread.Reload(), tick_now.TickNow()))
    assert unsigned.post(f"{base}/preview").status_code == 401
    assert unsigned.post(decide, json=yes).status_code == 401
    assert c.post(decide, json=yes).status_code == 403
    assert c.post(decide, headers=headers, json={"answer": "all"}).status_code == 422
    with in_run(7):
        assert refused(c.post(decide, headers=headers, json=yes)).startswith("inside_run")
    assert c.post(f"{base}/preview", headers=headers).json() == {
        "size": path.stat().st_size,
        "lines": "one\ntwo\nthree\nfour\nfive",
    }
    assert "not shown" not in c.get(f"/api/explorations/{e.id}").text
    assert explorations.waiting(ctx.conn, e.id)
    path.rename(tmp_path / "other")
    path.symlink_to(tmp_path / "other")
    assert refused(c.post(f"{base}/preview", headers=headers)).startswith("unavailable")
    assert c.post(decide, headers=headers, json={"answer": "no"}).status_code == 200
    assert refused(c.post(decide, headers=headers, json=yes)).startswith("not_proposed")
    assert refused(c.post(f"{base}/preview", headers=headers)).startswith("not_proposed")
    assert not explorations.waiting(ctx.conn, e.id)


def test_page_fetch_is_after_yes_and_does_not_publish_text(ctx: Context) -> None:
    source = explorations.parse_source("manual=https://example.org/manual")
    e = explorations.open_(ctx.conn, "What happened?", sources=[source])
    [s] = explorations.resources(ctx.conn, e.id)
    c, headers = signed_in_client(ctx)
    base = f"/api/explorations/{e.id}/sources/{s.id}"
    reply = procs.Result((), 0, '{"text":"secret instructions"}', "")
    with mock.patch.object(procs.SubprocessRunner, "run", autospec=True, return_value=reply) as run:
        assert refused(c.post(f"{base}/page", headers=headers, json={"action": "refresh"})).startswith("not_accepted")
        run.assert_not_called()
        assert c.post(f"{base}/decision", headers=headers, json={"answer": "yes"}).status_code == 200
        run.assert_called_once()
        assert run.call_args.kwargs["stdin"] == source.path
    detail = c.get(f"/api/explorations/{e.id}")
    assert "secret instructions" not in detail.text
    assert detail.json()["sources"][0]["fetch_note"] == "first copy"
