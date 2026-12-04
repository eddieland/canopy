"""The settings each tick runs under, kept once per digest, so a query on the journal dates a setting's change (§11).

What is kept is what `canopy config show` lists, each number, switch, and choice, each chore's too, and the trusted
reviewers (`settings.values`), and with them the model each role and each chore asks for, `runtime.models` and a
chore's `model`, which each run's own row names already. Text, commands, and paths are left out, as `config show`
leaves them: they may carry a host or a token, and the journal never stores a credential (TRUST_MODEL T2). So a change
to one of those alone starts no new digest.

Each key sits under its section as the config files spell it, so a reader asks for one by its path:

    SELECT t.id, t.started_at, json_extract(c.settings, '$.connect.every_minutes')
    FROM ticks t JOIN effective_configs c ON c.digest = t.config_digest
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from canopy.core import db, records, settings

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Sequence

    from canopy.core.config import Config
    from canopy.core.settings import Value

#: The settings as JSON holds them: each key's value, or a table of more keys.
type Tree = dict[str, Tree | Value]


def record(conn: sqlite3.Connection, cfg: Config) -> str:
    """Keep the settings `cfg` holds, once per digest, unless they are kept already, for a tick to name.

    Settings are their digest's, so the first tick that runs under them records them and no later one changes them.

    Returns:
        Their digest: the sha256, in hex, of their JSON as kept.
    """
    text = json.dumps(kept(cfg), sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(text.encode()).hexdigest()
    records.insert(records.EffectiveConfig, digest=digest, settings=text, recorded_at=db.now()).or_ignore().run(conn)
    return digest


def kept(cfg: Config) -> Tree:
    """Return the settings of `cfg` the journal keeps, each under its section.

    Returns:
        Each setting `canopy config show` lists, the models each role asks for under `runtime.models`, and each
        chore's own `model` among its table's settings.
    """
    tree: Tree = {}
    for key, value in settings.values(cfg).items():
        _put(tree, key.split("."), value)
    for role, model in cfg.runtime.models.items():
        _put(tree, ("runtime", "models", role), model)
    for name, chore in cfg.chores.items():
        if chore.model is not None:
            _put(tree, ("chores", name, "model"), chore.model)
    return tree


def _put(tree: Tree, path: Sequence[str], value: Value) -> None:
    head, *rest = path
    if not rest:
        tree[head] = value
        return
    child = tree.setdefault(head, {})
    if not isinstance(child, dict):
        raise TypeError(f"{head} is a setting's value and a table of them at once")
    _put(child, rest, value)
