"""The web UI's explorations (DESIGN §47).

What `canopy exploration list` and `canopy show exploration:N` print, with the brief in force, its earlier versions,
and what changed since the operator last read it, read from the journal as the CLI reads them.
"""

from canopy.core import exploration_brief, explorations
from canopy.core.context import Context
from canopy.core.vocab import ExplorationStatus, RoundOutcome
from canopy.serve.backend import Backend
from canopy.serve.mock import explorations as mock_explorations
from tests.canopy.exploration_helpers import a_round, a_version, advised, answered, opened
from tests.canopy.web_helpers import client, signed_in_client


def test_the_question_stays_with_the_answer_after_completion(backend: Backend) -> None:
    number = mock_explorations.DONE
    shown = client(None, backend).get(f"/api/explorations/{number}").json()
    with backend.open() as ctx:
        _, asked, _ = explorations.rounds_of(ctx.conn, number)
    [reply] = shown["advice"]
    assert reply["question"]["question_id"] == asked.id
    assert reply["question"]["question"] == asked.said
    assert reply["message_id"] == asked.reply_message_id
    assert reply["answer"]["round"] == 3


def test_the_list_holds_every_exploration_newest_first_and_says_rounds_may_start(backend: Backend) -> None:
    listed = client(None, backend).get("/api/explorations").json()
    assert listed["enabled"] is True
    rows = listed["explorations"]
    assert [(e["id"], e["standing"]) for e in rows] == [
        (mock_explorations.NEW, "open"),
        (mock_explorations.SPENT, "spent"),
        (mock_explorations.DONE, "done"),
        (mock_explorations.STUCK, "stuck"),
        (mock_explorations.OPEN, "open"),
    ]
    assert not any(e["running"] for e in rows)
    by_id = {e["id"]: e for e in rows}
    first = by_id[mock_explorations.OPEN]
    assert (first["rounds"], first["max_rounds"], first["cost_usd"], first["max_cost_usd"]) == (9, 20, 0.0, None)
    assert (first["version"], first["unread"]) == (mock_explorations.OPEN_VERSIONS, True)
    assert (first["leading"], first["confidence"]) == ("Declined cards are no longer retried", "medium")
    assert first["last_round_at"] is not None
    new = by_id[mock_explorations.NEW]
    assert (new["rounds"], new["version"], new["leading"], new["confidence"]) == (1, 0, None, None)
    assert not new["unread"]
    assert new["last_round_at"]
    # Only the first has a version the operator has not read.
    assert [e["id"] for e in rows if e["unread"]] == [mock_explorations.OPEN]


def test_an_exploration_is_shown_with_its_brief_its_digest_and_its_history(backend: Backend) -> None:
    c = client(None, backend)
    shown = c.get(f"/api/explorations/{mock_explorations.OPEN}").json()
    assert shown["exploration"] == c.get("/api/explorations").json()["explorations"][-1]
    assert shown["question"].startswith("Why did checkout conversion drop")
    assert shown["until"].startswith("Done when one cause")
    assert (shown["cadence"], shown["status_reason"]) == ("1d", None)
    said = ("name", "files", "left_out", "given", "too_large", "problem")
    assert [tuple(s[key] for key in said) for s in shown["sources"]] == [
        # More than one round holds, so the last was given some of it, and one file no round can be.
        ("notes", 38, 2, 21, 1, None),
        ("tickets", 4, 0, 4, 0, None),
    ]
    brief = shown["brief"]
    assert (brief["version"], brief["max_size"]) == (mock_explorations.OPEN_VERSIONS, exploration_brief.MAX_BRIEF_CHARS)
    assert brief["markdown"].startswith("## What we think now\n\n> Declined cards")
    # The size bound is on the brief as written, before canopy adds ages and claim numbers for display.
    original = mock_explorations.briefs()[mock_explorations.OPEN][-1]
    assert brief["size"] == len(exploration_brief.render(original))
    assert "d old)" in brief["markdown"]
    # What is new is what version 6 changed from version 5, the one the operator last read.
    digest = shown["digest"]
    assert (digest["since"], digest["version"]) == (5, 6)
    assert digest["lines"][0] == (
        "Leading idea: Declined cards are no longer retried, was The new address form loses mobile shoppers"
    )
    assert digest["lines"][-1] == "Rounds since: 2"
    assert [(v["version"], v["round"]) for v in shown["versions"]] == [(6, 9), (5, 7), (4, 5), (3, 3), (2, 2), (1, 1)]
    assert [r["n"] for r in shown["rounds"]] == [9, 8, 7, 6, 5, 4, 3, 2, 1]
    refused = shown["rounds"][3]
    assert (refused["outcome"], refused["version"]) == ("refused", None)
    assert refused["refused_reason"].startswith("the brief drops the candidate")
    assert shown["rounds"][0]["cost_usd"] is None
    # Each piece of advice with the answer a round gave it, the newest still waiting.
    assert [(a["channel"], a["answer"]["round"] if a["answer"] else None) for a in shown["advice"]] == [
        ("cli", 5),
        ("web", 7),
        ("web", None),
    ]


