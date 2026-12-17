"""`canopy config schema`: a JSON Schema of each config file, for completion and checks in the operator's editor."""

import contextlib
import json
import tomllib
from pathlib import Path
from typing import Any, Final

import jsonschema
import pytest
from syrupy.assertion import SnapshotAssertion

from canopy.cli.main import main
from canopy.core import config
from canopy.core.config_schema import FILES, ConfigFile, schema
from tests.canopy.conftest import map_text
from tests.conftest import CanopyEnv

EXAMPLE: Final = Path(__file__).parents[3] / "examples" / "config.toml"


def test_the_command_prints_a_valid_schema_outside_any_workspace(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for file in FILES:
        with contextlib.chdir(tmp_path):
            assert main(["config", "schema", "--file", file]) == 0
        printed = json.loads(capsys.readouterr().out)
        jsonschema.Draft202012Validator.check_schema(printed)
        assert printed == schema(file)
    with contextlib.chdir(tmp_path):
        assert main(["config", "schema"]) == 0
    assert json.loads(capsys.readouterr().out) == schema("private")


def test_the_example_config_is_valid_and_a_mistake_in_it_is_not() -> None:
    text = EXAMPLE.read_text()
    assert _errors("private", tomllib.loads(text)) == []
    misspelled = tomllib.loads(text.replace("[capacity]\n", "[capacity]\nmax_workerz = 2\n", 1))
    assert _errors("private", misspelled) == ["Additional properties are not allowed ('max_workerz' was unexpected)"]
    doc = tomllib.loads(text)
    doc["loop"] = {"interval_minutes": "15"}
    assert _errors("private", doc) == ["'15' is not of type 'integer'"]


def test_a_workspaces_files_are_valid(canopy_env: CanopyEnv) -> None:
    assert _errors("user", tomllib.loads(canopy_env.user_file.read_text())) == []
    assert _errors("workspace", tomllib.loads(canopy_env.shared_file.read_text())) == []


def test_the_workspace_schema_holds_shared_keys_and_the_map_alone() -> None:
    """A private key in the workspace file is refused, as `load` refuses it (TRUST_MODEL T7)."""
    layout = tomllib.loads(map_text(("api", "https://github.com/acme/api")))
    assert _errors("workspace", layout) == []
    assert _errors("workspace", {**layout, "capacity": {"max_workers": 3}}) == [
        "Additional properties are not allowed ('max_workers' was unexpected)",
    ]
    assert _errors("workspace", {"chores": {}}) == ["Additional properties are not allowed ('chores' was unexpected)"]
    assert _errors("workspace", {"repos": {"api": {"summary": "No url."}}}) == ["'url' is a required property"]


def test_every_key_canopy_reads_is_in_the_schema_under_its_section() -> None:
    sections = schema("private")["properties"]
    for name, spec in config.SPECS.items():
        section, _, key = name.partition(".")
        assert section in sections, name
        assert not key or key in sections[section]["properties"], name
        if spec.scope is config.Scope.SHARED:
            assert key in schema("workspace")["properties"][section]["properties"], name


def test_a_removed_key_is_deprecated_with_its_advice_and_no_value_satisfies_it() -> None:
    sections = schema("private")["properties"]
    for name, advice in config.REMOVED_KEYS.items():
        section, _, key = name.partition(".")
        assert sections[section]["properties"][key]["deprecated"] is True
        assert advice in sections[section]["properties"][key]["description"]
        assert _errors("private", {section: {key: 1}}) == ["1 should not be valid under {}"]


def test_a_named_table_is_checked_against_its_model() -> None:
    chore = {"prompt": "~/chores/deps.md", "every_minutes": 60}
    assert _errors("private", {"chores": {"build-health": chore}}) == []
    assert _errors("private", {"chores": {"build-health": {**chore, "colour": "blue"}}}) == [
        "Additional properties are not allowed ('colour' was unexpected)",
    ]


def test_the_private_schema(snapshot: SnapshotAssertion) -> None:
    """Any key added or changed shows in review."""
    assert schema("private") == snapshot


def _errors(file: ConfigFile, doc: dict[str, Any]) -> list[str]:
    validator = jsonschema.Draft202012Validator(schema(file))
    return [e.message for e in validator.iter_errors(doc)]
