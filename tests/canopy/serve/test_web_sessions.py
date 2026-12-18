"""The runtime's sessions in the web UI (DESIGN §13, ROADMAP M72): the Sessions page's list and the search's panels."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from canopy.core import db, records, runtime_sessions, session_index, session_list
from canopy.infra import resources
from canopy.runtime.implementation import Version
from canopy.runtime.report import SessionPage, SessionSpend
from canopy.serve.mock import T0
from canopy.serve.mock import sessions as mock_sessions
from tests.canopy.helpers import Kept, context, recorded, runtime_record, sent
from tests.canopy.web_helpers import client, signed_in_client

if TYPE_CHECKING:
    from collections.abc import Iterable

    from canopy.core.context import Context
    from canopy.serve.backend import Backend
    from tests.conftest import CanopyEnv


def titles(found: Iterable[dict[str, Any]]) -> list[object]:
    """Each session's title, with its subagents' under it."""
    return [(s["title"], titles(s["subagents"])) if s["subagents"] else s["title"] for s in found]


def test_the_list_opens_on_the_sessions_outside_canopy_each_with_the_command_that_reopens_it(backend: Backend) -> None:
    c = client(None, backend)
    found = c.get("/api/sessions").json()
    assert (found["search"], found["whose"], found["words"], found["more"]) == ("titles", "outside", [], False)
    # Newest first, the deploy question's subagent under it; the archived one and the client's left out.
    assert titles(found["sessions"]) == [
        ("Why does the deploy script hang on staging?", ["Find where deploy.sh waits on the health check"]),
        "Outline the Q4 planning doc",
        "XYZ-12 implement: Rate-limit the export endpoint",
        "Bisect the flaky checkout test",
    ]
    deploy = found["sessions"][0]
    assert (deploy["directory"], deploy["cost_usd"], deploy["made_by"]) == ("/home/op/acme/infra", 0.84, None)
    assert deploy["reopen"] == f"cd /home/op/acme/infra && opencode --session {mock_sessions.DEPLOY}"
    assert deploy["subagents"][0]["parent_id"] == mock_sessions.DEPLOY
    assert found["progress"] == {
        "status": "found",
        "read_at": "2026-10-08T12:08:00Z",
        "error": None,
        "through": "2026-10-08T12:06:00Z",
        "current": True,
    }
    # The archived one when asked for, never the client's.
    archived = c.get("/api/sessions", params={"archived": True}).json()["sessions"]
    assert [(s["title"], s["archived"]) for s in archived if s["archived"]] == [("Try the new router's loaders", True)]
    assert not any(s["directory"] == mock_sessions.EXCLUDED for s in archived)


def test_a_list_narrowed_to_a_directory_holds_its_sessions_alone_and_never_an_excluded_ones(
    backend: Backend,
) -> None:
    c = client(None, backend)
    infra = c.get("/api/sessions", params={"directory": "/home/op/acme/infra"}).json()
    assert (titles(infra["sessions"]), infra["more"]) == (
        [("Why does the deploy script hang on staging?", ["Find where deploy.sh waits on the health check"])],
        False,
    )
    # Exactly that directory, not the one above it; found by words within it too.
    assert c.get("/api/sessions", params={"directory": "/home/op/acme"}).json()["sessions"] == []
    found = c.get("/api/sessions", params={"directory": "/home/op/src/web-experiments", "q": "flaky"}).json()
    assert titles(found["sessions"]) == ["Bisect the flaky checkout test"]
    # The client's directory, which sessions.exclude names, lists nothing, however asked.
    asked: list[dict[str, str | bool]] = [{}, {"archived": True}, {"q": "globex"}, {"whose": "canopy"}]
    for params in asked:
        excluded = c.get("/api/sessions", params={"directory": mock_sessions.EXCLUDED, **params}).json()
        assert excluded["sessions"] == []
    assert c.get("/api/sessions", params={"directory": ""}).status_code == 422


def test_a_list_held_to_a_cost_holds_the_sessions_within_it_and_refuses_a_bound_that_is_no_amount(
    backend: Backend,
) -> None:
    c = client(None, backend)
    dear = c.get("/api/sessions", params={"cost_gte": 1.12}).json()["sessions"]
    assert [(s["title"], s["cost_usd"]) for s in dear] == [
        ("XYZ-12 implement: Rate-limit the export endpoint", 1.12),
        ("Bisect the flaky checkout test", 1.37),
    ]
    over = c.get("/api/sessions", params={"cost_gt": 1.12}).json()["sessions"]
    assert titles(over) == ["Bisect the flaky checkout test"]
    # A subagent's cost is its own, so it has a row of its own, not one under a session the bound leaves out.
    cheap = c.get("/api/sessions", params={"cost_lt": 0.21}).json()["sessions"]
    assert [(s["title"], s["parent_id"]) for s in cheap] == [
        ("Find where deploy.sh waits on the health check", mock_sessions.DEPLOY),
    ]
    under = c.get("/api/sessions", params={"cost_lte": 0.21}).json()["sessions"]
    assert titles(under) == ["Find where deploy.sh waits on the health check", "Outline the Q4 planning doc"]
    # Two bounds are a range, and the list's other filters hold with them.
    between = c.get("/api/sessions", params={"cost_gte": 0.5, "cost_lt": 1.2}).json()["sessions"]
    assert titles(between) == [
        "Why does the deploy script hang on staging?",
        "XYZ-12 implement: Rate-limit the export endpoint",
    ]
    assert c.get("/api/sessions", params={"cost_gte": 1, "q": "flaky"}).json()["sessions"][0]["cost_usd"] == 1.37
    assert c.get("/api/sessions", params={"cost_gte": 1, "q": "deploy"}).json()["sessions"] == []
    for bad in ("-1", "nan", "inf", "lots"):
        assert c.get("/api/sessions", params={"cost_gte": bad}).status_code == 422


def test_a_list_held_to_a_span_holds_the_sessions_that_started_in_it_and_refuses_a_moment_with_no_offset(
    backend: Backend,
) -> None:
    c = client(None, backend)
    # The mock's sessions started on 2026-10-08, the bisect at 00:30 UTC and the planning doc at 08:50.
    morning = c.get("/api/sessions", params={"started_from": "2026-10-08T08:00:00Z"}).json()["sessions"]
    # A subagent stays under the session it ran for.
    assert titles(morning) == [
        ("Why does the deploy script hang on staging?", ["Find where deploy.sh waits on the health check"]),
        "Outline the Q4 planning doc",
    ]
    night = c.get("/api/sessions", params={"started_before": "2026-10-08T01:00:00Z"}).json()["sessions"]
    assert titles(night) == ["Bisect the flaky checkout test"]
    # A moment is read with its offset: 02:00 at +02:00 is midnight UTC, the day's first.
    span = {"started_from": "2026-10-08T02:00:00+02:00", "started_before": "2026-10-08T07:30:00+02:00"}
    assert titles(c.get("/api/sessions", params=span).json()["sessions"]) == [
        "XYZ-12 implement: Rate-limit the export endpoint",
        "Bisect the flaky checkout test",
    ]
    assert c.get("/api/sessions", params={**span, "cost_gte": 1.2}).json()["sessions"][0]["cost_usd"] == 1.37
    # A span that ends before it starts lists none, and is no error.
    inverted = {"started_from": "2026-10-09T00:00:00Z", "started_before": "2026-10-08T00:00:00Z"}
    assert c.get("/api/sessions", params=inverted).json()["sessions"] == []
    for bad in ("2026-10-08T08:00:00", "yesterday", ""):
        assert c.get("/api/sessions", params={"started_from": bad}).status_code == 422


def test_canopys_sessions_each_name_the_run_that_made_them_and_the_page_it_opens(backend: Backend) -> None:
    c = client(None, backend)
    found = c.get("/api/sessions", params={"whose": "canopy", "limit": session_list.MAX_LISTED}).json()
    assert not found["more"]
    made = {s["session_id"]: s["made_by"] for s in found["sessions"]}
    assert all(s["reopen"] is None for s in found["sessions"])
    assert made["ses_tick2"] == {
        "kind": "tick",
        "id": 2,
        "ticket_key": None,
        "chore": None,
        "task_id": None,
        "epic_id": None,
    }
    assert (made["ses_mock41"]["kind"], made["ses_mock41"]["id"], made["ses_mock41"]["ticket_key"]) == (
        "run",
        41,
        "ABC-101",
    )
    with backend.open() as ctx:
        chore = records.select(records.ChoreRun).where("session_id IS NOT NULL").all(ctx.conn)[0]
        task = records.select(records.TaskRun).where("session_id IS NOT NULL").all(ctx.conn)[0]
        epic = records.select(records.EpicRun).where("session_id IS NOT NULL").all(ctx.conn)[0]
        review = records.select(records.ReviewRun).where("session_id IS NOT NULL").all(ctx.conn)[0]
    assert (made[chore.session_id]["kind"], made[chore.session_id]["chore"]) == ("chore_run", chore.chore)
    assert (made[task.session_id]["kind"], made[task.session_id]["task_id"]) == ("task_run", task.task_id)
    assert (made[epic.session_id]["kind"], made[epic.session_id]["epic_id"]) == ("epic_run", epic.epic_id)
    assert (made[review.session_id]["kind"], made[review.session_id]["id"]) == ("review", review.id)
    # Run 41's subagent is under its session, named by the run its parent's is.
    [run41] = [s for s in found["sessions"] if s["session_id"] == "ses_mock41"]
    [explore] = run41["subagents"]
    assert (explore["session_id"], explore["made_by"]["id"]) == (mock_sessions.EXPLORE, 41)
    # None of the operator's is among canopy's.
    assert not any(s["session_id"].startswith("ses_op_") for s in found["sessions"])


def test_a_search_finds_the_newest_whose_title_holds_every_word_subagents_among_them(backend: Backend) -> None:
    c = client(None, backend)
    found = c.get("/api/sessions", params={"q": "DEPLOY  the"}).json()
    assert found["words"] == ["DEPLOY", "the"]
    # Found flat, newest first, the subagent with the session it ran for named.
    assert [(s["title"], s["parent_id"], s["subagents"]) for s in found["sessions"]] == [
        ("Find where deploy.sh waits on the health check", mock_sessions.DEPLOY, []),
        ("Why does the deploy script hang on staging?", None, []),
    ]
    login = c.get("/api/sessions", params={"q": "login", "whose": "canopy"}).json()["sessions"]
    assert login[0]["title"] == "Explore where the login redirect is decided"
    assert c.get("/api/sessions", params={"q": "login"}).json()["sessions"] == []
    # The client's is found by no word of its title.
    assert c.get("/api/sessions", params={"q": "globex"}).json()["sessions"] == []
    # At most `limit`, saying there are more.
    one = c.get("/api/sessions", params={"q": "the", "limit": 1}).json()
    assert (len(one["sessions"]), one["more"]) == (1, True)


def test_a_query_the_search_would_refuse_is_a_422(backend: Backend) -> None:
    c = client(None, backend)
    assert c.get("/api/sessions", params={"q": "x"}).status_code == 422
    assert c.get("/api/sessions", params={"q": " ".join("abcdefghi")}).status_code == 422
    assert c.get("/api/sessions", params={"whose": "theirs"}).status_code == 422
    assert c.get("/api/sessions", params={"limit": session_list.MAX_LISTED + 1}).status_code == 422


def test_at_off_the_api_serves_no_session_whatever_the_journal_keeps(ctx: Context) -> None:
    """Titles kept before the key was turned off, which the loop's next read drops, are never served meanwhile."""
    kept_titles(ctx)
    c, _ = signed_in_client(ctx)
    found = c.get("/api/sessions").json()
    assert (found["search"], found["sessions"], found["progress"]) == ("off", [], None)
    assert c.get("/api/sessions", params={"q": "notes", "whose": "canopy"}).json()["sessions"] == []


