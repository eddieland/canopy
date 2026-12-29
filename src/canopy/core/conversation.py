"""Conversations (DESIGN §22): references to subjects, the operator's start records and messages, and runs' reports.

Every channel the operator writes through (`canopy start`, `stop`, `reply`, `forget`, `dismiss`, `send`, and the web UI)
calls the functions here, so the guards live in one place: the subject is valid and supports the verb, the command does
not run inside one of canopy's own runs, the ticket was started (or, for a reply, is one canopy knows), and the body is
within its bound. Agents never write a message: `_run` records a run's report and question from its result
(`close_run`), and nothing else a worker can call does.

A private ticket's start record and its operator messages are canopy's own facts, so the harness checks them in code
without reading the tracker (D003, D072). A source's connector records another kind, each comment it observes on a
ticket (`record_comment`), which authorizes nothing, but a comment on an artifact that `artifact_authority` finds is
authority. The last is canopy's own: a tick's note of what it did about the operator's messages (`note`), which no
agent writes and no agent's prompt carries.
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
import re
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, NotRequired, TypedDict

from canopy.core import (
    cards,
    chore_runs,
    chore_view,
    contract,
    db,
    exploration_budget,
    memory,
    outbox,
    records,
    review_drafts,
    review_result,
    review_runs,
    run_inbox,
    sql,
)
from canopy.core.chore_result import FINDING_ID_RE, MAX_ID
from canopy.core.config import CHORE_NAME_RE, KEY_RE, REPO_NAME_RE
from canopy.core.vocab import (
    CheckInStatus,
    DismissalReason,
    ExplorationStatus,
    ReviewRunStatus,
    RoundOutcome,
    RunKind,
    RunStatus,
    SeenKind,
    StartStatus,
)
from canopy.infra import lock
from canopy.infra.text import printable, quoted

if TYPE_CHECKING:
    from datetime import datetime

    from canopy.core.config import Chore, Config

MAX_KEY: Final = 100
#: Set for the agents of canopy's own runs, as CANOPY_TICK_ID is for the overseer: the operator's commands refuse in
#: either, so an agent that follows injected text naively cannot reply or start a ticket as the operator (TRUST_MODEL
#: T1).
TICK_ID_ENV: Final = "CANOPY_TICK_ID"
RUN_ID_ENV: Final = "CANOPY_RUN_ID"
MAX_OPERATOR: Final = 4000
MAX_PR_URL: Final = 300
#: The channel of a start record the loop wrote: with `tracker.private` set, a labeled ticket's first dispatch starts
#: it privately, as if the operator had (DESIGN §22).
LABEL: Final = "label"
#: What a refusal that suggests `canopy start` adds, since nothing makes a started ticket public again (DESIGN §22).
START_KEEPS_PRIVATE: Final = "a started ticket stays private whatever labels it carries"
#: A submission id a channel's form draws when it is rendered (DESIGN §22).
SUBMISSION_RE: Final = re.compile(r"[A-Za-z0-9_-]{8,64}")
#: Where the recorded submission of an operator message that answers no question starts: one an operator verb writes
#: as its instruction, such as a feedback plan's approval (DESIGN §32), never a reply. No reply's submission, a
#: channel's id behind its channel's name or a body's hash, can start so.
INSTRUCTION: Final = "instruction/"
#: A tracker comment's body is cut to this where a source records it, and marked truncated (DESIGN §22, §35).
MAX_COMMENT: Final = 2000
#: The channel of a comment on an artifact a source observed (DESIGN §38), apart from a tracker comment's `tracker`.
ARTIFACTS: Final = "artifacts"
#: The channel of a tracker comment a source observed, the operator's own on a private ticket included (§22, §35).
TRACKER: Final = "tracker"
#: The decision each `mirror` recorded, before M37 retired the overseer's mirror of tracker comments: a copy of one,
#: which decided nothing. Older ticks hold them.
MIRROR_ACTION: Final = "mirror"
#: A tracker's comment id, as a cursor id is: plain and short. An author is the tracker's account id: printable, no
#: whitespace.
COMMENT_ID_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}")
MAX_AUTHOR: Final = 200
MAX_TIME: Final = 64
#: How much of a conversation a worker's prompt carries: its latest messages, oldest first, and every message with
#: authority that is new to the ticket's runs, the operator's or an authorized author's, however many those are
#: (`_bounded`).
PROMPT_MESSAGES: Final = 20
PROMPT_CHARS: Final = 30_000
#: How many of a ticket's latest runs a public worker's prompt reports (`prompt_previous_runs`).
PREVIOUS_RUNS: Final = 3
#: How many of the operator's notes to a chore its prompt carries: the latest, oldest first (DESIGN §19).
CHORE_NOTES: Final = 10
#: Who wrote a tick's note on a ticket: canopy, from what the tick recorded (`loop/acknowledge.py`).
CANOPY: Final = "canopy"
#: What a tick's note is: canopy's word on the operator's messages, never an instruction or a report of work.
NOTE: Final = "note"

TICKET: Final = db.SUBJECT_TICKET
PR: Final = "pr"
CHORE: Final = "chore"
RUN: Final = "run"
REVIEW: Final = "review"
#: What a review's dismissal may give as its reason, as a refusal names them.
_REASONS: Final = ", ".join(f"`{r}`" for r in DismissalReason)
#: A one-off task the operator submitted (DESIGN §36), `task:N`.
TASK: Final = "task"
#: An epic the operator submitted (DESIGN §43), `epic:N`.
EPIC: Final = "epic"
#: An exploration the operator opened (DESIGN §47), `exploration:N`.
EXPLORATION: Final = "exploration"
#: The verbs each kind of subject takes. A PR takes `grant` (more reviews, DESIGN §21), `start --review`, `stop`, and
#: `persona` (a review request and its persona, `reviews/review_requests.py`), and `show`; working one is PR-scoped work
#: (ROADMAP M14).
VERBS: Final[Mapping[str, tuple[str, ...]]] = {
    # A ticket's `send` sends feedback its `review` cursors passed with no worker to one (DESIGN §7).
    TICKET: (
        "start",
        "stop",
        "reply",
        "forget",
        "grant",
        "send",
        "show",
        "plan",
        "persona",
        "model",
        "attach",
        "detach",
        "desk",
        "hide",
    ),
    PR: ("grant", "start", "stop", "show", "persona"),
    CHORE: ("reply", "dismiss", "show"),
    # A running run's reply answers the question it asks you with a letter, or sends it words (DESIGN §41, §44).
    RUN: ("show", "reply"),
    # `canopy review show ID` shows one; a reference to it serves to dismiss its findings, or send some to a worker
    # (DESIGN §21), to mark it seen, as that show and its page do (§22), and to note what a revision of its draft should
    # change, or grant its draft more revisions (§34).
    REVIEW: ("dismiss", "send", "seen", "reply", "grant"),
    # Submitted with `canopy task submit`; a reply queues its next run, and stopping one ends it, and drops it while it
    # waits (DESIGN §36). A ticket's, a task's, or an epic's attachments are text its runs read (§22,
    # `runs/attachments.py`).
    TASK: ("stop", "reply", "show", "attach", "detach"),
    # Submitted with `canopy epic submit`, its members added and removed there; a reply asks for its next plan,
    # `plan --approve` approves its plan, `grant` allows it more plan runs, and stopping it ends its planning (DESIGN
    # §43). Its attachments are text its plan runs and every run of its members read (§22).
    EPIC: ("stop", "show", "reply", "grant", "plan", "attach", "detach"),
    # Opened with `canopy exploration open`; a reply is the operator's advice, which its next round answers, and
    # stopping one ends its rounds (DESIGN §47).
    EXPLORATION: ("stop", "reply", "show"),
}
#: What a PR refuses beyond reviews: canopy works only tickets until PR-scoped work exists.
_PR_WORK: Final = (
    "{ref} is a PR; canopy only reviews PRs it does not own, and works them once PR-scoped work exists (ROADMAP M14)"
)
_PR_SHORT_RE: Final = re.compile(rf"({REPO_NAME_RE.pattern})#([1-9][0-9]{{0,9}})")
PR_URL_RE: Final = re.compile(r"https://[^\s/]+/[^\s/]+/[^\s/]+/pull/[1-9][0-9]{0,9}/?")


class Refused(Exception):  # noqa: N818  (an outcome the operator is told about, not an error)
    """A guard refused the operator's command. `guard` names it."""

    def __init__(self, guard: str, reason: str) -> None:
        """Name the guard and say why it refused."""
        super().__init__(f"{guard}: {reason}")
        self.guard = guard
        self.reason = reason


@dataclass(frozen=True)
class Ref:
    """A subject, named by a reference whose shape says its kind (DESIGN §22, D075)."""

    kind: str
    id: str

    def __str__(self) -> str:
        """The reference as the operator writes it.

        Returns:
            A ticket's key or a PR's reference as is, any other kind as `kind:id`.
        """
        return self.id if self.kind in (TICKET, PR) else f"{self.kind}:{self.id}"


def parse_ref(text: str) -> Ref:
    """Read a reference: a ticket key, `repo#N` or a PR's URL, `chore:NAME`, or a kind and an id, such as `run:ID`.

    The kinds named with an id are `run:ID`, `review:ID`, `task:N`, `epic:N`, and `exploration:N`.

    Returns:
        The subject, its kind read from the reference's shape. A run's, task's, epic's, or exploration's id is
        normalized to plain digits.

    Raises:
        Refused: (`bad_ref`) it is none of them.
    """
    if text.startswith(("run:", "review:", "task:", "epic:", "exploration:")):
        kind, run_id = text.split(":", 1)
        if run_id.isascii() and run_id.isdigit() and 0 < len(run_id) <= 18 and int(run_id) > 0:  # noqa: PLR2004
            return Ref(kind, str(int(run_id)))
    elif text.startswith("chore:"):
        name = text.removeprefix("chore:")
        if CHORE_NAME_RE.fullmatch(name):
            return Ref(CHORE, name)
    elif text.startswith("https://"):
        if contract.plain_url(text, MAX_PR_URL) and PR_URL_RE.fullmatch(text):
            return Ref(PR, text)
    elif "#" in text:
        if _PR_SHORT_RE.fullmatch(text):
            return Ref(PR, text)
    elif len(text) <= MAX_KEY and KEY_RE.fullmatch(text):
        return Ref(TICKET, text)
    raise Refused(
        "bad_ref",
        f"{text[:MAX_KEY]!r} is not a reference: a ticket key, REPO#N or a PR's URL, chore:NAME, run:ID, review:ID, "
        "task:N, epic:N, or exploration:N",
    )