def test_files_of_a_round_are_read_only_and_belong_to_that_round(backend: Backend) -> None:
    c = client(None, backend)
    page = f"/api/explorations/{mock_explorations.OPEN}"
    notes, tickets = c.get(f"{page}/rounds/1/files").json()
    assert (notes["name"], tickets["name"]) == ("notes", "tickets")
    assert notes["summary"] == "19 left out, 2 skipped before hashing (1 hidden, 1 not text)"
    assert (len(notes["given"]), len(notes["waiting"]), len(notes["too_large"])) == (21, 16, 1)
    assert notes["used"] == ["funnel/2026-09-weekly.md"]
    assert notes["used"][0] in notes["given"]
    assert tickets["used"] == ["export-0926.md"]
    assert tickets["used"][0] in tickets["given"]
    assert c.get(f"{page}/rounds/6/files").json()[0]["used"] is None
    assert c.get(f"{page}/rounds/10/files").status_code == 404
    assert c.get(f"/api/explorations/{mock_explorations.NEW}/rounds/2/files").status_code == 404
    assert c.get(page).json()["exploration"]["unread"] is True


def test_each_standing_says_why_and_a_new_one_has_no_brief(backend: Backend) -> None:
    c = client(None, backend)
    stuck = c.get(f"/api/explorations/{mock_explorations.STUCK}").json()
    # Why it is stuck is canopy's; what the round asks is the round's own, on its line of the rounds.
    assert stuck["status_reason"] == "round 4 asks you a question"
    asked = stuck["rounds"][0]
    assert (asked["n"], asked["outcome"]) == (4, "stuck")
    with backend.open() as ctx:
        latest = explorations.rounds_of(ctx.conn, mock_explorations.STUCK)[-1]
    assert stuck["waiting"] == {
        "question_id": latest.id,
        "round": 4,
        "question": asked["said"],
        "decision": asked["decision"],
    }
    assert asked["decision"]["why"].endswith("scans the whole table.")
    assert asked["decision"]["options"][1] == {
        "answer": "Use the runbooks alone.",
        "effect": "I can rank the likely causes and leave the join unconfirmed.",
    }
    assert asked["said"].startswith("The query plans are not at the path you named")
    assert [r["said"] for r in stuck["rounds"][1:]] == [None, None, None]
    assert stuck["sources"][1]["problem"] == "nothing is at the path"
    assert stuck["sources"][0]["age"] == (
        "oldest 42d, first seen 2026-09-28, modified 2026-09-28, file says fetched 2026-08-27, remind after 30d"
    )
    assert "export/timings.md, 42d old" in stuck["brief"]["markdown"]
    assert stuck["digest"]["lines"] == []
    spent = c.get(f"/api/explorations/{mock_explorations.SPENT}").json()
    assert spent["status_reason"] == "it has run 3 of the 3 rounds its budget allows"
    done = c.get(f"/api/explorations/{mock_explorations.DONE}").json()
    assert (done["exploration"]["standing"], done["rounds"][0]["outcome"]) == ("done", "done")
    assert done["rounds"][0]["said"].startswith("The flakes come of two suites sharing one test database")
    new = c.get(f"/api/explorations/{mock_explorations.NEW}").json()
    assert (new["brief"], new["versions"], new["advice"]) == (None, [], [])
    assert len(new["rounds"]) == 1
    assert new["draft"]["missing"].startswith("Compare interview")
    assert new["digest"] == {"since": 0, "version": 0, "lines": []}
    assert new["exploration"]["waiting"] == "waiting for 3 source decisions"
    assert [(s["name"], s["state"]) for s in new["sources"]] == [
        ("interviews", "proposed"),
        ("minutes", "proposed"),
        ("handbook", "proposed"),
        ("old", "rejected"),
    ]
    assert new["sources"][2]["host"] == "example.org"


