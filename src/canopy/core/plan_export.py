"""Plans exported into a directory of the operator's, each with what the journal records of it (DESIGN §25).

`export` writes every plan and feedback plan the journal records, superseded ones included, to `<dest>/<KEY>/`: a front
matter of its row and its planner's persona, models, and cost, then its file as it stands now. These are what a copy
of `plans/` alone would lose: whether the plan was approved, by whom, and as which hash, in whose voice it was written,
by which model, and at what cost, its own run's and every run it took to get there. The file's name says which plan it
is and where it stands, so a listing reads without opening one: its run, its status in capitals so it stands out, then
its title as a slug (`name`), as `412-APPROVED-export-reports-as-csv.md`; a plan that gives itself no title takes its
ticket's in the journal.

An export is the same bytes for the same plan and row, so a file is rewritten only when its plan's file or row changed,
and a git repository at `dest` sees a change only where there is one. When a plan's status or title changes, so does its
name: the export writes the new name, then removes the plan's file under any name it had before, and nothing else, so
git sees a rename. A plan whose file is missing or no plan is left as it was exported before, if it was. A file is
written under a temporary name, then renamed into place, so no reader sees half of one and a link at its name is
replaced, never followed.

Beside each plan goes the prompt its planner was given, unless `prompts` is off: `<run>-PROMPT.md`, its bytes as canopy
wrote them beside the run's log. It never changes, so its name changes only where an earlier export wrote it as
`<run>-prompt.md`. A plan whose run has no prompt there, as one from before prompts were kept, has none exported, and
one exported before is left.

Beside a plan the operator edited goes the plan as its planner wrote it, `<run>-ORIGINAL.md`: the copy `plans.write`
kept, its bytes as written, and only while that copy still has the hash its row recorded. Like a prompt it never
changes, and one exported before is left. A plan as its planner wrote it has none, nor does one written before canopy
kept the copy.

Beside a ticket's plans goes its conversation (DESIGN §22) when `conversations` is on: `CONVERSATION.md`, every message
the journal records on the ticket, oldest first, each body quoted under a heading of what canopy recorded of it, so no
body can pass for another message. A message is never changed or deleted, so the file changes only when one is added;
one exported before is left when `conversations` is off.

Beside them too go the operator's comments on the ticket's plans (DESIGN §25, Commenting on a plan) when `comments` is
on: `COMMENTS.md`, every thread, open and resolved, with its passage and its replies, each quoted as a conversation's
bodies are. A thread can be edited, resolved, or deleted, so the file is rewritten whenever it changes, and once
exported, it is kept up to date even after its last thread is deleted.

With `indexes`, each ticket's directory gets a `README.md` listing its plans, newest first, each linked with its prompt,
its original, its conversation, and its comments, then the work that followed them: each implement and resume, with the
plan it followed, and each PR of the ticket's with its state as canopy last read it. `dest` gets one listing every
ticket by its newest plan, with its PRs' states, so a forge that shows a directory's README shows each listing. An
index is canopy's only while `INDEX_MARK` opens it: a `README.md` that does not, a link among them, is the operator's
and never touched, and deleting the line takes one over. A plan's title is model text (TRUST_MODEL T1), so an index
escapes every character in it Markdown reads as markup and never puts it inside a link: it shows as text, never as a
link with a hidden target, an image, or HTML. A PR's URL is a link only when it is a plain PR URL with nothing Markdown
reads in it. An index is written once its ticket, or for `dest` every ticket, was checked, so `limit` leaves it for the
export that finishes them. A plan an index lists without
reading it has the title kept with its fingerprint.

A history of thousands of plans is exported each tick, so an export reads only what may have changed: for each plan it
found exported as it stands, it keeps a fingerprint of its row and of every file's stat in the state directory, and
next time skips a plan whose fingerprint still matches with a stat of each file and no read (`_Seen`). With `limit`,
it stops once it has written that many files, so a long history goes in over several exports.
"""

from __future__ import annotations

import collections
import contextlib
import dataclasses
import hashlib
import itertools
import json
import os
import re
import secrets
import stat
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Self
from urllib.parse import quote

from canopy.core import contract, db, plan_threads, plans, records, run_models, sql
from canopy.core.conversation import KEY_RE, MAX_KEY, MAX_PR_URL, PR_URL_RE
from canopy.core.vocab import PlanStatus, RunKind
from canopy.infra.text import printable

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable, Iterator, Mapping, Sequence
    from collections.abc import Set as AbstractSet

#: Which of a ticket's plans a file is: the plan before its implement (§25), or one before a resume (§32).
type Kind = Literal["plan", "feedback plan"]

#: A ticket's conversation's name in an export, beside its plans.
CONVERSATION_NAME: Final = "CONVERSATION.md"
#: The name of the operator's comments on a ticket's plans in an export, beside its plans.
COMMENTS_NAME: Final = "COMMENTS.md"
#: Each sort of file an export writes, as `counted` counts them, in its order: the noun, then its plural.
SORTS: Final[Sequence[tuple[str, str]]] = (
    ("plan", "plans"),
    ("original", "originals"),
    ("prompt", "prompts"),
    ("conversation", "conversations"),
    ("comments file", "comments files"),
    ("README", "READMEs"),
)
#: An index's name in an export: one in each ticket's directory, and one in `dest` for every ticket.
INDEX_NAME: Final = "README.md"
#: The line that opens every index canopy writes, so an export rewrites only its own.
INDEX_MARK: Final = "<!-- Written by canopy: each export rewrites this file while this line opens it. -->\n"
#: Where, under the state directory, each destination's fingerprints are kept (`_Seen`), one file for each.
SEEN_DIR: Final = "plan-exports"
_DIR_MODE: Final = 0o700
_FILE_MODE: Final = 0o600
_FRONT_MATTER: Final = "---\n"
#: Bumped whenever `document` or `name` changes, or what `_Seen` keeps of a plan, so every plan exported before is read
#: and compared again.
_FORMAT: Final = 10
#: A plan's columns its front matter leaves out: the hashes of its ticket's text at approval, which tell a reader of the
#: archive nothing the plan does not, and would bury the plan's own lines, so an approval no longer reads as a rename.
_UNEXPORTED: Final = frozenset({"approved_title_sha256", "approved_body_sha256"})
#: A plan's flags its front matter carries only when set, so a plan from before one existed exports as it did.
_ONLY_WHEN_SET: Final = frozenset({"approved_split"})
#: The decimal places of a cost in a front matter: a millionth of a dollar, below what any run's cost is reported to.
_COST_DIGITS: Final = 6
#: The most characters of a title a file's name carries.
_MAX_SLUG: Final = 60
#: The most characters of a title an index shows.
_MAX_INDEX_TITLE: Final = 100
#: What a line of Markdown text reads as markup: a link or an image, a tag, an entity, emphasis, code, math, a table's
#: cell, and the escape itself. A backslash before each makes it literal.
_MARKUP_RE: Final = re.compile(r"([\\`*_~\[\]()<>|&$])")
#: A prompt's name in an export, `<run>-PROMPT.md`, or `<run>-prompt.md` as earlier exports wrote it: never a plan's,
#: which always has a status after its run.
_PROMPT_NAME_RE: Final = re.compile(r"\d+-(?:PROMPT|prompt)\.md")
#: An original's name in an export, `<run>-ORIGINAL.md`: never a plan's either.
_ORIGINAL_NAME_RE: Final = re.compile(r"\d+-ORIGINAL\.md")
#: What a PR's URL holds to be a link in an index: nothing that could end the link or start markup of its own.
_LINKABLE_URL_RE: Final = re.compile(r"https://[A-Za-z0-9._~:/?#@!$&'*+,;=%-]+")
#: The runs an index lists as the work that followed a ticket's plans: every kind that works on its branch.
_WORK_KINDS: Final = (RunKind.IMPLEMENT, RunKind.FIX_CI, RunKind.RESUME)
#: What a planner's heading opens with before the ticket's title (the plan prompts' outline): `Plan: KEY`.
_HEADING_PREFIX: Final = re.compile(r"(?:feedback\s+)?plan(?:\s*:|\s*$)\s*", re.IGNORECASE)
#: What a planner puts between a heading's key and its title, as `PROJ-1 — Title`, or leaves at its end, as `Title -`:
#: a character class's members. Each is the planner's only where a space sets it apart, so `--dry-run` keeps its own.
_SEPARATORS: Final = r"\-\u2010-\u2015:,;|/·•"
#: A separator a space sets apart at a title's end.
_TRAILING_SEPARATOR: Final = re.compile(rf"(?:\s+[{_SEPARATORS}]+)+$")
#: A heading's closing sequence: `#`s a space sets apart at its end, or the whole of it, so `C#` keeps its own.
_CLOSING_HASHES: Final = re.compile(r"(?:^|\s+)#+$")
#: How long before an export a file must have last changed for its stat to stand for its bytes. A file changed in the
#: same tick of the filesystem's clock as it was read can change again with the same stat, git's "racily clean" case.
_SETTLED_NS: Final = 2_000_000_000