def check_verb(ref: Ref, verb: str) -> None:
    """Refuse a verb `ref`'s kind does not take (`unsupported`), naming the verbs it does.

    Raises:
        Refused: (`unsupported`) `ref`'s kind does not take `verb`.
    """
    verbs = VERBS[ref.kind]
    if verb in verbs:
        return
    if ref.kind == PR:
        raise Refused("unsupported", _PR_WORK.format(ref=ref))
    raise Refused("unsupported", f"{ref} is a {ref.kind}, which takes only {', '.join(verbs)}")


def is_operator(environ: Mapping[str, str] | None = None) -> bool:
    """Whether this runs outside canopy's own ticks and runs, as the operator's commands do (`check_operator`).

    Returns:
        False when CANOPY_TICK_ID or CANOPY_RUN_ID is set in `environ`, or in the process's environment when `environ`
        is None; else True.
    """
    env = os.environ if environ is None else environ
    return not any(env.get(name) for name in (TICK_ID_ENV, RUN_ID_ENV))


def check_operator(environ: Mapping[str, str] | None = None) -> None:
    """Refuse when run inside one of canopy's own ticks or runs (`inside_run`): only the operator starts or replies.

    `canopy pause` and `canopy resume` check it too: an agent that could pause the loop could hold off every tick
    after its own, and one that could resume it could undo the operator's pause.

    Raises:
        Refused: (`inside_run`) CANOPY_TICK_ID or CANOPY_RUN_ID is set in `environ`, or in the process's environment
            when `environ` is None.
    """
    env = os.environ if environ is None else environ
    for name in (TICK_ID_ENV, RUN_ID_ENV):
        if env.get(name):
            raise Refused(
                "inside_run",
                f"{name} is set: this runs inside one of canopy's own ticks or runs, and only the operator starts, "
                "stops, replies, forgets, grants attempts, plans, submits tasks, edits or opens explorations, sets "
                "budgets, attaches files, chooses personas or models, dismisses or sends findings, marks reviews seen, "
                "edits or sends drafts, pauses, resumes, collects garbage, opens or closes a desk, measures every "
                "session the runtime keeps, or reads the commands agents start with",
            )


def start_of(conn: sqlite3.Connection, key: str) -> records.Start | None:
    """Return a ticket's start record, or None if it is public: the operator never started it."""
    return db.get_start(conn, TICKET, key)


def is_started(record: records.Start | None) -> bool:
    """Whether a start record says the ticket is being worked: started and not stopped.

    Returns:
        True for a record whose status is `started`; False for a stopped one or None.
    """
    return record is not None and record.status is StartStatus.STARTED


# The operator's commands


@dataclass(frozen=True)
class Started:
    """What `start` did: whether the ticket was already started, and a run already working it."""

    already: bool
    running: records.Run | None


def start(
    conn: sqlite3.Connection,
    config: Config,
    ref: Ref,
    *,
    repo: str,
    channel: str,
) -> Started:
    """Start a ticket privately (DESIGN §22): write its start record, or mark a stopped one started again.

    `plans.start_setting`, called in the same transaction, sets whether it is planned first (DESIGN §25).

    Returns:
        Whether the ticket was already started, and the run working it, if one is.

    Raises:
        Refused: `unsupported` for a subject that is not a ticket, and `no_read_tools` when no tracker tools are known
            for a private worker to read the ticket with.
    """
    _check_ticket(ref, "start")
    if config.tracker.tools() is None:
        raise Refused(
            "no_read_tools",
            f"no tracker tools are known for provider {config.tracker.provider!r}: set tracker.mcp_server and "
            "tracker.read_tools in your user config, so a private worker can read the ticket and write nothing to it",
        )
    with db.transaction(conn):
        record = db.get_start(conn, TICKET, ref.id)
        running = db.running_run_of(conn, ref.id)
        db.touch_ticket(conn, ref.id, repo)
        # A ticket the overseer marked done is worked again: the operator asked for it.
        db.change_ticket(conn, ref.id, "done", 0)
        db.set_start(conn, TICKET, ref.id, status=StartStatus.STARTED, channel=channel)
    return Started(already=is_started(record), running=running)


def _check_ticket(ref: Ref, verb: str) -> None:
    """Refuse `verb` on anything but a ticket: on a PR, `start` and `stop` are a review request's (review_requests.py).

    Raises:
        Refused: (`unsupported`) `ref` is not a ticket.
    """
    check_verb(ref, verb)
    if ref.kind == PR:
        raise Refused("unsupported", f"{_PR_WORK.format(ref=ref)}; `canopy start {ref} --review` asks for a review")
    if ref.kind != TICKET:
        raise Refused("unsupported", f"{ref} is a {ref.kind}, which takes only {', '.join(VERBS[ref.kind])}")


@dataclass(frozen=True)
class Stopped:
    """What `stop` did: whether the ticket was already stopped, and the run still working it, if one is."""

    already: bool
    running: records.Run | None


def stop(conn: sqlite3.Connection, ref: Ref, *, channel: str) -> Stopped:
    """Mark a started ticket stopped, in one transaction with reading the run working it (DESIGN §22).

    A dispatch checks the record and inserts its run in one transaction too, so whichever commits first wins, and the
    run returned here is any run a dispatch committed first.

    Returns:
        Whether the ticket was already stopped, and the run still working it, if one is.

    Raises:
        Refused: `unsupported` for a subject that is not a ticket, `not_started` for a public ticket.
    """
    _check_ticket(ref, "stop")
    with db.transaction(conn):
        record = db.get_start(conn, TICKET, ref.id)
        if record is None:
            raise Refused(
                "not_started",
                f"{ref} was not started in canopy; a public ticket stops when its queue label is removed",
            )
        db.set_start(conn, TICKET, ref.id, status=StartStatus.STOPPED, channel=channel)
        running = db.running_run_of(conn, ref.id)
    return Stopped(already=record.status is StartStatus.STOPPED, running=running)


@dataclass(frozen=True)
class Replied:
    """What `reply` recorded: the message's id, the message it answers, and whether it was new."""

    message_id: int
    answers: int | None
    new: bool
    #: Whether it was written where a running run's agent hears that it waits, on its next tool call (DESIGN §44).
    told: bool = False


def reply(
    conn: sqlite3.Connection,
    ref: Ref,
    body: str,
    *,
    channel: str,
    submission: str | None = None,
    question_id: int | None = None,
    chores: Collection[str] = (),
    event: Callable[[int], db.Event | None] | None = None,
    state_dir: Path | None = None,
) -> Replied:
    """Record the operator's reply to a ticket canopy knows or a task, or a note to a chore in `chores` (§19, §22, §36).

    An epic's asks for its next plan, which carries it (§43). A started ticket's reply is its conversation. A
    public ticket's is the operator's word to the loop, beside its authorized repliers' comments on the ticket, and how
    the operator answers an untrusted reviewer's feedback (DESIGN §7, D089). It answers the ticket's latest question
    when there is one. A task's is the operator's next instruction to it, answering its waiting question, if any, and it
    queues the task's next run. A chore's is a note its next runs read. A channel whose form draws a submission id
    passes it, and it is stored as `<channel>:<id>`; without one the id is derived from the subject, the message it
    answers, or for an exploration the newest round it has started, and the body. Either way the same reply sent again
    after an uncertain result records nothing new. `event` builds, from a new message's id, the event a channel tells
    the sinks it with (§20), recorded in the same transaction.

    A reply to a running run, `run:ID` of a worker or a planner, is a message to it (§44): recorded on its ticket as
    the operator's instruction, answering no question, and written to the run's answers directory in `state_dir`, where
    its agent hears on its next tool call that a message waits. A reply to a task whose run is running is written to
    that run's directory too. Either is answered once the run that fetched it ends with its report
    (`run_inbox.HEARD`); until then it is the operator's word to its subject as any reply is.

    A reply to an exploration, `exploration:N`, is the operator's advice (§47), which its next round reads and
    answers. It opens again one that is stuck or done; one whose budget is used up is left spent, and keeps the
    advice until the operator raises the budget. It marks no brief read: only reading one does. The same words sent
    after another round started are new advice, and sent before one they are the advice already waiting, which opens
    again an exploration found stuck since. When a question waits, only an answer naming its `question_id`, the
    journal id of the round after which it was asked, can open it again. Ordinary advice names no question.

    Returns:
        The message's id, the question it answers, if any, and whether it was new. A repeated submission returns the
        message it recorded first, with what that answered.

    Raises:
        Refused: `unsupported` for a subject that is not a ticket, a task, an epic, an exploration, or a chore,
            `unknown` for a ticket that was neither started nor seen by a tick, a task, an epic, or an exploration
            canopy has no record of, or a chore not in `chores`, `stopped` for a task, an epic, or an exploration the
            operator stopped, `inside_run` for any of those three inside a tick or a run, `bad_body` for an empty
            body or one over 4000 characters, `bad_submission` for a submission id that is not 8 to 64 letters,
            digits, `-`, or `_`, or `stale` for a reply that does not match the question the exploration asks.
            For a run, `unknown` for one canopy has no record of,
            `ended` for one no longer running, whose ticket takes the reply instead, `too_many` for one sent
            `run_inbox.MAX_MESSAGES` already, and `inside_run` inside a tick or a run.
        ValueError: a reply to a run with no `state_dir`.
    """
    _check_reply_target(ref, question_id)
    if submission is not None and not SUBMISSION_RE.fullmatch(submission):
        raise Refused("bad_submission", f"a submission id is {SUBMISSION_RE.pattern}")
    text = _body(body)
    if ref.kind == CHORE and ref.id not in chores:
        raise Refused("unknown", f"no chore {ref.id!r} is defined for this workspace")
    if ref.kind == RUN:
        return _message_run(conn, ref, text, channel=channel, submission=submission, event=event, state_dir=state_dir)
    with db.transaction(conn):
        if ref.kind == EXPLORATION:
            sent = _check_exploration_reply(
                conn,
                ref,
                text,
                channel=channel,
                submission=submission,
                question_id=question_id,
            )
        else:
            check_subject(conn, ref, "reply")
            # A form sent first to the ticket's running run, and again to the ticket once the run ended (§44).
            sent = _sent_by_form(conn, ref, channel, submission, to_run=True) if ref.kind == TICKET else None
        if sent is not None:
            return sent
        replied = write_reply(conn, ref, text, channel=channel, submission=submission)
        built = event(replied.message_id) if event is not None and replied.new else None
        if built is not None:
            db.record_event(conn, built)
        running = _send_to_task_run(conn, int(ref.id), replied) if ref.kind == TASK else None
        if ref.kind == EXPLORATION:
            _advise_exploration(conn, int(ref.id), replied, question_id=question_id)
    if running is None:
        return replied
    # Written once it is recorded: the files never hold a message the journal does not (`run_inbox.deliver`).
    told = run_inbox.deliver(conn, "task_runs", running.id, cards.task_answers_dir(Path(running.log_path)))
    return dataclasses.replace(replied, told=told)


