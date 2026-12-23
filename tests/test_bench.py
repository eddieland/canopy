"""The benchmark (`tests/bench`): the journal it writes is whole, the same each time, and every read of it answers."""

from contextlib import closing
from pathlib import Path
from typing import Final

import pytest

from canopy.core import db, records
from canopy.core.vocab import RunStatus
from tests.bench import journal, reads

#: A few dozen tickets: enough for a row in each table but the rarest.
SCALE: Final = 0.002


@pytest.fixture(scope="module")
def large(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A workspace with a small one of the benchmark's journals."""
    root = tmp_path_factory.mktemp("bench") / "large"
    journal.write(root, scale=SCALE)
    return root


def _dump(path: Path) -> list[str]:
    # Every row, but when each migration was applied.
    with closing(db.connect(path)) as conn:
        return [line for line in conn.iterdump() if "schema_migrations" not in line]


def test_the_journal_is_whole(large: Path) -> None:
    """Every row it names exists, though the rows went in with foreign keys off, and every table holds one."""
    with closing(db.connect(large / ".canopy" / "canopy.db")) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert all(journal.sizes(conn).values())
        ended = records.select(records.Run).where("status != ?", RunStatus.RUNNING)
        assert ended.where("ended_at IS NULL OR ended_at < started_at").count(conn) == 0


def test_a_seed_writes_one_journal(large: Path, tmp_path: Path) -> None:
    """The same seed and scale write the same rows, and another seed others."""
    again = _dump(journal.write(tmp_path / "again" / "large", scale=SCALE))
    first = _dump(large / ".canopy" / "canopy.db")
    here, there = str(large), str(tmp_path / "again" / "large")
    assert [line.replace(there, here) for line in again] == first
    assert _dump(journal.write(tmp_path / "other", scale=SCALE, seed=2)) != first


def test_every_read_is_timed(large: Path) -> None:
    """Each path of the benchmark answers on the journal, so none is timed failing."""
    with reads.client(large) as browser:
        for path in reads.PATHS:
            response = browser.get(path)
            assert response.is_success, f"{path}: {response.status_code}"
            assert response.headers["content-type"] == "application/json"
