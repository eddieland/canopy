"""An epic's close-out review run (DESIGN §43): one review of every member's merged PRs together, with the epic plan.

`canopy _epic` does it when its run is a review (`epic_run.py`): each slot is checked out at its repository's base,
which holds the merged work, and each PR's merge base and head are fetched where origin still has them, so the
reviewer's git tools read every member's diff. The approved plan waits in the desk as a copy checked against its
approval. The reviewer, `runtime.review_cmd` as the agent canopy ships for reviews, reads and writes nothing: its result
is the review, kept on the run's row and shown with the epic, never posted.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator

from canopy.core import contract, epic_reviews, epics, hostgit, review_result, run_result
from canopy.core.contract import bounded
from canopy.infra import procs

if TYPE_CHECKING:
    from canopy.core import records
    from canopy.core.context import Context
    from canopy.infra import logs

#: The epic's approved plan, copied into the reviewer's desk as the operator approved it.
PLAN_COPY: Final = epics.EPIC_COPY
#: How long fetching one commit may take before the review goes on without it.
FETCH_TIMEOUT_SECONDS: Final = 120

#: How the reviewer reports, bounded as a PR's review is.
MAX_SUMMARY: Final = review_result.MAX_SUMMARY
MAX_FINDINGS: Final = review_result.MAX_FINDINGS


class Finding(BaseModel):
    """One defect at the seams the reviewer verified against the code, as its `result` call reports it."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    severity: Literal["blocking", "major", "minor"] = Field(description="How much it matters.")
    title: StrictStr = Field(
        description=f"The defect, in one line of at most {review_result.MAX_TITLE} characters.",
    )
    location: StrictStr = Field(default="", description="Where it is, as `<repository>/<path>:<line>`.")
    detail: StrictStr = Field(
        default="",
        description="What is wrong and why, which members it spans, and the smallest change that corrects it, in at "
        f"most {review_result.MAX_DETAIL:,} characters.",
    )


class Report(BaseModel):
    """What an epic's close-out reviewer reports with its `result` call (DESIGN §43): the whole review."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    status: Literal["done", "failed"] = Field(
        description="`done` when you read the work through; `failed` when you could not, with why in `summary`.",
    )
    verdict: Literal["clean", "findings"] | None = Field(
        default=None,
        description="With `done`: `findings` exactly when `findings` is not empty, else `clean`.",
    )
    summary: StrictStr = Field(
        default="",
        description="The review for the operator, in a paragraph, line breaks sparingly: whether the work together "
        f"meets the plan, and where its risk is. At most {MAX_SUMMARY:,} characters.",
    )
    findings: list[Finding] = Field(
        default_factory=list,
        description=f"Each defect you verified against the code, the most severe first: at most {MAX_FINDINGS}.",
    )


#: What an epic's close-out reviewer reports.
CONTRACT: Final = run_result.Contract(
    "epic_review",
    f"Report your close-out review of the epic: it is the whole review, kept in canopy. {run_result.REPORTING}",
    Report,
)


class ReviewFinding(BaseModel):
    """One finding as the journal keeps it: untrusted, so bounded."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    severity: Literal["blocking", "major", "minor"]
    title: Annotated[StrictStr, contract.one_line, bounded(review_result.MAX_TITLE)]
    location: Annotated[StrictStr, contract.one_line, bounded(review_result.MAX_LOCATION)] = ""
    detail: Annotated[StrictStr, bounded(review_result.MAX_DETAIL)] = ""


class EpicReviewResult(BaseModel):
    """An epic's close-out review as the journal keeps it (DESIGN §43): `done` read through, `failed` could not."""

    model_config = ConfigDict(extra="ignore", frozen=True, defer_build=True)

    status: Literal["done", "failed"]
    verdict: Literal["clean", "findings"] | None = None
    summary: Annotated[StrictStr, bounded(MAX_SUMMARY)] = ""
    findings: Annotated[list[ReviewFinding], Field(max_length=MAX_FINDINGS)] = []

    @model_validator(mode="after")
    def _verdict_matches(self) -> Self:
        if self.status == "done" and self.verdict is None:
            raise ValueError("a done review has a verdict")
        if self.verdict is not None and (self.verdict == "findings") != bool(self.findings):
            raise ValueError("verdict is findings exactly when findings is not empty")
        return self


def stored(result_json: object) -> EpicReviewResult | None:
    """Read a close-out review's result the journal stored, or None if there is none or it does not validate.

    Returns:
        The validated result, or None.
    """
    return contract.stored(EpicReviewResult, result_json)


def parse(reported: str) -> EpicReviewResult | None:
    """Parse the result a reviewer reported (DESIGN §13), as a close-out review's. None if it is missing or invalid.

    Returns:
        The validated result, or None.
    """
    return contract.last_line(EpicReviewResult, reported)


def fetch(
    ctx: Context,
    epic_id: int,
    trees: Mapping[str, Path],
    log: logs.TickAdapter,
    fields: Mapping[str, object],
) -> None:
    """Fetch each member's merged PR's merge base and head into its repository's checkout, where origin has them.

    Best effort: a PR's branch is often gone once it merged, and its work is on the base all the same, which the
    prompt says. A PR of a repository the run holds no slot of is left alone.
    """
    for pr in epic_reviews.merged_prs(ctx.conn, epic_id).prs:
        tree = trees.get(pr.repo)
        if tree is None:
            continue
        for sha in (pr.merge_base_sha, pr.head_sha):
            if sha:
                _fetch(ctx, tree, sha, log, fields)


def prs_note(prs: Sequence[records.UnitChange]) -> str:
    """Return the prompt's list of the members' merged PRs, one line each, with the commits its diff runs between.

    Returns:
        The lines, in member order.
    """
    lines: list[str] = []
    for pr in prs:
        line = f"- {pr.ticket_key} in `{pr.repo}`: {pr.pr_url}, merged into `{pr.base_ref or 'its base'}`"
        if pr.merge_base_sha and pr.head_sha:
            line += f"; its diff is `{pr.merge_base_sha}`..`{pr.head_sha}`"
        lines.append(line)
    return "\n".join(lines)


def _fetch(ctx: Context, tree: Path, sha: str, log: logs.TickAdapter, fields: Mapping[str, object]) -> bool:
    """Fetch `sha` from origin into the checkout at `tree`, unless it is there already.

    Returns:
        Whether the checkout holds it now.
    """
    for args in (("cat-file", "-e", f"{sha}^{{commit}}"), ("fetch", "--quiet", "origin", sha)):
        try:
            done = ctx.runner.run(hostgit.argv(*args), cwd=tree, env=hostgit.ENV, timeout=FETCH_TIMEOUT_SECONDS)
        except procs.ProcError as e:
            log.warning("close-out review could not fetch a commit", extra={**fields, "sha": sha, "error": str(e)})
            return False
        if done.ok:
            return True
    log.warning("close-out review could not fetch a commit", extra={**fields, "sha": sha})
    return False
