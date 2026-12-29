"""The operator's explorations (DESIGN §47): what `canopy exploration list` and `canopy show exploration:N` print.

Each is a question the operator opened, worked on a round at a time, with the brief its rounds
revise: a model's reading of sources no one vetted, untrusted text. The overseer never reads one.

The operator advises one, marks its brief read, and stops it through the functions `canopy reply exploration:N`,
`canopy exploration brief`, and `canopy stop exploration:N` call, with channel `web` (TRUST_MODEL T1). No route opens
one or changes its budget. Only the signed-in operator here can decide on sources and drafts.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Path

from canopy.core import conversation, db, exploration_budget, exploration_files, explorations
from canopy.core.vocab import ExplorationSourceKind, ExplorationStatus, SourceState
from canopy.explorations import pages, sources
from canopy.infra import logs
from canopy.serve import exploration_views
from canopy.serve.api.deps import BackendDep, SessionsDep
from canopy.serve.api.refs import REFUSED, WEB, ExplorationId, RefusedError, not_found
from canopy.serve.schema.exploration import (
    AcceptDraft,
    ExplorationBrief,
    ExplorationDetail,
    ExplorationFiles,
    ExplorationList,
    ExplorationMarked,
    ExplorationRead,
    ExplorationReplied,
    ExplorationReplyRequest,
    ExplorationStopped,
    PageAction,
    SourceDecision,
    SourcePreview,
)

if TYPE_CHECKING:
    import sqlite3

TAG: Final = "explorations"
router = APIRouter(tags=[TAG])
_log = logs.for_tick(None)

BriefVersion = Annotated[int, Path(ge=1, le=1_000_000, description="The version of the brief, counted from 1.")]
RoundNumber = Annotated[int, Path(ge=1, le=explorations.MAX_ROUNDS, description="The round number, counted from 1.")]


@router.get("/explorations", operation_id="listExplorations", summary="List the explorations")
def listed(backend: BackendDep) -> ExplorationList:
    """Every exploration the operator opened, the newest first, and whether the workspace lets a round start."""
    with backend.open() as ctx:
        return exploration_views.explorations_list(ctx)


@router.get(
    "/explorations/{exploration_id}",
    operation_id="getExploration",
    summary="Get an exploration",
    responses=not_found("exploration"),
)
def exploration(exploration_id: ExplorationId, backend: BackendDep) -> ExplorationDetail:
    """One exploration: what `canopy show exploration:N` prints, with its brief, its versions, and its rounds."""
    with backend.open() as ctx, db.read_snapshot(ctx.conn):
        found = exploration_views.exploration_detail(ctx, exploration_id, backend.clock())
    if found is None:
        raise HTTPException(status_code=404, detail=f"canopy has no exploration:{exploration_id}")
    return found


@router.get(
    "/explorations/{exploration_id}/versions/{version}",
    operation_id="getExplorationBrief",
    summary="Get a version of an exploration's brief",
    responses=not_found("version of this exploration's brief"),
)
def brief(exploration_id: ExplorationId, version: BriefVersion, backend: BackendDep) -> ExplorationBrief:
    """One version of the brief, as `canopy exploration brief --version N` prints it; reading it marks nothing."""
    with backend.open() as ctx:
        found = exploration_views.exploration_brief_at(ctx, exploration_id, version, backend.clock())
    if found is None:
        raise HTTPException(
            status_code=404,
            detail=f"exploration:{exploration_id}'s brief has no version {version}",
        )
    return found


@router.get(
    "/explorations/{exploration_id}/rounds/{number}/files",
    operation_id="getExplorationFiles",
    summary="List the files of a round",
    responses=not_found("round of this exploration"),
)
def files(exploration_id: ExplorationId, number: RoundNumber, backend: BackendDep) -> list[ExplorationFiles]:
    """The journal's lists for one round, as `canopy exploration files --all` prints them. Marks no brief read."""
    with backend.open() as ctx, db.read_snapshot(ctx.conn):
        found = exploration_files.by_number(ctx.conn, exploration_id, number)
        if found is None:
            raise HTTPException(status_code=404, detail=f"exploration:{exploration_id} has no round {number}")
        return [
            ExplorationFiles.model_validate(source, from_attributes=True)
            for source in exploration_files.files_of(ctx.conn, found)
        ]


