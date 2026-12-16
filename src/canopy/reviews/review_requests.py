"""Review requests (DESIGN §21, ROADMAP M42): the operator asks canopy to review a PR the loop does not own.

A request is a journal fact, like a start record (§22): the PR's URL, and when and through which channel it was made and
ended. It authorizes one review of its PR at its head, as `review.query` would, or one in each persona the operator
chose for it, so only the operator makes or stops one: every channel (`canopy start URL --review`, `canopy stop URL`,
and the web UI) calls the functions here, and each refuses inside canopy's own ticks and runs. The harness starts its
review, in the repository whose clone URL the PR's names (`repo_of`), and waits on or ends it (`loop.harness_reviews`,
DESIGN §37); one whose PR a ticket's unit has opened since is the overseer's. A request ends when a review of its PR
ends `done`, in each of its personas if it has any (`db.finish_run`), when a review of its head is refused `reviewed`
(`answered`), or when its PR merged or closed first, or is in none of the workspace's repositories (`end`). At most
one request per PR is open. A request may carry the operator's notes, which
the reviewer's prompt carries (`reviews.start`), the personas it is reviewed in, in place of `[personas] reviewer`'s
(DESIGN §31), which only the operator chooses (`request`, `choose_persona`), and the model its reviews run on, in place
of the reviewer's (DESIGN §13), which `reviews.start` checks again as each review starts, or several models, each its
own review of the same head, side by side, ending the request once each has a `done` one (`models_of`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from canopy.core import agent_models, contract, conversation, db, personas, records, ticket_models
from canopy.runtime import agents, invocation

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Iterable, Sequence

    from canopy.core.config import Config
    from canopy.core.review_result import ReviewResult
    from canopy.core.workspace import Repo, Workspace
    from canopy.runtime.report import ModelList

#: `review_runs.purpose` of a review that answers the operator's request, rather than one the loop started on its own.
PURPOSE: Final = "request"

#: Why a request ended: a `done` review of its PR; the PR merged or closed before one, or is in none of the
#: workspace's repositories (the overseer's reading); or the operator stopped it.
REVIEWED: Final = "reviewed"
MERGED: Final = "merged"
CLOSED: Final = "closed"
UNKNOWN_REPO: Final = "unknown_repo"
STOPPED: Final = "stopped"
#: The reasons the overseer may give the `review-end` tool: what it read on the PR, never the operator's own.
OVERSEER_REASONS: Final = (MERGED, CLOSED, UNKNOWN_REPO)
#: The most characters a request's notes may hold, after stripping: the operator's bound on what they write (§22).
MAX_NOTES: Final = conversation.MAX_OPERATOR
#: The decision that records a request ended before a review of its PR: the overseer's `review-end`, or the harness's.
END_ACTION: Final = "review:end"
#: A PR's URL, `https://HOST/OWNER/REPO/pull/N`, as `conversation.PR_URL_RE` takes it: its host and repository.
_PR_URL_RE: Final = re.compile(r"https://(?P<host>[^\s/]+)/(?P<path>[^\s/]+/[^\s/]+)/pull/[0-9]+/?")
#: A clone URL as `git clone` takes it: https (credentials allowed), ssh://, or scp-style SSH, with an optional `.git`
#: and trailing slash. An SSH URL's port is the SSH server's, so it is not part of the host.
_CLONE_RE: Final = re.compile(
    r"(?:https://(?:[^@/\s]+@)?(?P<https>[^/\s]+)/|ssh://(?:[^@/\s]+@)?(?P<ssh>[^/\s:]+)(?::[0-9]+)?/|"
    r"[^@/\s:]+@(?P<scp>[^/\s:]+):)(?P<path>[^\s/]+/[^\s/]+?)(?:\.git)?/?",
)


def reviews_on(conn: sqlite3.Connection, config: Config) -> bool:
    """Whether reviews run at all: `max_reviews` above 0, and `agent_prs`, `query`, or an open request (DESIGN §21).

    Returns:
        True when the config turns reviews on, or `max_reviews` is above 0 and a request is open.
    """
    return config.reviews_on or (config.capacity.max_reviews > 0 and bool(open_requests(conn)))


def open_requests(conn: sqlite3.Connection) -> list[records.ReviewRequest]:
    """Return the open requests, oldest first."""
    return records.select(records.ReviewRequest).where("ended_at IS NULL").order_by("id").all(conn)


def repo_of(ws: Workspace, url: str) -> Repo | None:
    """The workspace's repository whose clone URL names the same host, owner, and repository as the PR's URL `url`.

    Returns:
        The repository, or None when none does, or `url` is not a PR's.
    """
    pr = _PR_URL_RE.fullmatch(url)
    if pr is None or conversation.PR_URL_RE.fullmatch(url) is None:
        return None
    wanted = (pr["host"].lower(), pr["path"].lower())
    for repo in ws.repos:
        clone = _CLONE_RE.fullmatch(repo.url or "")
        if clone is None:
            continue
        host = clone["https"] or clone["ssh"] or clone["scp"]
        if (host.lower(), clone["path"].lower()) == wanted:
            return repo
    return None


def waiting_requests(conn: sqlite3.Connection) -> list[records.ReviewRequest]:
    """Return the open requests no review of their PR is running for, newest first: each waits on a tick to start one.

    A request whose review ended any way but `done` waits again, since only a `done` review ends it.
    """
    return (
        records.select(records.ReviewRequest, "q")
        .where("q.ended_at IS NULL")
        .where("NOT EXISTS (SELECT 1 FROM review_runs r WHERE r.pr_url = q.pr_url AND r.status = 'running')")
        .order_by("q.id DESC")
        .all(conn)
    )


def made_after(conn: sqlite3.Connection, since: str) -> bool:
    """Whether the operator made a request after `since`, a time the journal wrote (DESIGN §6, §21).

    Changing an open request's notes, personas, or model is not one: its review starts with them either way.

    Returns:
        True if one was made: it ends the loop's wait, so its review starts at the next tick, not the one after the
        wait.
    """
    return records.select(records.ReviewRequest).where("created_at > ?", since).limit(1).one(conn) is not None


def open_request(conn: sqlite3.Connection, pr_url: str) -> records.ReviewRequest | None:
    """Return the PR's open request, or None when it has none."""
    return records.select(records.ReviewRequest).where("pr_url = ? AND ended_at IS NULL", pr_url).one(conn)


