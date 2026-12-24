"""`runtime.models`: each agent's model, the operator's choice alone, and the templates that would override it."""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final
from unittest import mock

import pytest

from canopy.core import agent_models, config, db, model_limits
from canopy.core.config import ConfigError
from canopy.infra import procs, resources
from canopy.runtime import agents
from canopy.runtime.agents import Model
from canopy.runtime.implementation import Version
from canopy.runtime.report import ModelList
from tests.canopy.helpers import listed, lists_asked, model_list, untimed
from tests.conftest import CanopyEnv, Journals

MODEL: Final = "acme/fake-model-1"
OTHER: Final = "acme/fake-model-2"


def test_each_role_chooses_for_its_agents(canopy_env: CanopyEnv) -> None:
    models = {"worker": MODEL, "planner": "acme/plan-2", "reviewer": "other/review-3"}
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": models}})
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    assert cfg.runtime.models == models
    # A worker is the public or the private one: a task's run is the private one.
    assert agent_models.by_agent(cfg.runtime.models) == {
        agents.WORKER: Model(MODEL),
        agents.PRIVATE_WORKER: Model(MODEL),
        agents.PLANNER: Model("acme/plan-2"),
        agents.REVIEWER: Model("other/review-3"),
    }


@pytest.mark.parametrize(
    ("value", "model"),
    [
        ("acme/model-a", Model("acme/model-a")),
        ("acme/model-a@high", Model("acme/model-a", "high")),
        ("openrouter/vendor/model-a@max", Model("openrouter/vendor/model-a", "max")),
        # A model whose own id holds an `@`, as a dated one does: a variant starts with a letter.
        ("vertex/model-a@20250101", Model("vertex/model-a@20250101")),
        ("vertex/model-a@20250101@low", Model("vertex/model-a@20250101", "low")),
    ],
)
def test_a_variant_is_what_follows_the_last_at_when_it_starts_with_a_letter(value: str, model: Model) -> None:
    assert agent_models.parse(value) == model
    assert model.name == value


def test_a_variant_is_chosen_with_its_model(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": {"reviewer": "acme/model-a@high"}}})
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    assert agent_models.by_agent(cfg.runtime.models) == {agents.REVIEWER: Model("acme/model-a", "high")}


@pytest.mark.parametrize(
    ("models", "error"),
    [
        ({"tester": MODEL}, "runtime.models[tester]: Value error, 'tester' is not an agent runtime.models chooses"),
        ({"worker": "claude"}, "runtime.models[worker]: Value error, 'claude' must be a model as OpenCode names it"),
        ({"worker": 'acme/x" injected'}, "runtime.models[worker]: Value error"),
        # Nothing that would end the commit trailer's name, or the backticks a prompt quotes it in.
        ({"worker": "acme/x`y"}, "runtime.models[worker]: Value error"),
        ({"worker": "acme/x <y@z>"}, "runtime.models[worker]: Value error"),
        ({"worker": ""}, "runtime.models[worker]: Value error"),
        ({"worker": "acme@high"}, "runtime.models[worker]: Value error"),
        ({"worker": "acme/x@hi gh"}, "runtime.models[worker]: Value error"),
    ],
)
def test_an_unknown_agent_or_a_model_canopy_cannot_render_is_refused(
    canopy_env: CanopyEnv,
    models: dict[str, str],
    error: str,
) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"models": models}})
    with pytest.raises(ConfigError, match=re.escape(error)):
        config.load(canopy_env.root, canopy_env.user_file)


