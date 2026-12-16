"""The tickets canopy works, and their work in each repository.

Each ticket, its unit of work in each repository, and the tickets its runs filed (DESIGN §6, §18, D058).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, LiteralString

from canopy.core.orm import Row

# Imported for real, not under TYPE_CHECKING: `typing.get_type_hints` resolves a row type's fields when it is
# read.
from canopy.core.vocab import (
    ClosedAs,
    DoneCommentStatus,
    FollowUpReason,
    Phase,
    PlanSetting,
    PrState,
)


@dataclass(frozen=True)
class Ticket(Row):
    """A ticket canopy has seen (DESIGN §6): its own phase, branch, and cursors, and where any forget left it."""

    TABLE: ClassVar[LiteralString] = "tickets"

    key: str
    #: The workspace root.
    repo: str
    first_seen_at: str
    last_seen_at: str
    #: The ticket's own last derived phase, for display only; never read as truth.
    phase: Phase | None
    #: Fixed by its first implement, and the same in every unit.
    branch: str | None
    #: The comment cursor of a ticket no `tracker` source observed, the tracker's comment id: unread since config
    #: required one (DESIGN §39), and kept, since no migration drops a column.
    last_comment_id: str | None
    needs_human_since: str | None
    done: bool
    last_message_id: int | None
    #: The mirror cursor, unread since M37 retired the mirror (DESIGN §35); kept, since no migration drops a column.
    last_mirrored_id: str | None
    #: When the operator last forgot the ticket's work, and its newest run and message then (DESIGN §22).
    forgotten_at: str | None
    forgotten_run_id: int | None
    forgotten_message_id: int | None
    title: str | None
    #: The ticket's own plan setting, overriding `policy.plan`; None when unset (DESIGN §25).
    plan_setting: PlanSetting | None
    #: When it last changed: made, or its phase, title, done flag, plan setting, or a unit's phase or PR set anew.
    changed_at: str
    #: The comment cursor, a journal number (DESIGN §35).
    comment_cursor: int | None


@dataclass(frozen=True)
class FollowUp(Row):
    """A follow-up ticket a public worker filed and its validated result reported, worked under its parent (§18)."""

    TABLE: ClassVar[LiteralString] = "follow_ups"

    #: The follow-up's own key, a ticket of the tracker's that may have no `tickets` row yet.
    key: str
    #: The ticket whose run filed it, whose authorization it is worked under.
    parent_key: str
    #: The run whose result reported it.
    run_id: int
    #: The repository the worker named for it, the only one it is dispatched in; None leaves that to the overseer.
    repo: str | None
    at: str
    #: When the tracker source first saw it carry a queue label: the label's time where the tracker gave one, else
    #: the read's. None until then.
    labeled_at: str | None = None
    #: When it closed, as the tracker says, else when a read first saw it closed; None while open or never read.
    closed_at: str | None = None
    #: How it closed, where the tracker says; None while open, or closed and the tracker does not say.
    closed_as: ClosedAs | None = None
    #: When canopy last asked the tracker source for it, whether or not the read came back; None if never.
    asked_at: str | None = None
    #: How many reads in a row it was asked for and not read whole: past a few, it is no longer asked for.
    misses: int = 0
    #: Why its worker filed it, as its result says; None for one filed before canopy asked.
    reason: FollowUpReason | None = None


@dataclass(frozen=True)
class TicketUnit(Row):
    """A ticket's work in one repository (D058): its branch, PR, and phase."""

    TABLE: ClassVar[LiteralString] = "ticket_units"

    ticket_key: str
    repo: str | None
    branch: str | None
    pr_url: str | None
    phase: Phase | None
    #: The `review` and `ci` cursors as an earlier canopy wrote them, a time and a check run's id; unread since they
    #: became journal numbers (DESIGN §35), kept, since no migration drops a column.
    last_review_id: str | None
    last_ci_run_id: str | None
    #: The `review` and `ci` cursors, journal numbers (DESIGN §35).
    review_cursor: int | None
    ci_cursor: int | None


@dataclass(frozen=True)
class UnitChange(Row):
    """What a unit's branch changed as its PR ended (DESIGN §45): from where its last head left its base, to that head.

    Read by the harness in the primary clone once the PR is seen merged or closed, a row per unit's PR. Never removed.
    """

    TABLE: ClassVar[LiteralString] = "unit_changes"

    ticket_key: str
    #: The repository, by the map's name for it.
    repo: str
    #: The unit's PR whose branch this counts.
    pr_url: str
    #: How the PR ended, as canopy's reader saw it: merged or closed.
    state: PrState
    #: The branch the PR targeted, which the merge base is with.
    base_ref: str | None
    #: Where the head left its base: at the merge that took it, for a PR merged with a merge commit.
    merge_base_sha: str | None
    #: The PR's head as canopy's reader last saw it.
    head_sha: str | None
    #: How many files the branch touched; None when `missing` says why it was not counted.
    files_changed: int | None
    #: The lines it added, a binary file's counting none.
    lines_added: int | None
    #: The lines it removed.
    lines_removed: int | None
    #: The lines added in the files written by hand (`file_kinds`); None when the files were not classed.
    hand_added: int | None
    #: The lines removed in the files written by hand.
    hand_removed: int | None
    #: Why the branch was not counted; None when it was.
    missing: str | None
    #: When the harness counted it.
    recorded_at: str


@dataclass(frozen=True)
class DoneComment(Row):
    """The one comment canopy posts on a public ticket it marked done as merged (DESIGN §46), with `trust.done_comment`.

    Noted with the done mark and posted by the same tick, at most once a ticket, ever. Never removed.
    """

    TABLE: ClassVar[LiteralString] = "done_comments"

    ticket_key: str
    status: DoneCommentStatus
    #: The comment's text as noted: the harness's own words, with the workers' marks (D069).
    body: str
    #: How many posts said nothing was posted.
    attempts: int
    #: What the latest post that did not post it said, or one whose outcome is unknown; None otherwise.
    why: str | None
    #: The comment's id in the tracker, as the post named it; None until it is sent, or when the post named none.
    comment_id: str | None
    #: The comment's URL, as the post named it.
    url: str | None
    #: When the done mark noted it.
    noted_at: str
    #: When it was posted; None unless it is sent.
    posted_at: str | None


@dataclass(frozen=True)
class SplitChild(Row):
    """A ticket a split run filed, and the ticket it was split from."""

    TABLE: ClassVar[LiteralString] = "split_children"

    child_key: str
    parent_key: str
    repo: str
    run_id: int