def _check_reply_target(ref: Ref, question_id: int | None) -> None:
    check_verb(ref, "reply")
    if question_id is not None and ref.kind != EXPLORATION:
        raise Refused("unsupported", "only an exploration takes a question id")
    if ref.kind == REVIEW:
        # A reply on a review is a note on its draft, a journal fact of the draft's (`review_drafts_manage.note`).
        raise Refused("unsupported", f"a note on {ref}'s draft is recorded with the draft, not as a message")
    if ref.kind in (RUN, TASK, EPIC, EXPLORATION):
        # A task's, an epic's, and an exploration's guards are in core, as their submissions' are: a reply authorizes
        # the next run (TRUST_MODEL T1). A run's too: its message is the first operator text a running agent reads
        # (§44).
        check_operator()


def tell_run(conn: sqlite3.Connection, run_id: int, message_id: int, *, state_dir: Path) -> Replied:
    """Send running run `run_id` the operator's reply `message_id`, sent to its ticket while it ran, as a message (§44).

    The ticket's reply form chooses before a send whether a reply goes to the running run; this is the same choice made
    after it, for a reply sent to the ticket instead. The message is the one recorded, now naming the run, as if it had
    been sent there: the conversation holds it once, and the next run reads it only if this one never fetches it or
    ends without its report (`run_inbox.HEARD`). It is written where the run's agent reads it as any message to the run
    is (`run_inbox.deliver`), and telling the run again records nothing new.

    Returns:
        The message, `new` when it was sent to the run now, and whether its agent can hear of it.

    Raises:
        Refused: `inside_run` inside a tick or a run; `unknown` for a run canopy has no record of, or for a message
            that is not the operator's reply on the run's ticket; `ended` and `too_many` as for any message to the
            run; `sent` for a message already sent to another run; `answers` for one that answered a question, which
            stays its answer; `before` for one recorded before the run started, whose prompt held it.
    """
    check_operator()
    ref = Ref(RUN, str(run_id))
    with db.transaction(conn):
        run = records.select(records.Run).where("id = ?", run_id).one(conn)
        if run is None:
            raise Refused("unknown", f"canopy has no record of {ref}")
        message = db.get_message(conn, message_id)
        if message is None or (message.subject_kind, message.subject_id, message.source, message.kind) != (
            TICKET,
            run.ticket_key,
            "operator",
            "reply",
        ):
            raise Refused("unknown", f"{run.ticket_key} has no reply of yours numbered {message_id}")
        if message.to_run_id == run_id:
            return Replied(message_id=message_id, answers=None, new=False)
        if message.to_run_id is not None:
            raise Refused("sent", f"message {message_id} was sent to run:{message.to_run_id}, not {ref}")
        if message.answers is not None:
            raise Refused("answers", f"message {message_id} answers message {message.answers}, and stays its answer")
        if message.at < run.started_at:
            raise Refused("before", f"message {message_id} was recorded before {ref} started, so its prompt held it")
        _check_run_takes(conn, ref, run)
        run_inbox.mark_sent(conn, "runs", run_id, message_id)
    told = run_inbox.deliver(conn, "runs", run_id, cards.answers_dir(state_dir, str(run_id)))
    return Replied(message_id=message_id, answers=None, new=True, told=told)


def _body(body: str) -> str:
    """The text of the operator's message `body`: stripped, and held to its bound.

    Returns:
        The text.

    Raises:
        Refused: (`bad_body`) it is empty, or over `MAX_OPERATOR` characters.
    """
    text = body.strip()
    if not text:
        raise Refused("bad_body", "the reply is empty")
    if len(text) > MAX_OPERATOR:
        raise Refused("bad_body", f"the reply is {len(text)} characters; the most is {MAX_OPERATOR}")
    return text


def _message_run(
    conn: sqlite3.Connection,
    ref: Ref,
    text: str,
    *,
    channel: str,
    submission: str | None,
    event: Callable[[int], db.Event | None] | None,
    state_dir: Path | None,
) -> Replied:
    """Record the operator's message `text` to running run `ref` on its ticket, and write it where its agent reads it.

    It is the operator's instruction to the run, so it answers no question asked before it (`write_reply`), and the
    same text sent to the same run again records nothing new, and is refused for nothing that happened since: a retry
    of one already recorded is told so though the run has ended or had the most it takes. It is written once it is
    recorded, best effort (`run_inbox.deliver`).

    Returns:
        What was recorded, and whether its agent can hear of it: not when its answers directory is gone, as the run
        ends, or cannot be written, which leaves the message for the ticket's next run.

    Raises:
        Refused: `unknown` for a run canopy has no record of, `ended` for one no longer running, `too_many` for one
            sent `run_inbox.MAX_MESSAGES` already.
        ValueError: no `state_dir`, where the run's answers directory is.
    """
    if state_dir is None:
        raise ValueError("a message to a run is written to its answers directory: give the state directory")
    run_id = int(ref.id)
    with db.transaction(conn):
        run = records.select(records.Run).where("id = ?", run_id).one(conn)
        if run is None:
            raise Refused("unknown", f"canopy has no record of {ref}")
        # Its own submission for each run, so the same words sent to the ticket's next run are a message of their own.
        stored = submission or hashlib.sha256(f"{ref}\0{text}".encode()).hexdigest()[:32]
        ticket = Ref(TICKET, run.ticket_key)
        # A form sent first to the ticket, and again to its run: the reply it recorded is the message.
        sent = _sent_by_form(conn, ticket, channel, submission, to_run=False)
        if sent is not None:
            return sent
        # Recorded before the run's guards are held, so a retry finds the message it recorded; a new one they refuse
        # rolls back with the transaction.
        replied = write_reply(conn, ticket, text, channel=channel, submission=stored, answers=False)
        running = run.status is RunStatus.RUNNING
        if replied.new:
            _check_run_takes(conn, ref, run)
            run_inbox.mark_sent(conn, "runs", run_id, replied.message_id)
            built = event(replied.message_id) if event is not None else None
            if built is not None:
                db.record_event(conn, built)
    if not running:
        return replied
    told = run_inbox.deliver(conn, "runs", run_id, cards.answers_dir(state_dir, str(run_id)))
    return dataclasses.replace(replied, told=told)


def _sent_by_form(
    conn: sqlite3.Connection,
    ticket: Ref,
    channel: str,
    submission: str | None,
    *,
    to_run: bool,
) -> Replied | None:
    """The message a form's `submission` recorded on `ticket` the other way: as a message to its run, or a reply to it.

    The ticket's reply form sends to its running run or to the ticket, as the operator chooses (§44), with one
    submission id until one is recorded: sent again after an uncertain result, the other way, it records nothing new.
    With `to_run`, it looks for the message to a run of the ticket; without, for the reply to it. A reply with no
    form's submission finds nothing.

    Returns:
        The message, not new, with what it answered; None when the form recorded none the other way.
    """
    if submission is None:
        return None
    stored = f"{channel}:{submission}"
    found = records.select(records.Message).where(
        "subject_kind = ? AND subject_id = ? AND submission = ?",
        ticket.kind,
        ticket.id,
        f"{INSTRUCTION}{stored}" if to_run else stored,
    )
    if to_run:
        found = found.where("to_run_id IS NOT NULL")
    row = found.one(conn)
    return None if row is None else Replied(message_id=row.id, answers=row.answers, new=False)


def _check_run_takes(conn: sqlite3.Connection, ref: Ref, run: records.Run) -> None:
    """Check that run `run`, which `ref` names, takes another message: it runs, and has not had the most.

    Raises:
        Refused: `ended` for a run no longer running, `too_many` for one sent `run_inbox.MAX_MESSAGES` already.
    """
    instead = f"reply to its ticket instead, `canopy reply {run.ticket_key}`, which its next run reads"
    if run.status is not RunStatus.RUNNING:
        raise Refused("ended", f"{ref} has ended ({run.status}); its agent can no longer hear a message: {instead}")
    if len(run_inbox.sent_to(conn, "runs", run.id)) >= run_inbox.MAX_MESSAGES:
        most = run_inbox.MAX_MESSAGES
        raise Refused("too_many", f"{ref} has had {most} messages, the most a run takes: {instead}")


