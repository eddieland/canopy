"""A JSON Schema of each config file, which `canopy config schema` prints for the operator's editor (DESIGN §12).

A TOML editor that reads a `#:schema` line completes key names, shows choices, and flags an unknown key or a wrong type
as it is typed, before canopy reads the file. The schema is built from the config's models alone and reads no file, so
it carries nothing of the operator's. Each key's type, choices, bounds, and default are its field's; what a key does
is in `examples/config.toml`, not here, since the models document their fields in comments pydantic does not read.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any, Final, Literal, get_args

from canopy.core import config, workspace

#: The dialect pydantic writes, and the one an editor is told to read.
DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"
#: The files a schema describes: the private file and the user file take every key, the workspace file shared keys.
type ConfigFile = Literal["private", "user", "workspace"]
FILES: Final[tuple[ConfigFile, ...]] = get_args(ConfigFile.__value__)


def schema(file: ConfigFile) -> dict[str, Any]:
    """Return the JSON Schema of one config file: its sections, their keys, and nothing else.

    A key a model requires is not required by the schema, since another file may set it; a named table, such as a
    chore's, comes whole from one file, so its required keys stay required. A removed key is a `deprecated` key no
    value satisfies, its advice the description. The workspace file's schema has only shared keys, as `load` refuses a
    private one there (TRUST_MODEL T7), and its map tables.

    Returns:
        The schema, as JSON's objects.
    """
    whole = config.Config.model_json_schema()
    defs: dict[str, Any] = whole["$defs"]
    shared_only = file == "workspace"
    sections: dict[str, Any] = {}
    for section in (*config.SECTIONS, *config.TABLE_SECTIONS):
        field: dict[str, Any] = whole["properties"][section]
        if section in config.TABLE_SECTIONS:
            if not (shared_only and config.SPECS[section].scope is config.Scope.PRIVATE):
                sections[section] = field
            continue
        table: dict[str, Any] = copy.deepcopy(defs[_ref_name(field)])
        table.pop("required", None)
        keys = {
            key: value
            for key, value in table["properties"].items()
            if not shared_only or config.SPECS[f"{section}.{key}"].scope is config.Scope.SHARED
        }
        if not keys:
            continue
        for name, advice in config.REMOVED_KEYS.items():
            removed_from, _, key = name.partition(".")
            if removed_from == section:
                keys[key] = {"deprecated": True, "description": f"Removed: {advice}", "not": {}}
        sections[section] = {**table, "properties": keys}
    if shared_only:
        layout = workspace.map_schema()
        sections.update(layout["properties"])
        defs = {**defs, **layout.get("$defs", {})}
    found: dict[str, Any] = {
        "$schema": DIALECT,
        "title": f"canopy's {file} config file",
        "type": "object",
        "additionalProperties": False,
        "properties": sections,
    }
    used = _referenced(found, defs)
    if used:
        found["$defs"] = {name: defs[name] for name in sorted(used)}
    return found


def _ref_name(field: Mapping[str, Any]) -> str:
    """Return the name in `$defs` a section's `$ref` points at."""
    return str(field["$ref"]).rsplit("/", 1)[1]


def _referenced(node: object, defs: Mapping[str, Any]) -> set[str]:
    """Return the names in `defs` that `node` refers to, and those they refer to, so no unused model is printed.

    Returns:
        Each name once.
    """
    found: set[str] = set()
    pending = [node]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            ref = item.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.removeprefix("#/$defs/")
                if name not in found:
                    found.add(name)
                    pending.append(defs[name])
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return found