@dataclass(frozen=True)
class Skipped:
    """A plan not exported: its file under the state directory is not a plan, and why."""

    kind: Kind
    ticket_key: str
    run_id: int
    problem: plans.Problem


@dataclass(frozen=True)
class Exported:
    """What an export did."""

    #: The files it wrote, new or changed, relative to `dest`.
    written: Sequence[str]
    #: How many plans and conversations it found already exported as they stand.
    unchanged: int
    #: The plans it could not export.
    skipped: Sequence[Skipped]
    #: How many plans, conversations, and indexes it left unchecked, having written its `limit` of files first.
    left: int = 0
    #: The files it removed, relative to `dest`: each a plan's or prompt's earlier name, the file now under a new one.
    #: On a filesystem that ignores case, a name that differs in case alone names the new file, so is gone, not removed.
    removed: Sequence[str] = dataclasses.field(default_factory=list[str])


@dataclass(frozen=True)
class Planner:
    """What the journal records of the runs that wrote a plan, beyond the plan's own row."""

    #: The persona it was given (DESIGN §31); None for a run from before canopy recorded it.
    persona: str | None = None
    #: The model canopy chose for it (DESIGN §13), as it asked the runtime for it; None when it chose none, so the run
    #: went to the runtime's default, and for a run from before canopy chose one.
    model: str | None = None
    #: Each model its session names as having written its replies, as `provider/model`, the most costly first; empty
    #: until canopy has read the session, and for one the runtime no longer kept.
    models: Sequence[str] = ()
    #: What its run cost, as the runtime reported it; None when it reported none.
    cost_usd: float | None = None
    #: What every run it took cost (`_planners`), its own included; None when none reported a cost.
    total_cost_usd: float | None = None


class ExportError(Exception):
    """A plan could not be written into `dest`: a ticket's directory there is a link, or a write failed."""


def export(
    conn: sqlite3.Connection,
    state_dir: Path,
    dest: Path,
    *,
    limit: int | None = None,
    prompts: bool = True,
    conversations: bool = False,
    comments: bool = False,
    indexes: bool = False,
) -> Exported:
    """Export every plan and feedback plan in the journal into `dest`, made operator-only if it is missing.

    With `limit`, stop once that many files are written; the plans after them are left for the next export. Each plan
    the operator edited has its original beside it. With `prompts`, each plan's prompt goes beside it, with
    `conversations`, each planned ticket's conversation, with `comments`, the operator's comments on its plans, and
    with `indexes`, a `README.md` listing each ticket's plans and work in its directory and one listing every ticket in
    `dest`.

    Returns:
        The files written and removed, how many were already as they stand, the plans whose files are not plans, and
        how many plans, conversations, and indexes `limit` left unchecked.

    Raises:
        ExportError: `dest`, or a ticket's directory in it, is a link or not a directory, or a file could not be
            written.
    """
    rows: list[tuple[Kind, records.Plan | records.FeedbackPlan]] = [
        *(("plan", p) for p in records.select(records.Plan).all(conn)),
        *(("feedback plan", p) for p in records.select(records.FeedbackPlan).all(conn)),
    ]
    rows.sort(key=lambda kind_row: (kind_row[1].ticket_key, kind_row[1].run_id))
    prompt_paths = _prompt_paths(conn, state_dir) if prompts else None
    planners = _planners(conn, rows)
    planned = {row.ticket_key for _, row in rows}
    ticket_titles = db.ticket_titles(conn, planned)
    last_messages: dict[str, int] = (
        {k: m for k, m in _last_messages(conn).items() if k in planned} if conversations else {}
    )
    threads = _threads(conn, planned) if comments else {}
    work = _work(conn, planned) if indexes else {}
    tally = _Tally()
    checked = 0
    # Each ticket whose every plan, and conversation if it has one, was checked, for the index in `dest`.
    indexed: list[_Ticket] = []
    # Before any file is read: one changed after this is never taken as settled.
    settled_before = time.time_ns() - _SETTLED_NS
    with _dest_dir(dest) as dest_fd, _Seen.of(state_dir, dest) as seen:
        for key, group in itertools.groupby(rows, key=lambda kind_row: kind_row[1].ticket_key):
            if tally.full(limit):
                break
            source_dir = plans.dir_for(state_dir, key)
            with _source_dir(source_dir) as source_fd, _ticket_dir(dest_fd, dest / key) as dir_fd:
                dirs = _Dirs(key, source_dir, source_fd, dest / key, dir_fd, _list(dir_fd))
                written_before, removed_before = len(tally.written), len(tally.removed)
                ticket_rows = list(group)
                listed: list[_Listed] = []
                for kind, row in ticket_rows:
                    if tally.full(limit):
                        break
                    checked += 1
                    prompt = None if prompt_paths is None else _Prompt(prompt_paths.get(row.run_id))
                    listed.append(
                        _export_plan(
                            kind,
                            row,
                            dirs,
                            seen,
                            tally,
                            planner=planners.get(row.run_id, Planner()),
                            ticket_title=ticket_titles.get(key),
                            prompt=prompt,
                            settled_before=settled_before,
                        ),
                    )
                done = len(listed) == len(ticket_rows)
                if done:
                    # Comments exported before are kept up to date when the ticket's last thread is deleted.
                    commented = comments and (key in threads or COMMENTS_NAME in dirs.listing)
                    beside, done = _export_beside(
                        conn,
                        dirs,
                        seen,
                        tally,
                        last=last_messages.get(key),
                        threads=threads.get(key, []) if commented else None,
                        limit=limit,
                        settled_before=settled_before,
                    )
                    checked += beside
                if indexes and done and not tally.full(limit):
                    checked += 1
                    # What the ticket's directory holds now: as listed, less what was removed, and what was written.
                    present = {
                        *(set(dirs.listing) - {Path(r).name for r in tally.removed[removed_before:]}),
                        *(Path(w).name for w in tally.written[written_before:]),
                    }
                    data = _ticket_index(key, listed, present, work.get(key, _Work()))
                    _export_index(
                        dir_fd,
                        dest / key,
                        f"{key}/{INDEX_NAME}",
                        data,
                        seen=seen,
                        tally=tally,
                        settled_before=settled_before,
                    )
                    indexed.append(_Ticket(key, listed, work.get(key, _Work())))
        if indexes and planned and len(indexed) == len(planned) and not tally.full(limit):
            checked += 1
            top = _top_index(indexed)
            _export_index(dest_fd, dest, INDEX_NAME, top, seen=seen, tally=tally, settled_before=settled_before)
    index_items = len(planned) + 1 if indexes and planned else 0
    return Exported(
        written=tally.written,
        unchanged=tally.unchanged,
        skipped=tally.skipped,
        left=len(rows) + len(last_messages) + len(threads) + index_items - checked,
        removed=tally.removed,
    )


def name(
    kind: Kind,
    row: records.Plan | records.FeedbackPlan,
    text: str,
    *,
    ticket_title: str | None = None,
) -> str:
    """A plan's file name in an export: its run, its status in capitals, `feedback` for a feedback plan, and a slug.

    The title is the plan's own (`_title`), or `ticket_title`, the ticket's in the journal, when it has none. Either is
    model text (TRUST_MODEL T1), so its slug holds only lowercase letters, digits, and single hyphens, and is cut short;
    a plan with no title of either has none in its name.

    Returns:
        The name, as `412-APPROVED-export-reports-as-csv.md`.
    """
    parts = [str(row.run_id), row.status.value.upper()]
    if kind == "feedback plan":
        parts.append("feedback")
    slug = _slug(_title(text, row.ticket_key, ticket_title))
    if slug:
        parts.append(slug)
    return "-".join(parts) + ".md"


def prompt_name(run_id: int) -> str:
    """The name of the prompt of run `run_id` in an export.

    Returns:
        The name, as `412-PROMPT.md`.
    """
    return f"{run_id}-PROMPT.md"


def is_prompt(file_name: str) -> bool:
    """Whether `file_name` in an export is a plan's prompt rather than a plan.

    Returns:
        True for a name `prompt_name` gives, or an earlier export gave.
    """
    return _PROMPT_NAME_RE.fullmatch(file_name) is not None


def original_name(run_id: int) -> str:
    """The name of the plan of run `run_id` as its planner wrote it, in an export.

    Returns:
        The name, as `412-ORIGINAL.md`.
    """
    return f"{run_id}-ORIGINAL.md"


def is_original(file_name: str) -> bool:
    """Whether `file_name` in an export is a plan as its planner wrote it, before the operator's edits.

    Returns:
        True for a name `original_name` gives.
    """
    return _ORIGINAL_NAME_RE.fullmatch(file_name) is not None


