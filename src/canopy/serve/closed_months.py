"""The monthly report's months that have ended, kept in memory as last read (DESIGN §11).

A month that has ended changes little: a run that started in it may still report and end, a cost or a read of a run's
or the runtime's sessions may land in it late, a ticket it marked done may be reopened or done again, and the config
the CI figures read may change. Each read stamps the months it serves (`monthly.Stamp`), and a month kept is served
again only while its stamp, the journal's schema, and the config and workspace served (by identity, so any reload of
the config reads it again) are those it was read with, and for `KEEP_SECONDS` at most: what canopy learns later about
its landed tickets' PRs, its check heads, and its reviews, which the stamp does not cover, shows within that. The
month holding now is never kept.

Kept on the `Backend`, so it lasts as long as the server, and bounded: at most as many months as a report reads.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.serve import monthly

if TYPE_CHECKING:
    from canopy.core.config import Config
    from canopy.core.context import Context
    from canopy.core.workspace import Workspace
    from canopy.serve.schema.reports import ReportMonth

#: Seconds a month kept is served before it is read again however its stamp stands.
KEEP_SECONDS: Final = 3600.0
#: The most months kept: as many as one report reads, so a year's report and a longer one share theirs.
MOST: Final = monthly.MAX_MONTHS


class ClosedMonths:
    """The months that have ended as the monthly report last read them, each served while nothing it read changed."""

    def __init__(self) -> None:
        """Keep none yet."""
        #: Held while a month is looked up or kept: two reports may compute at once (`Backend.heavy_read`).
        self._lock = threading.Lock()
        #: Each month kept, by its name.
        self._kept: dict[str, _Kept] = {}

    def __len__(self) -> int:
        """How many months are kept.

        Returns:
            Their number, at most MOST.
        """
        with self._lock:
            return len(self._kept)

    def get(self, ctx: Context, span: monthly.Span, stamp: monthly.Stamp, at: float) -> ReportMonth | None:
        """The month `span` names as kept, if it was read with `stamp`, on `ctx`'s config and workspace, recently.

        `at` is now, on `Backend.monotonic`'s clock.

        Returns:
            The month as it was read; None when none is kept for it, or the one kept no longer holds.
        """
        with self._lock:
            kept = self._kept.get(span.month)
        return kept.found if kept is not None and kept.holds(ctx, span, stamp, at) else None

    def keep(self, ctx: Context, span: monthly.Span, stamp: monthly.Stamp, at: float, found: ReportMonth) -> None:
        """Keep `found`, the month `span` names, read with `stamp` on `ctx`'s config and workspace at `at`.

        The oldest months go once more than MOST are kept.
        """
        with self._lock:
            self._kept[span.month] = _Kept(
                span=span,
                stamp=stamp,
                config=ctx.config,
                workspace=ctx.ws,
                at=at,
                found=found,
            )
            for month in sorted(self._kept)[:-MOST]:
                del self._kept[month]


@dataclass(frozen=True)
class _Kept:
    """A month as the monthly report read it, and what it was read with."""

    span: monthly.Span
    stamp: monthly.Stamp
    config: Config
    workspace: Workspace
    #: When it was read, on `Backend.monotonic`'s clock.
    at: float
    found: ReportMonth

    def holds(self, ctx: Context, span: monthly.Span, stamp: monthly.Stamp, at: float) -> bool:
        """Whether it is still `span`'s month: read with `stamp`, on `ctx`'s config and workspace, recently at `at`.

        Returns:
            True while all three hold.
        """
        same_read = (self.span, self.stamp) == (span, stamp)
        same_config = self.config is ctx.config and self.workspace is ctx.ws
        return same_read and same_config and 0 <= at - self.at < KEEP_SECONDS
