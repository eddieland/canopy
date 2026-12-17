"""The API's types for a ticket's plans (DESIGN §25): the plans, the newest as its file stands, and comments on it.

Also the operator's word on a plan, and edits of it. Built on `schema.Model`, as every API type is (schema/__init__.py).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from canopy.core import plans
from canopy.serve.schema import Model
from canopy.serve.schema.persona import RunPersona


class FollowedEpicPlan(Model):
    """The epic plan a member ticket's plan was written against (DESIGN §43): the approved one its planner read."""

    epic_id: int
    """The epic the ticket is a member of, `epic:N`."""
    plan_id: int
    """The epic's plan."""
    sha256: str | None = None
    """Its file's SHA-256 as the operator approved it; none should the journal have lost it."""
    approved_at: datetime | None = None
    """When the operator approved it."""
    newer_approved_at: datetime | None = None
    """When the epic's latest approved plan was, should a newer one than this have been approved since; none while
    this is still the latest."""


class PlanSummary(Model):
    """One of a ticket's plans (DESIGN §25): its status and approval, never its text."""

    id: int
    """The plan's id, as `canopy show --plans` names it `plan:ID`."""
    run_id: int
    """The plan run that wrote it, whose id names its file."""
    status: Literal["proposed", "approved", "superseded"]
    """Waiting on the operator, approved, or replaced by a newer plan, a request for one, a skip, or a forget."""
    created_at: datetime
    """When the planner wrote it."""
    approved_at: datetime | None = None
    """When the operator approved it, the latest time; none if never."""
    approved_channel: str | None = None
    """How they approved it: `cli` or `web`; or `planner`, when the harness approved it on its planner's word."""
    approved_reason: str | None = None
    """Why the planner said the plan needs no review, when the harness approved it so; none otherwise."""
    effort: Literal["small", "medium", "large"] | None = None
    """How much work the plan is for its worker, as its planner judged; none when it gave no estimate."""
    split: Literal["none", "recommended"] | None = None
    """Whether its planner recommends splitting the work into pieces, each its own PR, as its `## Split` lists them;
    none when it said neither. A plan that recommends one, or says neither, waits on the operator."""
    split_reason: str | None = None
    """Its planner's one line on why, given with `split`."""
    split_approved: bool = False
    """Whether the operator approved its split rather than the plan whole: its implement does the first piece and
    files the rest as follow-ups. Never the planner's."""
    steps: int | None = None
    """Its `### Step` headings as its planner wrote it, which canopy counts; none when it could not be measured."""
    large: bool = False
    """Whether canopy counts it large, by its steps, whatever its planner said: a note for whoever reviews it, which
    refuses nothing, and a plan never approved on its planner's word alone."""
    epic_plan: FollowedEpicPlan | None = None
    """The epic plan it was written against, when its ticket was a member of an epic with an approved plan then."""


class PlanFile(Model):
    """A plan as its file stands now, read bounded and never through a link (DESIGN §25, Where plans live)."""

    plan: PlanSummary
    """The plan the file is."""
    persona: RunPersona | None = None
    """The persona its planner wrote in, and its instructions; none for a run from before canopy recorded one."""
    path: str
    """The file, under the state directory: the operator reads and edits it with their own tools too."""
    archive_name: str
    """Its name as `canopy archive` exports it, `412-APPROVED-export-reports-as-csv.md`: what a copy saved from the page
    is named, so one plan has one name whichever way it left."""
    text: str | None = None
    """Its Markdown, or none when the file is not a plan any more: `problem` says why."""
    problem: str | None = None
    """Why it is not: missing, not a regular file, unreadable, not UTF-8, empty, or over the bound."""
    sha256: str | None = None
    """The file's SHA-256 now, whenever it could be read: what a save sends back, so an edit made elsewhere since is
    never overwritten unseen."""
    edited: bool
    """Whether it differs from what the planner wrote."""
    changed_since_approval: bool
    """For an approved plan, whether it differs from the text the operator approved, which then needs approving again
    before its implement (`plan_changed`)."""
    ticket_changed: list[Literal["title", "description"]]
    """For an approved plan, what of its ticket's text, as last observed, differs from when it was approved: `title`,
    `description`, or both; empty when neither, or for a plan not approved. A warning, which refuses nothing: approving
    the plan again says it still fits (`ticket_changed`)."""
    epic_changed: list[str] = []
    """For a member ticket's approved plan, the ids of its epic's plan whose change reached it since, while they hold
    its implement, its ticket having no branch yet: until the operator approves the plan again or asks for a new one
    (`epic_changed`, DESIGN §43). Empty while nothing holds it."""
    split_pieces: int = 0
    """The distinct pieces its `## Split` lists as its file stands, `### Piece N` headings, as approving its split
    counts them; 0 for a plan with no such section."""
    split_approvable: bool = False
    """Whether its split may be approved as its file stands, as the ticket's newest plan (ROADMAP M74): a public
    ticket's plan whose `## Split` lists two pieces or more. A private ticket's never is, since its follow-ups would
    carry nothing from its plan (§18)."""


class PlanReplyView(Model):
    """A reply in a comment thread on a plan."""

    id: int
    """Its id, unique among the ticket's replies."""
    body: str
    """What it says."""
    at: datetime
    """When it was written."""