def _send_to_task_run(conn: sqlite3.Connection, task_id: int, replied: Replied) -> records.TaskRun | None:
    """Name task `task_id`'s running run as the one a new reply was sent to, if a run of it is running (§44).

    Call inside the reply's transaction, and write the run's messages once it commits. A reply that comes as no run
    runs, or past the most a run takes, is sent to none, and waits for the task's next run, as every reply did before.

    Returns:
        The run it was sent to, or None.
    """
    if not replied.new:
        return None
    running = records.select(records.TaskRun).where("task_id = ? AND status = ?", task_id, RunStatus.RUNNING).one(conn)
    if running is None or len(run_inbox.sent_to(conn, "task_runs", running.id)) >= run_inbox.MAX_MESSAGES:
        return None
    run_inbox.mark_sent(conn, "task_runs", running.id, replied.message_id)
    return running


def _check_exploration_reply(
    conn: sqlite3.Connection,
    ref: Ref,
    text: str,
    *,
    channel: str,
    submission: str | None,
    question_id: int | None,
) -> Replied | None:
    """Check the displayed question under the reply's write lock, before recording any message or event.

    Returns:
        An exact retry of a recorded answer, or None to record advice or an answer.

    Raises:
        Refused: an unknown or stopped exploration, or a stale question or submission.
    """
    found = _check_exploration(conn, ref, "reply")
    last = _newest_round(conn, found.id)
    stored = f"{channel}:{submission}" if submission is not None else _reply_key(ref, last.n if last else 0, text)
    previous = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND submission = ?", ref.kind, ref.id, stored)
        .one(conn)
    )
    if found.waiting_question_id is not None:
        # The CLI may deliberately repeat pending words with this question's id. A reused form predates it.
        same_question = (
            found.status is ExplorationStatus.STUCK
            and last is not None
            and last.id == found.waiting_question_id == question_id
            and last.reply_message_id is None
        )
        if same_question and (previous is None or submission is None):
            return None
    elif previous is not None:
        rounds = records.select(records.ExplorationRound).where("exploration_id = ?", found.id)
        asked = rounds.where("reply_message_id = ?", previous.id).one(conn)
        if asked is not None and asked.id == question_id and previous.body == text:
            retry = Replied(message_id=previous.id, answers=previous.answers, new=False)
            # A deliberate CLI retry can resume preparation (e.g. a missing source repaired).
            # Once another round has started, an old submission can never buy a second attempt.
            if submission is None and last == asked and found.status is ExplorationStatus.STUCK:
                _advise_exploration(conn, found.id, retry, question_id=None)
            return retry
        if asked is None and question_id is None:
            return None
    elif question_id is None:
        return None
    raise Refused(
        "stale",
        f"This reply does not match an open question. Reload the page or read `canopy show {ref}` again "
        "and use the --question-id shown with the question.",
    )


def _advise_exploration(
    conn: sqlite3.Connection,
    exploration_id: int,
    replied: Replied,
    *,
    question_id: int | None,
) -> None:
    """Do what the operator's advice `replied` does to exploration `exploration_id` beside its message (DESIGN §47).

    Call inside the reply's transaction. One that is stuck or done is open again, so a round is due that reads the
    advice, unless its rounds have used its budget up: then it is spent, with the reason, and the advice waits until
    the operator raises the budget, as it does for one spent already. So `open` always means within budget. It marks
    no version of its brief read: the operator may advise without having seen the newest, whose change of view they
    must still be told. Written here, with the message, so every channel a reply comes through does it, and advice
    recorded is never left with an exploration that waits on it unopened.

    Advice sent again is the message it was, and while no round has answered that one it does the same: one the
    harness found stuck since is open again, since what it waits on is this word. Once a round answered it, a
    submission sent again long after opens nothing.

    Raises:
        Refused: `stale` if the question could not be linked to this message.
    """
    now = db.now()
    answered = records.select(records.ExplorationAnswer).where("message_id = ?", replied.message_id)
    if not replied.new and answered.exists(conn):
        return
    found = records.select(records.Exploration).where("id = ?", exploration_id).one(conn)
    if found is None or found.status not in (ExplorationStatus.STUCK, ExplorationStatus.DONE):
        return
    used_up = exploration_budget.over_budget(found, exploration_budget.spent(conn, exploration_id))
    status = ExplorationStatus.OPEN if used_up is None else ExplorationStatus.SPENT
    if question_id is not None:
        # The operator's own message alone is advice. Link it to the question before clearing the wait.
        link = records.update(records.ExplorationRound).set(reply_message_id=replied.message_id)
        linked = link.where(
            "id = ? AND exploration_id = ? AND outcome = ? AND reply_message_id IS NULL",
            question_id,
            exploration_id,
            RoundOutcome.STUCK,
        ).run(conn)
        if not linked.rowcount:
            raise Refused("stale", "the question changed before your answer was recorded")
    reopened = records.update(records.Exploration).set(
        status=status,
        status_reason=used_up,
        status_at=now,
        waiting_question_id=None,
    )
    reopened.where("id = ?", exploration_id).run(conn)


def answer(
    conn: sqlite3.Connection,
    ref: Ref,
    body: str,
    *,
    state_dir: Path,
    asked_at: datetime | None = None,
) -> cards.Answered:
    """Record the operator's answer to the question a running run asks, and pass it to the agent (DESIGN §41).

    `ref` names a worker's or a planner's run, `run:ID`, or a review's, `review:ID`; `body` is the letter of one of the
    question's options, in either case. With `asked_at`, when the question the operator was shown was asked, an
    update that asks another since is refused. Once recorded, the answer is written to the run's answers directory in
    `state_dir`, where canopy's plugin tells the agent on its next tool call, in the same transaction, so the answer
    it hears last is the one recorded last; again for an answer already recorded, in case the first write found the
    directory gone.

    Returns:
        What was answered, whether the question already had this answer, and whether the agent can hear it.

    Raises:
        Refused: `unsupported` for a subject that is neither, `unknown` for a run canopy has no record of, `ended` for
            one no longer running, `no_question` for one that asks none, `moved_on` for one that asks another
            question than the one asked at `asked_at`, `bad_answer` for a body that is not the letter of one of
            its options.
    """
    if ref.kind not in (RUN, REVIEW):
        raise Refused("unsupported", f"{ref} is a {ref.kind}; a question is asked by a run, run:ID or review:ID")
    check_operator()
    table: cards.CardTable = "runs" if ref.kind == RUN else "review_runs"
    run_id = int(ref.id)
    with db.transaction(conn):
        row = records.select(records.Run if ref.kind == RUN else records.ReviewRun).where("id = ?", run_id).one(conn)
        if row is None:
            raise Refused("unknown", f"canopy has no record of {ref}")
        if row.status not in (RunStatus.RUNNING, ReviewRunStatus.RUNNING):
            raise Refused("ended", f"{ref} has ended ({row.status}); its agent can no longer hear an answer")
        standing = cards.of(row)
        question = standing.card.question if standing.card is not None else None
        if question is None or standing.asked_at is None:
            raise Refused("no_question", f"{ref} asks you no question")
        if asked_at is not None and asked_at != standing.asked_at:
            raise Refused("moved_on", f"{ref} asks you another question now: read it again before you answer")
        letters = cards.LETTERS[: len(question.options)]
        letter = next((x for x in letters if x == body.strip().upper()), None)
        option = question.option(letter) if letter is not None else None
        if letter is None or option is None:
            raise Refused("bad_answer", f"answer {ref} with one of {', '.join(letters)}: the options it gives")
        already = standing.answer == letter
        if not already and not cards.record_answer(conn, table, run_id, letter, standing.asked_at):
            raise Refused("no_question", f"{ref} asks you no question")
        answered = cards.Answered(question, standing.asked_at, letter, option, already=already, heard=False)
        run = f"review-{run_id}" if ref.kind == REVIEW else str(run_id)
        # Delivered while the transaction holds the journal's write lock, so two answers at once reach the agent in the
        # order they were recorded, and the one it hears last is the one the journal keeps.
        return dataclasses.replace(answered, heard=cards.deliver(cards.answers_dir(state_dir, run), answered))


def write_reply(
    conn: sqlite3.Connection,
    ref: Ref,
    text: str,
    *,
    channel: str,
    submission: str | None,
    answers: bool = True,
    comment: db.Comment | None = None,
) -> Replied:
    """Record an operator message `reply` checked, or another verb of the operator's writes. Call inside a transaction.

    Approving a feedback plan writes its message so, in the transaction that approves it (DESIGN §32): the caller has
    checked the operator, the subject, and the body's bound. Without `answers`, the message is the verb's instruction
    and answers no question: a question asked before it still waits on a reply (`latest_question`), and `submission`,
    which the verb makes distinct for each message it means to write, is recorded marked so (`INSTRUCTION`). With
    `comment`, the message is the operator's own tracker comment, and names it (`record_operator_comment`).

    Returns:
        What `reply` returns.
    """
    answered = _waiting_question(conn, ref) if answers else None
    if submission is None:
        # What the words are said to is in the id, so the same words said to what came next are a new message: the
        # message they answer, and for an exploration, the newest round it has started.
        if ref.kind == EXPLORATION:
            last = _newest_round(conn, int(ref.id))
            stored = _reply_key(ref, last.n if last else 0, text)
        else:
            stored = _reply_key(ref, answered or "", text)
    else:
        stored = f"{channel}:{submission}"
    if not answers:
        stored = f"{INSTRUCTION}{stored}"
    before = db.latest_message_id(conn)
    message_id = db.insert_message(
        conn,
        ref.kind,
        ref.id,
        source="operator",
        kind="reply",
        channel=channel,
        body=text,
        answers=answered,
        submission=stored,
        comment=comment,
    )
    new = message_id > before
    if new and ref.kind == TASK:
        # In the same transaction as the instruction. A claimed run hears it through the ordinary inbox.
        records.update(records.TaskCheckIn).set(status=CheckInStatus.SUPERSEDED, changed_at=db.now()).where(
            "task_id = ? AND status IN (?, ?, ?)",
            int(ref.id),
            CheckInStatus.ALLOWED,
            CheckInStatus.PENDING,
            CheckInStatus.REFUSED,
        ).run(conn)
    if not new:
        # The same submission again: what it answered then, whatever is waiting now.
        recorded = db.get_message(conn, message_id)
        answered = recorded.answers if recorded is not None else None
    return Replied(message_id=message_id, answers=answered, new=new)