def latest_request(conn: sqlite3.Connection, pr_url: str) -> records.ReviewRequest | None:
    """Return the PR's latest request, open or ended, or None when the operator never asked for it to be reviewed."""
    return records.select(records.ReviewRequest).where("pr_url = ?", pr_url).order_by("id DESC").limit(1).one(conn)


def personas_of(conn: sqlite3.Connection, request_id: int) -> list[str]:
    """Return the personas the operator chose for request `request_id`'s reviews, in the order chosen; none for none."""
    found = records.select(records.ReviewRequestPersona).where("request_id = ?", request_id).order_by("rowid").all(conn)
    return [p.persona for p in found]


def models_of(conn: sqlite3.Connection, request_id: int) -> list[str]:
    """Return the models the operator chose for request `request_id`'s reviews when several, in the order chosen.

    Returns:
        Each model, one review each; none when the request has one model, in its `model`, or none.
    """
    found = records.select(records.ReviewRequestModel).where("request_id = ?", request_id).order_by("rowid").all(conn)
    return [m.model for m in found]


def answered_by(conn: sqlite3.Connection, runs: Iterable[records.ReviewRun]) -> dict[int, int]:
    """Return the request each of `runs` answers, by run id: a review in each persona of one request shares it (§31).

    The journal ties a review to its request as `db.finish_run` does: a `request` review answers its PR's latest request
    made by the time it started, since a PR has at most one open at a time. A revision of a draft answers none (§34).

    Returns:
        Each run that answers a request, mapped to the request's id; a review the loop started on its own is left out.
    """
    asked = [r for r in runs if r.purpose == PURPOSE and r.revises is None]
    if not asked:
        return {}
    made = (
        records.select(records.ReviewRequest)
        .where_in("pr_url", sorted({r.pr_url for r in asked}))
        .order_by("id")
        .all(conn)
    )
    found: dict[int, int] = {}
    for run in asked:
        before = [q.id for q in made if q.pr_url == run.pr_url and q.created_at <= run.started_at]
        if before:
            found[run.id] = before[-1]
    return found


