"""Accepted exploration pages (§47). Only the bounded child process connects to a site."""

from __future__ import annotations

import hashlib
import sys
from collections import Counter
from datetime import timedelta
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict, ValidationError

from canopy.core import conversation, db, exploration_budget, exploration_rounds, explorations, records
from canopy.core.conversation import Refused
from canopy.core.vocab import ExplorationSourceKind, ExplorationStatus, RoundOutcome, SourceState
from canopy.infra import procs

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.context import Context

MAX_ATTEMPTS: Final = 1000
MAX_BYTES: Final = 128 * 1024
TIMEOUT: Final = 15
INTERVAL: Final = timedelta(minutes=1)


class _Page(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)
    problem: str | None = None
    text: str | None = None
    redirect: str | None = None


def refresh(ctx: Context, exploration_id: int, source_id: int) -> str:
    """Fetch one accepted page at the operator's request.

    Returns:
        A short account of the attempt, without any page text.

    Raises:
        Refused: inside a run, for an ineligible source or while rate limited.
    """
    conversation.check_operator()
    return _fetch(ctx, exploration_id, source_id, scheduled=False)


def schedule(conn: sqlite3.Connection, exploration_id: int, source_id: int, *, daily: bool) -> None:
    """Set or clear the optional daily check of one accepted page.

    Raises:
        Refused: inside a run, or for an ineligible source.
    """
    conversation.check_operator()
    with db.transaction(conn):
        _accepted(conn, exploration_id, source_id)
        when = db.format_time(db.parse_time(db.now()) + timedelta(days=1)) if daily else None
        records.update(records.ExplorationSource).set(refresh_at=when).where("id = ?", source_id).run(conn)


def check_due(ctx: Context) -> None:
    """Check at most one due page before a live tick takes its dispatch lock.

    A newly accepted page gets a first attempt here too if the server died before making it.
    """
    now = db.now()
    due = (
        records.select(records.ExplorationSource)
        .where(
            "state = ? AND kind = ? AND (fetch_note IS NULL OR refresh_at <= ?) "
            "AND exploration_id IN (SELECT id FROM explorations WHERE status = ?)",
            SourceState.ACCEPTED,
            ExplorationSourceKind.PAGE,
            now,
            ExplorationStatus.OPEN,
        )
        .order_by("refresh_at, id")
    )
    for source in due.all(ctx.conn):
        try:
            _fetch(ctx, source.exploration_id, source.id, scheduled=True)
        except Refused:
            continue
        break


def _accepted(conn: sqlite3.Connection, exploration_id: int, source_id: int) -> records.ExplorationSource:
    found = explorations.get(conn, exploration_id)
    if found is None or found.status is ExplorationStatus.STOPPED:
        raise Refused("unavailable", "unknown or stopped exploration")
    source = (
        records.select(records.ExplorationSource)
        .where(
            "id = ? AND exploration_id = ? AND state = ? AND kind = ?",
            source_id,
            exploration_id,
            SourceState.ACCEPTED,
            ExplorationSourceKind.PAGE,
        )
        .one(conn)
    )
    if source is None:
        raise Refused("not_accepted", "choose an accepted page")
    return source


def _fetch(ctx: Context, exploration_id: int, source_id: int, *, scheduled: bool) -> str:
    with db.transaction(ctx.conn):
        source = _accepted(ctx.conn, exploration_id, source_id)
        host = explorations.page_host(source.path)
        now = db.now()
        if scheduled and source.fetch_note and (not source.refresh_at or source.refresh_at > now):
            raise Refused("not_due", "this page is not due")
        since = db.format_time(db.parse_time(now) - INTERVAL)
        if records.select(records.ExplorationFetch).where("host = ? AND started_at > ?", host, since).exists(ctx.conn):
            raise Refused("rate_limit", "wait a minute between checks of the same host")
        if records.select(records.ExplorationFetch).where("source_id = ?", source.id).count(ctx.conn) >= MAX_ATTEMPTS:
            raise Refused("fetch_limit", "page check limit reached")
        [attempt] = records.insert(
            records.ExplorationFetch,
            source_id=source.id,
            host=host,
            started_at=now,
            before_sha=source.sha256,
        ).returned(ctx.conn)
        if source.refresh_at:
            later = db.format_time(db.parse_time(now) + timedelta(days=1))
            records.update(records.ExplorationSource).set(refresh_at=later).where("id = ?", source.id).run(ctx.conn)
    result = _request(ctx, source.path)
    with db.transaction(ctx.conn):
        newest = (
            records.select(records.ExplorationFetch)
            .where("source_id = ?", source.id)
            .order_by("id DESC")
            .limit(1)
            .one(ctx.conn)
        )
        if newest != attempt:
            raise Refused("stale", "a newer check of this page has started")
        return _finish(ctx.conn, source, attempt, result)


def _request(ctx: Context, address: str) -> _Page:
    try:
        result = ctx.runner.run([sys.executable, "-I", "-m", "canopy_http.page"], stdin=address, timeout=TIMEOUT)
        if result.ok:
            return _Page.model_validate_json(result.stdout)
    except (OSError, procs.ProcError, ValidationError):
        pass
    return _Page(problem="page check failed or timed out")


def _finish(
    conn: sqlite3.Connection,
    source: records.ExplorationSource,
    attempt: records.ExplorationFetch,
    result: _Page,
) -> str:
    now = db.now()
    digest = None
    found = explorations.get(conn, source.exploration_id)
    if found is None or found.status is ExplorationStatus.STOPPED:
        note = "stopped"
    elif result.redirect:
        note = explorations.redirect(conn, source, result.redirect)
    elif result.text and len(result.text.encode()) <= MAX_BYTES and "\0" not in result.text:
        digest = hashlib.sha256(result.text.encode()).hexdigest()
        note = _store(conn, found, source, result.text, digest, now=now)
    else:
        note = result.problem or "page could not be read"
    records.update(records.ExplorationFetch).set(ended_at=now, after_sha=digest, note=note).where(
        "id = ?",
        attempt.id,
    ).run(conn)
    records.update(records.ExplorationSource).set(fetch_note=note).where("id = ?", source.id).run(conn)
    return note


def _store(
    conn: sqlite3.Connection,
    found: records.Exploration,
    source: records.ExplorationSource,
    text: str,
    digest: str,
    *,
    now: str,
) -> str:
    records.update(records.ExplorationSource).set(page_text=text, sha256=digest, fetched_at=now).where(
        "id = ?",
        source.id,
    ).run(conn)
    if digest == source.sha256:
        return "unchanged"
    last = explorations.latest_round(conn, found.id)
    records.update(records.ExplorationSource).set(after_round=last.n if last else 0).where("id = ?", source.id).run(
        conn,
    )
    # Even a refresh already in flight cannot release a conclusion held for advice or a wait for direction.
    if (
        found.status is ExplorationStatus.STUCK
        and not (last and last.outcome is RoundOutcome.DONE)
        and not exploration_rounds.paused_early(conn, found.id)
    ):
        over = exploration_budget.over_budget(found, exploration_budget.spent(conn, found.id))
        explorations.set_status(conn, found.id, ExplorationStatus.SPENT if over else ExplorationStatus.OPEN, over)
    if source.page_text is None:
        return "first copy"
    before, after = Counter(source.page_text.splitlines()), Counter(text.splitlines())
    added, removed = (after - before).total(), (before - after).total()
    return f"changed · {added} line{'s' if added != 1 else ''} added, {removed} removed"