def test_at_titles_a_session_in_the_state_directory_is_canopys_with_no_run(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user("\n[sessions]\nsearch = 'titles'\n")
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    kept_titles(ctx)
    c, _ = signed_in_client(ctx)
    outside = c.get("/api/sessions").json()["sessions"]
    assert [(s["title"], s["made_by"]) for s in outside] == [("My notes", None)]
    canopys = c.get("/api/sessions", params={"whose": "canopy"}).json()["sessions"]
    assert [(s["title"], s["made_by"], s["reopen"]) for s in canopys] == [("A chore's trial", None, None)]


def kept_titles(ctx: Context) -> None:
    """Record two sessions the read kept titles of: the operator's notes, and a chore's trial in the state directory."""
    ms = int(T0.timestamp() * 1000)

    def session(session_id: str, title: str, directory: str) -> SessionSpend:
        return SessionSpend(session_id, None, directory, ms, ms, 0.5, 0, 0, 0, 0, 0, title=title)

    mine = session("ses_mine", "My notes", "/home/me/notes")
    trial = session("ses_trial", "A chore's trial", str((ctx.state_dir / "chores" / "deps").resolve()))
    runtime_sessions.record(
        ctx.conn,
        SessionPage("found", (mine, trial), cursor=(ms, "ses_trial")),
        titles=runtime_sessions.titles_setting([]),
        restarted=True,
    )


def test_at_text_a_search_finds_a_session_by_what_it_said_with_its_snippet_marked(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user("\n[sessions]\nsearch = 'text'\n")
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    mine = Kept("ses_mine", "/home/me/notes", title="Notes", messages=[sent("where the <b>bittern</b> nests")])
    runtime_record(mine)
    recorded(ctx.conn, mine)
    session_index.step(ctx.conn, ctx.state_dir, version=Version.TWO, exclude=())
    c, _ = signed_in_client(ctx)

    found = c.get("/api/sessions", params={"q": "bittern"}).json()

    if canopy_env.runtime is Version.ONE:
        assert (found["search"], found["sessions"], found["index"]) == ("titles", [], None)
        assert "runtime.version 1 is deprecated" in found["why_titles"]
        return
    assert (found["search"], found["why_titles"], found["index"]["sessions"]) == ("text", None, 1)
    [hit] = found["sessions"]
    # The snippet is text, its markup as it was written, the word found marked.
    assert hit["snippet"] == [
        {"text": "where the <b>", "marked": False},
        {"text": "bittern", "marked": True},
        {"text": "</b> nests", "marked": False},
    ]
    assert (hit["title"], hit["more_messages"], hit["cut"]) == ("Notes", 0, False)
    assert c.get("/api/sessions", params={"q": "bittern", "whose": "canopy"}).json()["sessions"] == []
