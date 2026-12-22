"""The web UI over the operator's own journal (DESIGN §22, ROADMAP M20).

Its channel writes through the CLI's guards, its pages read what `canopy show` and `canopy status` print, and
`canopy loop` serves it from a thread.
"""

import dataclasses
import json
import os
import time
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final
from unittest import mock

import httpx2
import pytest

from canopy.cli.main import main
from canopy.core import (
    checklist_answers,
    config,
    conversation,
    db,
    gc_passes,
    pause,
    records,
    review_diff,
    review_runs,
    run_models,
)
from canopy.core.checklist_answers import Answer, Checked, Pushed
from canopy.core.context import Context
from canopy.core.vocab import ItemAnswer, ModelsRead, Phase, PlanSetting, RunStatus, StartStatus, TickStatus
from canopy.infra import resources
from canopy.loop import repeat, reread, tick_now, web
from canopy.reviews import grants
from canopy.runs import policy, worker
from canopy.runtime.report import ModelUse, Usage
from canopy.serve import live, secret, spend_views
from canopy.serve.backend import Backend
from canopy.serve.schema.event import LoopUpdated
from tests.canopy.helpers import (
    KEY,
    FakeTime,
    answered,
    console,
    context,
    decides,
    in_run,
    messages,
    model_list,
    overseer_does,
    present,
    raises,
    running_run,
    tracker_holds,
    waits,
    with_events,
)
from tests.canopy.scenario_helpers import (
    Scenario,
    dispatches,
    pushes,
)
from tests.canopy.web_helpers import DEFAULT_CAPACITY, ORIGIN, client, free_port, refused, signed_in_client
from tests.conftest import SHARED_TOML, CanopyEnv, GitPool, user_toml

#: A stretch's diff, as `checklist_pushes.keep` writes it: the branch's text, a control character in its last line.
STRETCH: Final = """\
diff --git a/src/canopy/order.py b/src/canopy/order.py
index 1111111..2222222 100644
--- a/src/canopy/order.py
+++ b/src/canopy/order.py
@@ -1,2 +1,2 @@ def main() -> None:
 import os
-def _helper(): ...
+def main() -> None:\x07 # moved up
"""


def test_a_path_shown_from_the_workspace_root_joins_metas_root_back_to_the_journals(ctx: Context) -> None:
    # The UI copies a path whole by joining what a page shows to /meta's root: the two must agree.
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    db.touch_ticket(ctx.conn, KEY, ctx.repo)
    slot = ctx.workspace.root / ".treehouse" / "repo-3f9c2a1b" / "1" / "repo"
    run_id = db.insert_run(
        ctx.conn,
        tick_id=tick_id,
        key=KEY,
        kind="implement",
        branch=f"agent/{KEY}-work",
        slots=[
            db.RunSlot(repo="repo", slot_path=slot, lease_id="lease-1", lease_holder="canopy:x", base_branch="main"),
        ],
        runs_dir=ctx.state_dir / "runs",
        private=False,
    )
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")
    stored = present(db.get_run(ctx.conn, run_id))

    c, _ = signed_in_client(ctx)
    root = Path(c.get("/api/meta").json()["workspace_root"])
    run = c.get(f"/api/runs/{run_id}").json()
    assert root.is_absolute()
    assert not Path(run["log_path"]).is_absolute()
    assert root / run["log_path"] == Path(stored.log_path)
    assert [(w["repo"], root / w["path"], w["absolute"]) for w in run["worktrees"]] == [("repo", slot, str(slot))]


def test_a_runs_spend_is_its_new_tokens_and_its_peak_context(ctx: Context) -> None:
    run_id = running_run(ctx, KEY, private=False)
    usage = Usage(0.5, input=9000, output=1000, reasoning=0, cache_read=40_000, cache_write=0)
    db.set_run_report(ctx.conn, "runs", run_id, "ses_w1", dataclasses.replace(usage, peak_context=26_000))

    c, _ = signed_in_client(ctx)
    run = c.get(f"/api/runs/{run_id}").json()
    assert (run["cost_usd"], run["new_tokens"], run["peak_context"]) == (0.5, 10_000, 26_000)  # no cache reads

    db.set_run_report(ctx.conn, "runs", run_id, "ses_w1", usage)  # as a run recorded before the peak was kept
    run = c.get(f"/api/runs/{run_id}").json()
    assert (run["new_tokens"], run["peak_context"]) == (10_000, None)


def test_a_runs_page_carries_its_checklist_answers_by_repository_with_a_held_items_reason(ctx: Context) -> None:
    """As `canopy show run:ID` prints them: each list in its order, a held item's reason as printable text."""
    run_id = answered(ctx.conn, db.format_time(datetime.now(UTC)), "web", no_any=ItemAnswer.PASSED)
    checked = Checked(
        answers=(
            Answer("api", "newspaper", ItemAnswer.HELD, "The module\x07keeps its order.  \n<b>So</b> it stays."),
            Answer("api", "general-types", ItemAnswer.UNANSWERED),
        ),
    )
    checklist_answers.record(ctx.conn, run_id, checked)
    given = running_run(ctx, KEY, private=False)

    c, _ = signed_in_client(ctx)
    found = c.get(f"/api/runs/{run_id}").json()["checklist"]
    assert found == [
        {
            "repo": "api",
            "item": "newspaper",
            "answer": "held",
            "reason": "The module keeps its order.\n<b>So</b> it stays.",
        },
        {"repo": "api", "item": "general-types", "answer": "unanswered", "reason": None},
        {"repo": "web", "item": "no-any", "answer": "pass", "reason": None},
    ]
    assert c.get(f"/api/runs/{given}").json()["checklist"] == []
    # On its page alone: the list carries none.
    assert all(r["checklist"] == [] for r in c.get("/api/runs").json())


def test_a_runs_page_carries_each_stretch_it_pushed_after_its_list_with_the_diff_kept_beside_its_log(
    ctx: Context,
    tmp_path: Path,
) -> None:
    """In the order it was shown its lists; a diff that is missing or a link is none, said so, never an empty one."""
    run_id = running_run(ctx, KEY, private=False)
    db.finish_run(ctx.conn, "runs", run_id, RunStatus.DONE, None)
    shown, pushed = ("a1" * 20, "b2" * 20), ("c3" * 20, "d4" * 20)
    stretches = (
        Pushed("api", shown[0], pushed[0]),
        Pushed("web", shown[1], pushed[1]),
        Pushed("web", "e5" * 20, "f6" * 20),
    )
    answers = (Answer("api", "newspaper", ItemAnswer.FIXED), Answer("web", "no-any", ItemAnswer.PASSED))
    checklist_answers.record(ctx.conn, run_id, Checked(answers=answers, pushes=stretches))
    log_path = present(db.get_run(ctx.conn, run_id)).log_path
    kept = checklist_answers.diff_path(log_path, "api", shown[0])
    kept.parent.mkdir(parents=True, exist_ok=True)
    review_diff.keep(kept, STRETCH)
    elsewhere = tmp_path / "elsewhere.diff"
    elsewhere.write_text(STRETCH)
    checklist_answers.diff_path(log_path, "web", shown[1]).symlink_to(elsewhere)
    given = running_run(ctx, KEY, private=False)

    c, _ = signed_in_client(ctx)
    found = c.get(f"/api/runs/{run_id}").json()
    assert found["checklist_stretches_left_out"] == 0
    first, linked, missing = found["checklist_stretches"]
    assert (first["repo"], first["shown_sha"], first["pushed_sha"]) == ("api", shown[0], pushed[0])
    assert first["diff_removed_after_days"] is None
    assert first["diff"] == {
        "files": [
            {
                "path": "src/canopy/order.py",
                "old_path": None,
                "binary": False,
                "hunks": [
                    {
                        "header": "def main() -> None:",
                        "lines": [
                            {"kind": "ctx", "old": 1, "new": 1, "text": "import os"},
                            {"kind": "del", "old": 2, "new": None, "text": "def _helper(): ..."},
                            # The branch's text, its control characters made spaces, as a review's diff is.
                            {"kind": "add", "old": None, "new": 2, "text": "def main() -> None:  # moved up"},
                        ],
                    },
                ],
            },
        ],
        "truncated": False,
    }
    assert [(s["repo"], s["shown_sha"], s["diff"]) for s in (linked, missing)] == [
        ("web", shown[1], None),
        ("web", "e5" * 20, None),
    ]
    # A run never shown a list, and the list of runs, carry none.
    assert c.get(f"/api/runs/{given}").json()["checklist_stretches"] == []
    assert all(r["checklist_stretches"] == [] for r in c.get("/api/runs").json())


def test_a_runs_stretches_are_read_within_a_reviews_bounds_and_the_page_is_sent_the_first_five(ctx: Context) -> None:
    """A diff past a bound is cut and says so; a stretch past the first five is counted, not sent."""
    run_id = running_run(ctx, KEY, private=False)
    db.finish_run(ctx.conn, "runs", run_id, RunStatus.DONE, None)
    shas = [f"{n:02x}" * 20 for n in range(7)]
    pushes = tuple(Pushed("api", sha, "ff" * 20) for sha in shas)
    checklist_answers.record(ctx.conn, run_id, Checked(answers=(Answer("api", "x", ItemAnswer.FIXED),), pushes=pushes))
    log_path = present(db.get_run(ctx.conn, run_id)).log_path
    for sha in shas:
        kept = checklist_answers.diff_path(log_path, "api", sha)
        kept.parent.mkdir(parents=True, exist_ok=True)
        review_diff.keep(kept, STRETCH + STRETCH.replace("order.py", "other.py"))

    c, _ = signed_in_client(ctx)
    with mock.patch.object(review_diff, "MAX_FILES", 1):
        found = c.get(f"/api/runs/{run_id}").json()
    assert [s["shown_sha"] for s in found["checklist_stretches"]] == shas[:5]
    assert found["checklist_stretches_left_out"] == 2
    assert all(len(s["diff"]["files"]) == 1 and s["diff"]["truncated"] for s in found["checklist_stretches"])