def _reply_key(ref: Ref, said_to: int | str, text: str) -> str:
    return hashlib.sha256(f"{ref.kind}\0{ref.id}\0{said_to}\0{text}".encode()).hexdigest()[:32]


def check_subject(conn: sqlite3.Connection, ref: Ref, verb: Literal["reply", "attach"]) -> None:
    """Check that a subject can take a reply or an attachment, as `verb` says: a task or an epic not stopped.

    A ticket must be one canopy knows to take a reply, which answers a run; an attachment waits for any ticket's first
    run (DESIGN §22). A chore takes either too. An exploration takes a reply, its advice, until it is stopped. A
    refusal names the verb it refused.

    Raises:
        Refused: (`unknown`) a ticket that was neither started nor seen by a tick, for a reply, or a task, an epic, or
            an exploration canopy has no record of; (`stopped`) one of those three the operator stopped.
    """
    if ref.kind == TICKET:
        if verb == "reply" and db.get_start(conn, TICKET, ref.id) is None and db.get_ticket(conn, ref.id) is None:
            raise Refused(
                "unknown",
                f"canopy has no record of {ref}: label it and let a tick see it, or start it ({START_KEEPS_PRIVATE}), "
                "before replying, and put what its first run should know in the ticket's text",
            )
    elif ref.kind == TASK:
        task = records.view(_Stopped).from_("tasks").where("id = ?", int(ref.id)).one(conn)
        if task is None:
            raise Refused("unknown", f"canopy has no {ref} to {verb} to")
        if task.stopped_at is not None:
            raise Refused("stopped", f"{ref} is stopped, and nothing starts it again; submit a new task instead")
    elif ref.kind == EPIC:
        epic = records.view(_Stopped).from_("epics").where("id = ?", int(ref.id)).one(conn)
        if epic is None:
            raise Refused("unknown", f"canopy has no {ref} to {verb} to")
        if epic.stopped_at is not None:
            # A reply asks for its next plan, which no tick starts once it is stopped.
            raise Refused("stopped", f"{ref} is stopped, and nothing plans it again; submit a new epic instead")
    elif ref.kind == EXPLORATION:
        _check_exploration(conn, ref, verb)


@dataclass(frozen=True)
class _Stopped(records.View):
    """When the operator stopped a task or an epic, None while it is not stopped: no row is one canopy has not."""

    stopped_at: str | None


def _check_exploration(conn: sqlite3.Connection, ref: Ref, verb: str) -> records.Exploration:
    """Check that exploration `ref` can take the operator's advice: canopy has it, and it is not stopped.

    Returns:
        The exploration.

    Raises:
        Refused: (`unknown`) canopy has no record of it; (`stopped`) the operator stopped it.
    """
    exploration = records.select(records.Exploration).where("id = ?", int(ref.id)).one(conn)
    if exploration is None:
        raise Refused("unknown", f"canopy has no {ref} to {verb} to")
    if exploration.status is ExplorationStatus.STOPPED:
        # Advice is read by its next round, which no tick starts once it is stopped.
        raise Refused("stopped", f"{ref} is stopped, and no round reads advice now; open a new exploration instead")
    return exploration


def _newest_round(conn: sqlite3.Connection, exploration_id: int) -> records.ExplorationRound | None:
    """Return the newest round exploration `exploration_id` has started, or None while it has started none.

    Advice is said to an exploration as that round left it, or found it: a round started since has read what was
    sent before it, so the same words sent after it are advice anew, and sent before it the advice already waiting.
    """
    query = records.select(records.ExplorationRound).where("exploration_id = ?", exploration_id)
    return query.order_by("n DESC").limit(1).one(conn)


def _waiting_question(conn: sqlite3.Connection, ref: Ref) -> int | None:
    """Return the question an operator message to `ref` answers: a ticket's or a task's.

    Returns:
        The id of the subject's latest question that no operator message answering questions has followed, or None.
    """
    if ref.kind == TICKET:
        question = latest_question(conn, ref.id)
    elif ref.kind == TASK:
        question = task_question(conn, int(ref.id))
    else:
        question = None
    return question.id if question is not None else None


def dismiss(
    conn: sqlite3.Connection,
    ref: Ref,
    findings: Collection[str],
    *,
    channel: str,
    chores: Mapping[str, Chore],
    undo: bool = False,
    reason: DismissalReason | None = None,
) -> None:
    """Dismiss findings: a chore's, named by their ids (DESIGN §19), or a review run's, by their numbers (§21).

    A chore's open finding is kept off the attention list until it clears: the chore's runs still report it and its
    page still shows it, marked dismissed, and once an `ok` run leaves it out the dismissal is spent, so the finding is
    listed again if it comes back. A review's finding stays on the review's page, marked, and is left out of what a
    `resume` hands a worker and of the overseer's state block; on a review of a PR the loop does not own, what it made
    of the review's draft is dropped, and taking the dismissal back restores it (DESIGN §34). A review's finding is
    dismissed for a `reason`, which tells the reviewer's noise from a finding that held; a chore's takes none.
    Dismissing one again records the time and the reason anew; `undo` takes a dismissal back. The findings are
    dismissed together or not at all: one refused leaves every other as it was.

    Raises:
        Refused: `unsupported` for a subject that is not a chore or a review, `unknown` for a chore not in `chores`, a
            review run that does not exist or found nothing, or a finding the subject does not have (with `undo`, one
            not dismissed), `bad_finding` for no findings, or an id or number no finding can have, and `bad_reason`
            for a review's dismissal without a reason, or a reason given to a chore's dismissal or to an `undo`.
    """
    check_verb(ref, "dismiss")
    if not findings:
        raise Refused("bad_finding", "name one or more findings")
    if reason is not None and (undo or ref.kind != REVIEW):
        raise Refused("bad_reason", "only a review's dismissal takes a reason; taking one back takes none")
    if ref.kind == REVIEW:
        _dismiss_review(conn, ref, findings, channel=channel, undo=undo, reason=reason)
    else:
        _dismiss_chore(conn, ref, findings, channel=channel, chores=chores, undo=undo)


def _dismiss_chore(
    conn: sqlite3.Connection,
    ref: Ref,
    findings: Collection[str],
    *,
    channel: str,
    chores: Mapping[str, Chore],
    undo: bool,
) -> None:
    if ref.id not in chores:
        raise Refused("unknown", f"no chore {ref.id!r} is defined for this workspace")
    if any(len(f) > MAX_ID or not FINDING_ID_RE.fullmatch(f) for f in findings):
        raise Refused("bad_finding", f"a finding id matches {FINDING_ID_RE.pattern}, at most {MAX_ID} characters")
    ids = list(dict.fromkeys(findings))
    with db.transaction(conn):
        if undo:
            for finding in ids:
                if not chore_runs.delete_dismissal(conn, ref.id, finding):
                    raise Refused("unknown", f"{ref} has no dismissed finding {finding!r}")
            return
        state = chore_view.state_of(conn, ref.id, chores[ref.id])
        open_ids = {f.finding.id for f in state.findings()}
        for finding in ids:
            if finding not in open_ids:
                raise Refused("unknown", f"{ref} has no open finding {finding!r}")
            chore_runs.set_dismissal(conn, ref.id, finding, channel=channel)


def _dismiss_review(
    conn: sqlite3.Connection,
    ref: Ref,
    findings: Collection[str],
    *,
    channel: str,
    undo: bool,
    reason: DismissalReason | None,
) -> None:
    if not all(f.isascii() and f.isdigit() and 0 < len(f) <= 2 and int(f) > 0 for f in findings):  # noqa: PLR2004
        raise Refused("bad_finding", f"a review's finding is its number, from 1 to {review_result.MAX_FINDINGS}")
    numbers, run_id = sorted({int(f) for f in findings}), int(ref.id)
    with db.transaction(conn):
        if undo:
            for number in numbers:
                if not review_runs.delete_review_dismissal(conn, run_id, number):
                    raise Refused("unknown", f"{ref} has no dismissed finding {number}")
        else:
            if reason is None:
                raise Refused("bad_reason", f"say why: a review's finding is dismissed as {_REASONS}")
            run = review_runs.get_review_run(conn, run_id)
            if run is None:
                raise Refused("unknown", f"there is no review run {run_id}")
            stored = review_result.stored(run.result_json)
            found = len(stored.findings) if stored is not None and run.status is ReviewRunStatus.DONE else 0
            if numbers[-1] > found:
                raise Refused("unknown", f"{ref} has no finding {numbers[-1]}: it reported {found}")
            for number in numbers:
                review_runs.set_review_dismissal(conn, run_id, number, reason=reason, channel=channel)
        # A review of a PR the loop does not own drafts a review on it: a dismissal drops what the finding made of the
        # draft, and taking it back restores it (DESIGN §34).
        review_drafts.dismissed(conn, run_id, numbers, undo=undo, channel=channel)