def document(
    kind: Kind,
    row: records.Plan | records.FeedbackPlan,
    text: str,
    *,
    planner: Planner | None = None,
) -> bytes:
    """A plan as it is exported: a front matter of its kind, its row's columns that are set, and its planner's.

    Of `planner`, the front matter names the persona as `persona`, the model canopy chose as `model`, the models that
    wrote the plan as `models` unless they are that model alone, its run's cost as `cost_usd`, and every run's it took
    as `total_cost_usd`, each only when the journal records it. Each value is written as JSON, which YAML reads as the
    same string, number, or list, so a reason the planner wrote cannot end the front matter or add a key to it.

    Returns:
        The file's bytes, UTF-8.
    """
    lines = [_FRONT_MATTER, f"kind: {json.dumps(kind)}\n"]
    for field in dataclasses.fields(row):
        value: object = getattr(row, field.name)
        if value is not None and field.name not in _UNEXPORTED and (value or field.name not in _ONLY_WHEN_SET):
            lines.append(f"{field.name}: {json.dumps(value)}\n")
    if planner is not None:
        if planner.persona is not None:
            lines.append(f"persona: {json.dumps(planner.persona)}\n")
        if planner.model is not None:
            lines.append(f"model: {json.dumps(planner.model)}\n")
        # Only when they say more than `model` does: a run served by the model canopy chose alone names it once.
        if planner.models and list(planner.models) != [planner.model]:
            lines.append(f"models: {json.dumps(list(planner.models))}\n")
        for key, cost in (("cost_usd", planner.cost_usd), ("total_cost_usd", planner.total_cost_usd)):
            if cost is not None:
                # Rounded, so a sum reads as dollars rather than as a float's error.
                lines.append(f"{key}: {json.dumps(round(cost, _COST_DIGITS))}\n")
    lines.extend([_FRONT_MATTER, "\n", text])
    return "".join(lines).encode("utf-8")


def is_conversation(file_name: str) -> bool:
    """Whether `file_name` in an export is a ticket's conversation rather than a plan or a prompt.

    Returns:
        True for `CONVERSATION_NAME`.
    """
    return file_name == CONVERSATION_NAME


def is_index(file_name: str) -> bool:
    """Whether `file_name` in an export is an index, a ticket's or the one of every ticket, rather than a plan.

    Returns:
        True for `INDEX_NAME`.
    """
    return file_name == INDEX_NAME


def is_comments(file_name: str) -> bool:
    """Whether `file_name` in an export is the operator's comments on a ticket's plans.

    Returns:
        True for `COMMENTS_NAME`.
    """
    return file_name == COMMENTS_NAME


def sort(file_name: str) -> str:
    """Which of `SORTS` the file `file_name` in an export is.

    Returns:
        Its noun: a prompt, an original, a conversation, a comments file, or a README by its name, else a plan.
    """
    if is_prompt(file_name):
        return "prompt"
    if is_original(file_name):
        return "original"
    if is_conversation(file_name):
        return "conversation"
    if is_comments(file_name):
        return "comments file"
    return "README" if is_index(file_name) else "plan"


def counted(file_names: Iterable[str], *, always: AbstractSet[str] = frozenset()) -> str:
    """How many files of each sort `file_names` holds, in the order of `SORTS`, as `2 plans, 1 prompt and 1 README`.

    A sort none of them is counted only when its noun is in `always`, as `0 prompts`.

    Returns:
        The count; "" when there is nothing to count.
    """
    counts = collections.Counter(map(sort, file_names))
    *rest, last = [
        f"{counts[noun]} {noun if counts[noun] == 1 else plural}"
        for noun, plural in SORTS
        if counts[noun] or noun in always
    ] or [""]
    return f"{', '.join(rest)} and {last}" if rest else last


def owned(conn: sqlite3.Connection, dest: Path) -> list[str]:
    """What an export wrote in `dest`, told apart from what the operator keeps beside it there.

    Returns:
        The name of each planned ticket's directory in `dest`, sorted, then `INDEX_NAME` while `INDEX_MARK` opens it;
        only names `dest` holds, never a link.
    """
    planned = sql.union(sql.select("ticket_key").from_("plans"), sql.select("ticket_key").from_("feedback_plans"))
    keys = records.fetch_values(conn, str, planned)
    names = sorted(
        key
        for key in keys
        if len(key) <= MAX_KEY
        and KEY_RE.fullmatch(key)
        and (found := _lstat(dest / key)) is not None
        and stat.S_ISDIR(found.st_mode)
    )
    try:
        dest_fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return names
    try:
        index = _read_head(dest_fd, INDEX_NAME, len(INDEX_MARK.encode()))
    finally:
        os.close(dest_fd)
    if index is not None and index[1] == INDEX_MARK.encode():
        names.append(INDEX_NAME)
    return names


def conversation_document(key: str, messages: Sequence[records.Message]) -> bytes:
    """A ticket's conversation as it is exported: a front matter, then each message under a heading, its body quoted.

    A body is a worker's, a tracker commenter's, or the operator's text, so every line of it is quoted, control
    characters made spaces, and nothing in it can end the quote or start a heading of its own. A heading holds what
    canopy recorded of the message, a commenter's name as JSON.

    Returns:
        The file's bytes, UTF-8.
    """
    lines = [
        _FRONT_MATTER,
        f"kind: {json.dumps('conversation')}\n",
        f"ticket_key: {json.dumps(key)}\n",
        f"messages: {len(messages)}\n",
        _FRONT_MATTER,
        "\n",
        f"# Conversation: {key}\n",
    ]
    for m in messages:
        lines.extend(["\n", f"## {m.id}. {_heading(m)}\n", "\n"])
        lines.extend(_quoted(m.body))
    return "".join(lines).encode("utf-8")


def comments_document(key: str, threads: Iterable[plan_threads.Thread]) -> bytes:
    """The operator's comments on a ticket's plans as they are exported: a front matter, then each thread, oldest first.

    A thread's heading says whether it is open, and when it was written and resolved; below it, the passage it is on
    and the comment, then each reply under a heading of its own. The passage is the plan's text (TRUST_MODEL T1), so it
    is quoted as every body is, its lines made one, and nothing in it or a comment can end a quote or start a heading.

    Returns:
        The file's bytes, UTF-8.
    """
    threads = list(threads)
    lines = [
        _FRONT_MATTER,
        f"kind: {json.dumps('comments')}\n",
        f"ticket_key: {json.dumps(key)}\n",
        f"threads: {len(threads)}\n",
        _FRONT_MATTER,
        "\n",
        f"# Comments: {key}\n",
    ]
    for t in threads:
        thread = t.thread
        state = "Open" if thread.resolved_at is None else "Resolved"
        heading = f"{thread.id}. {state}, written at {thread.created_at}"
        if thread.resolved_at is not None:
            heading += f", resolved at {thread.resolved_at}"
        lines.extend(["\n", f"## {' '.join(printable(heading).split())}\n", "\n", "Passage:\n", "\n"])
        lines.extend(_quoted(" ".join(thread.quote.split())))
        lines.extend(["\n", "Comment:\n", "\n", *_quoted(thread.body)])
        for r in t.replies:
            lines.extend(["\n", f"### {' '.join(printable(f'Reply {r.id}, at {r.created_at}').split())}\n", "\n"])
            lines.extend(_quoted(r.body))
    return "".join(lines).encode("utf-8")


@dataclass(frozen=True)
class _Dirs:
    """Where one ticket's plans are read from, under the state directory, and exported to."""

    key: str
    source: Path
    #: The source directory's descriptor, to stat its files; None when it could not be opened.
    source_fd: int | None
    dest: Path
    dest_fd: int
    #: The names in `dest` as the ticket's export began.
    listing: Sequence[str]


@dataclass(frozen=True)
class _Prompt:
    """A plan run's prompt, to export beside its plan."""

    #: Where it is, under the state directory; None when the run has none canopy can export.
    path: Path | None


#: The stat of a file beside a plan, its prompt or its original, and of the file exported from it, each None where it
#: is missing.
type _Stats = tuple[os.stat_result | None, os.stat_result | None]


@dataclass
class _Tally:
    """What an export has done so far, kept as it goes."""

    written: list[str] = dataclasses.field(default_factory=list[str])
    removed: list[str] = dataclasses.field(default_factory=list[str])
    skipped: list[Skipped] = dataclasses.field(default_factory=list[Skipped])
    unchanged: int = 0

    def full(self, limit: int | None) -> bool:
        """Whether `limit` files are written, so the export stops.

        Returns:
            True once as many files as `limit` are written; never without one.
        """
        return limit is not None and len(self.written) >= limit


@dataclass(frozen=True)
class _Listed:
    """A plan as its ticket's index lists it."""

    kind: Kind
    row: records.Plan | records.FeedbackPlan
    #: Its file's name in the ticket's directory; None when it has none there to link.
    name: str | None
    #: Its title, as `_title` finds it; "" when it has none, or none is known without reading it.
    title: str
    #: Whether `name` is the file an earlier export left, the plan not exported as it stands now.
    stale: bool = False


@dataclass(frozen=True)
class _WorkRun:
    """A run that worked on a ticket's branch after its plans, as its index lists it."""

    id: int
    kind: str
    status: str
    started_at: str
    ended_at: str | None
    #: The run of the plan or feedback plan it followed; None when it followed none.
    followed: int | None


@dataclass(frozen=True)
class _Pr:
    """A PR of a ticket's, as its index lists it."""

    #: The repository of the ticket's unit that opened it; None in a workspace of one repository.
    repo: str | None
    url: str
    #: Its state and whether it is a draft, as canopy's GitHub reader last read it; None for one never read.
    state: str | None
    draft: bool
    #: The unit's phase, as canopy last derived it.
    phase: str | None


