"""The settings page's config writes (DESIGN §12, §22, ROADMAP M41).

Only the keys it lists, a retention no shorter than its floor, the workspace's private file alone,
its comments kept, and a reload asked for after.
"""

import enum
import json
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Final, get_args
from unittest import mock

import httpx2
import tomlkit
from fastapi.testclient import TestClient

from canopy.core import config, conversation
from canopy.core.context import Context
from canopy.loop import reread
from canopy.serve import config_edit
from tests.canopy.web_helpers import refused, signed_in_client
from tests.conftest import CanopyEnv, user_toml

#: The private file the tests edit: the user file under it is `user_toml()`, which no save writes.
COMMENTED: Final = """# Two on the laptop; the desktop has room for more.
[capacity]
max_workers = 2  # raise when the fans allow
repo_slots = { repo = 3 }  # the only repository

[trust]
trusted_reviewers = [
    "alice",  # reviews everything
    "lint-bot",  # posts style nits
]
rebase = false
"""


def settings(c: TestClient) -> dict[str, object]:
    response = c.get("/api/config")
    assert response.status_code == 200, response.text
    found: dict[str, object] = response.json()
    return found


def keys_of(found: Mapping[str, object]) -> list[dict[str, object]]:
    keys = found["keys"]
    assert isinstance(keys, list)
    return keys


def key(found: dict[str, object], name: str) -> dict[str, object]:
    return next(k for k in keys_of(found) if k["name"] == name)


def read_hash(c: TestClient) -> str:
    return str(settings(c)["hash"])


def save(
    c: TestClient,
    headers: dict[str, str],
    changes: Mapping[str, object],
    hash_: str | None = None,
) -> httpx2.Response:
    body = {"hash": hash_ if hash_ is not None else read_hash(c), "changes": changes}
    return c.patch("/api/config", json=body, headers=headers)