class PlanThreadView(Model):
    """One of the operator's comments on a ticket's plan: a thread on a passage, with its replies (DESIGN §25)."""

    id: int
    """Its id, unique among the ticket's threads."""
    quote: str
    """The passage it is on, whitespace collapsed."""
    prefix: str
    """Up to 32 characters before the passage, the nearest last."""
    suffix: str
    """Up to 32 characters after it, the nearest first."""
    body: str
    """What the comment says."""
    at: datetime
    """When it was written."""
    resolved: bool
    """Whether the operator resolved it. A resolved thread is kept, and asks the planner for nothing."""
    read: bool
    """Whether a planner has read it as it stands: sent in a request for changes, then answered by a new plan. Approve
    leaves it out of its notes, and a change to its words, a reply, or its resolution makes it unread again."""
    replies: list[PlanReplyView]
    """Its replies, oldest first."""


class TicketPlans(Model):
    """A ticket's plans: whether it needs one, the newest as its file stands, the earlier ones, and the comments."""

    needed: bool
    """Whether its implement waits on an approved plan, by its own setting, `policy.plan`, or its epic's plan."""
    trivial: str | None = None
    """Why its epic's approved plan marks it trivial, each entry's reason, which skips its own plan under
    `policy.plan` (DESIGN §43); none when it does not."""
    setting: Literal["plan", "skip"] | None = None
    """The operator's own word for this ticket, which overrides the policy; none to follow it."""
    policy: Literal["off", "approve"]
    """`policy.plan`."""
    planning: int | None = None
    """The plan run writing a plan for it now, if one is: the plan verbs and a save refuse until it ends."""
    changes_asked: datetime | None = None
    """When the operator asked for changes no planner has read yet, as the overseer reads it; none if they have not."""
    newest: PlanFile | None = None
    """The newest plan, as its file stands; none if it has had none."""
    plans: list[PlanSummary]
    """Every plan, oldest first, the newest included."""
    threads: list[PlanThreadView]
    """The operator's comments, oldest first: a thread is the ticket's, not one plan's, so it carries to the next."""


class PlanAction(Model):
    """The operator's word on a ticket's plan: `canopy plan KEY --approve`, `canopy plan KEY`, or `--skip`."""

    action: Literal["approve", "request", "skip"]
    """`approve` the newest plan as its file stands, `request` a new plan, or `skip` the plan."""
    message: Annotated[str, Field(max_length=plans.MAX_NOTE + 1000)] | None = None
    """With `approve`, the operator's note for its implement, written on the ticket with the approval, as `--message`.
    Bounded again in code."""
    split: bool | None = None
    """With `approve` and true, approve the plan's split rather than the plan whole, as `--split`: its implement does
    the first piece its `## Split` lists and files the rest as follow-ups. Refused `bad_plan` for a plan that lists
    fewer than two pieces. None or false approves it whole."""


class PlanChanged(Model):
    """What the operator's word on a plan did."""

    action: Literal["approve", "request", "skip"]
    """What was asked."""
    plan: int | None = None
    """The plan approved, for `approve`."""
    superseded: int | None = None
    """The plan a request or a skip superseded, if the ticket had one."""
    already: bool
    """Whether the ticket's setting already said so, and nothing was superseded."""
    split: bool = False
    """For `approve`, whether it approved the plan's split rather than the plan whole."""


class PlanSave(Model):
    """The plan editor's Markdown, to write over the plan's file, and the file's hash as the editor read it."""

    markdown: Annotated[str, Field(max_length=100_000)]
    """The plan as edited. A plan is at most 100,000 characters (DESIGN §25)."""
    read_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    """The file's SHA-256 when the editor read it: a file changed since is refused, never overwritten unseen."""


class PlanSaved(Model):
    """The plan's file as saved."""

    sha256: str
    """Its SHA-256 now: what the next save sends back."""
    size: int
    """Its size in bytes."""


class PlanCommentRequest(Model):
    """A comment on a passage of a ticket's plan: the passage, the text either side of it, and what it says."""

    quote: Annotated[str, Field(min_length=1, max_length=4000)]
    """The passage, whitespace collapsed."""
    prefix: Annotated[str, Field(max_length=32)] = ""
    """Up to 32 characters before it."""
    suffix: Annotated[str, Field(max_length=32)] = ""
    """Up to 32 characters after it."""
    body: Annotated[str, Field(max_length=20_000)]
    """What it says. Bounded again in code at 4000 characters, after stripping."""


class PlanReplyRequest(Model):
    """A reply in a comment thread on a plan."""

    body: Annotated[str, Field(max_length=20_000)]
    """What it says. Bounded again in code at 4000 characters, after stripping."""


class PlanAnchor(Model):
    """A comment's passage, as its words and the text either side of them, each with its whitespace collapsed."""

    quote: Annotated[str, Field(min_length=1, max_length=4000)]
    """The passage."""
    prefix: Annotated[str, Field(max_length=32)] = ""
    """Up to 32 characters before it."""
    suffix: Annotated[str, Field(max_length=32)] = ""
    """Up to 32 characters after it."""


class PlanThreadChange(Model):
    """A change to a comment thread on a plan: its words, a reply's, whether it is resolved, or that it was sent."""

    body: Annotated[str, Field(max_length=20_000)] | None = None
    """New words for the comment, or with `reply` for that reply."""
    reply: int | None = None
    """The reply `body` is for; none for the comment itself."""
    resolved: bool | None = None
    """Resolve the thread, or reopen it; none to leave it."""
    anchor: PlanAnchor | None = None
    """The passage as it now stands, after an edit of the plan moved or changed its words; none to leave it."""
    sent: bool | None = None
    """True when the operator just sent it, as it stands, to a planner in a request for changes."""


class PlanThreadDeleted(Model):
    """A comment thread on a plan, deleted with its replies."""

    id: int
    """The thread deleted."""
