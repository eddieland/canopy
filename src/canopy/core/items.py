"""Attention items: what needs a human, as the attention list, `attention.md`, and every notification name them.

The list itself is derived in `canopy.loop.attention` (DESIGN §14); this is the shape it has, shared with the features
that deliver it (`canopy.notify`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum
from typing import Final

from canopy.core import db

#: An attention item is a decision whose action is this prefix and its reason (D020).
ACTION_PREFIX: Final = "attention:"

#: The reasons that say something broke: a run, a run refused its model, a chore, a review, or the loop itself. The web
#: UI colors them so (`FAILED` in `ui/src/lib/attention.ts`): a reason added here is added there.
BROKEN_REASONS: Final[AbstractSet[str]] = frozenset(
    {
        "attempt_limit",
        "canopy_unavailable",
        "chore_failed",
        "crashed",
        "disk_low",
        "epic_plan_failed",
        "model_list_failed",
        "model_missing",
        "review_failed",
        "review_limit",
        "runtime_failing",
        "unknown_result",
        "unpushed",
        "worker_failed",
    },
)
#: The reasons that wait on the operator, the work they are about standing still until they act: a question, a plan, a
#: review's go-ahead, or a flaky check to rerun. With `_ASKS`, the web UI's `WAITING`.
_HOLDS: Final[AbstractSet[str]] = frozenset(
    {
        "awaiting_reply",
        "check_in_refused",
        "epic_changed",
        "epic_drift",
        "exploration_sources",
        "exploration_stuck",
        "flaky_rerun",
        "plan_review",
        "review_late",
        "review_rebuttal",
        "run_question",
        "untrusted_artifact_comment",
        "untrusted_review",
    },
)
#: The reasons that wait on the operator and hold nothing else up: drafts to send, publish, or settle.
_ASKS: Final[AbstractSet[str]] = frozenset({"drafts_waiting", "review_unsettled", "review_waiting"})
#: The reasons that come last of a ticket's: a PR done for now, which its other items hold up, and a warning.
_PARKED: Final[AbstractSet[str]] = frozenset({"needs_reviewer", "ready_to_merge", "ticket_changed"})


@dataclass(frozen=True)
class Item:
    """One attention item: a ticket or a repository, why it needs a human, and since when.

    An item about a repository, such as `repo_missing`, has `repo` set and no ticket key. An item about a chore has
    `chore:<name>` as its ticket key; a chore's finding has the finding's id as its reason and `finding` set.
    """

    ticket_key: str | None
    reason: str
    detail: str
    #: created_at of the first tick in the unbroken run of ticks that recorded this item, or of its cause if that came
    #: first or no tick records it, such as a task's question or the oldest of a unit's drafts waiting
    since: str
    repo: str | None = None
    finding: bool = False
    #: Whether it is about a PR whose latest reviewed commit has a `high` review, or that PR's ticket (DESIGN §21).
    high: bool = False
    #: The journal id of a rate-limit episode or an exploration's per-source reminder, when present.
    episode: int | None = None

    @property
    def identity(self) -> tuple[str | None, str, str | None, int | None]:
        """The item's identity across ticks."""
        return self.ticket_key, self.reason, self.repo, self.episode

    @property
    def subject(self) -> str:
        """What the item is about, for display: `PROJ-1`, `api`, or `PROJ-1 (api)`."""
        return subject(self.ticket_key, self.repo)


class Severity(IntEnum):
    """How much an item needs the operator, the worst first: the order the list's groups come in (DESIGN §14)."""

    BROKEN = 0
    WAITING = 1
    OTHER = 2
    FINDING = 3


@dataclass(frozen=True)
class Group:
    """Every item about one ticket, or about one chore, repository, or other subject, the one to act on first first."""

    #: What its items are about: `PROJ-1`, `chore:deps`, `api`, or `workspace` for those about none of them.
    about: str
    #: Whether they are a chore's findings, which are a group of their own apart from its other items.
    finding: bool
    items: Sequence[Item]


