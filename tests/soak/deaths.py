"""Where a tick or an operator's command dies, and what it is to die there: `dying`.

Both run in this process, so a death is an exception, `inline.Died`, raised at a named place. A SIGKILL runs nothing
after it, so once dead the process starts no other and reaches no journal, whatever `finally`s its code has.

What the world does not play: an agent that goes on calling canopy's tools once the process that started it is dead. A
killed tick's overseer dies with it here, though a real one runs in a session of its own, and a worker that outlives its
run only stays alive.
"""

from __future__ import annotations

import contextlib
import itertools
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, Final, NoReturn
from unittest import mock

from canopy_sql import sql as builder

from canopy.core import conversation, db, sql
from canopy.loop import tick
from canopy.runs import tidy
from tests.soak.inline import Died

if TYPE_CHECKING:
    from tests.soak.world import World

#: Where it dies, by name: at a step of `tick.Step`, but `unspawned` for the step `spawn`; `leased`, with a run's slots
#: leased and no row for it; `spawn`, just after it started its first detached run; `asked`, once `canopy stop --now`
#: has recorded the ask; or at one of `ENDING`.
#: `interrupt` is no death: the second Ctrl-C, which raises KeyboardInterrupt in the tick's main thread, just after that
#: thread started a run.
type DiesAt = str
#: Where it dies as it ends a run whose `_run` is gone (`reconcile.end_run`): before the run's row is closed; once it
#: is, with everything the run held still held; or with its slot tidied and not returned.
ENDING: Final = ("closing", "closed", "tidied")
#: Where a tick may die.
TICK: Final[Sequence[DiesAt]] = (
    *("gc", "reconcile", "connectors", "state", "overseer", "unspawned", "upkeep"),
    *("leased", "spawn", "spawn"),
    *ENDING,
)
#: Where a `canopy stop --now` may; most live.
STOP: Final[Sequence[DiesAt]] = ("", "", "", "asked", *ENDING)


@contextlib.contextmanager
def dying(world: World, where: DiesAt | None) -> Generator[None]:
    """Until the block ends, the process that runs in `world` is killed as it gets to `where`; None kills nothing."""
    if not where:
        yield
        return
    version = 0
    with contextlib.ExitStack() as killed:

        def die(why: str) -> NoReturn:
            nonlocal version
            version = _version(world)
            world.runner.dead = why
            if where == world.ending:
                world.ending = None
            # A transaction's rollback too, which its connection's close makes. In both modules: canopy's own statements
            # run by the name in its `core.sql`, and those of a record's read or write by the builder's.
            for module, name in itertools.product((sql, builder), ("execute", "execute_many")):
                killed.enter_context(mock.patch.object(module, name, autospec=True, side_effect=Died(why)))
            raise Died(why)

        killed.enter_context(_at(world, where, die))
        try:
            yield
        finally:
            if world.runner.dead is not None:
                world.runner.dead = None
                assert _version(world) == version, "a killed process wrote to the journal"


def around(
    module: object,
    name: str,
    *,
    before: Callable[..., None] | None = None,
    after: Callable[..., None] | None = None,
) -> AbstractContextManager[Any]:
    """Until the block ends, each call of `module`'s function `name` calls `before` first and `after` once it is done.

    Each is given the call's own arguments.
    """
    real = getattr(module, name)

    def called(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401  (it takes and gives what the real one does)
        if before is not None:
            before(*args, **kwargs)
        done = real(*args, **kwargs)
        if after is not None:
            after(*args, **kwargs)
        return done

    return mock.patch.object(module, name, autospec=True, side_effect=called)


def _at(world: World, where: DiesAt, die: Callable[[str], NoReturn]) -> AbstractContextManager[Any]:
    """What has the process call `die` as it gets to `where`."""

    def spawned(*_: object, **__: object) -> None:
        if where == "spawn":
            die("after a spawn")
        if not world.on_watch:
            raise KeyboardInterrupt

    def stepped(step: tick.Step) -> None:
        if where == ("unspawned" if step is tick.Step.SPAWN else str(step)):
            die(f"at {step}")

    if where in ENDING:
        return _as_it_ends_a_run(world, where, die)
    match where:
        case "spawn" | "interrupt":
            return around(world.runner, "spawn", after=spawned)
        case "leased":
            return around(db, "insert_run", before=_dies(die, "with slots leased, before the run's row"))
        case "asked":
            return around(db, "ask_stop", after=_dies(die, "once it had recorded the ask"))
        case _:
            return around(tick, "_step", before=stepped)


def _dies(die: Callable[[str], NoReturn], why: str) -> Callable[..., None]:
    def called(*_: object, **__: object) -> None:
        die(why)

    return called


def _as_it_ends_a_run(world: World, where: DiesAt, die: Callable[[str], NoReturn]) -> AbstractContextManager[Any]:
    def closed(_conn: object, _config: object, run: db.ShownRun, *_: object, **__: object) -> None:
        world.cut.add(run.id)
        die("once the run was closed")

    def tidied(*_: object, fields: Mapping[str, object], **__: object) -> None:
        world.cut.add(int(str(fields["run_id"])))
        die("with the slot tidied and not returned")

    match where:
        case "closing":
            return around(conversation, "close_run", before=_dies(die, "before it closed the run"))
        case "closed":
            return around(conversation, "close_run", after=closed)
        case _:
            return around(tidy, "tidy", after=tidied)


def _version(world: World) -> int:
    """A number that changes whenever another connection writes to the journal."""
    [version] = world.conn.execute("PRAGMA data_version").fetchone()
    return int(version)