def test_the_page_lists_each_editable_key_with_its_value_source_and_bound(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    canopy_env.write_user(user_toml(canopy_env.runtime).replace("[paths]", "[loop]\ninterval_minutes = 20\n\n[paths]"))
    canopy_env.write_shared(canopy_env.shared_file.read_text() + "\n[policy]\nmax_resume_attempts = 1\n")
    c, _ = signed_in_client(ctx)

    found = settings(c)

    assert [k["name"] for k in keys_of(found)] == [e.name for e in config_edit.EDITABLE]
    assert key(found, "capacity.max_workers") == {
        "name": "capacity.max_workers",
        "value": 2,
        "source": "private",
        "bound": None,
        "forever_at_zero": False,
        "choices": [],
        "default": 2,
    }
    assert key(found, "policy.max_resume_attempts")["source"] == "workspace"
    assert key(found, "policy.max_implement_attempts")["source"] == "default"
    assert key(found, "loop.interval_minutes") | {"value": None} == {
        "name": "loop.interval_minutes",
        "value": None,
        "source": "user",
        "bound": None,
        "forever_at_zero": False,
        "choices": [],
        "default": 15,
    }
    assert key(found, "capacity.repo_slots")["value"] == {"repo": 3}
    assert key(found, "trust.trusted_reviewers") | {"value": None} == {
        "name": "trust.trusted_reviewers",
        "value": None,
        "source": "private",
        "bound": None,
        "forever_at_zero": False,
        "choices": [],
        "default": [],
    }
    assert key(found, "policy.planner_may_approve") == {
        "name": "policy.planner_may_approve",
        "value": "off",
        "source": "default",
        "bound": None,
        "forever_at_zero": False,
        "choices": ["lenient", "normal", "strict", "off"],
        "default": "off",
    }
    assert found["private_file"] == str(canopy_env.private_file)
    assert found["user_file"] == str(canopy_env.user_file)
    assert found["repos"] == ["repo"]
    assert found["every"] is None
    assert found["hash"] == config_edit.digest(canopy_env.private_file.read_bytes())


def test_every_listed_key_carries_its_default_whatever_the_files_set(ctx: Context, canopy_env: CanopyEnv) -> None:
    """Each key's default is the config model's, the value it shows when no file sets it."""
    canopy_env.write_private(COMMENTED)
    c, _ = signed_in_client(ctx)
    found = settings(c)
    canopy_env.write_private("")

    bare = settings(c)

    assert [k["default"] for k in keys_of(found)] == [k["value"] for k in keys_of(bare)]
    reviewers = key(found, "trust.trusted_reviewers")
    assert (reviewers["value"], reviewers["default"]) == (["alice", "lint-bot"], [])
    assert key(found, "capacity.slots_per_repo")["default"] is None
    assert key(found, "capacity.repo_slots")["default"] == {}
    assert key(found, "spend.budget_alerts")["default"] == []


def test_with_no_private_file_the_hash_is_an_empty_file_s(ctx: Context, canopy_env: CanopyEnv) -> None:
    c, _ = signed_in_client(ctx)

    assert read_hash(c) == config_edit.digest(b"")


def test_a_save_writes_the_private_file_keeping_its_comments_and_asks_for_a_reload(
    ctx: Context,
    canopy_env: CanopyEnv,
) -> None:
    canopy_env.write_private(COMMENTED)
    shared = canopy_env.shared_file.read_text()
    reload = reread.Reload()
    c, headers = signed_in_client(ctx, reload)
    assert c.patch("/api/config", json={"hash": "x", "changes": {"capacity.max_workers": 3}}).status_code == 403
    assert not reload.requested

    response = save(
        c,
        headers,
        {
            "capacity.max_workers": 4,
            "capacity.repo_slots": {"repo": 2, "other": 5},
            "trust.trusted_reviewers": ["alice"],
            "policy.max_implement_attempts": 3,
        },
    )

    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["changed"] == [
        {"name": "capacity.max_workers", "old": 2, "new": 4},
        {"name": "capacity.repo_slots", "old": {"repo": 3}, "new": {"repo": 2, "other": 5}},
        {"name": "policy.max_implement_attempts", "old": 2, "new": 3},
        {"name": "trust.trusted_reviewers", "old": ["alice", "lint-bot"], "new": ["alice"]},
    ]
    assert saved["reload"]["changed"] == [
        "policy.max_implement_attempts",
        "trust.trusted_reviewers",
        "capacity.max_workers",
        "capacity.repo_slots",
    ]
    assert saved["reload"]["after_tick"] is False
    assert saved["reload_refused"] is None
    assert reload.requested
    text = canopy_env.private_file.read_text()
    assert saved["hash"] == config_edit.digest(text.encode())
    assert (
        text
        == COMMENTED.replace("max_workers = 2  #", "max_workers = 4  #")
        .replace("repo_slots = { repo = 3 }", "repo_slots = { repo = 2, other = 5}")
        .replace('    "lint-bot",  # posts style nits\n', "")
        + "\n[policy]\nmax_implement_attempts = 3\n"
    )
    assert canopy_env.shared_file.read_text() == shared  # a shared policy key goes to the private file, which wins
    assert canopy_env.user_file.read_text() == user_toml(canopy_env.runtime)
    log = [json.loads(line) for line in (canopy_env.state_dir / "canopy.log").read_text().splitlines()]
    assert {"key": "capacity.max_workers", "old": 2, "new": 4, "channel": "web"}.items() <= next(
        r for r in log if r.get("key") == "capacity.max_workers"
    ).items()


def test_a_key_from_the_user_file_is_written_to_the_private_file_whole(ctx: Context, canopy_env: CanopyEnv) -> None:
    # The user file is the operator's for every workspace: the change shadows it here, and leaves it as it was.
    user = user_toml(canopy_env.runtime).replace(
        "[paths]",
        "[capacity]\nmax_workers = 2\nrepo_slots = { repo = 3, other = 4 }\n\n"
        '[trust]\ntrusted_reviewers = ["alice", "bob", "lint-bot"]\n\n[paths]',
    )
    canopy_env.write_user(user)
    assert not canopy_env.private_file.exists()
    c, headers = signed_in_client(ctx)

    saved = save(
        c,
        headers,
        {"capacity.repo_slots": {"repo": 5}, "trust.trusted_reviewers": ["alice", "bob"]},
    ).json()

    assert saved["changed"] == [
        {"name": "capacity.repo_slots", "old": {"repo": 3, "other": 4}, "new": {"repo": 5, "other": 4}},
        {"name": "trust.trusted_reviewers", "old": ["alice", "bob", "lint-bot"], "new": ["alice", "bob"]},
    ]
    assert canopy_env.user_file.read_text() == user
    assert canopy_env.private_file.read_text() == (
        '[capacity]\nrepo_slots = {repo = 5, other = 4}\n\n[trust]\ntrusted_reviewers = ["alice", "bob"]\n'
    )
    assert canopy_env.private_file.stat().st_mode & 0o777 == 0o600
    assert not canopy_env.private_file.with_name("config.toml.bak").exists()  # nothing was there to keep
    found = settings(c)
    assert key(found, "capacity.max_workers")["source"] == "user"
    assert key(found, "capacity.repo_slots")["source"] == "private"


def test_a_save_that_changes_nothing_writes_nothing_and_asks_for_no_reload(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    reload = reread.Reload()
    c, headers = signed_in_client(ctx, reload)
    before = canopy_env.private_file.stat().st_mtime_ns

    saved = save(c, headers, {"capacity.max_workers": 2}).json()

    assert saved["changed"] == []
    assert saved["reload"] is None
    assert not reload.requested
    assert canopy_env.private_file.stat().st_mtime_ns == before
    canopy_env.private_file.unlink()
    assert save(c, headers, {"capacity.max_workers": 2}).json()["changed"] == []
    assert not canopy_env.private_file.exists()  # not made for nothing


def test_a_save_keeps_the_files_mode(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    canopy_env.private_file.chmod(0o640)
    c, headers = signed_in_client(ctx)

    assert save(c, headers, {"capacity.max_chores": 2}).status_code == 200

    assert canopy_env.private_file.stat().st_mode & 0o777 == 0o640
    assert [p.name for p in canopy_env.state_dir.iterdir() if p.name.endswith(".tmp")] == []


def test_each_refusal_leaves_the_files_as_they_were(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    reload = reread.Reload()
    c, headers = signed_in_client(ctx, reload)
    cases: tuple[tuple[dict[str, object], str], ...] = (
        ({"runtime.worker_cmd": "sh -c {prompt}"}, "not_editable"),
        ({"serve.port": 9000}, "not_editable"),
        ({"capacity": {"max_workers": 3}}, "not_editable"),
        ({"retention.run_files_days": 6}, "past_bound"),
        ({"retention.journal_days": 29}, "past_bound"),
        ({"trust.trusted_reviewers": ["alice", ""]}, "config_invalid"),
        ({"capacity.max_workers": -1}, "config_invalid"),
        ({"capacity.max_workers": "many"}, "config_invalid"),
        ({"capacity.max_workers": True}, "config_invalid"),
        ({"policy.stacking": "always"}, "config_invalid"),
        ({"policy.planner_may_approve": "never"}, "config_invalid"),
        ({"runtime.review_timeout_minutes": 0}, "config_invalid"),
        ({"capacity.slots_per_repo": None}, "config_invalid"),
        ({"spend.monthly_budget_usd": 0}, "config_invalid"),
        ({"spend.monthly_budget_usd": None}, "config_invalid"),
    )
    for changes, guard in cases:
        assert refused(save(c, headers, changes)).startswith(f"{guard}: "), changes
        assert canopy_env.private_file.read_text() == COMMENTED
        assert canopy_env.user_file.read_text() == user_toml(canopy_env.runtime)
    assert f"set less in {canopy_env.private_file}" in refused(save(c, headers, {"retention.run_files_days": 6}))
    assert not reload.requested
    assert [p.name for p in canopy_env.state_dir.iterdir() if p.name.endswith(".tmp")] == []


def test_the_loader_s_message_names_the_private_file_not_the_copy_it_checked(
    ctx: Context,
    canopy_env: CanopyEnv,
) -> None:
    c, headers = signed_in_client(ctx)

    reason = refused(save(c, headers, {"capacity.max_workers": "many"}))

    assert f"{canopy_env.private_file}: capacity.max_workers" in reason
    assert ".tmp" not in reason


def test_a_trust_setting_moves_either_way(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED.replace("rebase = false", "rebase = true\ncommit_trailer = false"))
    c, headers = signed_in_client(ctx)

    saved = save(
        c,
        headers,
        {
            "trust.rebase": False,
            "trust.commit_trailer": True,
            "policy.stacking": "never",
            "trust.trusted_reviewers": [],
        },
    ).json()

    assert {(c["name"], json.dumps(c["new"])) for c in saved["changed"]} == {
        ("trust.rebase", "false"),
        ("trust.commit_trailer", "true"),
        ("policy.stacking", '"never"'),
        ("trust.trusted_reviewers", "[]"),
    }
    loosened = save(
        c,
        headers,
        {"trust.rebase": True, "trust.commit_trailer": False, "policy.stacking": "auto"},
    )
    assert loosened.status_code == 200, loosened.text
    assert key(settings(c), "trust.rebase")["value"] is True


def test_a_list_gains_and_loses_names_in_place_keeping_its_comments(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    c, headers = signed_in_client(ctx)

    saved = save(
        c,
        headers,
        {"trust.trusted_reviewers": ["alice", "carol"], "trust.authorized_repliers": ["me"]},
    )

    assert saved.status_code == 200, saved.text
    text = canopy_env.private_file.read_text()
    assert '"alice",  # reviews everything' in text
    assert "lint-bot" not in text
    found = settings(c)
    assert key(found, "trust.trusted_reviewers")["value"] == ["alice", "carol"]
    assert key(found, "trust.authorized_repliers")["value"] == ["me"]
    # A new order is the list written whole.
    assert save(c, headers, {"trust.trusted_reviewers": ["carol", "alice"]}).status_code == 200
    assert key(settings(c), "trust.trusted_reviewers")["value"] == ["carol", "alice"]


def test_each_choice_lists_every_value_the_loader_takes() -> None:
    """A choice the loader gained would not be offered, and one it lost offered for nothing."""
    for editable in config_edit.EDITABLE:
        if not editable.choices:
            continue
        annotation = config.SPECS[editable.name].field.annotation
        # A `type` alias of a Literal, as `sessions.search`'s is, names its values a step down.
        annotation = getattr(annotation, "__value__", annotation)
        if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
            values = {str(member.value) for member in annotation}
        else:
            values = {str(v) for v in get_args(annotation)}
        assert set(editable.choices) == values, editable.name


def test_a_choice_and_a_count_move_either_way(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(
        COMMENTED.replace(
            "rebase = false",
            'rebase = false\nreview_replies = "post"\nmax_flaky_kicks = 2\n\n[policy]\nplanner_may_approve = "lenient"',
        ),
    )
    c, headers = signed_in_client(ctx)

    saved = save(
        c,
        headers,
        {
            "policy.planner_may_approve": "normal",
            "policy.plan": "approve",
            "policy.feedback_plan": "approve",
            "trust.review_replies": "approve",
            "trust.max_flaky_kicks": 1,
        },
    ).json()

    assert {(c["name"], json.dumps(c["new"])) for c in saved["changed"]} == {
        ("policy.planner_may_approve", '"normal"'),
        ("policy.plan", '"approve"'),
        ("policy.feedback_plan", '"approve"'),
        ("trust.review_replies", '"approve"'),
        ("trust.max_flaky_kicks", "1"),
    }
    back = save(
        c,
        headers,
        {
            "policy.planner_may_approve": "lenient",
            "policy.plan": "off",
            "policy.feedback_plan": "off",
            "trust.review_replies": "post",
            "trust.max_flaky_kicks": 5,
        },
    )
    assert back.status_code == 200, back.text
    assert key(settings(c), "trust.max_flaky_kicks")["value"] == 5


def test_a_limit_has_no_bound_of_the_page_s_own(ctx: Context, canopy_env: CanopyEnv) -> None:
    """A count raised and a pace lowered past where the page once stopped them are saved, as the file takes them."""
    canopy_env.write_private(COMMENTED)
    c, headers = signed_in_client(ctx)

    saved = save(
        c,
        headers,
        {
            "capacity.max_workers": 64,
            "capacity.repo_slots": {"repo": 40},
            "policy.max_resume_attempts": 25,
            "loop.interval_minutes": 1,
            "policy.ci_cooldown_minutes": 0,
            "runtime.worker_timeout_minutes": 600,
            "spend.monthly_budget_usd": 50000,
        },
    )

    assert saved.status_code == 200, saved.text
    found = settings(c)
    assert key(found, "capacity.max_workers")["value"] == 64
    assert key(found, "capacity.repo_slots")["value"] == {"repo": 40}
    assert key(found, "loop.interval_minutes")["value"] == 1
    assert "max_workers = 64  # raise when the fans allow" in canopy_env.private_file.read_text()
    # The loader's own rules still hold.
    assert refused(save(c, headers, {"capacity.max_workers": -1})).startswith("config_invalid: ")


def test_a_pool_s_upkeep_is_saved_in_its_own_table_and_its_switch_goes_either_way(
    ctx: Context,
    canopy_env: CanopyEnv,
) -> None:
    """The maintenance switch turns off and back on, and the counts beside it take what the loader does."""
    canopy_env.write_private(COMMENTED)
    c, headers = signed_in_client(ctx)
    assert key(settings(c), "pools.git_maintenance") == {
        "name": "pools.git_maintenance",
        "value": True,
        "source": "default",
        "bound": None,
        "forever_at_zero": False,
        "choices": [],
        "default": True,
    }

    saved = save(
        c,
        headers,
        {
            "pools.git_maintenance": False,
            "pools.git_max_packs": 20,
            "pools.git_max_loose": 5000,
            "pools.git_every_hours": 6,
            "pools.idle_after_days": 1,
            "pools.idle_timeout_minutes": 90,
        },
    )

    assert saved.status_code == 200, saved.text
    text = canopy_env.private_file.read_text()
    assert text.startswith(COMMENTED)
    assert "[pools]" in text
    assert "git_maintenance = false" in text
    found = settings(c)
    assert key(found, "pools.git_every_hours")["value"] == 6
    assert key(found, "pools.idle_timeout_minutes")["value"] == 90
    assert save(c, headers, {"pools.git_maintenance": True}).status_code == 200
    assert key(settings(c), "pools.git_maintenance")["value"] is True
    # The loader's own rules still hold, and no other key of the table is the page's to set.
    assert refused(save(c, headers, {"pools.git_every_hours": 0})).startswith("config_invalid: ")
    assert refused(save(c, headers, {"pools.backend": "canopy"})).startswith("not_editable: ")


def test_what_canopy_remembers_and_sends_moves_either_way(ctx: Context, canopy_env: CanopyEnv) -> None:
    """A memory tier, session search, an artifact list, and the plan archive's extras are each set as asked."""
    canopy_env.write_private(
        COMMENTED
        + '\n[memory]\nticket_notes = "use"\n\n[sessions]\nsearch = "text"\n'
        + '\n[artifacts]\nauthorized_authors = ["me", "you"]\n',
    )
    c, headers = signed_in_client(ctx)
    assert key(settings(c), "memory.ticket_notes")["choices"] == ["use", "record", "off"]

    saved = save(
        c,
        headers,
        {
            "memory.ticket_notes": "record",
            "sessions.search": "titles",
            "artifacts.authorized_authors": ["me"],
            "paths.plan_archive_prompts": False,
        },
    )

    assert saved.status_code == 200, saved.text
    text = canopy_env.private_file.read_text()
    assert 'ticket_notes = "record"' in text
    assert 'authorized_authors = ["me"]' in text
    assert "plan_archive_prompts = false" in text
    back = save(
        c,
        headers,
        {
            "memory.ticket_notes": "use",
            "memory.proposals": "record",
            "sessions.search": "text",
            "artifacts.authorized_authors": ["me", "you"],
            "paths.plan_archive_prompts": True,
            "paths.plan_archive_conversations": True,
        },
    )
    assert back.status_code == 200, back.text
    found = settings(c)
    assert key(found, "artifacts.authorized_authors")["value"] == ["me", "you"]
    assert key(found, "paths.plan_archive_conversations")["value"] is True
    # The loader's own rules still hold for a name it does not know.
    assert refused(save(c, headers, {"artifacts.publish_roles": ["nobody"]})).startswith("config_invalid: ")


def test_the_log_s_rotation_keeps_its_defaults_as_floors_and_the_other_switches_and_paces_move_freely(
    ctx: Context,
    canopy_env: CanopyEnv,
) -> None:
    """The page keeps more log, or all of it, never less than stock; a review switch and the archive's pace move."""
    canopy_env.write_private(COMMENTED)
    c, headers = signed_in_client(ctx)
    assert key(settings(c), "retention.log_keep")["bound"] == 3

    assert refused(save(c, headers, {"retention.log_max_mib": 10})).startswith("past_bound: ")
    assert refused(save(c, headers, {"retention.log_keep": 1})).startswith("past_bound: ")
    saved = save(
        c,
        headers,
        {
            "retention.log_max_mib": 200,
            "retention.log_keep": 0,
            "review.agent_prs": True,
            "paths.plan_archive_every_minutes": 30,
        },
    )

    assert saved.status_code == 200, saved.text
    found = settings(c)
    assert key(found, "retention.log_keep")["value"] == 0
    assert key(found, "paths.plan_archive_every_minutes")["value"] == 30
    assert key(found, "review.agent_prs")["value"] is True
    assert save(c, headers, {"review.agent_prs": False}).status_code == 200
    assert key(settings(c), "review.agent_prs")["value"] is False


def test_a_monthly_budget_may_be_set_raised_and_lowered(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    c, headers = signed_in_client(ctx)
    assert key(settings(c), "spend.monthly_budget_usd") == {
        "name": "spend.monthly_budget_usd",
        "value": None,
        "source": "default",
        "bound": None,
        "forever_at_zero": False,
        "choices": [],
        "default": None,
    }

    assert save(c, headers, {"spend.monthly_budget_usd": 300}).status_code == 200
    assert canopy_env.private_file.read_text().endswith("\n[spend]\nmonthly_budget_usd = 300\n")
    assert save(c, headers, {"spend.monthly_budget_usd": 10000}).status_code == 200
    assert save(c, headers, {"spend.monthly_budget_usd": 50}).status_code == 200
    assert key(settings(c), "spend.monthly_budget_usd")["value"] == 50
    assert canopy_env.private_file.read_text().startswith(COMMENTED)


def test_a_retention_may_be_lengthened_shortened_to_its_floor_or_kept_forever(
    ctx: Context,
    canopy_env: CanopyEnv,
) -> None:
    """A retention shortens to its floor and no further, 0 keeps forever, and from forever only to days within it."""
    canopy_env.write_private(COMMENTED + "\n[retention]\njournal_days = 10\n")
    c, headers = signed_in_client(ctx)
    assert key(settings(c), "retention.run_files_days") == {
        "name": "retention.run_files_days",
        "value": 30,
        "source": "default",
        "bound": 7,
        "forever_at_zero": True,
        "choices": [],
        "default": 30,
    }

    assert save(c, headers, {"retention.run_files_days": 7}).status_code == 200
    assert refused(save(c, headers, {"retention.run_files_days": 6})).startswith("past_bound: ")
    assert save(c, headers, {"retention.run_files_days": 0}).status_code == 200
    # From forever, any count of days is shorter: only one within the floor.
    assert refused(save(c, headers, {"retention.run_files_days": 3})).startswith("past_bound: ")
    assert save(c, headers, {"retention.run_files_days": 60}).status_code == 200
    # The file set the journal's below its floor: the page may lengthen it, or keep it forever, but not shorten it.
    assert refused(save(c, headers, {"retention.journal_days": 9})).startswith("past_bound: ")
    assert save(c, headers, {"retention.journal_days": 12}).status_code == 200
    assert save(c, headers, {"retention.journal_days": 0}).status_code == 200
    text = canopy_env.private_file.read_text()
    assert text.startswith(COMMENTED)
    assert "journal_days = 0" in text
    assert "run_files_days = 60" in text


def test_the_paces_of_the_tracker_the_connectors_and_reviews_are_saved_in_their_own_tables(
    ctx: Context,
    canopy_env: CanopyEnv,
) -> None:
    """A key outside `capacity`, `policy`, `loop`, and `trust` is written to its own table, under the loader's rules."""
    canopy_env.write_private(COMMENTED)
    c, headers = signed_in_client(ctx)

    saved = save(
        c,
        headers,
        {
            "tracker.query_every_minutes": 30,
            "connect.every_minutes": 5,
            "connect.max_age_minutes": 60,
            "review.settle_minutes": 15,
            "policy.feedback_ci_wait_minutes": 10,
            "policy.max_epic_tickets": 12,
            "runtime.setup_timeout_minutes": 45,
        },
    )

    assert saved.status_code == 200, saved.text
    found = settings(c)
    assert key(found, "tracker.query_every_minutes")["value"] == 30
    assert key(found, "connect.max_age_minutes")["value"] == 60
    assert key(found, "review.settle_minutes")["source"] == "private"
    assert canopy_env.private_file.read_text().startswith(COMMENTED)
    assert save(c, headers, {"tracker.query_every_minutes": 0, "review.settle_minutes": 0}).status_code == 200
    # The loader's own rule between two keys holds: an observation is stale no sooner than the connectors poll.
    assert refused(save(c, headers, {"connect.every_minutes": 90})).startswith("config_invalid: ")


def test_the_budget_s_alerts_are_set_whole_to_anything_the_loader_takes(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    c, headers = signed_in_client(ctx)
    assert key(settings(c), "spend.budget_alerts") == {
        "name": "spend.budget_alerts",
        "value": [],
        "source": "default",
        "bound": None,
        "forever_at_zero": False,
        "choices": [],
        "default": [],
    }

    assert save(c, headers, {"spend.budget_alerts": [80, 50]}).status_code == 200
    assert "budget_alerts = [80, 50]" in canopy_env.private_file.read_text()
    # Entries added and dropped alike: the 100% alert is sent whatever the list holds.
    assert save(c, headers, {"spend.budget_alerts": [150]}).status_code == 200
    assert key(settings(c), "spend.budget_alerts")["value"] == [150]
    assert save(c, headers, {"spend.budget_alerts": []}).status_code == 200
    for bad in ([0], [1001], [50, 50], list(range(1, 12)), ["half"]):
        assert refused(save(c, headers, {"spend.budget_alerts": bad})).startswith("config_invalid: "), bad
    assert canopy_env.private_file.read_text().startswith(COMMENTED)


def test_a_save_on_a_stale_hash_is_refused(ctx: Context, canopy_env: CanopyEnv) -> None:
    c, headers = signed_in_client(ctx)
    read = read_hash(c)
    canopy_env.write_private("# edited by hand\n")

    assert refused(save(c, headers, {"capacity.max_workers": 3}, read)).startswith("stale: ")
    assert canopy_env.private_file.read_text() == "# edited by hand\n"


def test_two_saves_on_one_hash_cannot_both_pass(ctx: Context, canopy_env: CanopyEnv) -> None:
    c, headers = signed_in_client(ctx)
    read = read_hash(c)
    first_holds = threading.Event()
    let_go = threading.Event()
    reads: list[Path] = []
    real = config_edit._read_own  # noqa: SLF001  (the first save is held inside the lock, past its hash check)

    def slow(path: Path) -> tuple[bytes, int | None]:
        reads.append(path)
        found = real(path)
        if len(reads) == 1:
            first_holds.set()
            assert let_go.wait(10)
        return found

    answers: dict[str, httpx2.Response] = {}

    def saving(name: str, workers: int) -> threading.Thread:
        thread = threading.Thread(
            target=lambda: answers.update({name: save(c, headers, {"capacity.max_workers": workers}, read)}),
        )
        thread.start()
        return thread

    with mock.patch.object(config_edit, "_read_own", autospec=True, side_effect=slow):
        first = saving("first", 3)
        assert first_holds.wait(10)
        second = saving("second", 4)
        second.join(0.5)
        assert second.is_alive()
        assert len(reads) == 1  # the second waits for the lock before it reads the file
        let_go.set()
        first.join(10)
        second.join(10)

    assert answers["first"].status_code == 200, answers["first"].text
    assert refused(answers["second"]).startswith("stale: ")
    assert "max_workers = 3" in canopy_env.private_file.read_text()


def test_a_symlinked_private_file_is_refused(ctx: Context, canopy_env: CanopyEnv, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere.toml"
    elsewhere.write_text(COMMENTED)
    c, headers = signed_in_client(ctx)
    canopy_env.private_file.symlink_to(elsewhere)

    # The page cannot read the files to get a hash now, so the save carries the one the target would have.
    reason = refused(save(c, headers, {"capacity.max_workers": 3}, config_edit.digest(COMMENTED.encode())))

    assert reason.startswith("unsafe_file: ")
    assert elsewhere.read_text() == COMMENTED
    assert canopy_env.private_file.is_symlink()


def test_a_save_inside_a_run_is_refused(ctx: Context, canopy_env: CanopyEnv) -> None:
    c, headers = signed_in_client(ctx)

    with mock.patch.dict(os.environ, {conversation.RUN_ID_ENV: "7"}):
        assert refused(save(c, headers, {"capacity.max_workers": 3})).startswith("inside_run: ")
    assert not canopy_env.private_file.exists()


def test_a_save_says_every_still_sets_the_pace(ctx: Context, canopy_env: CanopyEnv) -> None:
    c, headers = signed_in_client(ctx, every=3)

    assert settings(c)["every"] == 3
    saved = save(c, headers, {"loop.interval_minutes": 30}).json()
    assert saved["every"] == 3
    assert saved["changed"] == [{"name": "loop.interval_minutes", "old": 15, "new": 30}]
    assert canopy_env.private_file.read_text() == "[loop]\ninterval_minutes = 30\n"


def test_a_section_written_as_an_inline_table_is_edited_in_place(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private("capacity = { max_workers = 3, max_chores = 2 }\n")
    c, headers = signed_in_client(ctx)

    saved = save(c, headers, {"capacity.max_workers": 4}).json()

    assert saved["changed"] == [{"name": "capacity.max_workers", "old": 3, "new": 4}]
    assert canopy_env.private_file.read_text() == "capacity = { max_workers = 4, max_chores = 2 }\n"


def test_a_save_keeps_the_file_as_it_was_beside_it(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(COMMENTED)
    canopy_env.private_file.chmod(0o600)
    c, headers = signed_in_client(ctx)
    backup = canopy_env.private_file.with_name("config.toml.bak")

    assert save(c, headers, {"capacity.max_workers": 3}).status_code == 200
    assert backup.read_text() == COMMENTED
    assert backup.stat().st_mode & 0o777 == 0o600

    written = canopy_env.private_file.read_text()
    assert save(c, headers, {"capacity.max_workers": 4}).status_code == 200
    assert backup.read_text() == written  # the last save's, not the first


def test_a_symlinked_backup_is_refused(ctx: Context, canopy_env: CanopyEnv, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    canopy_env.write_private(COMMENTED)
    canopy_env.private_file.with_name("config.toml.bak").symlink_to(elsewhere)
    c, headers = signed_in_client(ctx)

    assert refused(save(c, headers, {"capacity.max_workers": 3})).startswith("unsafe_file: ")
    assert not elsewhere.exists()
    assert canopy_env.private_file.read_text() == COMMENTED


def test_a_file_that_would_not_write_back_exactly_is_refused(ctx: Context, canopy_env: CanopyEnv) -> None:
    c, headers = signed_in_client(ctx)
    real = tomlkit.dumps

    def lossy(data: Mapping[str, object], sort_keys: bool = False) -> str:  # noqa: FBT001, FBT002  (tomlkit's own signature)
        return real(data, sort_keys=sort_keys).replace("# ", "#")

    canopy_env.write_private("# a comment tomlkit would change\n")
    with mock.patch.object(tomlkit, "dumps", autospec=True, side_effect=lossy):
        assert refused(save(c, headers, {"capacity.max_workers": 3})).startswith("not_roundtrip: ")
    assert canopy_env.private_file.read_text() == "# a comment tomlkit would change\n"


def lists(state: Path, *models: str, variants: Mapping[str, list[str]] | None = None) -> None:
    """Have the fake runtime list `models` from now on, each with the `variants` named for it."""
    state.write_text(json.dumps({"models": list(models), "variants": dict(variants or {})}))


def choose(c: TestClient, headers: dict[str, str], agent: str, model: str | None) -> httpx2.Response:
    return c.put(f"/api/config/models/{agent}", json={"model": model}, headers=headers)


def test_choosing_an_agents_model_writes_runtime_models_in_the_private_file_and_asks_for_a_reload(
    ctx: Context,
    canopy_env: CanopyEnv,
    opencode_state: Path,
) -> None:
    lists(opencode_state, "acme/fake-model-1", "acme/fake-model-2", variants={"acme/fake-model-2": ["high"]})
    canopy_env.write_private(COMMENTED)
    reload = reread.Reload()
    c, headers = signed_in_client(ctx, reload)
    assert c.put("/api/config/models/worker", json={"model": "acme/fake-model-1"}).status_code == 403

    saved = choose(c, headers, "reviewer", "acme/fake-model-2@high")

    assert saved.status_code == 200, saved.text
    found = saved.json()
    assert found["agent"] == {"agent": "reviewer", "model": "acme/fake-model-2", "variant": "high", "source": "config"}
    assert (found["changed"], found["reload_refused"], found["reload"]["after_tick"]) == (True, None, False)
    # The reload names every key the private file changed since the loop read it, the model's among them.
    assert "runtime.models" in found["reload"]["changed"]
    assert reload.requested
    # Every line the operator wrote stays, and the table is added under them.
    added = '\n[runtime.models]\nreviewer = "acme/fake-model-2@high"\n'
    assert canopy_env.private_file.read_text() == COMMENTED + added
    assert Path(f"{canopy_env.private_file}.bak").read_text() == COMMENTED
    assert canopy_env.user_file.read_text() == user_toml(canopy_env.runtime)

    # A second role joins the table; the same choice again writes nothing and asks for no reload.
    assert choose(c, headers, "worker", "acme/fake-model-1").json()["changed"] is True
    worker = 'worker = "acme/fake-model-1"\n'
    assert canopy_env.private_file.read_text() == COMMENTED + added + worker
    reload.requested = False
    again = choose(c, headers, "worker", "acme/fake-model-1").json()
    assert (again["changed"], again["reload"], reload.requested) == (False, None, False)

    # Cleared, the role's key is dropped: the runtime's default.
    cleared = choose(c, headers, "reviewer", None).json()
    assert cleared["agent"] == {"agent": "reviewer", "model": None, "variant": None, "source": "default"}
    assert canopy_env.private_file.read_text() == COMMENTED + "\n[runtime.models]\n" + worker


def test_a_model_chosen_over_the_user_files_keeps_its_other_roles_for_this_workspace(
    ctx: Context,
    canopy_env: CanopyEnv,
    opencode_state: Path,
) -> None:
    """`runtime.models` is one key: the private file's table shadows the user file's whole, so it starts from it."""
    lists(opencode_state, "acme/fake-model-1", "acme/fake-model-2")
    models = {"worker": "acme/fake-model-1", "chore": "acme/fake-model-2"}
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": models}})
    user = canopy_env.user_file.read_text()
    c, headers = signed_in_client(ctx)

    assert choose(c, headers, "worker", None).json()["changed"] is True

    assert canopy_env.user_file.read_text() == user
    assert canopy_env.private_file.read_text() == '[runtime.models]\nchore = "acme/fake-model-2"\n'
    assert config.load(canopy_env.root, canopy_env.user_file).runtime.models == {"chore": "acme/fake-model-2"}
    assert stat_mode(canopy_env.private_file) == 0o600


def test_a_model_the_runtime_does_not_list_is_refused_and_nothing_is_written(
    ctx: Context,
    canopy_env: CanopyEnv,
    opencode_state: Path,
) -> None:
    lists(opencode_state, "acme/fake-model-1", variants={"acme/fake-model-1": ["high"]})
    reload = reread.Reload()
    c, headers = signed_in_client(ctx, reload)

    assert refused(choose(c, headers, "worker", "acme/gone")).startswith("unknown_model: ")
    assert refused(choose(c, headers, "worker", "acme/fake-model-1@max")).startswith("unknown_model: ")
    # No agent of canopy's, so no key of the table: refused before anything is read.
    assert choose(c, headers, "janitor", "acme/fake-model-1").status_code == 422
    with mock.patch.dict(os.environ, {conversation.RUN_ID_ENV: "7"}):
        assert refused(choose(c, headers, "worker", "acme/fake-model-1")).startswith("inside_run: ")
    assert not canopy_env.private_file.exists()
    assert not reload.requested


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777