def test_a_stretchs_diff_retention_removed_says_after_how_many_days(ctx: Context) -> None:
    run_id = running_run(ctx, KEY, private=False)
    db.finish_run(ctx.conn, "runs", run_id, RunStatus.DONE, None)
    pushes = (Pushed("api", "a1" * 20, "b2" * 20),)
    checklist_answers.record(ctx.conn, run_id, Checked(answers=(Answer("api", "x", ItemAnswer.FIXED),), pushes=pushes))
    gc_passes.record(
        ctx.conn,
        tick_id=None,
        started_at=datetime.now(UTC),
        run_files_days=30,
        tick_files_days=7,
        run_cutoff=db.format_time(datetime.now(UTC) + timedelta(days=1)),
        tick_cutoff=None,
        removed={},
        failures=0,
        error=None,
    )
    c, _ = signed_in_client(ctx)
    [stretch] = c.get(f"/api/runs/{run_id}").json()["checklist_stretches"]
    assert (stretch["diff"], stretch["diff_removed_after_days"]) == (None, 30)


def test_a_runs_page_names_the_models_its_session_says_served_it_once_a_tick_has_read_them(ctx: Context) -> None:
    run_id = running_run(ctx, KEY, private=False)
    c, _ = signed_in_client(ctx)

    def models() -> dict[str, object]:
        return c.get(f"/api/runs/{run_id}").json()["models"]

    assert models() == {"status": "running", "models": [], "error": None}
    assert [r["models"] for r in c.get(f"/api/tickets/{KEY}").json()["runs"]] == [models()]  # its ticket's runs too
    db.finish_run(ctx.conn, "runs", run_id, RunStatus.DONE, None)
    assert models()["status"] == "no_session"  # the runtime reported none, so there is nothing to read
    db.set_run_report(ctx.conn, "runs", run_id, "ses_w1", None)
    assert models()["status"] == "unread"
    [due] = run_models.due(ctx.conn, limit=1)
    run_models.record(ctx.conn, due, ModelsRead.FAILED, error="the runtime timed out")
    assert models() == {"status": "failed", "models": [], "error": "the runtime timed out"}
    run_models.record(ctx.conn, due, ModelsRead.MISSING)
    assert models()["status"] == "missing"
    used = [ModelUse("anthropic/claude-x", replies=3, cost_usd=0.1), ModelUse("openai/gpt-y", replies=2, cost_usd=0.4)]
    run_models.record(ctx.conn, due, ModelsRead.FOUND, used)
    # The most costly first, as `canopy spend` splits a kind's cost.
    assert models() == {
        "status": "found",
        "models": [
            {"model": "openai/gpt-y", "replies": 2, "cost_usd": 0.4},
            {"model": "anthropic/claude-x", "replies": 3, "cost_usd": 0.1},
        ],
        "error": None,
    }
    assert [r["models"] for r in c.get("/api/runs").json()] == [models()]  # the runs list carries them too
    assert [r["models"] for r in c.get(f"/api/tickets/{KEY}").json()["runs"]] == [models()]
    found = models()
    # Read again, as a found run may be: what was found stays shown while the read is due, fails, or finds
    # the session gone.
    ctx.conn.execute("DELETE FROM run_model_reads")
    assert models() == found
    run_models.record(ctx.conn, due, ModelsRead.FAILED, error="the runtime timed out")
    assert models() == found
    run_models.record(ctx.conn, due, ModelsRead.MISSING)
    assert models() == found


def test_a_runs_page_names_the_model_canopy_asked_for_while_it_runs_before_its_session_is_read(
    scenario: Scenario,
    opencode_state: Path,
    git_pool: GitPool,
) -> None:
    opencode_state.write_text(json.dumps({"models": ["acme/fake-model-1"]}))
    scenario.configures(runtime={"models": {"worker": "acme/fake-model-1"}})
    working = scenario.starts(worker=pushes())
    c, _ = signed_in_client(context(scenario.env))

    def asked() -> list[tuple[str | None, str]]:
        found = [c.get(f"/api/runs/{working.id}").json(), *c.get("/api/runs").json()]
        return [(r["model"], r["models"]["status"]) for r in found]

    # Known from its start, while what served it is read only once it ends.
    assert asked() == [("acme/fake-model-1", "running")] * 2
    working.finishes()
    assert [m for m, _ in asked()] == ["acme/fake-model-1"] * 2
    # A run canopy chose no model for went to the runtime's default: it asked for none.
    scenario.configures(runtime={"models": {"worker": None}})
    ran = scenario.run(dispatches("PROJ-2"), worker=pushes())
    assert c.get(f"/api/runs/{ran.id}").json()["model"] is None


@pytest.mark.parametrize("version", [1, 2])
def test_a_transcript_names_each_calls_model_once_canopy_reads_a_session_two_models_served(
    scenario: Scenario,
    opencode_state: Path,
    ctx: Context,
    version: int,
) -> None:
    scenario.configures(runtime={"version": version})
    with_events(scenario.env, "canopy-overseer")
    # The fake overseer's two calls write replies `msg_1` and `msg_2`, which the session's record names the models of.
    served = [["anthropic", "claude-x", 0.25], ["openai", "gpt-y", 0.5]]
    opencode_state.write_text(json.dumps({"sessions": {"ses_fake": served}}))
    tick_id = scenario.tick(*waits(KEY)).tick.id
    c, _ = signed_in_client(ctx)
    steps = [e for e in c.get(f"/api/ticks/{tick_id}/transcript").json()["entries"] if e["kind"] == "step"]
    assert [s["model"] for s in steps] == ["anthropic/claude-x", "openai/gpt-y"]
    # One model's session names none: the tick's models name it.
    opencode_state.write_text(json.dumps({"sessions": {"ses_fake": [served[0], served[0]]}}))
    tick_id = scenario.tick(*waits(KEY)).tick.id
    steps = [e for e in c.get(f"/api/ticks/{tick_id}/transcript").json()["entries"] if e["kind"] == "step"]
    assert [s["model"] for s in steps] == [None, None]


def test_a_ticks_spend_is_its_overseers_new_tokens_and_peak_context(ctx: Context) -> None:
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    c, _ = signed_in_client(ctx)
    tick = c.get("/api/ticks").json()[0]
    assert (tick["new_tokens"], tick["peak_context"]) == (None, None)  # nothing reported while it runs

    usage = Usage(0.25, input=3000, output=400, reasoning=100, cache_read=20_000, cache_write=500)
    db.set_tick_report(ctx.conn, tick_id, "ses_o1", dataclasses.replace(usage, peak_context=12_000))
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")
    tick = c.get("/api/ticks").json()[0]
    assert (tick["cost_usd"], tick["new_tokens"], tick["peak_context"]) == (0.25, 4000, 12_000)  # no cache reads
    detail = c.get(f"/api/ticks/{tick_id}").json()["tick"]
    assert (detail["new_tokens"], detail["peak_context"]) == (4000, 12_000)