def test_an_earlier_version_of_the_brief_is_read_by_its_number(backend: Backend) -> None:
    c = client(None, backend)
    second = c.get(f"/api/explorations/{mock_explorations.OPEN}/versions/2").json()
    assert second["version"] == 2
    assert "The new address form loses mobile shoppers" in second["markdown"]
    assert "Declined cards are no longer retried" in second["markdown"]
    # Version 2 had no third candidate yet.
    assert "The checkout bundle got slower to load" not in second["markdown"]


def test_what_canopy_has_no_record_of_is_a_404(backend: Backend) -> None:
    c = client(None, backend)
    missing = c.get("/api/explorations/99")
    assert (missing.status_code, missing.json()["detail"]) == (404, "canopy has no exploration:99")
    version = c.get(f"/api/explorations/{mock_explorations.OPEN}/versions/7")
    assert (version.status_code, version.json()["detail"]) == (404, "exploration:1's brief has no version 7")
    assert c.get(f"/api/explorations/{mock_explorations.NEW}/versions/1").status_code == 404
    assert c.get("/api/explorations/0").status_code == 422


def test_what_a_round_and_the_operator_wrote_is_sent_as_text_without_control_characters(ctx: Context) -> None:
    found = opened(ctx.conn, "Why is the build slow?\nSay what to fix.")
    told = advised(ctx.conn, found.id, "Look at\x1b[31m the cache.")
    entry = a_round(ctx.conn, found.id, outcome=RoundOutcome.REVISED, summary="Read\x00 the notes.\nTwo lines.")
    a_version(ctx.conn, entry)
    answered(ctx.conn, entry, told, "The cache\x07 is cold.")
    explorations.set_status(ctx.conn, found.id, ExplorationStatus.STUCK, "3 rounds\x07 in a row found nothing new")
    c, _headers = signed_in_client(ctx)
    listed = c.get("/api/explorations").json()
    # Off by default: the list says no round starts.
    assert listed["enabled"] is False
    [row] = listed["explorations"]
    assert row["question"] == "Why is the build slow? Say what to fix."
    shown = c.get(f"/api/explorations/{found.id}").json()
    assert shown["question"] == "Why is the build slow?\nSay what to fix."
    assert shown["status_reason"] == "3 rounds in a row found nothing new"
    [only] = shown["rounds"]
    assert (only["summary"], only["version"], only["run_id"] > 0) == ("Read  the notes.\nTwo lines.", 1, True)
    # A round that neither asked nor concluded said nothing.
    assert only["said"] is None
    [advice] = shown["advice"]
    assert (advice["text"], advice["channel"]) == ("Look at [31m the cache.", "cli")
    assert (advice["answer"]["text"], advice["answer"]["round"]) == ("The cache  is cold.", 1)
    # A version whose stored text is no brief reads as an empty one, never an error.
    assert shown["brief"]["markdown"].startswith("## What we think now\n\nNothing yet.")
    # Asked for by its number, it is no version, as `canopy exploration brief --version` says of it.
    assert c.get(f"/api/explorations/{found.id}/versions/1").status_code == 404
    # The source's snapshot is whatever the round kept; one that kept none says nothing of the copy.
    assert shown["sources"] == [
        {
            "name": "notes",
            "path": "/srv/notes",
            "id": 1,
            "kind": "file",
            "state": "accepted",
            "origin": "opening",
            "proposer": "operator",
            "reason": "Named at opening",
            "host": None,
            "fetched_at": None,
            "fetch_note": None,
            "refresh_at": None,
            "sha256": None,
            "age": None,
            "files": None,
            "left_out": None,
            "given": None,
            "too_large": None,
            "problem": None,
        },
    ]


def test_what_a_stuck_round_asks_is_sent_on_its_round_on_one_line_without_control_characters(ctx: Context) -> None:
    """A round's question is the round's field, cleaned as its other text is; why it is stuck stays canopy's."""
    found = opened(ctx.conn, "Why is the build slow?")
    a_round(ctx.conn, found.id, outcome=RoundOutcome.UNCHANGED, summary="Nothing new.")
    a_round(ctx.conn, found.id, outcome=RoundOutcome.STUCK, said="Which cache\x1b[31m do you mean:\n the CI one?\x07")
    explorations.set_status(ctx.conn, found.id, ExplorationStatus.STUCK, "round 2 asks you a question")
    c, _headers = signed_in_client(ctx)
    shown = c.get(f"/api/explorations/{found.id}").json()
    assert shown["status_reason"] == "round 2 asks you a question"
    asked, before = shown["rounds"]
    assert (asked["n"], asked["outcome"], asked["said"]) == (2, "stuck", "Which cache [31m do you mean: the CI one?")
    assert before["said"] is None