@dataclass(frozen=True)
class _Work:
    """What followed a ticket's plans: the runs on its branch, oldest first, and its PRs."""

    runs: Sequence[_WorkRun] = ()
    prs: Sequence[_Pr] = ()


@dataclass(frozen=True)
class _Ticket:
    """A ticket as the index of every ticket lists it: its plans, every one of them checked, and its work."""

    key: str
    listed: Sequence[_Listed]
    work: _Work


def _export_plan(
    kind: Kind,
    row: records.Plan | records.FeedbackPlan,
    dirs: _Dirs,
    seen: _Seen,
    tally: _Tally,
    *,
    planner: Planner,
    ticket_title: str | None,
    prompt: _Prompt | None,
    settled_before: int,
) -> _Listed:
    """Export one plan into its ticket's directory, unless it is there as it stands, and remove its earlier names.

    `planner` is what the journal records of its run, for its front matter, and `ticket_title` its ticket's, for its
    name when it has no title of its own. With `prompt`, its run's prompt goes beside it too, unless that is there as
    it stands, and its original does when the operator edited it.

    Returns:
        The plan as its ticket's index lists it: under the name it is exported as, or for a plan not exported, the
        one name an earlier export left it under.

    Raises:
        ExportError: its file, its prompt, or its original could not be written, or an earlier one removed.
    """
    plan = f"{dirs.key}/{row.run_id}"
    source_name = plans.file_name(row.run_id)
    # Every name this plan's file has in `dest`: one, unless its status or title changed since.
    names = [n for n in dirs.listing if _is_name_of(row.run_id, n)]
    # Each stat before its file is read, so a change after the read shows on the next export.
    source_stat = None if dirs.source_fd is None else _stat(source_name, dirs.source_fd)
    prompt_stats = None if prompt is None else _prompt_stats(prompt, row.run_id, dirs.dest_fd)
    original_stats = _original_stats(row.run_id, dirs)
    # A prompt still under the name earlier exports gave it is renamed, so read as if no fingerprint were kept.
    if len(names) == 1 and (prompt is None or _earlier_prompt_name(row.run_id) not in dirs.listing):
        exported = _stat(names[0], dirs.dest_fd)
        if seen.matches(
            plan,
            kind,
            row,
            planner=planner,
            ticket_title=ticket_title,
            source=source_stat,
            exported_name=names[0],
            exported=exported,
            prompt=prompt_stats,
            original=original_stats,
        ):
            tally.unchanged += 1
            return _Listed(kind, row, names[0], seen.title(plan))
    reading = plans.read(dirs.source / source_name)
    if reading.text is None:
        # A reading without text always says why; "unreadable" only satisfies the type.
        tally.skipped.append(Skipped(kind, dirs.key, row.run_id, reading.problem or "unreadable"))
        return _Listed(kind, row, names[0] if len(names) == 1 else None, seen.title(plan), stale=True)
    title = _title(reading.text, row.ticket_key, ticket_title)
    exported_name = name(kind, row, reading.text, ticket_title=ticket_title)
    data = document(kind, row, reading.text, planner=planner)
    # Only a name listed as it is: a filesystem that ignores case would find the plan under an earlier name that
    # differs in case alone, and the name would never change to the new one.
    held = _held(dirs.dest_fd, exported_name, data) if exported_name in dirs.listing else None
    if held is None:
        _write(dirs.dest_fd, dirs.dest / exported_name, data)
        tally.written.append(f"{dirs.key}/{exported_name}")
    else:
        tally.unchanged += 1
    # Only once the plan is in place under its name, so a failed write leaves it under the earlier one.
    _remove_earlier(names, exported_name, dirs, tally)
    prompt_held = None if prompt is None else _export_prompt(prompt, row.run_id, dirs, tally)
    original_held = _export_original(row, reading.sha256, original_stats, dirs, tally)
    # Kept only when the plan, its prompt if it has one, and its original were found as they stand.
    if held is not None and (prompt is None or prompt_held is not None) and original_held is not None:
        seen.record(
            plan,
            kind,
            row,
            planner=planner,
            ticket_title=ticket_title,
            source=source_stat,
            exported_name=exported_name,
            exported=held,
            prompt=prompt_held,
            original=original_held,
            title=title,
            settled_before=settled_before,
        )
    return _Listed(kind, row, exported_name, title)


def _export_beside(
    conn: sqlite3.Connection,
    dirs: _Dirs,
    seen: _Seen,
    tally: _Tally,
    *,
    last: int | None,
    threads: Sequence[plan_threads.Thread] | None,
    limit: int | None,
    settled_before: int,
) -> tuple[int, bool]:
    """Export what goes beside a ticket's plans once they are: its conversation, up to message `last`, and `threads`.

    Each is exported unless it is None. Comments with no thread keep an earlier export of them up to date, and count as
    no item of the export's.

    Returns:
        How many of them it checked, and whether it checked all of them before `limit` was written.

    Raises:
        ExportError: one could not be written.
    """
    checked = 0
    if last is not None:
        if tally.full(limit):
            return checked, False
        checked += 1
        _export_conversation(conn, last, dirs, seen, tally, settled_before=settled_before)
    if threads is not None:
        if tally.full(limit):
            return checked, False
        if threads:
            checked += 1
        _export_comments(comments_document(dirs.key, threads), dirs, seen, tally, settled_before=settled_before)
    return checked, True


def _export_conversation(
    conn: sqlite3.Connection,
    last: int,
    dirs: _Dirs,
    seen: _Seen,
    tally: _Tally,
    *,
    settled_before: int,
) -> None:
    """Export a ticket's conversation, up to message `last`, unless it is there as it stands.

    Raises:
        ExportError: it could not be written.
    """
    exported = _stat(CONVERSATION_NAME, dirs.dest_fd)
    if seen.conversation_matches(dirs.key, last, exported):
        tally.unchanged += 1
        return
    # Only up to `last`, so a message added since it was read is left for the next export, which its fingerprint asks.
    data = conversation_document(dirs.key, _messages(conn, dirs.key, last))
    held = _held(dirs.dest_fd, CONVERSATION_NAME, data) if CONVERSATION_NAME in dirs.listing else None
    if held is None:
        _write(dirs.dest_fd, dirs.dest / CONVERSATION_NAME, data)
        tally.written.append(f"{dirs.key}/{CONVERSATION_NAME}")
        return
    tally.unchanged += 1
    seen.record_conversation(dirs.key, last, held, settled_before=settled_before)


def _export_comments(data: bytes, dirs: _Dirs, seen: _Seen, tally: _Tally, *, settled_before: int) -> None:
    """Write `data`, a ticket's comments, as `COMMENTS_NAME` in its directory, unless it is there as it stands.

    Raises:
        ExportError: it could not be written.
    """
    exported_as = f"{dirs.key}/{COMMENTS_NAME}"
    if seen.computed_matches(exported_as, data, _stat(COMMENTS_NAME, dirs.dest_fd)):
        tally.unchanged += 1
        return
    held = _held(dirs.dest_fd, COMMENTS_NAME, data) if COMMENTS_NAME in dirs.listing else None
    if held is None:
        _write(dirs.dest_fd, dirs.dest / COMMENTS_NAME, data)
        tally.written.append(exported_as)
        return
    tally.unchanged += 1
    seen.record_computed(exported_as, data, held, settled_before=settled_before)


def _threads(conn: sqlite3.Connection, planned: AbstractSet[str]) -> dict[str, list[plan_threads.Thread]]:
    """The operator's comments on each planned ticket's plans, in two queries for every ticket.

    Returns:
        Each thread, oldest first, with its replies, by its ticket's key; a ticket with none is not there.
    """
    found = records.select(records.PlanThread).order_by("id").all(conn)
    replies: dict[int, list[records.PlanReply]] = {}
    for r in records.select(records.PlanReply).order_by("id").all(conn):
        replies.setdefault(r.thread_id, []).append(r)
    threads: dict[str, list[plan_threads.Thread]] = {}
    for t in found:
        if t.ticket_key in planned:
            threads.setdefault(t.ticket_key, []).append(plan_threads.Thread(t, replies.get(t.id, [])))
    return threads