def test_the_models_are_private(canopy_env: CanopyEnv) -> None:
    """A shared workspace file cannot choose what the operator's spend buys (TRUST_MODEL T7)."""
    canopy_env.configure(canopy_env.shared_file, {"runtime": {"models": {"worker": MODEL}}})
    with pytest.raises(ConfigError, match=r"runtime\.models is private and cannot be set in the workspace file"):
        config.load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("key", "value", "role"),
    [
        (
            "overseer_cmd",
            "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-overseer -m a/b",
            "overseer",
        ),
        (
            "worker_cmd",
            "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-worker --format json --model a/b",
            "worker",
        ),
        (
            "private_worker_cmd",
            (
                "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-worker-private --format json "
                "--model=a/b"
            ),
            "worker",
        ),
        (
            "plan_cmd",
            "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-planner --format json -m a/b",
            "planner",
        ),
        (
            "review_cmd",
            "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-reviewer --format json -m a/b",
            "reviewer",
        ),
        (
            "chore_cmd",
            "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-chore --format json --model a/b",
            "chore",
        ),
        (
            "review_cmd",
            (
                "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-reviewer --format json "
                "--variant high"
            ),
            "reviewer",
        ),
        ("worker_cmd_prefix", "wrap --model a/b --", "worker or runtime.models.planner"),
        ("worker_cmd_suffix", "-m a/b", "worker or runtime.models.planner"),
        ("worker_cmd_suffix", "--variant=max", "worker or runtime.models.planner"),
    ],
)
def test_a_template_prefix_or_suffix_that_passes_a_model_is_refused(
    canopy_env: CanopyEnv,
    key: str,
    value: str,
    role: str,
) -> None:
    """A model or variant on the command line beats the one in the agent's definition (DESIGN §13).

    So the run would record one and run on another. The error names the key to set instead.
    """
    canopy_env.configure(canopy_env.user_file, {"runtime": {key: value}})
    with pytest.raises(ConfigError) as e:
        config.load(canopy_env.root, canopy_env.user_file)
    assert f"runtime.{key}: Value error, must not pass a model" in str(e.value)
    assert f"Set runtime.models.{role} instead" in str(e.value)


def test_a_wrapper_may_take_a_short_option_of_its_own(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"worker_cmd_prefix": "python3 -m mywrapper --"}})
    assert config.load(canopy_env.root, canopy_env.user_file).runtime.worker_cmd_prefix == "python3 -m mywrapper --"


@pytest.mark.parametrize(
    ("template", "model"),
    [
        (
            "env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent canopy-worker --format json {prompt}",
            Model(MODEL),
        ),
        (
            "env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent canopy-worker-private --format json {prompt}",
            Model(MODEL),
        ),
        ("env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent canopy-planner --format json {prompt}", None),
        # The operator's own agent: its model is the runtime's choice, not canopy's.
        ("env OPENCODE_CONFIG_DIR={definitions_dir} agent run --agent my-agent {prompt}", None),
    ],
)
def test_a_template_asks_for_the_model_of_the_agent_it_runs(template: str, model: Model | None) -> None:
    assert agent_models.of_template({"worker": MODEL}, template) == model


def test_a_listed_model_passes_the_check(opencode_state: Path, tmp_path: Path) -> None:
    opencode_state.write_text(json.dumps({"models": [MODEL]}))
    agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=Version.ONE)


def test_a_check_keeps_the_window_of_each_model_the_list_gives_one_for(
    opencode_state: Path,
    tmp_path: Path,
    journals: Journals,
) -> None:
    """A run records the window its model was listed with, not a later listing's (DESIGN §13)."""
    conn = journals.open(tmp_path / db.DB_FILE_NAME)
    db.migrate(conn, resources.migrations_dir())
    limits = {MODEL: {"context": 128000, "input": 64000, "output": 16000}, OTHER: {"context": 200000}}
    opencode_state.write_text(json.dumps({"models": [MODEL, OTHER, "acme/limitless"], "limits": limits}))
    agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=Version.TWO, conn=conn)
    kept = model_limits.of_models(conn, [MODEL, OTHER, "acme/limitless"])
    assert {m: (k.input_limit, k.context_limit) for m, k in kept.items()} == {
        MODEL: (64000, 128000),
        OTHER: (None, 200000),
    }
    # With no journal, as a check outside a workspace runs, nothing is kept.
    opencode_state.write_text(json.dumps({"models": [MODEL], "limits": {MODEL: {"context": 8000}}}))
    agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=Version.TWO)
    assert model_limits.of_models(conn, [MODEL])[MODEL].context_limit == 128000


def test_a_variant_is_looked_up_among_its_models_variants(opencode_state: Path, tmp_path: Path) -> None:
    """The runtime drops a variant its model lacks without a word, so canopy looks it up first (DESIGN §13)."""
    opencode_state.write_text(
        json.dumps({"models": ["a plugin says hello", MODEL, OTHER], "variants": {MODEL: ["low", "high"]}}),
    )
    agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL, "high"), version=Version.ONE)
    with pytest.raises(agent_models.ModelError) as missing:
        agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL, "max"), version=Version.ONE)
    assert missing.value.guard == agent_models.MISSING
    expected = f"lists the model {MODEL} chosen in runtime.models but not its variant max (it lists high, low)"
    assert expected in missing.value.reason
    with pytest.raises(agent_models.ModelError, match="it lists none for it"):
        agent_models.check(procs.SubprocessRunner(), tmp_path, Model(OTHER, "high"), version=Version.ONE)