def grouped(items: Iterable[Item], tickets: Mapping[str, str] | None = None) -> list[Group]:
    """Group the attention list by what its items are about, as `canopy status` and the web UI list it (DESIGN §14).

    A ticket's items come together, whatever their repository, with the one the others wait behind first: what broke,
    then what stands still until the operator acts, then drafts of theirs, then the rest, and a PR that waits on its
    reviewer or its merge last. The groups come by their most severe item, a PR with a `high` review first among equals
    (§21), then by which has had an item that severe open longest.

    `tickets` gives the ticket of an item that names something else, such as a run's question, to list it with that
    ticket's own.

    Returns:
        The groups, chores' findings last.
    """
    about: dict[tuple[str, bool], list[Item]] = {}
    for item in items:
        name = item.ticket_key or item.repo or "workspace"
        about.setdefault(((tickets or {}).get(name, name), item.finding), []).append(item)
    groups = [Group(name, finding, sorted(found, key=_within)) for (name, finding), found in about.items()]
    return sorted(groups, key=_among)


def severity(item: Item) -> Severity:
    """How much `item` needs the operator.

    Returns:
        A chore's finding is `FINDING`, whatever its reason; a reason of neither kind above is `OTHER`.
    """
    if item.finding:
        return Severity.FINDING
    if item.reason in BROKEN_REASONS:
        return Severity.BROKEN
    return Severity.WAITING if item.reason in _HOLDS or item.reason in _ASKS else Severity.OTHER


def _within(item: Item) -> tuple[Severity, bool, bool, datetime, str, str]:
    """Where `item` comes among those of its group.

    Returns:
        A key that sorts the item the others wait behind first, and of equals the one open longest.
    """
    parked, asks = item.reason in _PARKED, item.reason in _ASKS
    return severity(item), asks, parked, db.parse_time(item.since), item.reason, item.repo or ""


def _among(group: Group) -> tuple[Severity, bool, datetime, str]:
    """Where `group` comes on the list.

    Returns:
        A key that sorts by its worst item, then a `high` review, then the longest it has had one that severe.
    """
    worst = severity(group.items[0])
    since = min(db.parse_time(i.since) for i in group.items if severity(i) is worst)
    return worst, not any(i.high for i in group.items), since, group.about


def subject(ticket_key: str | None, repo: str | None) -> str:
    """Name an item's ticket, its repository, or both, for display.

    Returns:
        The ticket key with the repository in parentheses when both are set, whichever one is set otherwise, or `-`
        when neither is.
    """
    if ticket_key is None:
        return repo or "-"
    return f"{ticket_key} ({repo})" if repo else ticket_key


def fingerprint(ticket_key: str | None, reason: str, repo: str | None = None, episode: int | None = None) -> str:
    """Identify an item across ticks. The detail is left out: rewording it does not make a new item.

    An item without a repository has the fingerprint it had before items could have one, so none is notified again.

    Returns:
        The hex SHA-256 of the ticket key, reason, repository, and episode when set.
    """
    text = f"{ticket_key or ''}\0{reason}" + (f"\0{repo}" if repo is not None else "")
    if episode is not None:
        text += f"\0episode:{episode}"
    return hashlib.sha256(text.encode()).hexdigest()


def age(timestamp: str, now: datetime | None = None) -> str:
    """Return how long ago `timestamp` was, in its largest whole unit: `3d`, `2h`, `5m`, `40s`.

    Returns:
        The age as a whole number and a unit. A timestamp in the future is `0s`.
    """
    seconds = max(0, int(((now or datetime.now(UTC)) - db.parse_time(timestamp)).total_seconds()))
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def one_line(text: str) -> str:
    """`text` with its whitespace, line breaks included, collapsed to single spaces.

    Returns:
        `text` on one line, with no leading or trailing whitespace.
    """
    return " ".join(text.split())