def _work(conn: sqlite3.Connection, planned: AbstractSet[str]) -> dict[str, _Work]:
    """What followed each planned ticket's plans: the runs on its branch, and its PRs.

    A run that wrote a plan is never work, whatever its kind.

    Returns:
        Each ticket's work, by its key; a ticket with none is not there.
    """
    plan_runs = sql.union(sql.select("run_id").from_("plans"), sql.select("run_id").from_("feedback_plans"))
    columns = "r.id, r.ticket_key, r.kind, r.status, r.started_at, r.ended_at, p.run_id AS plan, f.run_id AS fb"
    runs = (
        records.view(_RanAfter, columns)
        .from_("runs r")
        .left_join("plans p ON p.id = r.plan_id")
        .left_join("feedback_plans f ON f.id = r.feedback_plan_id")
        .where("r.kind IN (?, ?, ?) AND r.id NOT IN ({})", *_WORK_KINDS, plan_runs)
        .order_by("r.id")
    )
    found_runs: dict[str, list[_WorkRun]] = {}
    for ran in runs.all(conn):
        if ran.ticket_key in planned:
            followed = ran.fb if ran.fb is not None else ran.plan
            found_runs.setdefault(ran.ticket_key, []).append(
                _WorkRun(ran.id, ran.kind, ran.status, ran.started_at, ran.ended_at, followed),
            )
    prs = (
        records.view(_UnitPr, "u.ticket_key, u.repo, u.pr_url, u.phase, o.state, o.draft")
        .from_("ticket_units u")
        .left_join("observed_prs o ON o.url = u.pr_url")
        .where("u.pr_url IS NOT NULL")
        .order_by("u.ticket_key, u.repo")
    )
    found_prs: dict[str, list[_Pr]] = {}
    for unit in prs.all(conn):
        if unit.ticket_key in planned:
            pr = _Pr(unit.repo, unit.pr_url, unit.state, bool(unit.draft), unit.phase)
            found_prs.setdefault(unit.ticket_key, []).append(pr)
    return {key: _Work(found_runs.get(key, ()), found_prs.get(key, ())) for key in {*found_runs, *found_prs}}


@dataclass(frozen=True)
class _RanAfter(records.View):
    """A run that worked on a ticket's branch, with the run of the plan and of the feedback plan it followed."""

    id: int
    ticket_key: str
    kind: str
    status: str
    started_at: str
    ended_at: str | None
    plan: int | None
    fb: int | None


@dataclass(frozen=True)
class _UnitPr(records.View):
    """A unit's PR, with what canopy's GitHub reader last read of it: no state and no draft for one never read."""

    ticket_key: str
    repo: str | None
    pr_url: str
    phase: str | None
    state: str | None
    draft: bool | None


def _last_messages(conn: sqlite3.Connection) -> dict[str, int]:
    """The newest message of each ticket that has one.

    Returns:
        The id of each ticket's newest message, by its key.
    """
    newest = (
        records.view(_NewestMessage, "subject_id, MAX(id) AS last")
        .from_("messages")
        .where("subject_kind = ?", db.SUBJECT_TICKET)
        .group_by("subject_id")
        .all(conn)
    )
    return {n.subject_id: n.last for n in newest}


@dataclass(frozen=True)
class _NewestMessage(records.View):
    """A ticket's newest message: the ticket's key, as a message names its subject, and the message's id."""

    subject_id: str
    last: int


def _messages(conn: sqlite3.Connection, key: str, last: int) -> list[records.Message]:
    """A ticket's messages up to message `last`, oldest first.

    Returns:
        The messages.
    """
    query = (
        records.select(records.Message)
        .where("subject_kind = ? AND subject_id = ? AND id <= ?", db.SUBJECT_TICKET, key, last)
        .order_by("id")
    )
    return query.all(conn)


def _quoted(text: str) -> list[str]:
    """`text` as lines of a Markdown quote, control characters made spaces, so nothing in it can end the quote.

    Returns:
        Each line, `> ` before it, and `>` alone for an empty one.
    """
    return [f"> {line}\n" if line else ">\n" for line in printable(text).rstrip("\n").split("\n")]


def _heading(m: records.Message) -> str:
    """What canopy recorded of a message, for its heading: who wrote what, where, for which run, and when.

    Returns:
        The heading's text, one line, as `worker report, run 41, at 2026-10-22T10:00:00+00:00`.
    """
    parts = [f"{m.source} {m.kind}"]
    # A run's report reaches the journal through the run alone, which its run already says.
    if m.channel != "run":
        parts.append(f"through {m.channel}")
    if m.author is not None:
        parts.append(f"by {json.dumps(m.author)}")
    if m.run_id is not None:
        parts.append(f"run {m.run_id}")
    if m.answers is not None:
        parts.append(f"answering {m.answers}")
    if m.truncated:
        parts.append("cut short")
    parts.append(f"at {m.at}")
    return " ".join(printable(", ".join(parts)).split())


def _planners(
    conn: sqlite3.Connection,
    rows: Iterable[tuple[Kind, records.Plan | records.FeedbackPlan]],
) -> dict[int, Planner]:
    """What the journal records of each plan's runs: its persona (DESIGN §31), its models (§13), and its cost.

    A plan's runs are those of its kind on its ticket since the run of the ticket's last plan of that kind approved
    before it, through its own: a planner blocked, failed, or asked for changes before it wrote this plan counts
    towards it. A plan approved ends them, so a ticket's later plan, or a feedback plan's next round, starts afresh.

    Returns:
        Each plan's planner, by its run's id.
    """
    plan_rows = {row.run_id: (kind, row) for kind, row in rows}
    planned = sql.union(sql.select("run_id").from_("plans"), sql.select("run_id").from_("feedback_plans"))
    runs = sql.select("id, ticket_key, kind, persona, model, cost_usd").from_("runs")
    query = runs.where("kind IN (?, ?) OR id IN ({})", RunKind.PLAN, RunKind.FEEDBACK_PLAN, planned).order_by("id")
    found = list(sql.execute(conn, query))
    served = run_models.of_runs(conn, "runs", plan_rows.keys())
    planners: dict[int, Planner] = {}
    # Each ticket's costs of each kind since its last plan of that kind approved, oldest first.
    since: dict[tuple[str, Kind], list[float | None]] = {}
    for r in found:
        run_id, cost = int(r["id"]), r["cost_usd"]
        kind, row = plan_rows.get(run_id, (None, None))
        # A run that wrote no plan counts towards the next plan of its kind.
        kind = kind or ("plan" if r["kind"] == RunKind.PLAN else "feedback plan")
        costs = since.setdefault((str(r["ticket_key"]), kind), [])
        costs.append(None if cost is None else float(cost))
        if row is None:
            continue
        planners[run_id] = Planner(
            r["persona"],
            r["model"],
            tuple(m.model for m in served[run_id]),
            costs[-1],
            _sum(costs),
        )
        if row.approved_at is not None:
            costs.clear()
    return planners


def _sum(costs: Iterable[float | None]) -> float | None:
    """The sum of the costs reported.

    Returns:
        The sum, or None when none was.
    """
    reported = [c for c in costs if c is not None]
    return sum(reported) if reported else None


def _export_index(
    dir_fd: int,
    dir_path: Path,
    exported_as: str,
    data: bytes,
    *,
    seen: _Seen,
    tally: _Tally,
    settled_before: int,
) -> None:
    """Write an index as `INDEX_NAME` in the directory `dir_fd`, unless it is there as it stands or is not canopy's.

    `exported_as` is its path relative to `dest`, as `written` names it, and what its fingerprint is kept as.

    Raises:
        ExportError: it could not be written.
    """
    exported = _stat(INDEX_NAME, dir_fd)
    if seen.computed_matches(exported_as, data, exported):
        return
    found = _read_head(dir_fd, INDEX_NAME, len(data) + 1)
    if found is None:
        # A link, a directory, or a file that cannot be read is the operator's, or not one canopy can tell is its own.
        if exported is None:
            _write(dir_fd, dir_path / INDEX_NAME, data)
            tally.written.append(exported_as)
        return
    held, head = found
    if head == data:
        seen.record_computed(exported_as, data, held, settled_before=settled_before)
    elif head.startswith(INDEX_MARK.encode()):
        _write(dir_fd, dir_path / INDEX_NAME, data)
        tally.written.append(exported_as)


def _ticket_index(key: str, listed: Sequence[_Listed], present: AbstractSet[str], work: _Work) -> bytes:
    """A ticket's index: its conversation and comments when exported, a table of its plans, newest first, then its work.

    `present` is the names in the ticket's directory, so a prompt, an original, a conversation, or comments are linked
    only where they are.

    Returns:
        The file's bytes, UTF-8.
    """
    lines = [INDEX_MARK, "\n", f"# {key}\n", "\n"]
    for label, file_name in (("Conversation", CONVERSATION_NAME), ("Comments", COMMENTS_NAME)):
        if file_name in present:
            lines.extend([f"{label}: [{file_name}]({file_name})\n", "\n"])
    lines.extend(
        [
            "| Run | Title | Kind | Status | Written | Approved | Prompt | Original |\n",
            "| --- | --- | --- | --- | --- | --- | --- | --- |\n",
        ],
    )
    for entry in sorted(listed, key=lambda e: e.row.run_id, reverse=True):
        row, prompt, original = entry.row, prompt_name(entry.row.run_id), original_name(entry.row.run_id)
        approved = "" if row.approved_at is None else f"{row.approved_at[:10]}, {row.approved_channel or 'unknown'}"
        cells = [
            _run_cell(entry, ""),
            _escaped_title(entry.title),
            entry.kind,
            row.status.value,
            row.created_at[:10],
            approved,
            f"[prompt]({quote(prompt)})" if prompt in present else "",
            f"[original]({quote(original)})" if original in present else "",
        ]
        lines.append(f"| {' | '.join(cells)} |\n")
    lines.extend(_work_lines(work, {entry.row.run_id: entry for entry in listed}))
    return "".join(lines).encode("utf-8")


