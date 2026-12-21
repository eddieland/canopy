"""The contract stands apart from canopy's local store, so another store can serve it (DESIGN §38)."""

from __future__ import annotations

import ast
from pathlib import Path

from canopy_artifacts import contract


def test_the_contract_imports_nothing_of_the_local_store() -> None:
    folder = Path(contract.__file__).parent
    found = {
        (path.name, name)
        for path in folder.glob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        for name in _imported(node)
        if name.partition(".")[0] in {"canopy_artifacts", "click", "sqlite3"}
        and not f"{name}.".startswith(f"{contract.__name__}.")
    }
    assert not found


def _imported(node: ast.AST) -> list[str]:
    match node:
        case ast.Import(names=names):
            return [alias.name for alias in names]
        case ast.ImportFrom(module=str(module), names=names):
            # The member's whole name, so `from canopy_artifacts import store` is seen for what it is.
            return [f"{module}.{alias.name}" for alias in names]
        case _:
            return []