def see(conn: sqlite3.Connection, refs: Sequence[Ref], *, channel: str) -> list[Ref]:
    """Mark each subject seen by the operator (DESIGN §22): a review run's result, once the run has ended.

    A subject is new to the operator until they see it, on its page or in the CLI; a mark authorizes nothing and no
    agent reads it. Seeing one again records nothing new. All of `refs` are marked, or none.

    Returns:
        The subjects not seen before, in the order given.

    Raises:
        Refused: `unsupported` for a subject whose kind takes no `seen`, `unknown` for a review run that does not exist,
            and `running` for one that has not ended, which has no result to see yet.
    """
    for ref in refs:
        check_verb(ref, "seen")
    unique = list(dict.fromkeys(refs))
    with db.transaction(conn):
        for ref in unique:
            run = review_runs.get_review_run(conn, int(ref.id))
            if run is None:
                raise Refused("unknown", f"there is no review run {ref.id}")
            if run.ended_at is None:
                raise Refused("running", f"{ref} is still running: it has no result to see yet")
        new = set(db.set_seen(conn, SeenKind.REVIEW, [ref.id for ref in unique], channel=channel))
    return [ref for ref in unique if ref.id in new]


@dataclass(frozen=True)
class Sent:
    """What `send` recorded: the ticket the message went to, and the reply it is."""

    ticket: str
    replied: Replied


def send(
    conn: sqlite3.Connection,
    ref: Ref,
    findings: Collection[int],
    *,
    channel: str,
    submission: str | None = None,
) -> Sent:
    """Send some of a review run's findings to a worker: the operator's go-ahead on them, as a reply (DESIGN §21).

    It records an operator message on the review's ticket that names the findings by number and the run by id, and
    the ones it leaves alone. The message is the instruction, as any reply is: the next tick reads it as the operator's
    go-ahead (DESIGN §7, D089) and resumes a worker with the run's findings, which addresses the ones it names. It names
    them and never quotes them, since a finding is the reviewer's text and the message is the operator's. A finding
    canopy held for the operator, a rebuttal of a worker's decline or a late one, is released, so the resume hands it
    on.

    Returns:
        The ticket, and the reply it recorded.

    Raises:
        Refused: `unsupported` for a subject that is not a review, `bad_finding` for no findings or a number no
            finding can have, `unknown` for a review run that does not exist or did not end `done` with findings, or a
            finding it does not have, `dismissed` for a finding the operator dismissed, and `not_ours` for a review of
            a PR that is not one of the loop's own (`own_pr`), which no worker pushes to. As `reply`:
            `bad_submission`, and `unknown` for a ticket canopy has no record of.
    """
    check_verb(ref, "send")
    numbers = sorted(set(findings))
    if not numbers or any(not 0 < n <= review_result.MAX_FINDINGS for n in numbers):
        raise Refused("bad_finding", f"name one or more findings by number, from 1 to {review_result.MAX_FINDINGS}")
    run_id = int(ref.id)
    run = review_runs.get_review_run(conn, run_id)
    if run is None:
        raise Refused("unknown", f"there is no review run {run_id}")
    stored = review_result.stored(run.result_json)
    found = len(stored.findings) if stored is not None and run.status is ReviewRunStatus.DONE else 0
    if numbers[-1] > found:
        raise Refused("unknown", f"{ref} has no finding {numbers[-1]}: it reported {found}")
    dismissed = review_runs.review_dismissals(conn, run_id)
    if held := [n for n in numbers if n in dismissed]:
        raise Refused("dismissed", f"{ref} {_numbered(held)} dismissed; undo the dismissal to send it")
    key = run.ticket_key
    if key is None or not own_pr(conn, run):
        raise Refused("not_ours", f"{ref} is of a PR the loop did not open, which no worker pushes to")
    left = tuple(n for n in range(1, found + 1) if n not in numbers and n not in dismissed)
    body = f"Address {_numbered(numbers, verb=False)} of canopy's review run {run_id}, of commit {run.sha[:12]}."
    if left:
        body += f" Leave its {_numbered(left, verb=False)} alone."
    replied = reply(conn, Ref(TICKET, key), body, channel=channel, submission=submission)
    # A finding canopy held for the operator is theirs to send: sent, it reaches a worker (DESIGN §21).
    review_runs.release_holds(conn, run_id, numbers, channel=channel)
    return Sent(ticket=key, replied=replied)


def own_pr(conn: sqlite3.Connection, run: records.ReviewRun) -> bool:
    """Whether review run `run` is of one of the loop's own PRs, and its ticket's unit still has that PR.

    Only such a review's findings can be sent to a worker (DESIGN §21). Its purpose was checked when it started; the
    unit is checked again because `canopy forget` clears it, and a forgotten ticket's next PR is another PR.

    Returns:
        True when the run's purpose is `own` and its ticket's unit in its repository has the run's PR.
    """
    return (
        run.purpose == "own"
        and run.ticket_key is not None
        and review_runs.is_unit_pr(conn, run.ticket_key, run.pr_url, repo=run.repo)
    )


def _numbered(numbers: Collection[int], *, verb: bool = True) -> str:
    # `finding 2 is`, `findings 1 and 3 are`, `findings 1, 3, and 5`.
    words = [str(n) for n in numbers]
    if len(words) == 1:
        return f"finding {words[0]}{' is' if verb else ''}"
    listed = f"{words[0]} and {words[1]}" if len(words) == 2 else f"{', '.join(words[:-1])}, and {words[-1]}"  # noqa: PLR2004
    return f"findings {listed}{' are' if verb else ''}"


@dataclass(frozen=True)
class Forgot:
    """What `forget` cleared: the ticket's branch and its units' PRs, as the journal had them."""

    branch: str | None
    prs: Sequence[str]
    #: Whether the ticket itself was removed: the journal held nothing of it but its decisions (`db.holds_nothing_of`).
    removed: bool = False


def forget(conn: sqlite3.Connection, ref: Ref, *, channel: str, dispatch_lock: Path) -> Forgot:
    """Forget a ticket's work, so its next `implement` starts over on a new branch (DESIGN §22).

    Clears its branch, units, phases, and done flag, and marks where the loop's view of it begins: the overseer's state
    block and the attention list skip its earlier runs, and its waiting question, new operator messages, and a private
    worker's conversation skip its earlier messages. The runs stay, so attempt limits still count them (D030), and the
    cursors stay, so what was handled stays handled. Each forget is recorded, from `channel`, with what it dropped. It
    holds the dispatch lock, so a dispatch that read the old branch cannot record it again afterwards.

    A ticket the journal holds nothing of but its decisions, which no source ever observed, such as a key the overseer
    named from nowhere, is removed instead, its decisions kept: no tracker read asks for it again, and no tick decides
    it. Nothing of it was ever more than a key.

    Returns:
        The ticket's branch and its units' PRs, as the journal had them before they were cleared, and whether the
        ticket itself was removed.

    Raises:
        Refused: `unsupported` for a subject that is not a ticket, `unknown` for a ticket canopy has no record of,
            `running` while a run works it, `already_forgotten` for one with nothing new since its last forget, `held`
            for one to remove that another record of the journal names.
    """
    check_verb(ref, "forget")
    with lock.hold(dispatch_lock, wait=True), db.transaction(conn):
        ticket = db.get_ticket(conn, ref.id)
        if ticket is None:
            raise Refused("unknown", f"canopy has no record of {ref}, so there is nothing to forget")
        running = db.running_run_of(conn, ref.id)
        if running is not None:
            raise Refused(
                "running",
                f"run {running.id} ({running.kind}) is working {ref}; wait for it to end, or on a started "
                f"ticket end it with `canopy stop {ref} --now`",
            )
        if db.holds_nothing_of(conn, ref.id):
            try:
                db.remove_ticket(conn, ref.id)
            except sqlite3.IntegrityError:
                raise Refused(
                    "held",
                    f"no source ever observed {ref}, but the journal holds records that name it, so it is kept",
                ) from None
            return Forgot(branch=None, prs=[], removed=True)
        if not db.worked_since_forget(conn, ticket):
            raise Refused(
                "already_forgotten",
                f"{ref} has had no run, message, branch, or PR since you forgot it, so there is nothing new to forget",
            )
        prs = [str(u.pr_url) for u in db.units(conn, ref.id) if u.pr_url]
        db.forget_ticket(conn, ref.id, channel=channel, branch=ticket.branch, prs=prs)
        # Its notes are about work that is gone, as its earlier runs' reports are (DESIGN §28, Retention).
        memory.end_ticket_notes(conn, ref.id, "forgotten work")
    return Forgot(branch=ticket.branch, prs=prs)


# Comments a source observed


def record_comment(
    conn: sqlite3.Connection,
    key: str,
    comment: db.Comment,
    *,
    source: str,
    body: str,
    channel: str,
) -> bool:
    """Record a comment a source observed on ticket `key` in its conversation, once per ticket and comment id (§35).

    The source cut the body and decided whether it carries the workers' marks (D069), as it recorded the observation:
    `source` is `worker` for one that does, else the source's own, such as `tracker`. Either way it authorizes
    nothing here: phases, `awaiting_reply`, and the loop's wake read operator messages, and phases a comment on an
    artifact only as `artifact_authority` decides it is authority. A comment already in the
    conversation, such as one the overseer mirrored before M37, keeps the message it was recorded as. Call inside the
    transaction that records the observation.

    Returns:
        True if it was new to the conversation.
    """
    if db.comment_message(conn, TICKET, key, comment.id) is not None:
        return False
    db.insert_message(conn, TICKET, key, source=source, kind="comment", channel=channel, body=body, comment=comment)
    return True