def _work_lines(work: _Work, plans_by_run: Mapping[int, _Listed]) -> list[str]:
    """What followed a ticket's plans, as its index shows it: a table of its runs, then one of its PRs, each if any.

    Returns:
        The lines; none for a ticket with no work.
    """
    lines: list[str] = []
    if work.runs:
        lines.extend(
            [
                "\n",
                "## Work\n",
                "\n",
                "| Run | Kind | Followed | Status | Started | Ended |\n",
                "| --- | --- | --- | --- | --- | --- |\n",
            ],
        )
        for run in work.runs:
            followed = plans_by_run.get(run.followed) if run.followed is not None else None
            cells = [
                str(run.id),
                run.kind,
                _run_cell(followed, "") if followed is not None else str(run.followed or ""),
                run.status,
                run.started_at[:10],
                (run.ended_at or "")[:10],
            ]
            lines.append(f"| {' | '.join(cells)} |\n")
    if work.prs:
        lines.extend(
            [
                "\n",
                "## Pull requests\n",
                "\n",
                "| Repository | PR | State | Phase |\n",
                "| --- | --- | --- | --- |\n",
            ],
        )
        for pr in work.prs:
            cells = [_escaped_title(pr.repo or ""), _pr_cell(pr.url), _pr_state(pr), pr.phase or ""]
            lines.append(f"| {' | '.join(cells)} |\n")
    return lines


def _pr_cell(url: str) -> str:
    """A PR's URL as an index's cell: a link to it, named for its number, only when nothing in it is Markdown.

    A URL comes from what a worker reported or the GitHub reader printed, so one that is not a plain PR URL shows as
    escaped text, never as a link.

    Returns:
        The cell's Markdown.
    """
    if contract.plain_url(url, MAX_PR_URL) and PR_URL_RE.fullmatch(url) and _LINKABLE_URL_RE.fullmatch(url):
        return f"[#{url.rstrip('/').rpartition('/')[2]}]({url})"
    return _escaped_title(url)


def _pr_state(pr: _Pr) -> str:
    """A PR's state as an index shows it.

    Returns:
        Its state, `draft` for an open draft, or `unread` for one canopy's GitHub reader never read.
    """
    if pr.state is None:
        return "unread"
    return "draft" if pr.state == "open" and pr.draft else pr.state


def _top_index(tickets: Iterable[_Ticket]) -> bytes:
    """The index of every ticket: a table of each, by its newest plan and with its PRs' states, the newest first.

    Returns:
        The file's bytes, UTF-8.
    """
    lines = [
        INDEX_MARK,
        "\n",
        "# Plans\n",
        "\n",
        "| Ticket | Plans | Newest | Title | Kind | Status | Written | PRs |\n",
        "| --- | --- | --- | --- | --- | --- | --- | --- |\n",
    ]
    newest = [(t, max(t.listed, key=lambda e: e.row.run_id)) for t in tickets]
    for ticket, entry in sorted(newest, key=lambda t_e: t_e[1].row.run_id, reverse=True):
        cells = [
            f"[{ticket.key}]({quote(ticket.key)}/)",
            str(len(ticket.listed)),
            _run_cell(entry, f"{ticket.key}/"),
            _escaped_title(entry.title),
            entry.kind,
            entry.row.status.value,
            entry.row.created_at[:10],
            ", ".join(map(_pr_state, ticket.work.prs)),
        ]
        lines.append(f"| {' | '.join(cells)} |\n")
    return "".join(lines).encode("utf-8")


def _run_cell(entry: _Listed, prefix: str) -> str:
    """A plan's run as an index's cell, linked to the plan's file at `prefix`.

    The link is the run's number, never the title: a title inside a link's text could still pass for a link of its own
    to a renderer that reads escapes loosely.

    Returns:
        The cell's Markdown; the run's number, marked not exported, for a plan with no file to link, and marked not
        exported as it stands for one whose file an earlier export left, which its row's status may no longer match.
    """
    if entry.name is None:
        return f"{entry.row.run_id} (not exported)"
    link = f"[{entry.row.run_id}]({quote(prefix + entry.name)})"
    return f"{link} (not exported as it stands)" if entry.stale else link


def _escaped_title(title: str) -> str:
    """A plan's title as an index shows it: one line, cut short, and every character Markdown reads as markup escaped.

    A title is model text (TRUST_MODEL T1), so nothing in it can be read as Markdown or HTML: not a link with a target
    of its own, an image, a tag, an entity, or a table's `|`.

    Returns:
        The title, "..." ended where it was cut; "" when it has nothing but whitespace.
    """
    flat = " ".join(printable(title).split())
    cut = flat[:_MAX_INDEX_TITLE].rstrip()
    escaped = _MARKUP_RE.sub(r"\\\1", cut)
    return escaped + "..." if len(flat) > _MAX_INDEX_TITLE else escaped


def _prompt_paths(conn: sqlite3.Connection, state_dir: Path) -> dict[int, Path]:
    """Where each plan run's prompt is: beside its log, as the run wrote it, and only inside the state directory.

    Returns:
        The path of each plan run's prompt, by its run's id; a run whose log is outside the state directory has none.
    """
    planned = sql.union(sql.select("run_id").from_("plans"), sql.select("run_id").from_("feedback_plans"))
    runs = records.view(_RunLog).from_("runs").where("id IN ({})", planned).all(conn)
    root = os.path.realpath(state_dir)
    # Resolved once for each directory: every plan run logs to the same one.
    inside: dict[Path, bool] = {}
    paths: dict[int, Path] = {}
    for run in runs:
        prompt = Path(run.log_path).with_suffix(".prompt")
        if prompt.parent not in inside:
            inside[prompt.parent] = Path(os.path.realpath(prompt.parent)).is_relative_to(root)
        if inside[prompt.parent]:
            paths[run.id] = prompt
    return paths


@dataclass(frozen=True)
class _RunLog(records.View):
    """Where a run logs."""

    id: int
    log_path: str


def _prompt_stats(prompt: _Prompt, run_id: int, dest_fd: int) -> _Stats:
    """The stat of a plan run's prompt and of its export, neither read.

    Returns:
        Each stat, None where its file is missing; the prompt's also where it is not a regular file, as
        `_export_prompt` finds it, so a fingerprint taken there matches.
    """
    source = None if prompt.path is None else _lstat(prompt.path)
    if source is not None and not stat.S_ISREG(source.st_mode):
        source = None
    return source, _stat(prompt_name(run_id), dest_fd)


def _export_prompt(prompt: _Prompt, run_id: int, dirs: _Dirs, tally: _Tally) -> _Stats | None:
    """Export a plan run's prompt beside its plan, unless it is there as it stands or the run has none.

    Returns:
        The stat of the prompt and of its export, each taken before it was read, when nothing was written; None when
        the prompt was written.

    Raises:
        ExportError: it could not be written.
    """
    exported_name = prompt_name(run_id)
    found = None if prompt.path is None else _read_regular(prompt.path)
    if found is None:
        return None, _stat(exported_name, dirs.dest_fd)
    source, data = found
    held = _held(dirs.dest_fd, exported_name, data) if exported_name in dirs.listing else None
    if held is None:
        _write(dirs.dest_fd, dirs.dest / exported_name, data)
        tally.written.append(f"{dirs.key}/{exported_name}")
    earlier = _earlier_prompt_name(run_id)
    _remove_earlier([earlier] if earlier in dirs.listing else [], exported_name, dirs, tally)
    return None if held is None else (source, held)


def _original_stats(run_id: int, dirs: _Dirs) -> _Stats:
    """The stat of the plan's original under the state directory and of its export, neither read.

    Returns:
        Each stat, None where its file is missing; the original's also where it is not a regular file.
    """
    source = None if dirs.source_fd is None else _stat(plans.original_name(run_id), dirs.source_fd)
    if source is not None and not stat.S_ISREG(source.st_mode):
        source = None
    return source, _stat(original_name(run_id), dirs.dest_fd)


def _export_original(
    row: records.Plan | records.FeedbackPlan,
    sha256: str | None,
    stats: _Stats,
    dirs: _Dirs,
    tally: _Tally,
) -> _Stats | None:
    """Export the plan as its planner wrote it, when its file as read, of hash `sha256`, is no longer that.

    `stats` are the original's and its export's, taken before the plan was read. Only an original that still has the
    hash its row recorded is the plan as written; one that does not, or a plan with none, has nothing exported.

    Returns:
        The stat of the original and of its export when nothing was written; None when it was.

    Raises:
        ExportError: it could not be written.
    """
    if sha256 == row.sha256:
        return stats
    found = _read_regular(dirs.source / plans.original_name(row.run_id))
    if found is None or hashlib.sha256(found[1]).hexdigest() != row.sha256:
        return stats
    source, data = found
    exported_name = original_name(row.run_id)
    held = _held(dirs.dest_fd, exported_name, data) if exported_name in dirs.listing else None
    if held is None:
        _write(dirs.dest_fd, dirs.dest / exported_name, data)
        tally.written.append(f"{dirs.key}/{exported_name}")
        return None
    return source, held