def test_meta_carries_each_repositorys_branch_url_when_set(canopy_env: CanopyEnv, ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    assert c.get("/api/meta").json()["branch_urls"] == {}

    template = "https://github.com/acme/repo/tree/{branch}"
    shared = canopy_env.shared_file.read_text()
    canopy_env.write_shared(shared.replace("[tracker]", f'branch_url = "{template}"\n\n[tracker]', 1))
    other = context(canopy_env)
    try:
        c, _ = signed_in_client(other)
        assert c.get("/api/meta").json()["branch_urls"] == {"repo": template}
    finally:
        other.conn.close()


def test_meta_names_the_workspaces_repositories(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    assert c.get("/api/meta").json()["repos"] == ["repo"]


def test_meta_carries_the_trackers_ticket_url_when_set(canopy_env: CanopyEnv, ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    assert c.get("/api/meta").json()["ticket_url"] is None

    template = "https://jira.example/browse/{key}"
    canopy_env.append_shared(f'ticket_url = "{template}"\n')
    other = context(canopy_env)
    try:
        c, _ = signed_in_client(other)
        assert c.get("/api/meta").json()["ticket_url"] == template
    finally:
        other.conn.close()


def test_the_web_channel_starts_stops_and_replies_through_the_cli_guards(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)

    assert refused(
        c.post(f"/api/tickets/{KEY}/replies", json={"body": "hi", "submission": "form-0001"}, headers=headers),
    ) == (
        f"unknown: canopy has no record of {KEY}: label it and let a tick see it, or start it (a started ticket stays "
        "private whatever labels it carries), before replying, and put what its first run should know in the ticket's "
        "text"
    )
    assert refused(c.post(f"/api/tickets/{KEY}/stop", json={"now": False}, headers=headers)).startswith("not_started")
    assert refused(c.post("/api/tickets/run:4/start", headers=headers)).startswith("unsupported")
    assert refused(c.post("/api/tickets/a%20b/start", headers=headers)).startswith("bad_ref")

    started = c.post(f"/api/tickets/{KEY}/start", headers=headers)
    assert started.json() == {"already": False, "running_run": None, "running_private": None}
    record = present(conversation.start_of(ctx.conn, KEY))
    assert (record.status, record.channel) == (StartStatus.STARTED, "web")
    assert c.post(f"/api/tickets/{KEY}/start", headers=headers).json()["already"] is True

    too_long = {"body": "x" * (conversation.MAX_OPERATOR + 1), "submission": "form-0002"}
    assert refused(c.post(f"/api/tickets/{KEY}/replies", json=too_long, headers=headers)).startswith("bad_body")
    assert refused(
        c.post(f"/api/tickets/{KEY}/replies", json={"body": "  ", "submission": "form-0002"}, headers=headers),
    ).startswith("bad_body")
    assert (
        c.post(f"/api/tickets/{KEY}/replies", json={"body": "x", "submission": "a b"}, headers=headers).status_code
        == 422
    )

    body = {"body": "  Blue, to match the header.  ", "submission": "form-0003"}
    first = c.post(f"/api/tickets/{KEY}/replies", json=body, headers=headers).json()
    again = c.post(f"/api/tickets/{KEY}/replies", json=body, headers=headers).json()
    assert first["new"] is True
    assert again == {**first, "new": False}
    [message] = db.messages_of(ctx.conn, conversation.TICKET, KEY, 10)
    assert (message.source, message.kind, message.channel) == ("operator", "reply", "web")
    assert (message.body, message.submission) == ("Blue, to match the header.", "web:form-0003")

    stopped = c.post(f"/api/tickets/{KEY}/stop", json={"now": False}, headers=headers).json()
    assert stopped == {"already": False, "running_run": None, "ended": False}
    record = present(conversation.start_of(ctx.conn, KEY))
    assert (record.status, record.channel) == (StartStatus.STOPPED, "web")


def test_stop_now_from_the_web_ends_the_run_as_canopy_stop_now_does(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post(f"/api/tickets/{KEY}/start", headers=headers).status_code == 200
    run_id = running_run(ctx, KEY)

    graceful = c.post(f"/api/tickets/{KEY}/stop", json={"now": False}, headers=headers).json()
    assert graceful == {"already": False, "running_run": run_id, "ended": False}
    run = present(db.get_run(ctx.conn, run_id))
    assert run.status is RunStatus.RUNNING

    now = c.post(f"/api/tickets/{KEY}/stop", json={"now": True}, headers=headers).json()
    assert now == {"already": True, "running_run": run_id, "ended": True}
    run = present(db.get_run(ctx.conn, run_id))
    assert run.status is RunStatus.STOPPED
    assert "canopy stop --now" in str(run.result_json)


def test_a_run_says_its_ticket_was_stopped_so_its_question_waits_on_nothing(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post(f"/api/tickets/{KEY}/start", headers=headers).status_code == 200
    run_id = running_run(ctx, KEY)
    run = present(db.get_run(ctx.conn, run_id))
    result = {"status": "blocked", "summary": "half done", "question": "Red or blue?"}
    assert conversation.close_run(ctx.conn, ctx.config, run, RunStatus.BLOCKED, json.dumps(result))
    [listed] = c.get("/api/runs").json()
    assert (listed["state"], listed["ticket_stopped"]) == ("blocked", False)

    assert c.post(f"/api/tickets/{KEY}/stop", json={"now": False}, headers=headers).status_code == 200

    [listed] = c.get("/api/runs").json()
    assert (listed["state"], listed["ticket_stopped"]) == ("blocked", True)
    assert c.get(f"/api/runs/{run_id}").json()["ticket_stopped"] is True
    assert c.get(f"/api/tickets/{KEY}").json()["ticket"]["awaiting"] is None


def test_forget_from_the_web_needs_the_key_typed_and_then_forgets_as_canopy_forget_does(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    pr = "https://example.test/pr/1"
    assert refused(c.post(f"/api/tickets/{KEY}/forget", json={"confirm": KEY}, headers=headers)).startswith("unknown")
    run_id = running_run(ctx, KEY)
    db.set_unit(ctx.conn, KEY, ctx.repo, "repo", pr_url=pr, phase=Phase.REVIEW_PENDING)
    ctx.conn.execute("UPDATE tickets SET branch = ? WHERE key = ?", (f"agent/{KEY}-work", KEY))
    ctx.conn.commit()

    # The challenge is checked before anything is read: a wrong or missing key forgets nothing.
    assert refused(c.post(f"/api/tickets/{KEY}/forget", json={"confirm": "PROJ-2"}, headers=headers)) == (
        f"not_confirmed: type {KEY} to confirm forgetting its work"
    )
    assert c.post(f"/api/tickets/{KEY}/forget", json={}, headers=headers).status_code == 422
    # The CLI's guards hold: a run still works it.
    assert refused(c.post(f"/api/tickets/{KEY}/forget", json={"confirm": KEY}, headers=headers)).startswith("running")
    assert db.units(ctx.conn, KEY)

    ctx.conn.execute("UPDATE runs SET status = 'done', ended_at = started_at WHERE id = ?", (run_id,))
    ctx.conn.commit()
    assert c.get(f"/api/tickets/{KEY}").json()["forgets"] == []
    before = conversation.reply(ctx.conn, conversation.Ref(conversation.TICKET, KEY), "try again", channel="web")
    forgot = c.post(f"/api/tickets/{KEY}/forget", json={"confirm": KEY}, headers=headers)
    assert forgot.json() == {"branch": f"agent/{KEY}-work", "prs": [pr]}
    ticket = present(db.get_ticket(ctx.conn, KEY))
    assert (ticket.branch, ticket.phase, ticket.forgotten_run_id) == (None, None, run_id)
    assert db.units(ctx.conn, KEY) == []
    assert db.get_run(ctx.conn, run_id) is not None
    # The page keeps the conversation, and says where the forget falls in it and what it dropped.
    detail = c.get(f"/api/tickets/{KEY}").json()
    [forget] = detail["forgets"]
    assert {k: v for k, v in forget.items() if k != "at"} == {
        "channel": "web",
        "run_id": run_id,
        "message_id": before.message_id,
        "branch": f"agent/{KEY}-work",
        "prs": [pr],
    }
    assert [m["id"] for m in detail["messages"]] == [before.message_id]
    # Nothing has happened since, so there is nothing new to forget.
    assert refused(c.post(f"/api/tickets/{KEY}/forget", json={"confirm": KEY}, headers=headers)).startswith(
        "already_forgotten",
    )


def ended_run(ctx: Context, key: str, kind: str) -> int:
    """A `kind` run of `key` in the workspace's repository, ended `failed`: it counts toward the unit's limit."""
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    db.touch_ticket(ctx.conn, key, ctx.repo)
    slot = db.RunSlot("repo", Path("/pool/1"), f"lease-{key}", f"canopy:{key}", "main")
    run_id = db.insert_run(
        ctx.conn,
        tick_id=tick_id,
        key=key,
        kind=kind,
        branch=f"agent/{key}-work",
        slots=[slot],
        runs_dir=ctx.state_dir / "runs",
    )
    ctx.conn.execute("UPDATE runs SET status = 'failed', ended_at = started_at WHERE id = ?", (run_id,))
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")
    return run_id


def test_grant_from_the_web_raises_a_units_limit_as_canopy_grant_does(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)

    def grant(body: dict[str, str]) -> httpx2.Response:
        return c.post(f"/api/tickets/{KEY}/grants", json=body, headers=headers)

    assert refused(grant({"kind": "implement"})).startswith("unknown: canopy has no record of PROJ-1")
    for _ in range(2):
        ended_run(ctx, KEY, "implement")
    implement = {"kind": "implement", "repo": "repo", "pr_url": None, "runs": 2, "granted": 0, "limit": 2}
    assert c.get(f"/api/tickets/{KEY}").json()["limits"] == [
        implement,
        {"kind": "resume", "repo": "repo", "pr_url": None, "runs": 0, "granted": 0, "limit": 6},
    ]

    # The CLI's guards hold, and a split's limit is only config's to raise.
    assert refused(grant({"kind": "implement", "repo": "other"})) == "unknown_repo: PROJ-1 has had no runs in other"
    assert grant({"kind": "split"}).status_code == 422
    # A resume fixes CI now: its limit counts the old fix-ci runs, and fix-ci is not a kind to grant (DESIGN §8).
    assert grant({"kind": "fix-ci"}).status_code == 422
    assert c.post(f"/api/tickets/{KEY}/grants", json={"kind": "implement"}, headers={"origin": ORIGIN}).status_code == (
        403
    )
    assert policy.grants(ctx.conn) == {}

    # One more run, every earlier one still counted; the ticket's page shows the new limit.
    assert grant({"kind": "implement"}).json() == {"kind": "implement", "repo": "repo", "runs": 2, "limit": 3}
    assert policy.grants(ctx.conn) == {(KEY, "repo"): {"implement": 1}}
    assert c.get(f"/api/tickets/{KEY}").json()["limits"][0] == {**implement, "granted": 1, "limit": 3}


def test_a_persona_chosen_from_the_web_is_the_tickets_override_as_canopy_persona_makes_it(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)

    def choose(body: dict[str, str | None]) -> httpx2.Response:
        return c.post(f"/api/tickets/{KEY}/personas", json=body, headers=headers)

    # The CLI's guards hold, and a ticket canopy has not seen may have one.
    assert refused(choose({"persona": "lenient"})).startswith("unknown_persona: persona lenient has no file")
    assert choose({"agent": "overseer", "persona": "skeptic"}).status_code == 422
    assert c.post(f"/api/tickets/{KEY}/personas", json={}, headers={"origin": ORIGIN}).status_code == 403
    assert choose({"agent": "reviewer", "persona": "skeptic"}).json() == {
        "agent": "reviewer",
        "persona": "skeptic",
        "source": "ticket",
        "error": None,
        "once": None,
        "several": [],
    }
    ended_run(ctx, KEY, "implement")
    got = c.get(f"/api/tickets/{KEY}").json()
    assert [(p["agent"], p["persona"], p["source"]) for p in got["personas"]] == [
        ("worker", "canopy", "default"),
        ("planner", "canopy", "default"),
        ("reviewer", "skeptic", "ticket"),
    ]
    assert {"canopy", "skeptic", "minimalist", "explainer"} <= set(got["persona_names"])
    channel = ctx.conn.execute("SELECT channel FROM ticket_overrides").fetchone()[0]
    assert channel == "web"
    # No persona clears it, as `--clear` does.
    assert choose({"agent": "reviewer"}).json()["source"] == "default"
    assert ctx.conn.execute("SELECT count(*) FROM ticket_overrides").fetchone()[0] == 0


def test_a_start_from_the_web_sets_each_agents_persona_and_model_with_it_or_starts_nothing(
    ctx: Context,
    opencode_state: Path,
) -> None:
    opencode_state.write_text(
        json.dumps({"models": ["acme/fake-model-1"], "variants": {"acme/fake-model-1": ["high"]}}),
    )
    c, headers = signed_in_client(ctx)

    def start(body: Mapping[str, object]) -> httpx2.Response:
        return c.post(f"/api/tickets/{KEY}/start", json=body, headers=headers)

    def overrides() -> list[tuple[str, str, str]]:
        rows = ctx.conn.execute("SELECT agent, kind, value FROM ticket_overrides ORDER BY agent, kind").fetchall()
        return [tuple(row) for row in rows]

    # A choice refused starts nothing, and sets none of the others.
    both = {"personas": [{"agent": "planner", "persona": "skeptic"}], "models": [{"model": "acme/nope"}]}
    assert refused(start(both)).startswith("unknown_model: ")
    assert refused(start({"personas": [{"agent": "planner", "persona": "lenient"}]})).startswith("unknown_persona: ")
    assert conversation.start_of(ctx.conn, KEY) is None
    assert overrides() == []
    # One choice per agent, and only a ticket's agents.
    assert start({"personas": [{"persona": "skeptic"}, {"persona": "minimalist"}]}).status_code == 422
    assert start({"models": [{"agent": "overseer", "model": "acme/fake-model-1"}]}).status_code == 422
    with mock.patch.dict(os.environ, {conversation.TICK_ID_ENV: "7"}):
        assert refused(start({"models": [{"model": "acme/fake-model-1"}]})).startswith("inside_run: ")

    body = {
        "personas": [{"agent": "planner", "persona": "skeptic"}, {"agent": "worker", "persona": "minimalist"}],
        "models": [{"agent": "reviewer", "model": "acme/fake-model-1@high"}],
    }
    assert start(body).json() == {"already": False, "running_run": None, "running_private": None}
    assert present(conversation.start_of(ctx.conn, KEY)).channel == "web"
    assert overrides() == [
        ("planner", "persona", "skeptic"),
        ("reviewer", "model", "acme/fake-model-1@high"),
        ("worker", "persona", "minimalist"),
    ]
    channels = {row[0] for row in ctx.conn.execute("SELECT channel FROM ticket_overrides")}
    assert channels == {"web"}
    # The ticket's page shows them, as it shows a choice made there.
    got = c.get(f"/api/tickets/{KEY}").json()
    assert [(p["agent"], p["persona"], p["source"]) for p in got["personas"]] == [
        ("worker", "minimalist", "ticket"),
        ("planner", "skeptic", "ticket"),
        ("reviewer", "canopy", "default"),
    ]
    assert [(m["agent"], m["model"], m["source"]) for m in got["models"]] == [
        ("worker", None, "default"),
        ("planner", None, "default"),
        ("reviewer", "acme/fake-model-1@high", "ticket"),
    ]
    # A start that chooses none leaves them be, and an empty body is a start that chooses none.
    assert start({}).json()["already"] is True
    assert len(overrides()) == 3


def test_a_start_from_the_web_asks_for_a_plan_or_waives_one_whatever_the_policy(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)

    def start(key: str, body: Mapping[str, object]) -> httpx2.Response:
        return c.post(f"/api/tickets/{key}/start", json=body, headers=headers)

    def setting(key: str) -> PlanSetting | None:
        return present(db.get_ticket(ctx.conn, key)).plan_setting

    # True is `canopy start --plan`'s, False `canopy plan --skip`'s, and none leaves the ticket's own setting be.
    assert start(KEY, {"plan": True}).json()["already"] is False
    assert setting(KEY) is PlanSetting.PLAN
    assert start(KEY, {}).json()["already"] is True
    assert setting(KEY) is PlanSetting.PLAN
    assert start("PROJ-2", {"plan": False}).status_code == 200
    assert setting("PROJ-2") is PlanSetting.SKIP

    # A plan asked of work already started is refused, and so is the rest of the start with it.
    records.update(records.Ticket).set(branch="agent/PROJ-2-work").where("key = ?", "PROJ-2").run(ctx.conn)
    with_persona = {"plan": True, "personas": [{"agent": "planner", "persona": "skeptic"}]}
    assert refused(start("PROJ-2", with_persona)) == (
        "bad_plan: PROJ-2 already has work on agent/PROJ-2-work; a started ticket is not planned"
    )
    assert setting("PROJ-2") is PlanSetting.SKIP
    assert ctx.conn.execute("SELECT count(*) FROM ticket_overrides").fetchone()[0] == 0
    # Only the operator sets it: never from inside one of canopy's own runs.
    with mock.patch.dict(os.environ, {conversation.RUN_ID_ENV: "7"}):
        assert refused(start("PROJ-3", {"plan": True})).startswith("inside_run: ")
    assert db.get_ticket(ctx.conn, "PROJ-3") is None


def test_a_model_chosen_from_the_web_is_the_tickets_override_as_canopy_model_makes_it(
    ctx: Context,
    opencode_state: Path,
) -> None:
    listed = ["acme/fake-model-2", "a plugin says hello", "acme/fake-model-1"]
    opencode_state.write_text(json.dumps({"models": listed, "variants": {"acme/fake-model-1": ["low", "high"]}}))
    c, headers = signed_in_client(ctx)

    def choose(body: dict[str, str | None]) -> httpx2.Response:
        return c.post(f"/api/tickets/{KEY}/models", json=body, headers=headers)

    # The Model panel's choices, read from the runtime when it opens, in the workspace root, each model's variants
    # with them, in the runtime's order.
    assert c.get("/api/models").json() == {
        "models": ["acme/fake-model-1", "acme/fake-model-2"],
        "variants": {"acme/fake-model-1": ["low", "high"]},
        "hidden": [],
        "error": None,
    }
    # The CLI's guards hold, and a ticket canopy has not seen may have one.
    assert refused(choose({"model": "acme/nope"})) == (
        "unknown_model: OpenCode does not list the model acme/nope: name one `canopy models` lists, or set up its "
        "provider"
    )
    assert refused(choose({"model": "acme/fake-model-2@high"})) == (
        "unknown_model: OpenCode lists the model acme/fake-model-2 but not its variant high (it lists none for it): "
        "name one it lists, or the model alone"
    )
    assert choose({"agent": "reviewer", "model": "acme/fake-model-1@high"}).json() == {
        "agent": "reviewer",
        "model": "acme/fake-model-1@high",
        "source": "ticket",
        "variant": "high",
        "dropped_variant": None,
        "rule": None,
        "last_served": None,
        "trial": None,
    }
    assert choose({"agent": "reviewer"}).json()["source"] == "default"
    assert choose({"agent": "overseer", "model": "acme/fake-model-1"}).status_code == 422
    assert choose({"model": "acme/" + "x" * 200}).status_code == 422
    assert c.post(f"/api/tickets/{KEY}/models", json={}, headers={"origin": ORIGIN}).status_code == 403
    with mock.patch.dict(os.environ, {conversation.TICK_ID_ENV: "7"}):
        assert refused(choose({"model": "acme/fake-model-1"})).startswith("inside_run: ")
    assert choose({"agent": "planner", "model": "acme/fake-model-2"}).json() == {
        "agent": "planner",
        "model": "acme/fake-model-2",
        "source": "ticket",
        "variant": None,
        "dropped_variant": None,
        "rule": None,
        "last_served": None,
        "trial": None,
    }
    ended_run(ctx, KEY, "implement")
    got = c.get(f"/api/tickets/{KEY}").json()
    assert [(m["agent"], m["model"], m["source"]) for m in got["models"]] == [
        ("worker", None, "default"),
        ("planner", "acme/fake-model-2", "ticket"),
        ("reviewer", None, "default"),
    ]
    assert [tuple(r) for r in ctx.conn.execute("SELECT kind, channel FROM ticket_overrides")] == [("model", "web")]
    # No model clears it, as `--clear` does.
    assert choose({"agent": "planner"}).json() == {
        "agent": "planner",
        "model": None,
        "source": "default",
        "variant": None,
        "dropped_variant": None,
        "rule": None,
        "last_served": None,
        "trial": None,
    }
    assert ctx.conn.execute("SELECT count(*) FROM ticket_overrides").fetchone()[0] == 0
    # A list that cannot be read says why, and refuses a choice as the CLI does.
    opencode_state.write_text(json.dumps({"exit": 1}))
    assert c.get("/api/models", params={"refresh": 1}).json() == {
        "models": [],
        "variants": {},
        "hidden": [],
        "error": f"{model_list(ctx.config.runtime.version, variants=True)[1]}",
    }
    assert refused(choose({"model": "acme/fake-model-1"})).startswith("model_list_failed: ")


def test_the_settings_page_reads_each_agents_and_chores_model_as_the_loop_runs_on_it(
    ctx: Context,
    canopy_env: CanopyEnv,
) -> None:
    canopy_env.configure(
        canopy_env.user_file,
        {
            "runtime": {"models": {"worker": "acme/fake-model-1", "chore": "acme/fake-model-2@low"}},
            "chores": {
                "deps": {"prompt": "~/deps.md", "every_minutes": 60, "model": "acme/fake-model-1@high"},
                "lint": {"prompt": "~/lint.md", "every_minutes": 60},
                "sentry": {"prompt": "~/sentry.md", "every_minutes": 60, "cmd": "agent run --agent triage {prompt}"},
                "elsewhere": {"prompt": "~/elsewhere.md", "every_minutes": 60, "workspaces": ["another"]},
            },
        },
    )
    c, _ = signed_in_client(dataclasses.replace(ctx, config=config.load(canopy_env.root, canopy_env.user_file)))

    got = c.get("/api/config/models").json()

    assert got["agents"] == [
        {"agent": "worker", "model": "acme/fake-model-1", "variant": None, "source": "config"},
        {"agent": "planner", "model": None, "variant": None, "source": "default"},
        {"agent": "reviewer", "model": None, "variant": None, "source": "default"},
        {"agent": "overseer", "model": None, "variant": None, "source": "default"},
        {"agent": "chore", "model": "acme/fake-model-2", "variant": "low", "source": "config"},
    ]
    # This workspace's chores only, by name; one running an agent of the operator's own takes its model there.
    assert got["chores"] == [
        {"chore": "deps", "model": "acme/fake-model-1", "variant": "high", "source": "chore", "agent": None},
        {"chore": "lint", "model": "acme/fake-model-2", "variant": "low", "source": "config", "agent": None},
        {"chore": "sentry", "model": None, "variant": None, "source": "agent", "agent": "triage"},
    ]
    user, private = str(canopy_env.user_file), str(canopy_env.private_file)
    files = (got["models_file"], got["chores_file"], got["user_file"], got["private_file"])
    assert files == (user, user, user, private)
    # A file that cannot be read names no file, and the page still shows what the loop runs on.
    canopy_env.append_user("\n[capacity\n")
    broken = c.get("/api/config/models").json()
    assert (broken["models_file"], broken["chores_file"], broken["agents"]) == (None, None, got["agents"])


def test_the_mocks_settings_page_names_a_model_for_the_overseer_and_the_chores(backend: Backend) -> None:
    c = client(None, backend)
    got = c.get("/api/config/models").json()
    assert [(a["agent"], a["model"], a["source"]) for a in got["agents"]] == [
        ("worker", None, "default"),
        ("planner", None, "default"),
        ("reviewer", None, "default"),
        ("overseer", "anthropic/claude-sonnet-4-5", "config"),
        ("chore", "anthropic/claude-haiku-4-5", "config"),
    ]
    assert [(ch["chore"], ch["model"], ch["variant"], ch["source"]) for ch in got["chores"]] == [
        ("build-health", "anthropic/claude-haiku-4-5", None, "config"),
        ("deps", "anthropic/claude-haiku-4-5", "high", "chore"),
    ]
    assert got["models_file"] == got["chores_file"] == str(backend.user_file)


def test_a_configured_model_with_a_variant_is_sent_with_it_and_an_override_naming_none_says_it_drops_it(
    ctx: Context,
    opencode_state: Path,
) -> None:
    """Config's model at a variant names it; an override naming none runs at the model's default, and says so."""
    listed = {"models": ["acme/fake-model-1"], "variants": {"acme/fake-model-1": ["high"]}}
    opencode_state.write_text(json.dumps(listed))
    runtime = ctx.config.runtime.model_copy(update={"models": {"worker": "acme/fake-model-1@high"}})
    c, headers = signed_in_client(dataclasses.replace(ctx, config=ctx.config.model_copy(update={"runtime": runtime})))
    ended_run(ctx, KEY, "implement")
    assert c.get(f"/api/tickets/{KEY}").json()["models"][0] == {
        "agent": "worker",
        "model": "acme/fake-model-1@high",
        "source": "config",
        "variant": "high",
        "dropped_variant": None,
        "rule": None,
        "last_served": None,
        "trial": None,
    }
    chosen = c.post(f"/api/tickets/{KEY}/models", json={"model": "acme/fake-model-1"}, headers=headers).json()
    assert (chosen["model"], chosen["variant"], chosen["dropped_variant"]) == ("acme/fake-model-1", None, "high")
    assert c.get(f"/api/tickets/{KEY}").json()["models"][0]["dropped_variant"] == "high"


def test_a_ticket_drawn_into_a_trial_says_so_on_its_workers_model_whatever_chooses_it_now(
    ctx: Context,
    opencode_state: Path,
) -> None:
    """A ticket's draw, an arm or the control, rides on its workers' model for its life, an override after it too."""
    opencode_state.write_text(json.dumps({"models": ["acme/fake-model-1"]}))
    runtime = ctx.config.runtime.model_copy(update={"models": {"worker": "acme/default"}})
    c, headers = signed_in_client(dataclasses.replace(ctx, config=ctx.config.model_copy(update={"runtime": runtime})))
    ended_run(ctx, "PROJ-3", "implement")
    for key, arm in ((KEY, "acme/strong@high"), ("PROJ-2", None)):
        ended_run(ctx, key, "implement")
        records.insert(
            records.TrialDraw,
            ticket_key=key,
            agent="worker",
            until="2026-12-31",
            bucket="medium",
            arm=arm,
            plan_id=None,
            drawn_at=db.now(),
        ).run(ctx.conn)

    def worker(key: str) -> tuple[str, str | None, object]:
        found = c.get(f"/api/tickets/{key}").json()["models"]
        assert [m["trial"] for m in found[1:]] == [None, None]  # the planner's and the reviewer's are in no trial
        return found[0]["source"], found[0]["model"], found[0]["trial"]

    arm = {"arm": "acme/strong@high", "until": "2026-12-31"}
    assert worker(KEY) == ("trial", "acme/strong@high", arm)
    # The control runs on what it would without the trial, and still says it is the trial's.
    assert worker("PROJ-2") == ("config", "acme/default", {"arm": None, "until": "2026-12-31"})
    assert worker("PROJ-3")[2] is None
    # An override after the draw takes the ticket's runs off its arm; the draw stays, for the trial's report counts it.
    chosen = c.post(f"/api/tickets/{KEY}/models", json={"model": "acme/fake-model-1"}, headers=headers).json()
    assert (chosen["source"], chosen["trial"]) == ("ticket", arm)
    assert worker(KEY) == ("ticket", "acme/fake-model-1", arm)


def test_each_agent_names_the_model_that_served_its_latest_read_run_beside_the_one_its_next_runs_on(
    ctx: Context,
    opencode_state: Path,
) -> None:
    """The runtime's default names no model, so the page names what served the agent's runs instead (DESIGN §13)."""
    opencode_state.write_text(json.dumps({"models": ["acme/fake-model-1"]}))
    c, headers = signed_in_client(ctx)

    def served(run_table: run_models.RunTable, run_id: int, *models: str) -> None:
        used = [ModelUse(m, replies=1, cost_usd=1.0 / (i + 1)) for i, m in enumerate(models)]
        run_models.record(ctx.conn, run_models.Due(run_table, run_id, "ses", 0), ModelsRead.FOUND, used)

    def last_served() -> list[tuple[str, str | None]]:
        return [(m["agent"], m["last_served"]) for m in c.get(f"/api/tickets/{KEY}").json()["models"]]

    served("runs", ended_run(ctx, KEY, "implement"), "acme/older")
    # The latest worker run, a resume after it, named by its most costly model.
    served("runs", ended_run(ctx, KEY, "resume"), "acme/costly", "acme/cheap")
    served("runs", ended_run(ctx, KEY, "plan"), "acme/planned")
    served("runs", ended_run(ctx, KEY, "feedback-plan"))  # read, but it made no model call: the plan before names it
    ended_run(ctx, KEY, "implement")  # not read yet: the run before it names the model
    served("runs", ended_run(ctx, "PROJ-2", "implement"), "acme/another-tickets")
    assert last_served() == [("worker", "acme/costly"), ("planner", "acme/planned"), ("reviewer", None)]
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    review = review_runs.insert_review_run(
        ctx.conn,
        tick_id=tick_id,
        pr_url="https://github.com/acme/web/pull/1",
        sha="a" * 40,
        ticket=KEY,
        repo=None,
        purpose="own",
        logs_dir=ctx.workspace.root,
    )
    served("review_runs", review, "acme/reviewed")
    assert last_served()[2] == ("reviewer", "acme/reviewed")
    # A choice says what served the agent before it, which its next run may not.
    chosen = c.post(f"/api/tickets/{KEY}/models", json={"model": "acme/fake-model-1"}, headers=headers).json()
    assert (chosen["model"], chosen["last_served"]) == ("acme/fake-model-1", "acme/costly")


def test_the_web_lists_the_personas_canopy_personas_lists(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    listed = c.get("/api/personas").json()
    assert listed["reviewer"] == "canopy"
    got = {p["name"]: p for p in listed["personas"]}
    assert {"canopy", "skeptic", "minimalist", "explainer"} <= set(got)
    # Never the file's path, which is the operator's machine's.
    assert got["canopy"] == {
        "name": "canopy",
        "yours": False,
        "defaults": ["worker", "planner", "reviewer"],
        "error": None,
        "description": (
            "canopy's own voice: plans as long as the work needs, reviews that read the change as an adversary, and "
            "PR text left alone unless it is wrong."
        ),
    }
    assert got["skeptic"]["defaults"] == []
    assert got["minimalist"]["description"] == (
        "The lazy senior developer: the smallest diff the ticket allows, what already exists before new code, and few "
        "words."
    )


def test_grant_from_the_web_raises_a_prs_review_limit_as_canopy_grant_review_does(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    pr = "https://github.com/acme/repo/pull/7"

    def grant(url: str) -> httpx2.Response:
        return c.post("/api/pull-request/grants", params={"url": url}, headers=headers)

    assert refused(grant(pr)).startswith("unknown: canopy has not reviewed")
    assert refused(grant("https://github.com/acme/repo/issues/7")).startswith("bad_ref")
    assert refused(grant(KEY)).startswith("bad_ref")

    ended_run(ctx, KEY, "implement")
    db.set_unit(ctx.conn, KEY, ctx.repo, "repo", pr_url=pr, phase=Phase.REVIEW_PENDING)
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    review_runs.insert_review_run(
        ctx.conn,
        tick_id=tick_id,
        pr_url=pr,
        sha="a" * 40,
        ticket=KEY,
        repo="repo",
        purpose="own",
        logs_dir=ctx.state_dir / "reviews",
    )
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")
    review = {"kind": "review", "repo": "repo", "pr_url": pr, "runs": 1, "granted": 0, "limit": 3}
    assert c.get("/api/pull-request", params={"url": pr}).json()["review_limit"] == review

    assert grant(pr).json() == {"kind": "review", "repo": None, "runs": 1, "limit": 4}
    assert grants.granted(ctx.conn, pr) == 1
    assert c.get("/api/pull-request", params={"url": pr}).json()["review_limit"] == {**review, "granted": 1, "limit": 4}
    # The ticket's page shows the review limit of its unit's PR after its units' attempt limits.
    assert c.get(f"/api/tickets/{KEY}").json()["limits"][-1] == {**review, "granted": 1, "limit": 4}


def test_an_item_about_a_pr_no_ticket_owns_names_the_pr(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    pr = "https://github.com/acme/repo/pull/7"
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    db.record_decision(ctx.conn, tick_id, None, "attention:review_limit", "at its limit", pr=pr)
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")
    [item] = c.get("/api/attention").json()
    assert (item["pr"], item["ticket_key"], item["ticket_title"], item["subject"]) == (pr, None, None, f"pr:{pr}")


def test_the_loop_state_carries_what_may_run_at_once_as_the_config_sets_it(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user("\n[capacity]\nmax_workers = 4\nmax_reviews = 2\nmax_chores = 0\n")
    found = context(canopy_env)
    db.migrate(found.conn, resources.migrations_dir())
    c, _ = signed_in_client(found)
    assert c.get("/api/loop").json()["capacity"] == {"workers": 4, "reviews": 2, "chores": 0}


def test_the_web_channel_pauses_and_resumes_the_loop_as_canopy_pause_and_resume_do(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    idle = {"capacity": DEFAULT_CAPACITY.model_dump(), "paused": None, "notice": None, "memory": None}
    assert c.get("/api/loop").json() == idle
    # A write without the session's token is refused, as every other write is.
    assert c.post("/api/loop/pause", headers={"origin": ORIGIN}).status_code == 403
    assert pause.paused(ctx.conn) is None

    paused = c.post("/api/loop/pause", headers=headers).json()
    assert paused["already"] is False
    assert paused["loop"]["paused"]["channel"] == "web"
    held = present(pause.paused(ctx.conn))
    assert held.channel == "web"
    again = c.post("/api/loop/pause", headers=headers).json()
    assert again == {**paused, "already": True}
    assert c.get("/api/loop").json() == paused["loop"]

    assert c.post("/api/loop/resume", headers=headers).json() == {
        "already": False,
        "loop": idle,
    }
    assert pause.paused(ctx.conn) is None
    assert c.post("/api/loop/resume", headers=headers).json()["already"] is True


def test_a_web_reload_reads_the_config_and_asks_the_loop_to_read_it_again(ctx: Context, canopy_env: CanopyEnv) -> None:
    reload = reread.Reload()
    c, headers = signed_in_client(ctx, reload)
    assert c.post("/api/loop/reload").status_code == 403  # a write: it needs the session's token
    assert not reload.requested

    unchanged = c.post("/api/loop/reload", headers=headers)
    assert unchanged.json() == {"changed": [], "restart": [], "after_tick": False}
    assert reload.requested

    reload.requested, reload.ticking = False, True
    dictation = 'dictation_cmd = "stt -f {audio}"\n'
    canopy_env.write_user(
        user_toml(canopy_env.runtime) + "\n[capacity]\nmax_workers = 7\n\n[serve]\nport = 8766\n" + dictation,
    )
    found = c.post("/api/loop/reload", headers=headers).json()
    changed = ["capacity.max_workers", "serve.port", "serve.dictation_cmd"]
    # The server reads dictation's command from the config a reload gives it: only the listener's keys wait.
    assert found == {"changed": changed, "restart": ["serve.port"], "after_tick": True}
    assert reload.requested

    reload.requested = False
    canopy_env.write_user(user_toml(canopy_env.runtime) + "\n[capacity]\nmax_workers = 'many'\n")
    assert refused(c.post("/api/loop/reload", headers=headers)).startswith("config_invalid: ")
    assert "capacity.max_workers" in refused(c.post("/api/loop/reload", headers=headers))
    assert not reload.requested  # the loop is not asked to read a config that does not load


def test_a_web_tick_now_asks_the_loop_for_a_tick(ctx: Context) -> None:
    reload, asked = reread.Reload(), tick_now.TickNow()
    c, headers = signed_in_client(ctx, reload, asked)
    assert c.post("/api/loop/tick").status_code == 403  # a write: it needs the session's token
    assert not asked.requested

    assert c.post("/api/loop/tick", headers=headers).json() == {"after_tick": False}
    assert asked.take()
    assert not asked.take()  # one request ends one wait

    reload.ticking = True
    assert c.post("/api/loop/tick", headers=headers).json() == {"after_tick": True}
    assert asked.requested  # kept for the wait after the running tick


def test_the_stream_sends_the_pause_when_it_changes(ctx: Context) -> None:
    backend = web.backend(ctx, reread.Reload(), tick_now.TickNow())
    sent = live._Sent()  # noqa: SLF001  (the stream's own record of what it sent)
    first = [e.root for e in sent.changes(live.read_lists(backend, ctx))]
    assert LoopUpdated(capacity=DEFAULT_CAPACITY, paused=None) in first
    assert sent.changes(live.read_lists(backend, ctx)) == []
    pause.pause(ctx.conn, channel="cli")
    [event] = [e.root for e in sent.changes(live.read_lists(backend, ctx))]
    assert isinstance(event, LoopUpdated)
    assert event.paused is not None
    assert event.paused.channel == "cli"


def test_a_web_pause_holds_the_loops_wait_until_the_web_resumes_it(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
) -> None:
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    c, headers = signed_in_client(ctx)
    time_ = FakeTime()

    def browser() -> None:
        if len(time_.slept) == 1:
            assert c.post("/api/loop/pause", headers=headers).status_code == 200
        elif len(time_.slept) == 300:  # 150 seconds in, past the one-minute wait's deadline
            assert c.post("/api/loop/resume", headers=headers).status_code == 200

    time_.on_sleep = browser
    with overseer_does():
        statuses = repeat.run(
            ctx,
            dry_run=True,
            interval_minutes=1,
            max_ticks=2,
            console=console()[0],
            stop=repeat.Stop(),
            sleep=time_.sleep,
            clock=time_.clock,
        )
    assert statuses == {"ok": 2}
    assert sum(time_.slept) == 150


def test_the_pages_read_what_canopy_show_and_status_print(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post(f"/api/tickets/{KEY}/start", headers=headers).status_code == 200
    run_id = running_run(ctx, KEY)
    db.set_ticket(ctx.conn, KEY, ctx.repo, title="Pick a color")
    run = present(db.get_run(ctx.conn, run_id))
    result = {"status": "blocked", "summary": "half done\x1b[2J", "question": "Red <b>or</b> blue?"}
    assert conversation.close_run(ctx.conn, ctx.config, run, RunStatus.BLOCKED, json.dumps(result))
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    db.record_decision(ctx.conn, tick_id, KEY, "attention:needs_author", "https://example.test/pr/9")
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "test")

    [item] = c.get("/api/attention").json()
    assert (item["ticket_key"], item["ticket_title"], item["reason"], item["detail"]) == (
        KEY,
        "Pick a color",
        "needs_author",
        "https://example.test/pr/9",
    )

    [listed] = c.get("/api/runs").json()
    assert (listed["id"], listed["state"], listed["private"]) == (run_id, "blocked", True)
    assert listed["summary"] == "half done [2J"  # control characters dropped
    assert listed["ticket_title"] == "Pick a color"

    assert [(t["key"], t["title"]) for t in c.get("/api/tickets").json()] == [(KEY, "Pick a color")]
    detail = c.get(f"/api/tickets/{KEY}").json()
    question = detail["messages"][-1]
    assert (question["kind"], question["body"]) == ("question", "Red <b>or</b> blue?")
    assert detail["ticket"]["awaiting"] == question["id"]
    assert detail["ticket"]["private"] is True
    assert [r["status"] for r in detail["runs"]] == ["blocked"]
    assert c.get("/api/tickets/PROJ-404").status_code == 404

    reply = {"body": "Blue.", "submission": "form-0004"}
    assert c.post(f"/api/tickets/{KEY}/replies", json=reply, headers=headers).json()["answers"] == question["id"]
    assert c.get(f"/api/tickets/{KEY}").json()["ticket"]["awaiting"] is None


def test_summaries_and_rationales_keep_their_line_breaks(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post(f"/api/tickets/{KEY}/start", headers=headers).status_code == 200
    run = present(db.get_run(ctx.conn, running_run(ctx, KEY)))
    result = {"status": "done", "summary": "Done:\r\n- one\x1b  \n- two\n\n"}
    assert conversation.close_run(ctx.conn, ctx.config, run, RunStatus.DONE, json.dumps(result))
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    db.record_decision(ctx.conn, tick_id, KEY, "wait", "Checks running:\n  - lint")
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "\nOne wait.\nNothing else.\n")

    [listed] = c.get("/api/runs").json()
    assert listed["summary"] == "Done:\n- one\n- two"  # control characters dropped, trailing space cut
    detail = c.get(f"/api/ticks/{tick_id}").json()
    assert detail["tick"]["summary"] == "One wait.\nNothing else."
    assert [d["rationale"] for d in detail["decisions"]] == ["Checks running:\n  - lint"]


def test_a_runs_summary_is_sent_whole_up_to_what_a_worker_may_write(ctx: Context) -> None:
    """A summary as long as a worker's result may hold reaches the runs list and the run's page uncut."""
    c, headers = signed_in_client(ctx)
    assert c.post(f"/api/tickets/{KEY}/start", headers=headers).status_code == 200
    run_id = running_run(ctx, KEY)
    run = present(db.get_run(ctx.conn, run_id))
    summary = "\n".join(f"- step {i}: " + "x" * 40 for i in range(60))[: worker.MAX_TEXT]
    result = {"status": "done", "summary": summary}
    assert conversation.close_run(ctx.conn, ctx.config, run, RunStatus.DONE, json.dumps(result))

    [listed] = c.get("/api/runs").json()
    assert listed["summary"] == summary.rstrip()
    assert c.get(f"/api/runs/{run_id}").json()["summary"] == summary.rstrip()


def test_spend_is_what_the_runs_and_ticks_that_started_in_the_last_day_30_days_and_ever_cost(ctx: Context) -> None:
    now = datetime(2026, 10, 8, 12, tzinfo=UTC)
    backend = dataclasses.replace(web.backend(ctx, reread.Reload(), tick_now.TickNow()), clock=lambda: now)
    nothing = spend_views.spend(backend, ctx)
    assert (nothing.day.cost_usd, nothing.month.cost_usd, nothing.total_usd) == (None, None, None)  # nothing yet

    def started(table: str, row_id: int, hours_ago: float, cost: float | None) -> None:
        at = db.format_time(now - timedelta(hours=hours_ago))
        ctx.conn.execute(f"UPDATE {table} SET started_at = ?, cost_usd = ? WHERE id = ?", (at, cost, row_id))  # noqa: S608

    started("runs", running_run(ctx, KEY), 2, 1.25)
    started("runs", running_run(ctx, "PROJ-2"), 25, 9.0)  # before the day, within the 30 days
    started("runs", running_run(ctx, "PROJ-3"), 1, None)  # reported nothing
    started("runs", running_run(ctx, "PROJ-4"), 30 * 24 + 1, 40.0)  # before both
    started("ticks", db.start_tick(ctx.conn, dry_run=False), 23.5, 0.5)

    spend = spend_views.spend(backend, ctx)
    day, month = spend.day, spend.month
    assert (day.hours, day.since, day.cost_usd) == (24, now - timedelta(hours=24), pytest.approx(1.75))
    assert (month.hours, month.since, month.cost_usd) == (720, now - timedelta(days=30), pytest.approx(10.75))
    assert spend.total_usd == pytest.approx(50.75)  # everything, the run before both windows included


def test_a_tickets_cost_is_every_run_of_it_and_every_review_naming_it(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    first = running_run(ctx, KEY)
    assert c.get(f"/api/tickets/{KEY}").json()["cost"] == {
        "runs": 1,
        "reviews": 0,
        "priced": 0,
        "cost_usd": None,
        "models": [],
        "unread_cost_usd": None,
    }

    second = running_run(ctx, KEY)
    running_run(ctx, "PROJ-2")  # another ticket's
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    review = review_runs.insert_review_run(
        ctx.conn,
        tick_id=tick_id,
        pr_url="https://github.com/acme/web/pull/1",
        sha="a" * 40,
        ticket=KEY,
        repo=None,
        purpose="own",
        logs_dir=ctx.workspace.root,
    )
    for table, row_id, cost in (("runs", first, 1.25), ("runs", second, None), ("review_runs", review, 0.5)):
        ctx.conn.execute(f"UPDATE {table} SET cost_usd = ? WHERE id = ?", (cost, row_id))  # noqa: S608
    ctx.conn.execute("UPDATE ticks SET cost_usd = 3.0 WHERE id = ?", (tick_id,))  # the overseer's is the workspace's

    cost = c.get(f"/api/tickets/{KEY}").json()["cost"]
    # Every one still runs, so no session has been read: all of it is unread.
    assert cost == {
        "runs": 2,
        "reviews": 1,
        "priced": 2,
        "cost_usd": pytest.approx(1.75),
        "models": [],
        "unread_cost_usd": pytest.approx(1.75),
    }


def test_the_last_tick_is_the_latest_row_with_its_status_and_cost(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    assert c.get("/api/tick").json() == {"tick": None, "acknowledged": None}
    db.start_tick(ctx.conn, dry_run=False)
    later = db.start_tick(ctx.conn, dry_run=True)
    db.finish_tick(ctx.conn, later, TickStatus.OK, "nothing to do\x1b[2J")
    ctx.conn.execute("UPDATE ticks SET cost_usd = 0.25 WHERE id = ?", (later,))

    tick = c.get("/api/tick").json()["tick"]
    assert (tick["id"], tick["status"], tick["dry_run"], tick["cost_usd"]) == (later, "ok", True, 0.25)
    assert tick["summary"] == "nothing to do [2J"  # control characters dropped
    assert tick["ended_at"] is not None


def test_a_message_is_acknowledged_by_the_latest_ok_tick_that_read_it(ctx: Context) -> None:
    c, headers = signed_in_client(ctx)
    assert c.post(f"/api/tickets/{KEY}/start", headers=headers).status_code == 200
    first = db.start_tick(ctx.conn, dry_run=False)
    db.set_tick_read(ctx.conn, first)
    db.finish_tick(ctx.conn, first, TickStatus.OK, "read nothing")
    assert c.get("/api/tick").json()["acknowledged"] == 0

    reply = {"body": "blue", "submission": "form-ack-1"}
    replied = c.post(f"/api/tickets/{KEY}/replies", json=reply, headers=headers).json()["message_id"]
    # A tick that read the reply but did not close `ok` acknowledges nothing: the attention list is still the last's.
    failed = db.start_tick(ctx.conn, dry_run=False)
    db.set_tick_read(ctx.conn, failed)
    db.finish_tick(ctx.conn, failed, TickStatus.OVERSEER_FAILED, "exit 1")
    last = c.get("/api/tick").json()
    assert (last["tick"]["id"], last["acknowledged"]) == (failed, 0)

    read = db.start_tick(ctx.conn, dry_run=False)
    db.set_tick_read(ctx.conn, read)
    assert c.get("/api/tick").json()["acknowledged"] == 0  # still running
    db.finish_tick(ctx.conn, read, TickStatus.OK, "resumed")
    assert c.get("/api/tick").json()["acknowledged"] == replied


def test_a_running_ticks_overseers_latest_tool_call_is_sent_until_it_ends(ctx: Context) -> None:
    """As a running run's is (DESIGN §8): on the tick, the ticks list, and the tick's page, and none once it ends."""
    c, _ = signed_in_client(ctx)
    tick_id = db.start_tick(ctx.conn, dry_run=False)
    assert c.get("/api/tick").json()["tick"]["activity"] is None
    db.set_progress(ctx.conn, "ticks", tick_id, "ses_o1", did=("canopy_decide", "decide 2 tickets"))
    sent = c.get("/api/tick").json()["tick"]["activity"]
    assert (sent["tool"], sent["did"]) == ("canopy_decide", "decide 2 tickets")
    assert c.get(f"/api/ticks/{tick_id}").json()["tick"]["activity"] == sent
    assert c.get("/api/ticks").json()[0]["activity"] == sent
    db.finish_tick(ctx.conn, tick_id, TickStatus.OK, "2 decisions")
    assert c.get("/api/tick").json()["tick"]["activity"] is None


def serve_on(env: CanopyEnv, port: int, extra: str = "") -> None:
    env.write_user(user_toml(env.runtime) + f"\n[serve]\nport = {port}\n{extra}")


def wait_until_up(url: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            httpx2.get(url, timeout=1)
        except httpx2.TransportError:
            time.sleep(0.05)
        else:
            return
    raise AssertionError(f"nothing answered at {url}")


def test_the_loop_serves_the_ui_and_a_web_reply_ends_its_wait(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
) -> None:
    port = free_port()
    serve_on(canopy_env, port)
    secret.create(secret.path(), rotate=False)
    key = secret.read(secret.path())
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    conversation.start(ctx.conn, ctx.config, conversation.parse_ref(KEY), repo=ctx.repo, channel="cli")
    base = f"http://127.0.0.1:{port}"
    time_ = FakeTime()
    seen: list[dict[str, object]] = []

    def reply_from_the_browser() -> None:
        if seen:
            return
        wait_until_up(f"{base}/api/session")
        with httpx2.Client(base_url=base, timeout=10) as browser:
            assert browser.get("/api/tickets").status_code == 401
            token = browser.post("/api/session", json={"secret": key}).json()["token"]
            seen.extend(browser.get("/api/tickets").json())
            response = browser.post(
                f"/api/tickets/{KEY}/replies",
                json={"body": "Go ahead.", "submission": "form-loop-1"},
                headers={"x-canopy-token": token, "origin": base},
            )
            assert response.status_code == 200, response.text

    time_.on_sleep = reply_from_the_browser
    term, out = console()
    with overseer_does(decides(KEY, "wait", "waiting on the operator")):
        statuses = repeat.run(
            ctx,
            dry_run=True,
            interval_minutes=15,
            max_ticks=2,
            console=term,
            stop=repeat.Stop(),
            serve=True,
            sleep=time_.sleep,
            clock=time_.clock,
        )

    assert statuses == {"ok": 2}
    assert [t["key"] for t in seen] == [KEY]
    # The reply, from the server's thread, woke the wait as `canopy reply` does: a minute in, not fifteen.
    assert sum(time_.slept) == pytest.approx(60)  # loop.min_gap_minutes, by default
    text = out.getvalue()
    assert f"web UI      {base}/" in text
    # Stopping the loop stopped the server.
    with pytest.raises(httpx2.TransportError):
        httpx2.get(f"{base}/api/session", timeout=1)


def test_a_reload_from_the_ui_reaches_the_loop_and_what_the_ui_serves(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
) -> None:
    port = free_port()
    serve_on(canopy_env, port)
    secret.create(secret.path(), rotate=False)
    key = secret.read(secret.path())
    ctx = context(canopy_env)
    db.migrate(ctx.conn, resources.migrations_dir())
    base = f"http://127.0.0.1:{port}"
    time_ = FakeTime()
    ticket_urls: list[object] = []
    reloads: list[dict[str, object]] = []
    url = "https://example.test/browse/{key}"

    def reload_from_the_browser() -> None:
        if len(ticket_urls) == 2:
            return
        wait_until_up(f"{base}/api/session")
        with httpx2.Client(base_url=base, timeout=10) as browser:
            token = browser.post("/api/session", json={"secret": key}).json()["token"]
            ticket_urls.append(browser.get("/api/meta").json()["ticket_url"])
            if not reloads:
                canopy_env.write_shared(SHARED_TOML + f'ticket_url = "{url}"\n')
                response = browser.post("/api/loop/reload", headers={"x-canopy-token": token, "origin": base})
                assert response.status_code == 200, response.text
                reloads.append(response.json())

    time_.on_sleep = reload_from_the_browser
    term, out = console()
    with overseer_does():
        statuses = repeat.run(
            ctx,
            dry_run=True,
            interval_minutes=15,
            max_ticks=2,
            console=term,
            stop=repeat.Stop(),
            serve=True,
            sleep=time_.sleep,
            clock=time_.clock,
        )

    assert statuses == {"ok": 2}
    assert reloads == [{"changed": ["tracker.ticket_url"], "restart": [], "after_tick": False}]
    # The wait's next step applied it, and the server served it from the next request on.
    assert ticket_urls == [None, url]
    assert "config reloaded  tracker.ticket_url changed" in out.getvalue()


def test_without_a_secret_the_loop_serves_nothing_and_says_how_to_make_one(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
) -> None:
    port = free_port()
    serve_on(canopy_env, port)
    term, out = console()
    with overseer_does():
        statuses = repeat.run(
            context(canopy_env),
            dry_run=True,
            interval_minutes=1,
            max_ticks=1,
            console=term,
            stop=repeat.Stop(),
            serve=True,
        )
    assert statuses == {"ok": 1}
    assert "not served: there is no listener secret at" in out.getvalue()
    assert "canopy secret" in out.getvalue()


@pytest.mark.parametrize("url", [None, "http://localhost:9000/canopy/"])
def test_a_loop_that_serves_the_ui_links_its_notifications_to_it(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    sink_script: Path,
    tmp_path: Path,
    url: str | None,
) -> None:
    port = free_port()
    out = tmp_path / "slack.txt"
    moved = f'url = "{url}"\n' if url is not None else ""
    serve_on(canopy_env, port, f"{moved}[notify.sinks.slack]\ncmd = '{sink_script} {out}'\n")
    secret.create(secret.path(), rotate=False)
    term, _ = console()
    tracker_holds(canopy_env.journal())
    with overseer_does(raises(KEY, "needs_author"), *waits(KEY)):
        statuses = repeat.run(
            context(canopy_env),
            dry_run=True,
            interval_minutes=1,
            max_ticks=1,
            console=term,
            stop=repeat.Stop(),
            serve=True,
        )
    assert statuses == {"ok": 1}
    [sent] = [json.loads(m) for m in messages(out)]
    # `serve.url` moves the links, not the listener.
    ui = url or f"http://127.0.0.1:{port}/"
    assert (sent["ui"], sent["attention"]["ui"]) == (ui, f"{ui}attention")
    assert [a["ui"] for a in sent["attention"]["added"]] == [f"{ui}tickets/{KEY}"]


@pytest.mark.parametrize(
    ("args", "extra", "serves"),
    [([], "", True), (["--no-serve"], "", False), ([], "enabled = false", False)],
)
def test_the_loop_serves_unless_told_not_to(
    canopy_env: CanopyEnv,
    treehouse_state: Path,
    agent_log: Path,
    capsys: pytest.CaptureFixture[str],
    args: Iterable[str],
    extra: str,
    *,
    serves: bool,
) -> None:
    serve_on(canopy_env, free_port(), extra)
    with overseer_does():
        assert main(["loop", "--dry-run", "--ticks", "1", *args]) == 0
    # No secret: a loop that would serve says so; one told not to says nothing about it.
    assert ("not served" in capsys.readouterr().out) is serves


def test_canopy_secret_makes_one_prints_it_and_rotates_only_when_asked(
    canopy_env: CanopyEnv,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["secret"]) == 0
    first = capsys.readouterr()
    value = first.out.strip()
    assert secret.read(secret.path()) == value
    assert f"wrote {secret.path()}" in first.err
    assert main(["secret"]) == 0
    assert capsys.readouterr().out.strip() == value
    assert main(["secret", "--rotate"]) == 0
    assert capsys.readouterr().out.strip() != value
    with in_run(3):
        assert main(["secret"]) == 1
    assert "inside_run" in capsys.readouterr().err


@pytest.mark.parametrize("bind", ["0.0.0.0", "::", "8.8.8.8", "canopy.example"])  # noqa: S104
def test_serve_bind_must_be_loopback_or_private(canopy_env: CanopyEnv, bind: str) -> None:
    canopy_env.write_user(user_toml(canopy_env.runtime) + f'\n[serve]\nbind = "{bind}"\n')
    with pytest.raises(config.ConfigError, match=r"serve\.bind"):
        config.load(canopy_env.root, canopy_env.user_file)


def test_serve_is_user_only(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared('\n[serve]\nbind = "10.0.0.5"\n')
    with pytest.raises(config.ConfigError, match="is private"):
        config.load(canopy_env.root, canopy_env.user_file)


def test_a_private_bind_loads(canopy_env: CanopyEnv) -> None:
    canopy_env.write_user(user_toml(canopy_env.runtime) + '\n[serve]\nbind = "10.0.0.5"\nbase_path = "/canopy"\n')
    loaded = config.load(canopy_env.root, canopy_env.user_file).serve
    assert (loaded.enabled, loaded.bind, loaded.port, loaded.base_path) == (True, "10.0.0.5", 8765, "/canopy")


def test_a_web_reply_is_the_same_submission_only_with_the_same_id(ctx: Context) -> None:
    ref = conversation.parse_ref(KEY)
    conversation.start(ctx.conn, ctx.config, ref, repo=ctx.repo, channel="web")
    one = conversation.reply(ctx.conn, ref, "yes", channel="web", submission="form-aaaa")
    two = conversation.reply(ctx.conn, ref, "yes", channel="web", submission="form-bbbb")
    assert one.new
    assert two.new
    with pytest.raises(conversation.Refused, match="bad_submission"):
        conversation.reply(ctx.conn, ref, "yes", channel="web", submission="short")


def test_runs_since_counts_the_runs_that_ended_since_and_the_prs_none_before_them_named(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    since = datetime(2026, 10, 8, 12, tzinfo=UTC)
    old_pr, new_pr = "https://example.test/pr/1", "https://example.test/pr/2"
    ended = [
        (since - timedelta(hours=1), RunStatus.DONE, {"summary": "opened", "pr": old_pr}),
        (since + timedelta(minutes=5), RunStatus.DONE, {"summary": "fixed CI", "pr": old_pr}),
        (since + timedelta(minutes=9), RunStatus.DONE, {"summary": "opened", "prs": {"repo": new_pr}}),
        (since + timedelta(minutes=12), RunStatus.FAILED, {"summary": "gave up"}),
    ]
    for at, status, result in ended:
        run = present(db.get_run(ctx.conn, running_run(ctx, KEY, private=False)))
        assert conversation.close_run(ctx.conn, ctx.config, run, status, json.dumps({"status": status, **result}))
        ctx.conn.execute("UPDATE runs SET ended_at = ? WHERE id = ?", (db.format_time(at), run.id))
    running_run(ctx, KEY, private=False)  # still running: it ended nothing
    ctx.conn.commit()

    got = c.get("/api/runs/since", params={"since": since.isoformat()}).json()
    # The resume naming PR 1 again opened nothing; PR 2 is new, and the failed run counts as ended.
    assert got == {"ended": 3, "prs_opened": 1}
    assert c.get("/api/runs/since", params={"since": "yesterday"}).status_code == 422