def load_persona(config: Config, pr_url: str, name: str) -> personas.Persona:
    """Return persona `name`, one the operator chose for the review the PR's open request asks for, read now (§31).

    Returns:
        The persona, read from its file.

    Raises:
        PersonaError: (`MISSING`) the name has no file, or (`BAD`) its file is one canopy would not put in a prompt;
            never fallen back from.
    """
    try:
        return personas.load(config, name)
    except personas.PersonaError as e:
        clear = f"; or clear it: canopy persona {pr_url} --clear"
        raise personas.PersonaError(e.guard, f"{pr_url}'s review request: {e.reason}{clear}") from e


@dataclass(frozen=True)
class Requested:
    """What `request` did: the open request, and whether it was already open."""

    request: records.ReviewRequest
    already: bool


def request(
    conn: sqlite3.Connection,
    config: Config,
    ref: conversation.Ref,
    *,
    channel: str,
    notes: str | None = None,
    chosen: Sequence[str] = (),
    model: str | None = None,
    models: Sequence[str] = (),
    listing: Callable[[bool], ModelList] | None = None,
) -> Requested:
    """Ask for the PR `ref` names to be reviewed at its head, through `channel`, with `notes`. Operator only.

    `notes` is what the operator wants the reviewer to know, stripped; blank is none. `chosen` are the personas it is
    reviewed in, one review each, in place of `[personas] reviewer`'s one (DESIGN §31). `model` is the one every
    review it makes runs on, in place of the reviewer's (DESIGN §13); `models`, given with it or alone, are more: with
    two or more, the PR is reviewed once on each, side by side. `listing` reads the models the runtime lists, as
    `ticket_models.choose` reads them, and is needed only with a model. On a request already open, notes, personas, or
    models replace its own, and none leaves them as they were. A review already running keeps the prompt and model it
    started with.

    Returns:
        The PR's open request, and whether one was already open.

    Raises:
        Refused: `inside_run` inside one of canopy's own ticks or runs; `reviews_off` when `capacity.max_reviews` is 0;
            `bad_notes` for notes over `MAX_NOTES` characters; `unknown_persona` or `bad_persona` for a persona a run
            could not use; `bad_pr` for a subject that is not a PR's plain https:// URL; `loop_pr` for a PR a ticket's
            run pushed to, which `review.agent_prs` covers; `no_reviewer` for a model when `runtime.review_cmd` runs
            no reviewer of canopy's to give it to; `unknown_model` for a model the runtime does not list, or a variant
            the model does not, and `model_list_failed` when its list cannot be read; `models_and_personas` when the
            request would have several models and several personas.
        RuntimeError: the request was not there to read back once written.
    """
    conversation.check_operator()
    if config.capacity.max_reviews <= 0:
        raise conversation.Refused("reviews_off", "capacity.max_reviews is 0, so no review can run")
    said = (notes or "").strip() or None
    if said is not None and len(said) > MAX_NOTES:
        raise conversation.Refused("bad_notes", f"the notes are {len(said)} characters; the most is {MAX_NOTES}")
    names = list(dict.fromkeys(chosen))
    for name in names:
        personas.check(config, name)
    url = _pr_url(ref)
    if records.select(records.TicketUnit).where("pr_url = ?", url).exists(conn):
        raise conversation.Refused(
            "loop_pr",
            f"{url} is one of the loop's own PRs, a ticket's unit's; `review.agent_prs` reviews those",
        )
    on = list(dict.fromkeys([*([model] if model is not None else []), *models]))
    for each in on:
        _check_model(config, each, listing)
    one = on[0] if len(on) == 1 else None
    with db.transaction(conn):
        found = open_request(conn, url)
        if found is not None:
            _replace(conn, found, said, names, on)
            return Requested(request=open_request(conn, url) or found, already=True)
        _check_both(names, on)
        records.insert(
            records.ReviewRequest,
            pr_url=url,
            created_at=db.now(),
            channel=channel,
            notes=said,
            model=one,
        ).run(conn)
        made = open_request(conn, url)
        if made is not None and names:
            _set_personas(conn, made.id, names)
        if made is not None and one is None:
            _set_models(conn, made.id, on)
    if made is None:
        raise RuntimeError(f"the request for {url} vanished")
    return Requested(request=made, already=False)