def _remove_earlier(names: Iterable[str], exported_name: str, dirs: _Dirs, tally: _Tally) -> None:
    """Remove each of `names`, a file's earlier names, now that it is in place as `exported_name`.

    Raises:
        ExportError: one could not be removed.
    """
    for earlier in names:
        if earlier == exported_name:
            continue
        first, second = _stat(earlier, dirs.dest_fd), _stat(exported_name, dirs.dest_fd)
        # Never removed on a guess that the two differ: a name that cannot be statted is left for the next export.
        if first is None or second is None:
            continue
        # A filesystem that ignores case finds the new file under an earlier name that differs in case alone. That
        # name is gone all the same, and said to be, so a git index that ignores case can be told.
        if not os.path.samestat(first, second):
            _remove(dirs.dest_fd, dirs.dest / earlier)
        elif earlier.casefold() != exported_name.casefold():
            continue
        tally.removed.append(f"{dirs.key}/{earlier}")


def _earlier_prompt_name(run_id: int) -> str:
    """The name earlier exports gave the prompt of run `run_id`, in lowercase.

    Returns:
        The name, as `412-prompt.md`.
    """
    return f"{run_id}-prompt.md"


def _title(text: str, key: str, ticket_title: str | None = None) -> str:
    """The plan's own title (`_own_title`), or `ticket_title`, the ticket's in the journal, on one line.

    Returns:
        The title, or "" when neither the plan nor `ticket_title` has one.
    """
    return _own_title(text, key) or " ".join((ticket_title or "").split())


def _own_title(text: str, key: str) -> str:
    """The plan's first `# ` heading, less a leading `Plan:` or `Feedback plan:` and the ticket's key.

    A heading of the key alone takes its title from the first line of text below it, unless that is a heading: a
    planner can read the outline's "then the ticket's title" as the line after. A separator after the key, as the dash
    in `Plan: KEY — Title`, is not the title's, nor is one a space sets apart at its end, as in `Title -`.

    Returns:
        The title, or "" when the plan has no such heading or nothing past its prefix.
    """
    lines = text.splitlines()
    at = next((i for i, line in enumerate(lines) if line.startswith("# ")), None)
    if at is None:
        return ""
    heading = _CLOSING_HASHES.sub("", lines[at][2:].strip())
    title = _HEADING_PREFIX.sub("", heading, count=1)
    # The key alone, never the start of a longer one: `PROJ-1` stays in `PROJ-12`.
    # A separator after it only when a space or the heading's end follows: `PROJ-1 --dry-run` keeps its own.
    keyed = rf"^{re.escape(key)}(?![A-Za-z0-9])\s*(?:[{_SEPARATORS}]+(?=\s|$))?\s*"
    rest = re.sub(keyed, "", title, flags=re.IGNORECASE)
    if rest == title or any(c.isalnum() for c in rest):
        return _TRAILING_SEPARATOR.sub("", rest)
    below = next((line.strip() for line in lines[at + 1 :] if line.strip()), "")
    return "" if below.startswith("#") else _TRAILING_SEPARATOR.sub("", below)


def _slug(title: str) -> str:
    """`title` in lowercase ASCII letters and digits, each run of anything else one hyphen, at most `_MAX_SLUG` long.

    Returns:
        The slug, cut at a hyphen where it is too long; "" when nothing of the title is a letter or digit.
    """
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
    if len(slug) > _MAX_SLUG:
        cut = slug[: _MAX_SLUG + 1]
        slug = cut[: cut.rfind("-")] if "-" in cut else slug[:_MAX_SLUG]
    return slug


def _is_name_of(run_id: int, file_name: str) -> bool:
    """Whether `file_name` is one an export could have given the plan of run `run_id`, now or in an earlier format.

    Returns:
        True for `<run>.md`, and for `<run>-<status>.md`, the status lowercase, capitalized, or in capitals, with
        anything `name` adds after it.
    """
    statuses = "|".join(f"{s.value}|{s.value.capitalize()}|{s.value.upper()}" for s in PlanStatus)
    return re.fullmatch(rf"{run_id}(?:-(?:{statuses})(?:-[a-z0-9]+)*)?\.md", file_name) is not None


class _Seen:
    """The fingerprints of what an export found exported as it stands in one destination, kept between exports.

    A fingerprint is of a plan's row and the stat of its file and of the file exported from it, taken before either was
    read. One that still matches spares an export both reads; one that is missing or does not match is read and
    compared as if none were kept, so this file only ever spares work. It lives in the operator-only state directory,
    written whole under a temporary name.
    """

    def __init__(self, path: Path, dest: Path, fingerprints: Mapping[str, str], titles: Mapping[str, str]) -> None:
        self.path = path
        self.dest = dest
        self.fingerprints = dict(fingerprints)
        #: Each plan's title by its `KEY/RUN`, kept with its fingerprint, so an index lists a plan it does not read.
        self.titles = dict(titles)
        self.changed = False

    @classmethod
    @contextlib.contextmanager
    def of(cls, state_dir: Path, dest: Path) -> Iterator[Self]:
        """Read the fingerprints kept for `dest`, and keep what changed when the block ends, however it ends.

        Yields:
            The fingerprints, none when the file is missing, unreadable, or from another format.
        """
        dest = dest.resolve()
        path = state_dir / SEEN_DIR / f"{hashlib.sha256(os.fsencode(dest)).hexdigest()[:32]}.json"
        seen = cls(path, dest, *_load(path))
        try:
            yield seen
        finally:
            seen.save()

    def matches(
        self,
        plan: str,
        kind: Kind,
        row: records.Plan | records.FeedbackPlan,
        *,
        planner: Planner,
        ticket_title: str | None,
        source: os.stat_result | None,
        exported_name: str,
        exported: os.stat_result | None,
        prompt: _Stats | None,
        original: _Stats,
    ) -> bool:
        """Whether `plan`, `KEY/RUN`, was found exported as it stands under `exported_name`, and nothing changed since.

        `prompt` is the stat of its prompt and of that prompt's export, None while prompts are not exported, and
        `original` the same of its original.

        Returns:
            False when either of the plan's files is missing, or nothing was kept for `plan`.
        """
        kept = self.fingerprints.get(plan)
        return (
            kept is not None
            and source is not None
            and exported is not None
            and kept
            == _fingerprint(
                kind,
                row,
                source,
                exported_name,
                exported,
                planner=planner,
                ticket_title=ticket_title,
                prompt=prompt,
                original=original,
            )
        )

    def record(
        self,
        plan: str,
        kind: Kind,
        row: records.Plan | records.FeedbackPlan,
        *,
        planner: Planner,
        ticket_title: str | None,
        source: os.stat_result | None,
        exported_name: str,
        exported: os.stat_result,
        prompt: _Stats | None,
        original: _Stats,
        title: str,
        settled_before: int,
    ) -> None:
        """Keep that `plan` was found exported as it stands, with its title, unless a file changed too recently.

        A file changed too recently cannot be told unchanged by its stat; a plan's file that could not be statted before
        it was read is not kept either.
        """
        stats = [source, exported, *(prompt or ()), *original]
        if source is not None and all(
            max(s.st_mtime_ns, s.st_ctime_ns) < settled_before for s in stats if s is not None
        ):
            fingerprint = _fingerprint(
                kind,
                row,
                source,
                exported_name,
                exported,
                planner=planner,
                ticket_title=ticket_title,
                prompt=prompt,
                original=original,
            )
            self.changed |= self.fingerprints.get(plan) != fingerprint or self.titles.get(plan) != title
            self.fingerprints[plan] = fingerprint
            self.titles[plan] = title

    def title(self, plan: str) -> str:
        """The title kept with `plan`'s fingerprint.

        Returns:
            The title; "" when none was kept.
        """
        return self.titles.get(plan, "")

    def computed_matches(self, exported_as: str, data: bytes, exported: os.stat_result | None) -> bool:
        """Whether `exported_as`, an index or comments an export computes whole, was found holding `data`, unchanged.

        Returns:
            False when it is missing, or nothing was kept for it.
        """
        kept = self.fingerprints.get(exported_as)
        return kept is not None and exported is not None and kept == _computed_fingerprint(data, exported)

    def record_computed(self, exported_as: str, data: bytes, exported: os.stat_result, *, settled_before: int) -> None:
        """Keep that `exported_as` was found holding `data`, unless it changed too recently to tell."""
        if max(exported.st_mtime_ns, exported.st_ctime_ns) < settled_before:
            fingerprint = _computed_fingerprint(data, exported)
            self.changed |= self.fingerprints.get(exported_as) != fingerprint
            self.fingerprints[exported_as] = fingerprint

    def conversation_matches(self, key: str, last: int, exported: os.stat_result | None) -> bool:
        """Whether `key`'s conversation was found exported as it stands up to message `last`, and unchanged since.

        Returns:
            False when its export is missing, or nothing was kept for it.
        """
        kept = self.fingerprints.get(_conversation_item(key))
        return kept is not None and exported is not None and kept == _conversation_fingerprint(last, exported)

    def record_conversation(self, key: str, last: int, exported: os.stat_result, *, settled_before: int) -> None:
        """Keep that `key`'s conversation was found exported as it stands, unless its export changed too recently."""
        if max(exported.st_mtime_ns, exported.st_ctime_ns) < settled_before:
            item, fingerprint = _conversation_item(key), _conversation_fingerprint(last, exported)
            self.changed |= self.fingerprints.get(item) != fingerprint
            self.fingerprints[item] = fingerprint

    def save(self) -> None:
        """Write the fingerprints if any changed. A file that cannot be written costs the next export its reads only."""
        if not self.changed:
            return
        kept = {"format": _FORMAT, "dest": str(self.dest), "plans": self.fingerprints, "titles": self.titles}
        data = json.dumps(kept).encode()
        temporary = self.path.with_name(f".{self.path.name}.{secrets.token_hex(8)}.tmp")
        try:
            self.path.parent.mkdir(mode=_DIR_MODE, exist_ok=True)
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, _FILE_MODE)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            temporary.replace(self.path)
        except OSError:
            with contextlib.suppress(OSError):
                temporary.unlink()


