"""The mock journal's change of settings (DESIGN §11): what its second tick ran under and its first did not.

An hour before T0 the operator let the loop run three workers instead of two, and moved its overseer to a smaller
model, and canopy's definitions changed with it, so Changes has one of each kind to list. Each value it changed to is
the mock's config's, as the settings page shows it, and it adds no tick and no run.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Final, cast

from canopy.core import effective_config, records
from canopy.serve.mock import history

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Sequence

    from canopy.core.config import Config
    from canopy.core.effective_config import Tree
    from canopy.core.settings import Value

#: What the first tick ran under where it was not the config's now: each a table's key, and its value then.
_BEFORE: Final[Sequence[tuple[str, str, Tree | Value]]] = (
    ("capacity", "max_workers", 2),
    ("runtime", "question_hold_minutes", 10),
    ("runtime", "models", {"overseer": "anthropic/claude-opus-4-1", "chore": "anthropic/claude-haiku-4-5"}),
)


def seed(conn: sqlite3.Connection, config: Config, at: str) -> None:
    """Record the settings ticks 1 and 2 ran under, both of them `at`: the second's are the config's."""
    now = effective_config.kept(config)
    before = effective_config.kept(config)
    for table, key, value in _BEFORE:
        cast("Tree", before[table])[key] = value
    for tick_id, settings, loaded in ((1, before, history.FIRST_SNAPSHOT), (2, now, history.SNAPSHOT)):
        text = json.dumps(settings, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(text.encode()).hexdigest()
        records.insert(records.EffectiveConfig, digest=digest, settings=text, recorded_at=at).run(conn)
        ran_under = records.update(records.Tick).set(config_digest=digest, definitions_digest=loaded)
        ran_under.where("id = ?", tick_id).run(conn)
