"""The settings each tick runs under, kept once per digest (DESIGN §11)."""

import hashlib
import json

from canopy.core import config, effective_config, records, sql
from canopy.core.context import Context
from tests.conftest import CanopyEnv


def test_the_models_sit_beside_what_config_show_lists_and_text_commands_and_paths_are_left_out(
    canopy_env: CanopyEnv,
) -> None:
    """Each key sits under its section, a chore's under its name, and no command, path, or text is kept."""
    canopy_env.configure(
        canopy_env.private_file,
        {
            "connect": {"every_minutes": 3},
            "runtime": {"setup_cmd": "make setup TOKEN=s3cret", "models": {"worker": "acme/fake-model-1"}},
            "chores": {
                "build-health": {"prompt": "~/chores/build-health.md", "every_minutes": 60, "model": "acme/fake-2"},
            },
        },
    )
    kept = effective_config.kept(config.load(canopy_env.root, canopy_env.user_file))
    text = json.dumps(kept)
    assert "s3cret" not in text
    assert "build-health.md" not in text
    assert kept["connect"] == {"every_minutes": 3, "max_age_minutes": 30, "reuse_poll_seconds": 60}
    runtime = kept["runtime"]
    assert isinstance(runtime, dict)
    assert runtime["models"] == {"worker": "acme/fake-model-1"}
    assert "setup_cmd" not in runtime
    assert "worker_cmd" not in runtime
    chores = kept["chores"]
    assert isinstance(chores, dict)
    chore = chores["build-health"]
    assert isinstance(chore, dict)
    assert (chore["every_minutes"], chore["model"]) == (60, "acme/fake-2")
    assert "prompt" not in chore


def test_the_same_settings_are_kept_once_and_a_change_keeps_another(canopy_env: CanopyEnv, ctx: Context) -> None:
    """A digest names its settings: recording them again adds nothing, and a changed setting is a new row."""
    conn = ctx.conn
    first = effective_config.record(conn, ctx.config)
    assert effective_config.record(conn, ctx.config) == first
    canopy_env.configure(canopy_env.private_file, {"connect": {"every_minutes": 3}})
    changed = effective_config.record(conn, config.load(canopy_env.root, canopy_env.user_file))
    assert changed != first
    found = {c.digest: c.settings for c in records.select(records.EffectiveConfig).all(conn)}
    assert set(found) == {first, changed}
    assert all(hashlib.sha256(text.encode()).hexdigest() == digest for digest, text in found.items())
    every = sql.select("json_extract(settings, '$.connect.every_minutes')").from_("effective_configs")
    assert records.fetch_value(conn, int, every.where("digest = ?", changed)) == 3