def record_operator_comment(conn: sqlite3.Connection, key: str, comment: db.Comment, text: str) -> bool:
    """Record the operator's own comment on private ticket `key` as their message, as `canopy reply` records one (§22).

    The tracker source decided, in code, that a listed account of the operator's wrote it without the workers' marks
    (D069), as a `slack` source decides a reply is theirs. Only a comment written since the ticket's latest start
    counts: a ticket's first read brings its whole history, and what the operator wrote before starting it was not
    said to its workers. It answers the ticket's latest question, and names the comment, whose id is its submission,
    so a second read records nothing new. Call inside the transaction that records the observation.

    Returns:
        True if it is the operator's message; False, for the caller to record the comment as data, on a ticket that is
        not started, for a comment written before its start or already in the conversation, or for an empty text or
        one past `MAX_OPERATOR`, which `reply` would refuse.
    """
    record = start_of(conn, key)
    if record is None or not is_started(record) or comment.at <= record.started_at:
        return False
    if db.comment_message(conn, TICKET, key, comment.id) is not None:
        return False
    if not text or len(text) > MAX_OPERATOR:
        return False
    write_reply(conn, Ref(TICKET, key), text, channel=TRACKER, submission=comment.id, comment=comment)
    return True


def mark(text: str, prefix: str, suffix: str) -> str:
    """Return `text` with the marks workers put on their comments (D069): the prefix before it, the suffix below it.

    Returns:
        The text, starting with `prefix` and ending with `suffix`, whichever are set.
    """
    marked = f"{prefix} {text}" if prefix else text
    return f"{marked}\n\n{suffix}" if suffix else marked


def worker_marked(body: str, prefix: str, suffix: str) -> bool:
    """Whether a comment carries every mark workers put on theirs (D069).

    It starts with the prefix and ends with the suffix, whichever are set, and its last line is not a quote.

    Returns:
        True if it carries them all; False for an empty body, or when neither prefix nor suffix is set.
    """
    text = body.strip()
    if not text or (not prefix and not suffix):
        return False
    if prefix and not text.startswith(prefix):
        return False
    return not suffix or (text.endswith(suffix) and not text.splitlines()[-1].lstrip().startswith(">"))


# What the harness reads


def latest_question(conn: sqlite3.Connection, key: str) -> records.Message | None:
    """Return a ticket's latest question if no operator message that answers questions came after it, else None.

    A question asked before the operator forgot the ticket's work waits on nothing.
    """
    row = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ?", TICKET, key)
        .where("kind = 'question' AND id > ?", db.forgotten_message_id(conn, key))
        .order_by("id DESC")
        .limit(1)
        .one(conn)
    )
    if row is None or any(answers_questions(m) for m in operator_messages_after(conn, key, row.id)):
        return None
    return row


def answers_questions(message: records.Message) -> bool:
    """Whether an operator message answers a question asked before it: a reply does, a verb's instruction does not.

    Returns:
        False for a message an operator verb wrote as its instruction (`write_reply` without `answers`), else True.
    """
    return not (message.submission or "").startswith(INSTRUCTION)


def task_question(conn: sqlite3.Connection, task_id: int) -> records.Message | None:
    """Return task `task_id`'s latest question if no operator message came after it, else None (DESIGN §36)."""
    row = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND kind = 'question'", TASK, str(task_id))
        .order_by("id DESC")
        .limit(1)
        .one(conn)
    )
    if row is None:
        return None
    replied = records.select(records.Message).where(
        "subject_kind = ? AND subject_id = ? AND source = 'operator' AND id > ?",
        TASK,
        str(task_id),
        row.id,
    )
    return None if replied.exists(conn) else row


@dataclass(frozen=True)
class Awaiting:
    """A started ticket waiting on the operator: its latest question, which no operator message came after."""

    key: str
    message_id: int
    question: str


def awaiting(conn: sqlite3.Connection) -> list[Awaiting]:
    """Return every started, open ticket whose latest question has no operator message after it, by key."""
    found: list[Awaiting] = []
    started = (
        sql.select("s.subject_id")
        .from_("starts s")
        .left_join("tickets t ON t.key = s.subject_id")
        .where("s.subject_kind = ? AND s.status = 'started' AND coalesce(t.done, 0) = 0", TICKET)
        .order_by("s.subject_id")
    )
    for key in records.fetch_values(conn, str, started):
        question = latest_question(conn, key)
        if question is not None:
            found.append(Awaiting(key, question.id, question.body))
    return found


def stopped(conn: sqlite3.Connection) -> list[str]:
    """Return every ticket the operator stopped, by key: what the overseer decides nothing about (DESIGN §22)."""
    stops = (
        sql.select("subject_id")
        .from_("starts")
        .where("subject_kind = ? AND status = 'stopped'", TICKET)
        .order_by("subject_id")
    )
    return records.fetch_values(conn, str, stops)


def operator_messages_after(conn: sqlite3.Connection, key: str, after: int) -> list[records.Message]:
    """Return a ticket's operator messages newer than message id `after` that no run has answered, oldest first.

    A message to a running run that the run fetched and then reported on is answered, and left out, as one past the
    ticket's message cursor is (DESIGN §44): its run said what it did with it.
    """
    return (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND source = 'operator' AND id > ?", TICKET, key, after)
        .where("id NOT IN ({})", run_inbox.HEARD)
        .order_by("id")
        .all(conn)
    )


class OperatorMessage(TypedDict):
    """One of the operator's messages as the overseer's state block carries it."""

    id: int
    at: str
    # The message it replies to, when the channel knew it.
    answers: int | None
    body: str


class AwaitingReply(TypedDict):
    """The question a private ticket's worker asked that no operator message has followed."""

    message_id: int
    run_id: int | None
    at: str


class PrivateSection(TypedDict):
    """A started ticket's `private` key in the overseer's state block (DESIGN §22)."""

    started_at: str
    message_cursor: int | None
    new_operator_messages: list[OperatorMessage]
    awaiting_reply: AwaitingReply | None


class OperatorSection(TypedDict):
    """A public ticket's `operator` key in the overseer's state block (DESIGN §7, D089).

    `artifact_comments` only when it has some: the comments on its artifacts that are authority (DESIGN §38).
    """

    message_cursor: int | None
    new_operator_messages: list[OperatorMessage]
    artifact_comments: NotRequired[list[ArtifactComment]]


class ArtifactComment(TypedDict):
    """A comment on an artifact that is authority, as the overseer's state block carries it (DESIGN §38).

    `id` is its message's, which a `message` cursor names; `comment` the store's comment, as the message names it.
    """

    id: int
    at: str
    author: str | None
    comment: str | None
    body: str


def state_section(conn: sqlite3.Connection, ticket: records.Ticket) -> PrivateSection | None:
    """Return a started ticket's part of the overseer's state block, or None for a public ticket (DESIGN §22).

    It carries the operator's messages newer than the ticket's message cursor, and the question waiting on a reply.
    Messages from before the operator forgot the ticket's work are not new, whatever the cursor says. A stopped ticket
    is not asked for: the block names it only by key (`stopped`).
    """
    key = ticket.key
    record = start_of(conn, key)
    if record is None:
        return None
    cursor = ticket.last_message_id or 0
    forgotten = ticket.forgotten_message_id or 0
    question = latest_question(conn, key)
    return {
        "started_at": record.started_at,
        "message_cursor": cursor or None,
        "new_operator_messages": [
            _operator_message(m) for m in operator_messages_after(conn, key, max(cursor, forgotten))
        ],
        "awaiting_reply": None
        if question is None
        else {"message_id": question.id, "run_id": question.run_id, "at": question.at},
    }


def operator_section(
    conn: sqlite3.Connection,
    ticket: records.Ticket,
    *,
    authorized: Sequence[records.Message],
) -> OperatorSection | None:
    """Return a public ticket's operator messages for the overseer's state block, or None when it has no new ones.

    They are the operator's replies (DESIGN §22) newer than the ticket's message cursor, and after any forget, and of
    `authorized`, the messages of the ticket's comments on artifacts that are authority (`artifact_authority`), those
    newer than the cursor (§38). The overseer reads both as instructions, as it reads an authorized reply on the
    ticket (DESIGN §7). A private ticket's are in its own section (`state_section`).
    """
    key = ticket.key
    if start_of(conn, key) is not None:
        return None
    cursor = ticket.last_message_id or 0
    forgotten = ticket.forgotten_message_id or 0
    messages = operator_messages_after(conn, key, max(cursor, forgotten))
    comments = [m for m in authorized if m.id > max(cursor, forgotten)]
    if not messages and not comments:
        return None
    found: OperatorSection = {
        "message_cursor": cursor or None,
        "new_operator_messages": [_operator_message(m) for m in messages],
    }
    if comments:
        found["artifact_comments"] = [
            {"id": m.id, "at": m.at, "author": m.author, "comment": m.comment_id, "body": m.body} for m in comments
        ]
    return found


def _operator_message(row: records.Message) -> OperatorMessage:
    return {"id": row.id, "at": row.at, "answers": row.answers, "body": row.body}


def has_operator_messages(conn: sqlite3.Connection, key: str) -> bool:
    """Whether the operator has written to a ticket in canopy since any forget: what its worker must hear (D093).

    Returns:
        True if the ticket has an operator message newer than its last forget, one a run answered among them: what
        the operator told one run, the next still hears.
    """
    query = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND source = 'operator'", TICKET, key)
        .where("id > ?", db.forgotten_message_id(conn, key))
    )
    return query.exists(conn)


def prompt_operator_messages(
    conn: sqlite3.Connection,
    key: str,
    *,
    authorized: Sequence[records.Message],
) -> str | None:
    """Return a public worker's `{{OPERATOR_MESSAGES}}`: the operator's replies, oldest first, bounded.

    A public ticket's worker hears the operator here rather than on the ticket (DESIGN §22, D089), and, of
    `authorized`, the comments on the ticket's artifacts that are authority (`artifact_authority`, §38), each marked
    so. The questions workers reported come with them, so a reply to message N names something the worker can read
    (D093); the rest of the conversation is on the tracker. The bound drops none of the operator's or the authorized
    that are new since the ticket's message cursor, which the run's start moves past them. Messages from before the
    operator forgot the ticket's work are left out.

    Returns:
        The messages; None, which leaves the prompt's section out, when there are none.
    """
    forgotten = db.forgotten_message_id(conn, key)
    comments = {m.id: m for m in authorized if m.id > forgotten}
    if not has_operator_messages(conn, key) and not comments:
        return None
    rows = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND id > ?", TICKET, key, forgotten)
        .where("source = 'operator' OR kind = 'question'")
        .all(conn)
    )
    messages = sorted({**{m.id: m for m in rows}, **comments}.values(), key=lambda m: m.id)
    cursor = _message_cursor(conn, key)
    new = {m.id for m in operator_messages_after(conn, key, cursor)} | {i for i in comments if i > cursor}
    return _bounded(messages, new=new, authority=comments.keys())