@router.post(
    "/explorations/{exploration_id}/replies",
    operation_id="replyExploration",
    summary="Advise an exploration",
    responses=REFUSED,
)
def reply(exploration_id: ExplorationId, body: ExplorationReplyRequest, backend: BackendDep) -> ExplorationReplied:
    """`canopy reply exploration:N`: the operator's advice, which its next round reads and answers.

    It opens a stuck or done one again, and marks no brief read. Refused `stopped` for one the operator stopped, and
    `unknown` for one canopy has no record of. Refused `stale` if the question waiting differs from the one
    displayed, including when ordinary advice arrives after a question. Retries use the same submission id.
    """
    ref = conversation.Ref(conversation.EXPLORATION, str(exploration_id))
    with backend.open() as ctx:
        try:
            replied = conversation.reply(
                ctx.conn,
                ref,
                body.body,
                channel=WEB,
                submission=body.submission,
                question_id=body.question_id,
            )
        except conversation.Refused as r:
            raise RefusedError(r) from None
        found = explorations.get(ctx.conn, exploration_id)
        running = explorations.running_round(ctx.conn, exploration_id)
        spent = found is not None and (
            found.status is ExplorationStatus.SPENT
            or exploration_budget.over_budget(found, exploration_budget.spent(ctx.conn, exploration_id)) is not None
        )
    _log.info("operator replied", extra={"subject": str(ref), "message_id": replied.message_id, "channel": WEB})
    return ExplorationReplied(
        message_id=replied.message_id,
        answers=replied.answers,
        new=replied.new,
        running_round=running.n if running is not None else None,
        spent=spent,
    )


@router.post(
    "/explorations/{exploration_id}/read",
    operation_id="readExploration",
    summary="Mark an exploration's brief read",
    responses=REFUSED,
)
def read(exploration_id: ExplorationId, body: ExplorationRead, backend: BackendDep) -> ExplorationMarked:
    """`canopy exploration brief exploration:N`'s mark: the operator has read the version of its brief the page showed.

    What canopy says is new is what changed since that version. Refused `stale` when a round made a newer version
    since the page read it, so a mark never hides a change of view the operator was not shown (TRUST_MODEL T1), and
    `unknown` for one canopy has no record of.
    """
    with backend.open() as ctx:
        try:
            version = _mark_shown(ctx.conn, exploration_id, body.version)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info("exploration read", extra={"exploration": exploration_id, "version": version, "channel": WEB})
    return ExplorationMarked(version=version)


@router.post(
    "/explorations/{exploration_id}/stop",
    operation_id="stopExploration",
    summary="Stop an exploration",
    responses=REFUSED,
)
def stop(exploration_id: ExplorationId, backend: BackendDep) -> ExplorationStopped:
    """`canopy stop exploration:N`: no round of it starts again, and it takes no advice; a running round finishes."""
    with backend.open() as ctx:
        try:
            stopped = explorations.stop(ctx.conn, exploration_id)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info("exploration stopped", extra={"exploration": exploration_id, "channel": WEB})
    return ExplorationStopped(
        already=stopped.already,
        running_round=stopped.running.n if stopped.running is not None else None,
    )


def _review_session(backend: BackendDep, sessions: SessionsDep) -> None:
    # The common signed_in dependency checks cookie, Origin and token. Its open mode is for fixtures alone.
    if sessions.open and not backend.mock:
        raise HTTPException(401, "sign in to review an exploration")


@router.post(
    "/explorations/{exploration_id}/draft",
    operation_id="acceptExplorationDraft",
    dependencies=[Depends(_review_session)],
    summary="Accept one scoping draft with the operator's wording",
    responses=REFUSED,
)
def accept_draft(exploration_id: ExplorationId, body: AcceptDraft, backend: BackendDep) -> AcceptDraft:
    """Take this wording and leave every proposal for its own decision."""
    with backend.open() as ctx:
        try:
            explorations.accept_draft(ctx.conn, exploration_id, body.round_id, question=body.question, until=body.until)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    return body