def test_a_model_not_listed_or_a_list_not_read_is_refused(opencode_state: Path, tmp_path: Path) -> None:
    opencode_state.write_text(json.dumps({"models": ["acme/other"]}))
    with pytest.raises(agent_models.ModelError) as missing:
        agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=Version.ONE)
    assert missing.value.guard == agent_models.MISSING
    opencode_state.write_text(json.dumps({"exit": 1}))
    with pytest.raises(agent_models.ModelError) as failed:
        agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=Version.ONE)
    assert failed.value.guard == agent_models.LIST_FAILED
    assert "`opencode models` exited 1" in failed.value.reason
    with pytest.raises(agent_models.ModelError) as failed:
        agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL, "high"), version=Version.ONE)
    assert "`opencode models --verbose` exited 1" in failed.value.reason


@pytest.mark.parametrize("version", list(Version))
def test_a_list_that_fails_once_is_asked_for_again_and_read(
    opencode_state: Path,
    tmp_path: Path,
    version: Version,
) -> None:
    """A list command that exits non-zero often reads the next time, so one failure refuses nothing (DESIGN §13)."""
    listed(opencode_state, MODEL, fails=1, stderr="Error: provider timed out\n")
    agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=version)
    assert lists_asked(opencode_state) == [(model_list(version)[0], str(tmp_path))] * 2


@pytest.mark.parametrize("version", list(Version))
def test_a_list_that_fails_every_time_is_refused_naming_its_attempts_with_the_end_of_its_stderr(
    opencode_state: Path,
    tmp_path: Path,
    version: Version,
) -> None:
    listed(opencode_state, MODEL, fails=3, stderr="starting\nError: provider timed out\n")
    with pytest.raises(agent_models.ModelError) as failed:
        agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=version)
    assert failed.value.guard == agent_models.LIST_FAILED
    error = "`opencode models` exited 1" if version == Version.ONE else "`opencode api model.list` exited 1"
    assert untimed(failed.value.reason) == (
        f"could not look up the model {MODEL} chosen in runtime.models: {error}, the last of 3 attempts, which took "
        "N, N and N seconds. Nothing ran on another model; the work resumes once the list can be read"
    )
    # OpenCode 1's own words, kept apart from canopy's; OpenCode 2's server keeps none, since an error about the
    # config may quote a value of it.
    assert failed.value.stderr == ("starting\nError: provider timed out" if version == Version.ONE else "")
    assert len(lists_asked(opencode_state)) == 3


@pytest.mark.parametrize("version", list(Version))
def test_a_model_missing_from_a_list_that_was_read_is_refused_at_once(
    opencode_state: Path,
    tmp_path: Path,
    version: Version,
) -> None:
    """A list that was read is the runtime's answer: a model missing from it is config's to fix, not a passing fault."""
    listed(opencode_state, OTHER)
    with pytest.raises(agent_models.ModelError) as missing:
        agent_models.check(procs.SubprocessRunner(), tmp_path, Model(MODEL), version=version)
    assert (missing.value.guard, missing.value.stderr) == (agent_models.MISSING, "")
    assert len(lists_asked(opencode_state)) == 1


def test_a_list_that_times_out_is_asked_for_again_after_each_wait_and_one_that_cannot_start_is_not() -> None:
    """The waits between attempts are `RETRY_SECONDS`; a list that cannot start would not start the next time."""
    answers = [
        procs.Result(("opencode", "models"), -9, "", "fetching the catalog\n", timed_out=True),
        procs.Result(("opencode", "models"), 1, "", "Error: auth refresh failed\n"),
        procs.Result(("opencode", "models"), 0, f"{MODEL}\n", ""),
    ]
    runner = mock.create_autospec(procs.SubprocessRunner, instance=True)
    runner.run.side_effect = answers
    with (
        mock.patch.object(agent_models, "RETRY_SECONDS", (5.0, 15.0)),
        mock.patch.object(agent_models.time, "sleep", autospec=True) as slept,
    ):
        agent_models.check(runner, Path("/ws"), Model(MODEL), version=Version.ONE)
    assert slept.call_args_list == [mock.call(5.0), mock.call(15.0)]
    assert runner.run.call_count == 3

    runner.run.side_effect = procs.CommandNotFoundError("opencode")
    with pytest.raises(agent_models.ModelError, match=r"opencode is not on PATH\. Nothing ran"):
        agent_models.check(runner, Path("/ws"), Model(MODEL), version=Version.ONE)
    assert runner.run.call_count == 4