def prompt_conversation(conn: sqlite3.Connection, key: str) -> str | None:
    """Return a private worker prompt's `{{CONVERSATION}}`: the ticket's latest messages, oldest first, bounded.

    Messages from before the operator forgot the ticket's work are left out: they are about work that is gone. So is a
    an old triage's report: model text written from the ticket, which no other run hears (M55).
    So are canopy's notes: they say what the loop did, which the worker knows, and quote the overseer's reasons.
    The bound drops none of the operator's messages new since the ticket's message cursor, which the run's start moves
    past them, however many comments and reports came after.

    Returns:
        The messages; None, which leaves the prompt's section out, when there are none.
    """
    rows = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND id > ?", TICKET, key, db.forgotten_message_id(conn, key))
        .where("source != ?", CANOPY)
        .where("run_id IS NULL OR run_id NOT IN (SELECT id FROM runs WHERE kind = ?)", RunKind.NEEDS_PLAN)
        .order_by("id")
        .all(conn)
    )
    return _bounded(rows, new={m.id for m in operator_messages_after(conn, key, _message_cursor(conn, key))})


def prompt_previous_runs(conn: sqlite3.Connection, key: str) -> str | None:
    """Return a public worker's `{{PREVIOUS_RUNS}}`: what the ticket's latest runs reported, oldest first.

    Each run's kind, how it ended, its report, and a `blocked` run's question, as the run recorded them
    (`run_messages`). Every run starts a fresh session, so this is how a worker learns what the runs before it
    concluded (DESIGN §8). A private worker reads the same reports in its conversation. Runs from before the operator
    forgot the ticket's work are left out, and so are old triages, whose reason no worker hears (M55). A summary and
    a question are each at most 2000 characters (`worker.MAX_TEXT`), so the section is bounded.

    Returns:
        The reports; None, which leaves the prompt's section out, when no earlier run has ended.
    """
    blocks: list[str] = []
    for run in db.ended_runs_of(conn, key, PREVIOUS_RUNS, skip_kind=RunKind.NEEDS_PLAN):
        ended = f" at {run.ended_at}" if run.ended_at else ""
        lines = [f"Run {run.id}, `{run.kind}`, ended `{run.status}`{ended}."]
        for m in db.run_messages(conn, run.id):
            lines += [f"Its {m.kind}:", quoted(m.body)]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) or None


class ChoreNote(TypedDict):
    """One of the operator's notes to a chore, as its prompt carries it (DESIGN §19)."""

    id: int
    at: str
    note: str


def prompt_task_conversation(conn: sqlite3.Connection, task_id: int, up_to: int | None) -> str | None:
    """Return a task prompt's `{{CONVERSATION}}`: its messages up to message `up_to`, oldest first, bounded (§36).

    They are its earlier runs' reports and questions, data, and the operator's replies, instructions; the task's own
    text is the prompt's `{{TASK}}`. The bound drops no reply that no earlier run reported on: this run takes them all,
    so one left out would start no other.

    Returns:
        The messages; None, which leaves the prompt's section out, when there are none, as for a task's first run.
    """
    if up_to is None:
        return None
    rows = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND id <= ?", TASK, str(task_id), up_to)
        .order_by("id")
        .all(conn)
    )
    return _bounded(rows, new=_unreported_replies(conn, task_id))


def _unreported_replies(conn: sqlite3.Connection, task_id: int) -> set[int]:
    # The operator's messages to a task past the newest its last run that ended with a report was given, but for those
    # that a run fetched as it worked and then reported on.
    reported = records.select(records.TaskRun).where("task_id = ?", task_id)
    reported = reported.where("status IN (?, ?)", RunStatus.DONE, RunStatus.BLOCKED).order_by("id DESC").limit(1)
    last = reported.one(conn)
    replies = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND source = 'operator'", TASK, str(task_id))
        .where("id > ?", (last.message_id or 0) if last is not None else 0)
        .where("id NOT IN ({})", run_inbox.HEARD)
        .all(conn)
    )
    return {m.id for m in replies}


def chore_notes(conn: sqlite3.Connection, name: str) -> list[ChoreNote]:
    """Return what a chore's prompt carries of the operator's notes to it: the latest, oldest first (DESIGN §19)."""
    return [{"id": m.id, "at": m.at, "note": printable(m.body)} for m in db.messages_of(conn, CHORE, name, CHORE_NOTES)]


def _message_cursor(conn: sqlite3.Connection, key: str) -> int:
    # The newest message of a ticket that its message cursor or a forget has passed; a run's start moves the cursor only
    # after its prompt is rendered, so what is past this is what the run must hear.
    ticket = db.get_ticket(conn, key)
    return 0 if ticket is None else max(ticket.last_message_id or 0, ticket.forgotten_message_id or 0)


def _bounded(
    messages: Sequence[records.Message],
    *,
    new: AbstractSet[int] = frozenset(),
    authority: AbstractSet[int] = frozenset(),
) -> str | None:
    # Of `messages`, oldest first: every one in `new`, which no later prompt is sure to carry, whatever its size, each
    # with the message it answers, which it may make no sense without, and the newest message; then the newest others
    # while all of them fit in PROMPT_MESSAGES and PROMPT_CHARS. They stay oldest first, under a note of how many were
    # left out, which may be from between those kept.
    always = new | {m.answers for m in messages if m.id in new} | {m.id for m in messages[-1:]}
    kept = {m.id: _prompt_message(m, authority=m.id in authority) for m in messages if m.id in always}
    total = sum(len(block) for block in kept.values())
    for m in reversed(messages):
        if m.id in kept:
            continue
        block = _prompt_message(m, authority=m.id in authority)
        total += len(block)
        if len(kept) >= PROMPT_MESSAGES or total > PROMPT_CHARS:
            break
        kept[m.id] = block
    if not kept:
        return None
    left_out = len(messages) - len(kept)
    note = [f"[{left_out} other messages are left out.]"] if left_out else []
    return "\n\n".join([*note, *(kept[i] for i in sorted(kept))])


def _prompt_message(m: records.Message, *, authority: bool = False) -> str:
    if m.source == "operator":
        what = "the operator's reply" + (f" to message {m.answers}" if m.answers else "")
    elif m.comment_id is not None:
        # A tracker or artifact comment a source observed, or the overseer mirrored before M37: data, whoever wrote it
        # (§22, §38), but a comment on an artifact that `artifact_authority` found authority.
        whose = "an earlier worker's" if m.source == "worker" else f"account {m.author}'s"
        where = "artifact" if m.channel == ARTIFACTS else "tracker"
        said = "an instruction, from an author the operator lists" if authority else "data"
        what = f"{whose} {where} comment {m.comment_id}, {said}"
    else:
        run = m.run_id or m.task_run_id
        what = f"an earlier worker's {m.kind}" + (f", run {run}" if run else "")
    return f"Message {m.id}, {what}, at {m.at}:\n{quoted(m.body)}"


# A tick's note


def note(
    conn: sqlite3.Connection,
    key: str,
    body: str,
    *,
    answers: int | None = None,
    run_id: int | None = None,
) -> int:
    """Record canopy's note on ticket `key`: what a tick did about the operator's messages, the newest `answers`.

    Or, with `run_id`, what canopy did or left undone as that run closed, which the run's own report does not say.

    Returns:
        The note's id.
    """
    return db.insert_message(
        conn,
        TICKET,
        key,
        source=CANOPY,
        kind=NOTE,
        channel="tick" if run_id is None else "run",
        body=body,
        run_id=run_id,
        answers=answers,
    )


# A run's messages


def run_messages(status: RunStatus, result_json: str | None) -> list[tuple[str, str]]:
    """Return the `(kind, body)` messages a run that closed as `status` reports.

    That is a report, and for a `blocked` run its question. The report is the worker's summary, an old triage's reason,
    or the harness's note, or the status, then each PR on a line of its own. A ticket's run names its PRs by
    repository, a task's in a list (DESIGN §36).
    """
    result = contract.stored_object(result_json)
    # An old triage's report is its reason (M55).
    summary = (
        _text(result.get("summary")) or _text(result.get("reason")) or _text(result.get("harness")) or f"ended {status}"
    )
    prs = result.get("prs")
    listed: list[object] = list(prs.values()) if isinstance(prs, dict) else prs if isinstance(prs, list) else []
    urls = [str(u) for u in listed if isinstance(u, str) and u]
    found = [("report", "\n".join([summary, *urls]))]
    question = _text(result.get("question"))
    if status == RunStatus.BLOCKED and question:
        found.append(("question", question))
    return found


def close_run(
    conn: sqlite3.Connection,
    config: Config,
    run: records.Run,
    status: RunStatus,
    result_json: str | None,
    *,
    then: Callable[[], object] | None = None,
) -> bool:
    """Close a running run as `status`, recording its messages and its `run.ended` event with it, in one transaction.

    `then` writes what else the run reported in the same transaction, such as its memory (DESIGN §28).

    Returns:
        True if this closed the run. False if it was already closed: nothing is recorded.
    """
    return db.finish_ticket_run(
        conn,
        run.id,
        status,
        result_json,
        messages=run_messages(status, result_json),
        event=outbox.run_ended(config, run, status, result_json),
        then=then,
    )


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""