SourceId = Annotated[int, Path(ge=1, le=2**53 - 1, description="The proposal shown on this exploration.")]


@router.post(
    "/explorations/{exploration_id}/sources/{source_id}/decision",
    operation_id="decideExplorationSource",
    dependencies=[Depends(_review_session)],
    summary="Decide on one proposed source",
    responses=REFUSED,
)
def decide(
    exploration_id: ExplorationId,
    source_id: SourceId,
    body: SourceDecision,
    backend: BackendDep,
) -> SourceDecision:
    """Accept or reject exactly one outstanding proposal as the signed-in operator."""
    with backend.open() as ctx:
        try:
            explorations.decide(ctx.conn, exploration_id, source_id, accept=body.answer == "yes")
        except conversation.Refused as r:
            raise RefusedError(r) from None
        if body.answer == "yes" and not backend.mock:
            row = next(s for s in explorations.resources(ctx.conn, exploration_id) if s.id == source_id)
            if row.kind is ExplorationSourceKind.PAGE:
                # A concurrent tick may have claimed the first attempt. A rate-limited page stays queued.
                with contextlib.suppress(conversation.Refused):
                    pages.refresh(ctx, exploration_id, source_id)
    return body


@router.post(
    "/explorations/{exploration_id}/sources/{source_id}/page",
    operation_id="checkExplorationPage",
    dependencies=[Depends(_review_session)],
    summary="Refresh or schedule an accepted page",
    responses=REFUSED,
)
def page(exploration_id: ExplorationId, source_id: SourceId, body: PageAction, backend: BackendDep) -> PageAction:
    """Check one accepted address now or change its daily schedule."""
    with backend.open() as ctx:
        if backend.mock:
            raise RefusedError(conversation.Refused("mock", "the mock does not contact sites"))
        try:
            if body.action == "refresh":
                pages.refresh(ctx, exploration_id, source_id)
            else:
                pages.schedule(ctx.conn, exploration_id, source_id, daily=body.action == "daily")
        except conversation.Refused as r:
            raise RefusedError(r) from None
    return body


@router.post(
    "/explorations/{exploration_id}/sources/{source_id}/preview",
    operation_id="previewExplorationSource",
    dependencies=[Depends(_review_session)],
    summary="Read the first lines for the operator alone",
    responses=REFUSED,
)
def preview(exploration_id: ExplorationId, source_id: SourceId, backend: BackendDep) -> SourcePreview:
    """Preview a proposed local file on request. Never take a path from the browser or contact a page."""
    with backend.open() as ctx:
        try:
            conversation.check_operator()
            row = next((s for s in explorations.resources(ctx.conn, exploration_id) if s.id == source_id), None)
            if row is None or row.state is not SourceState.PROPOSED or row.kind is not ExplorationSourceKind.FILE:
                raise RefusedError(conversation.Refused("not_proposed", "choose a proposed file"))
            if backend.mock:
                return SourcePreview(size=236, lines="First week interviews\nThree teams asked about setup.")
            size, lines = sources.preview(row, version=ctx.config.runtime.version)
        except conversation.Refused as r:
            raise RefusedError(r) from None
        except (ValueError, OSError):
            raise RefusedError(conversation.Refused("unavailable", "cannot preview this file safely")) from None
    return SourcePreview(size=size, lines=lines)


def _mark_shown(conn: sqlite3.Connection, exploration_id: int, shown: int) -> int:
    """Mark exploration `exploration_id`'s brief read, if its newest version is `shown`, the one the page showed.

    Returns:
        The version now read.

    Raises:
        Refused: `stale` when a round made a newer version since, and whatever `explorations.mark_read` refuses.
    """
    # One transaction, so no round's version lands between the check and the mark.
    with db.transaction(conn):
        conversation.check_operator()
        newest = explorations.newest_version(conn, exploration_id)
        if newest != shown and explorations.get(conn, exploration_id) is not None:
            raise conversation.Refused(
                "stale",
                f"exploration:{exploration_id}'s brief is at version {newest}, not the version {shown} this page "
                "showed; read what changed, then mark it",
            )
        return explorations.mark_read(conn, exploration_id)