CHORE_CMD: Final = "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-chore --format json {prompt}"
OWN_CMD: Final = "opencode run --agent sentry-triage --format json {prompt}"
#: A command as `canopy chore install` writes one for a chore that comes with its agent.
INSTALLED_CMD: Final = (
    "env OPENCODE_CONFIG_DIR=/ws/.canopy/chore-agents/briefing opencode run --agent canopy-briefing --format json "
    "{prompt}"
)


def chore(**keys: object) -> dict[str, object]:
    """A `[chores.triage]` table, with `keys` added."""
    return {"triage": {"prompt": "~/triage.md", "every_minutes": 60, **keys}}


def test_a_chore_with_a_model_of_its_own_runs_its_own_copy_of_the_chore_agent(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(
        canopy_env.user_file,
        {"runtime": {"models": {"chore": MODEL}}, "chores": chore(model=f"{OTHER}@low")},
    )
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    assert agent_models.by_agent(cfg.runtime.models, {"triage": f"{OTHER}@low"}) == {
        agents.CHORE: Model(MODEL),
        agents.EXPLORATION: Model(MODEL),
        "canopy-chore-triage": Model(OTHER, "low"),
    }
    template = agent_models.chore_template(cfg.runtime.chore_cmd, "triage", f"{OTHER}@low")
    assert "--agent canopy-chore-triage " in template
    assert template.replace("canopy-chore-triage", "canopy-chore") == cfg.runtime.chore_cmd
    # A chore without one runs the chore's agent, on `runtime.models.chore`.
    assert agent_models.chore_template(cfg.runtime.chore_cmd, "triage", None) == cfg.runtime.chore_cmd


@pytest.mark.parametrize(
    ("keys", "error"),
    [
        ({"model": "claude"}, "chores.triage.model: Value error, 'claude' must be a model"),
        # An agent of the operator's own takes its model in its own definition, which canopy does not write.
        ({"model": MODEL, "cmd": OWN_CMD}, "chores.triage: Value error, model needs cmd to run canopy's chore agent"),
        (
            {"model": MODEL, "cmd": "opencode run --agent canopy-chore {prompt}"},
            "chores.triage: Value error, with model, cmd must contain {definitions_dir}",
        ),
        (
            {"model": MODEL, "cmd": f"{CHORE_CMD} --variant high"},
            "chores.triage: Value error, cmd must not pass a model or a variant ('--variant')",
        ),
        # The chore's agent's model is canopy's to choose, `runtime.models.chore`, whether or not it chooses one.
        ({"cmd": f"{CHORE_CMD} -m {MODEL}"}, "Set model in this table instead"),
        # So is the model of the agent installed with a chore.
        ({"cmd": f"{INSTALLED_CMD} -m {MODEL}"}, "Set model in this table instead"),
    ],
)
def test_a_chore_whose_model_and_command_could_disagree_is_refused(
    canopy_env: CanopyEnv,
    keys: Mapping[str, object],
    error: str,
) -> None:
    canopy_env.configure(canopy_env.user_file, {"chores": chore(**keys)})
    with pytest.raises(ConfigError, match=re.escape(error)):
        config.load(canopy_env.root, canopy_env.user_file)


def test_an_agent_of_the_operators_own_may_take_a_model_on_its_command_line(canopy_env: CanopyEnv) -> None:
    """No model is chosen for it, and canopy records what served it from the session, as before."""
    canopy_env.configure(canopy_env.user_file, {"chores": chore(cmd=f"{OWN_CMD} --model {MODEL}")})
    assert config.load(canopy_env.root, canopy_env.user_file).chores["triage"].cmd == f"{OWN_CMD} --model {MODEL}"


def test_a_chore_model_with_a_chore_cmd_that_runs_another_agent_is_refused(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(
        canopy_env.user_file,
        {
            "runtime": {
                "chore_cmd": "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent my-chore --format json",
            },
            "chores": chore(model=MODEL),
        },
    )
    with pytest.raises(ConfigError, match=re.escape("chores.triage.model needs runtime.chore_cmd to run canopy's")):
        config.load(canopy_env.root, canopy_env.user_file)


def test_config_names_each_roles_model_and_each_chores_and_where_it_comes_from(canopy_env: CanopyEnv) -> None:
    """What the settings page shows, read only: a chore running an agent of the operator's own takes no model."""
    canopy_env.configure(
        canopy_env.user_file,
        {
            "runtime": {"models": {"reviewer": f"{OTHER}@high", "chore": MODEL}},
            "chores": {
                **chore(model=f"{OTHER}@low"),
                "deps": {"prompt": "~/deps.md", "every_minutes": 60},
                "sentry": {"prompt": "~/sentry.md", "every_minutes": 60, "cmd": OWN_CMD},
            },
        },
    )
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    assert agent_models.configured(cfg) == {
        "worker": agent_models.Chosen(None, "default"),
        "planner": agent_models.Chosen(None, "default"),
        "reviewer": agent_models.Chosen(Model(OTHER, "high"), "config"),
        "overseer": agent_models.Chosen(None, "default"),
        "chore": agent_models.Chosen(Model(MODEL), "config"),
    }
    assert {name: agent_models.of_chore(cfg, c) for name, c in cfg.chores.items()} == {
        "triage": agent_models.Chosen(Model(OTHER, "low"), "chore"),
        "deps": agent_models.Chosen(Model(MODEL), "config"),
        # Its agent's own definition chooses, which canopy does not write: `runtime.models.chore` does not reach it.
        "sentry": agent_models.Chosen(None, "agent", "sentry-triage"),
    }


def test_a_chore_that_runs_the_agent_installed_with_it_takes_its_model_or_the_chores(canopy_env: CanopyEnv) -> None:
    """Config's models reach that agent, whose definition canopy writes, with no copy of the chore's agent made."""
    canopy_env.configure(
        canopy_env.user_file,
        {
            "runtime": {"models": {"chore": MODEL}},
            "chores": {
                "briefing": {"prompt": "~/briefing.md", "every_minutes": 60, "cmd": INSTALLED_CMD},
                "health": {
                    "prompt": "~/health.md",
                    "every_minutes": 60,
                    "cmd": INSTALLED_CMD.replace("briefing", "health"),
                    "model": f"{OTHER}@low",
                },
                # In a config directory of the operator's own, the agent is theirs.
                "mine": {"prompt": "~/mine.md", "every_minutes": 60, "cmd": INSTALLED_CMD.replace("chore-agents/", "")},
            },
        },
    )
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    installed = agent_models.installed_agent(cfg.chores["briefing"].cmd)
    assert installed == Path("/ws/.canopy/chore-agents/briefing/agents/canopy-briefing.md")
    assert {name: agent_models.of_chore(cfg, c) for name, c in cfg.chores.items()} == {
        "briefing": agent_models.Chosen(Model(MODEL), "config"),
        "health": agent_models.Chosen(Model(OTHER, "low"), "chore"),
        "mine": agent_models.Chosen(None, "agent", "canopy-briefing"),
    }
    assert agent_models.chores(cfg) == {}


def test_every_chore_runs_an_agent_of_the_operators_own_when_the_chore_command_does(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(
        canopy_env.user_file,
        {
            "runtime": {
                "chore_cmd": (
                    "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent my-chore --format json {prompt}"
                ),
                "models": {"chore": MODEL},
            },
            "chores": chore(),
        },
    )
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    assert agent_models.of_chore(cfg, cfg.chores["triage"]) == agent_models.Chosen(None, "agent", "my-chore")


def test_hide_models_hides_a_model_whole_or_one_variant_of_it_by_glob(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"hide_models": ["github-copilot/*", "*@xhigh"]}})
    cfg = config.load(canopy_env.root, canopy_env.user_file)
    found = ModelList(
        frozenset({MODEL, OTHER, "github-copilot/model-3", "GitHub-Copilot/model-4"}),
        {MODEL: ("high", "xhigh"), "github-copilot/model-3": ("xhigh",), OTHER: ("XHIGH",)},
    )
    # A model hidden takes its variants with it, and a glob matches case and all.
    assert agent_models.hidden(found, cfg.runtime.hide_models) == {"github-copilot/model-3", f"{MODEL}@xhigh"}
    assert agent_models.hidden(found, ()) == frozenset()


def test_hide_models_takes_no_blank_pattern(canopy_env: CanopyEnv) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"hide_models": [" "]}})
    with pytest.raises(ConfigError, match="must not be empty"):
        config.load(canopy_env.root, canopy_env.user_file)