def choose_persona(
    conn: sqlite3.Connection,
    config: Config,
    ref: conversation.Ref,
    name: str | None,
) -> records.ReviewRequest:
    """Set the persona the PR's open request is reviewed in, or clear it with None (DESIGN §31). Operator only.

    It covers the request's review from the next that starts; one already running keeps the prompt it started with.

    Returns:
        The PR's open request.

    Raises:
        Refused: `inside_run` inside one of canopy's own ticks or runs, `unknown_persona` or `bad_persona` for a
            persona a run could not use, `bad_pr` for a subject that is not a PR's URL, and `not_requested` for a PR
            with no open request.
    """
    conversation.check_operator()
    if name is not None:
        personas.check(config, name)
    url = _pr_url(ref)
    with db.transaction(conn):
        found = open_request(conn, url)
        if found is None:
            raise conversation.Refused(
                "not_requested",
                f"{url} has no open review request; ask for one with its persona: canopy start {url} --review "
                f"--persona {name or 'NAME'}",
            )
        _set_personas(conn, found.id, [name] if name is not None else [])
    return found


@dataclass(frozen=True)
class Stopped:
    """What `stop` did: the request it ended, and a review of the PR still running, which finishes."""

    request: records.ReviewRequest
    running: records.ReviewRun | None


def stop(conn: sqlite3.Connection, ref: conversation.Ref) -> Stopped:
    """End the open request on the PR `ref` names, as `stopped`. Operator only.

    A review of the PR already running finishes, and its findings stay in the journal.

    Returns:
        The request as it was before it ended, and the PR's running review run, if one is.

    Raises:
        Refused: `inside_run` inside one of canopy's own ticks or runs, `bad_pr` for a subject that is not a PR's URL,
            and `not_requested` for a PR with no open request.
    """
    conversation.check_operator()
    url = _pr_url(ref)
    with db.transaction(conn):
        found = open_request(conn, url)
        if found is None:
            raise conversation.Refused("not_requested", f"{url} has no open review request to stop")
        _end(conn, found.id, STOPPED)
        running = (
            records.select(records.ReviewRun)
            .where("pr_url = ? AND status = 'running'", url)
            .order_by("id DESC")
            .limit(1)
            .one(conn)
        )
    return Stopped(request=found, running=running)


def end(conn: sqlite3.Connection, pr_url: str, reason: str, *, dry_run: bool = False) -> records.ReviewRequest:
    """End the open request on `pr_url`, before a review of it: the overseer's, in a tick.

    `reason` is what the overseer read: the PR `merged` or `closed`, or is in none of the workspace's repositories
    (`unknown_repo`), so no review of it can run here.

    A steered overseer could end one early; that costs a review, never adds one, and the PR's page shows the reason.
    A dry run checks the same and ends nothing (D036).

    Returns:
        The request as it was before it ended.

    Raises:
        Refused: `bad_reason` for a reason other than `merged`, `closed`, or `unknown_repo`, and `not_requested` for a
            PR with no open request.
    """
    if reason not in OVERSEER_REASONS:
        raise conversation.Refused("bad_reason", f"reason must be one of {', '.join(OVERSEER_REASONS)}")
    with db.transaction(conn):
        found = open_request(conn, pr_url)
        if found is None:
            raise conversation.Refused("not_requested", f"{pr_url[: conversation.MAX_PR_URL]} has no open request")
        if not dry_run:
            _end(conn, found.id, reason)
    return found


def answered(conn: sqlite3.Connection, pr_url: str) -> bool:
    """End the PR's open request as `reviewed`: a `done` review of the head the overseer read already exists.

    The `review-run` tool calls it when it refuses `reviewed`, so a request made after its PR's head was reviewed, which
    no new review will end, ends with the review that answers it.

    Returns:
        True if this call ended a request.
    """
    with db.transaction(conn):
        cur = (
            records.update(records.ReviewRequest)
            .set(ended_at=db.now(), end_reason=REVIEWED)
            .where("pr_url = ? AND ended_at IS NULL", pr_url)
            .run(conn)
        )
    return cur.rowcount == 1