def _load(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """The fingerprints and titles kept at `path`.

    Returns:
        Each plan's fingerprint by its `KEY/RUN`, each conversation's by `KEY/conversation`, and each index's and
        comments file's by its path in `dest`; then each plan's title by its `KEY/RUN`. Neither has any when the file
        is missing, unreadable, not canopy's, or from another format.
    """
    try:
        kept: object = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}, {}
    if (
        not isinstance(kept, dict)
        or kept.get("format") != _FORMAT
        or not isinstance(kept.get("plans"), dict)
        or not isinstance(kept.get("titles"), dict)
    ):
        return {}, {}
    fingerprints: dict[object, object] = kept["plans"]
    titles: dict[object, object] = kept["titles"]
    return _strings(fingerprints), _strings(titles)


def _strings(kept: Mapping[object, object]) -> dict[str, str]:
    """What of `kept` maps a string to a string.

    Returns:
        Those entries alone.
    """
    return {k: v for k, v in kept.items() if isinstance(k, str) and isinstance(v, str)}


def _fingerprint(
    kind: Kind,
    row: records.Plan | records.FeedbackPlan,
    source: os.stat_result,
    exported_name: str,
    exported: os.stat_result,
    *,
    planner: Planner,
    ticket_title: str | None,
    prompt: _Stats | None,
    original: _Stats,
) -> str:
    """A plan's row, planner, ticket title, file's stat, export's name and stat, and its prompt's and original's.

    The ticket's title is in it for a plan named for that title, so a ticket retitled moves the plan to its new name.

    Returns:
        Their digest, hex.
    """
    stats = [_identity(s) for s in (source, exported)]
    prompt_stats = None if prompt is None else [None if s is None else _identity(s) for s in prompt]
    original_stats = [None if s is None else _identity(s) for s in original]
    # A row's repr names each column and its value, so it changes with either, and with a column added.
    digested = (_FORMAT, kind, row, planner, ticket_title, exported_name, stats, prompt_stats, original_stats)
    return hashlib.blake2b(repr(digested).encode(), digest_size=16).hexdigest()


def _conversation_item(key: str) -> str:
    """What a ticket's conversation is kept as among the fingerprints, never a plan's `KEY/RUN`.

    Returns:
        `KEY/conversation`.
    """
    return f"{key}/conversation"


def _conversation_fingerprint(last: int, exported: os.stat_result) -> str:
    """A conversation's newest message and the stat of its export, as one digest.

    Returns:
        The digest, hex.
    """
    digested = (_FORMAT, "conversation", last, _identity(exported))
    return hashlib.blake2b(repr(digested).encode(), digest_size=16).hexdigest()


def _computed_fingerprint(data: bytes, exported: os.stat_result) -> str:
    """The bytes of a file an export computes whole, an index or comments, and the stat of its file, as one digest.

    Returns:
        The digest, hex.
    """
    digested = (_FORMAT, "index", hashlib.sha256(data).hexdigest(), _identity(exported))
    return hashlib.blake2b(repr(digested).encode(), digest_size=16).hexdigest()


def _identity(s: os.stat_result) -> tuple[int, ...]:
    """What of a file's stat changes when the file does.

    Returns:
        Its device, inode, mode, size, and times.
    """
    return (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


@contextlib.contextmanager
def _dest_dir(dest: Path) -> Iterator[int]:
    """Open `dest`, made operator-only if it is missing.

    Yields:
        The directory's descriptor, closed when the block ends.

    Raises:
        ExportError: it is not a directory, or cannot be made.
    """
    try:
        dest.mkdir(mode=_DIR_MODE, parents=True, exist_ok=True)
        dest_fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as e:
        raise ExportError(f"{dest} is not a directory canopy can export into: {e.strerror}") from None
    try:
        yield dest_fd
    finally:
        os.close(dest_fd)


@contextlib.contextmanager
def _ticket_dir(dest_fd: int, path: Path) -> Iterator[int]:
    """Open a ticket's directory in the destination `dest_fd`, made if it is missing, never through a link.

    Yields:
        The directory's descriptor, closed when the block ends.

    Raises:
        ExportError: it is a link or not a directory.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        try:
            dir_fd = os.open(path.name, flags, dir_fd=dest_fd)
        except FileNotFoundError:
            os.mkdir(path.name, _DIR_MODE, dir_fd=dest_fd)
            dir_fd = os.open(path.name, flags, dir_fd=dest_fd)
    except OSError as e:
        raise ExportError(f"{path} is not a directory canopy can export into: {e.strerror}") from None
    try:
        yield dir_fd
    finally:
        os.close(dir_fd)


@contextlib.contextmanager
def _source_dir(path: Path) -> Iterator[int | None]:
    """Open a ticket's directory of plans under the state directory, to stat its files, never through a link.

    Yields:
        The directory's descriptor, closed when the block ends; None when it cannot be opened so, and each of its plans
        is then read as if it had no fingerprint.
    """
    try:
        dir_fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        yield None
        return
    try:
        yield dir_fd
    finally:
        os.close(dir_fd)


def _list(dir_fd: int) -> list[str]:
    """The names in the directory `dir_fd`.

    Returns:
        Its names, in no order.

    Raises:
        ExportError: it cannot be listed.
    """
    try:
        return os.listdir(dir_fd)
    except OSError as e:
        raise ExportError(f"a ticket's directory could not be listed: {e.strerror}") from None


def _remove(dir_fd: int, path: Path) -> None:
    """Remove `path`, whose directory is `dir_fd`: the name itself, never what a link there names.

    Raises:
        ExportError: it could not be removed.
    """
    try:
        os.unlink(path.name, dir_fd=dir_fd)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise ExportError(f"{path} was not removed: {e.strerror}") from None


def _stat(name: str, dir_fd: int) -> os.stat_result | None:
    """Stat `name` in the directory `dir_fd`, a link itself rather than what it names.

    Returns:
        Its stat, or None when it cannot be had.
    """
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except OSError:
        return None


def _lstat(path: Path) -> os.stat_result | None:
    """Stat `path`, a link itself rather than what it names.

    Returns:
        Its stat, or None when it cannot be had.
    """
    try:
        return path.lstat()
    except OSError:
        return None


def _read_regular(path: Path) -> tuple[os.stat_result, bytes] | None:
    """Read `path` whole when it is a regular file, never through a link.

    Returns:
        Its stat, taken before it was read, and its bytes; None when it is missing, a link, not a regular file, or
        unreadable.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        found = os.fstat(f.fileno())
        if not stat.S_ISREG(found.st_mode):
            return None
        try:
            return found, f.read()
        except OSError:
            return None


def _write(dir_fd: int, path: Path, data: bytes) -> None:
    """Write `data` to `path`, whose directory is `dir_fd`, under a temporary name first.

    Raises:
        ExportError: the file could not be written.
    """
    temporary = f".{path.name}.{secrets.token_hex(8)}.tmp"
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, _FILE_MODE, dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        # A rename replaces the name itself, never what a link there names.
        os.rename(temporary, path.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except OSError as e:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=dir_fd)
        raise ExportError(f"{path} was not written: {e.strerror}") from None


def _held(dir_fd: int, name: str, data: bytes) -> os.stat_result | None:
    """Whether `name` in the directory `dir_fd` is a regular file holding exactly `data`, read without following a link.

    Returns:
        The file's stat, taken before it was read, when it holds `data`; None when it is missing, a link, not a regular
        file, unreadable, or holds anything else.
    """
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        held = os.fstat(f.fileno())
        if not stat.S_ISREG(held.st_mode):
            return None
        # One byte past `data` tells a longer file apart without reading the rest of it.
        return held if f.read(len(data) + 1) == data else None


def _read_head(dir_fd: int, name: str, size: int) -> tuple[os.stat_result, bytes] | None:
    """Read at most `size` bytes from the start of `name` in the directory `dir_fd`, never through a link.

    Returns:
        Its stat, taken before it was read, and its first bytes; None when it is missing, a link, not a regular file,
        or unreadable.
    """
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        found = os.fstat(f.fileno())
        if not stat.S_ISREG(found.st_mode):
            return None
        try:
            return found, f.read(size)
        except OSError:
            return None
