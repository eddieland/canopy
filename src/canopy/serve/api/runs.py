"""The runs (DESIGN §8), each one's session transcript and its log's end, and the operator's words to a running run.

The transcript and the log are untrusted text. The answer is the operator's to the question a running run's card asks
(§41), as `canopy reply run:ID LETTER` gives it; a message is the operator's own words to it (§44), as `canopy reply
run:ID "..."` sends one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Final

from fastapi import APIRouter, HTTPException, Query

from canopy.core import conversation
from canopy.infra import logs
from canopy.serve import views
from canopy.serve.api.deps import BackendDep
from canopy.serve.api.refs import REFUSED, WEB, MessageId, RefusedError, RepoName, RunId, not_found
from canopy.serve.schema import Answered, AnswerRequest, ReplyRequest, ReviewDiff, Run, RunMessaged, RunsSince
from canopy.serve.schema.transcript import RawOutput, Transcript

TAG: Final = "runs"
router = APIRouter(tags=[TAG])
_log = logs.for_tick(None)


@router.get("/runs", operation_id="listRuns", summary="List the runs")
def runs(backend: BackendDep) -> list[Run]:
    """The running runs, then the 50 that ended last."""
    with backend.open() as ctx:
        return views.runs(ctx)


# Before `/runs/{run_id}`, which would otherwise take `since` for a run's id and refuse it.
@router.get("/runs/since", operation_id="getRunsSince", summary="Count what the runs did since a moment")
def runs_since(
    since: Annotated[datetime, Query(description="The moment to count from, as an ISO 8601 time with its offset.")],
    backend: BackendDep,
) -> RunsSince:
    """How many runs ended since `since`, and how many PRs they opened, over the whole journal."""
    with backend.open() as ctx:
        return views.runs_since(ctx, since)


@router.get("/runs/{run_id}", operation_id="getRun", summary="Get a run", responses=not_found("run"))
def run(run_id: RunId, backend: BackendDep) -> Run:
    """One run, as the runs list shows it."""
    with backend.open() as ctx:
        found = views.run_detail(ctx, run_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"no run {run_id}")
    return found


# Agent output, read back from the run's log on each request; never on the stream (DESIGN §22).
@router.get(
    "/runs/{run_id}/transcript",
    operation_id="getRunTranscript",
    summary="Get a run's transcript",
    responses=not_found("run"),
)
def run_transcript(run_id: RunId, backend: BackendDep) -> Transcript:
    """The run's session, read back from its log: agent output, untrusted and bounded."""
    with backend.open() as ctx:
        found = views.run_transcript(ctx, run_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"no run {run_id}")
    return found


# The end of the same log as written, setup output and stderr included, read again on each request (DESIGN §22).
@router.get(
    "/runs/{run_id}/output",
    operation_id="getRunOutput",
    summary="Get a run's output",
    responses=not_found("run"),
)
def run_output(run_id: RunId, backend: BackendDep) -> RawOutput:
    """The end of the run's log as written, its setup commands' and its stderr included: untrusted and bounded."""
    with backend.open() as ctx:
        found = views.run_raw_output(ctx, run_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"no run {run_id}")
    return found


# A kept diff, read on each request within a review's diff's bounds, when the run's page opens it (DESIGN §45).
@router.get(
    "/runs/{run_id}/changes/{repo}",
    operation_id="getRunChange",
    summary="Get the diff of what a run changed in a repository",
    responses=not_found("diff of this run's change"),
)
def run_change(run_id: RunId, repo: RepoName, backend: BackendDep) -> ReviewDiff:
    """The diff of the run's own change to `repo`, from the commit it started from to the one it left: untrusted."""
    with backend.open() as ctx:
        found = views.run_change_diff(ctx, run_id, repo)
    if found is None:
        raise HTTPException(status_code=404, detail=f"run {run_id} kept no diff of its change to {repo}")
    return found