def has_news(run: records.ReviewRun, found: ReviewResult | None) -> bool:
    """Whether review run `run`, which stored `found`, has a result for the operator to read (DESIGN §22).

    It has once it ended with a verdict that found something, or with any verdict when the operator asked for it: a
    clean review the loop started on its own tells them nothing they need to read.

    Returns:
        True when the result is one to bring to the operator.
    """
    if run.ended_at is None or found is None or found.verdict is None:
        return False
    return found.verdict == "findings" or run.purpose == PURPOSE


def _check_model(config: Config, model: str | None, listing: Callable[[bool], ModelList] | None) -> None:
    """Refuse a model for a request's reviews that no reviewer of canopy's would run on, or the runtime does not list.

    None, the reviewer's own, is never refused.

    Raises:
        Refused: `no_reviewer`, `unknown_model`, or `model_list_failed`.
        ValueError: no `listing` was given to look the model up in.
    """
    if model is None:
        return
    if invocation.agent_of(config.runtime.review_cmd) != agents.REVIEWER:
        raise conversation.Refused(
            "no_reviewer",
            f"runtime.review_cmd runs no {agents.REVIEWER}, so a model has no reviewer to choose for",
        )
    if listing is None:
        raise ValueError("a request's model is looked up in the runtime's list, and none was given")
    ticket_models.check(model, listing(agent_models.parse(model).variant is not None))


def _replace(
    conn: sqlite3.Connection,
    found: records.ReviewRequest,
    said: str | None,
    names: Sequence[str],
    on: Sequence[str],
) -> None:
    """Replace the open request `found`'s notes, personas, and models with those given, inside the caller's transaction.

    None given leaves its own as they were.

    Raises:
        Refused: `models_and_personas` when it would have several of each.
    """
    _check_both(
        names or personas_of(conn, found.id),
        on or models_of(conn, found.id) or ([found.model] if found.model is not None else []),
    )
    one = on[0] if len(on) == 1 else None
    replaced: dict[str, str | None] = {"notes": said} if said is not None else {}
    if on:
        replaced["model"] = one
    if replaced:
        records.update(records.ReviewRequest).set(**replaced).where("id = ?", found.id).run(conn)
    if names:
        _set_personas(conn, found.id, names)
    if on:
        _set_models(conn, found.id, on if one is None else [])


def _check_both(names: Sequence[str], models: Sequence[str]) -> None:
    """Refuse a request with several personas and several models: which review runs on which is not the operator's.

    Raises:
        Refused: `models_and_personas`.
    """
    if len(names) > 1 and len(models) > 1:
        raise conversation.Refused(
            "models_and_personas",
            f"a request is reviewed in several personas ({', '.join(names)}) or on several models "
            f"({', '.join(models)}), not both",
        )


def _set_models(conn: sqlite3.Connection, request_id: int, models: Iterable[str]) -> None:
    # In place of the request's own, in the order given, inside the caller's transaction; none for one model or none.
    records.delete(records.ReviewRequestModel).where("request_id = ?", request_id).run(conn)
    for model in models:
        records.insert(records.ReviewRequestModel, request_id=request_id, model=model).run(conn)


def _set_personas(conn: sqlite3.Connection, request_id: int, names: Iterable[str]) -> None:
    # In place of the request's own, in the order given, inside the caller's transaction.
    records.delete(records.ReviewRequestPersona).where("request_id = ?", request_id).run(conn)
    for name in names:
        records.insert(records.ReviewRequestPersona, request_id=request_id, persona=name).run(conn)


def _end(conn: sqlite3.Connection, request_id: int, reason: str) -> None:
    (
        records.update(records.ReviewRequest)
        .set(ended_at=db.now(), end_reason=reason)
        .where("id = ? AND ended_at IS NULL", request_id)
        .run(conn)
    )


def _pr_url(ref: conversation.Ref) -> str:
    """The PR's URL, as review runs record it.

    Returns:
        `ref`'s id, a PR's plain https:// URL.

    Raises:
        Refused: (`bad_pr`) `ref` is not a PR, or names one as `REPO#N`, which a review run cannot fetch by.
    """
    if ref.kind != conversation.PR or not contract.plain_url(ref.id, conversation.MAX_PR_URL):
        raise conversation.Refused(
            "bad_pr",
            f"name the PR by its plain https:// URL, as `canopy review show` does, not {ref}",
        )
    return ref.id