@router.post("/runs/{run_id}/answers", operation_id="answerRun", summary="Answer a run's question", responses=REFUSED)
def answer(run_id: RunId, body: AnswerRequest, backend: BackendDep) -> Answered:
    """`canopy reply run:ID LETTER`: the operator's answer to the question the running run's card asks.

    Refused `moved_on` when its card asks another question than the one asked at `asked_at`, which the page showed.
    """
    return answered(backend, conversation.Ref(conversation.RUN, str(run_id)), body)


@router.post(
    "/runs/{run_id}/messages",
    operation_id="messageRun",
    summary="Send a running run a message",
    responses=REFUSED,
)
def message(run_id: RunId, body: ReplyRequest, backend: BackendDep) -> RunMessaged:
    """`canopy reply run:ID "..."`: the operator's message to a running worker or planner, in their own words (§44).

    Recorded on the run's ticket through the function the CLI calls, with its guards, and written where its agent hears
    on its next tool call that a message waits. Refused `ended` for a run no longer running, whose ticket takes the
    reply instead, `too_many` past the most a run takes, `bad_body` for an empty text or one too long, and `inside_run`
    inside a tick or a run. Idempotent on the submission id: a retried submission records nothing new.
    """
    ref = conversation.Ref(conversation.RUN, str(run_id))
    with backend.open() as ctx:
        try:
            replied = conversation.reply(
                ctx.conn,
                ref,
                body.body,
                channel=WEB,
                submission=body.submission,
                state_dir=ctx.state_dir,
            )
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info(
        "run messaged",
        extra={
            "subject": str(ref),
            "message_id": replied.message_id,
            "new": replied.new,
            "told": replied.told,
            "channel": WEB,
        },
    )
    return RunMessaged(message_id=replied.message_id, new=replied.new, told=replied.told)


@router.put(
    "/runs/{run_id}/messages/{message_id}",
    operation_id="tellRun",
    summary="Send a running run a reply sent to its ticket",
    responses=REFUSED,
)
def tell(run_id: RunId, message_id: MessageId, backend: BackendDep) -> RunMessaged:
    """The operator's reply to a ticket, sent while its run worked, sent to that run now, as if it had been (§44).

    The reply form's box chooses this before a send; this is the choice made after one. The message is the one
    recorded, now the run's, written where its agent hears on its next tool call that a message waits. Refused `ended`
    for a run no longer running, `too_many` past the most a run takes, `unknown` for a message that is not the
    operator's reply on the run's ticket, `sent` for one sent to another run, `answers` for one that answered a
    question, `before` for one recorded before the run started, and `inside_run` inside a tick or a run. Idempotent:
    telling the run again records nothing new.
    """
    with backend.open() as ctx:
        try:
            replied = conversation.tell_run(ctx.conn, run_id, message_id, state_dir=ctx.state_dir)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info(
        "run told a reply",
        extra={
            "subject": f"run:{run_id}",
            "message_id": message_id,
            "new": replied.new,
            "told": replied.told,
            "channel": WEB,
        },
    )
    return RunMessaged(message_id=replied.message_id, new=replied.new, told=replied.told)


def answered(backend: BackendDep, ref: conversation.Ref, body: AnswerRequest) -> Answered:
    """Record and pass on the operator's answer to the question run or review `ref`'s card asks, as the CLI does.

    Returns:
        What was answered.

    Raises:
        RefusedError: `conversation.answer` refused it.
    """
    with backend.open() as ctx:
        try:
            got = conversation.answer(ctx.conn, ref, body.letter, state_dir=ctx.state_dir, asked_at=body.asked_at)
        except conversation.Refused as r:
            raise RefusedError(r) from None
    _log.info(
        "question answered",
        extra={"subject": str(ref), "answer": got.letter, "already": got.already, "channel": WEB},
    )
    return Answered(letter=got.letter, option=got.option, already=got.already, heard=got.heard)
