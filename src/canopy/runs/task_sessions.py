"""Continuity for timed task returns (DESIGN §50). Checkout authority is checked before coming here.

Only an isolated launch with an exact, priced reply boundary can be continued. Everything else gets
the same guarded handoff in a fresh session. No session id from a result, no retry in another conversation.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from canopy.core import agent_models, db, records, run_models
from canopy.core.vocab import CheckInStatus, ModelsRead
from canopy.infra import distribution
from canopy.runs import attachments, checkpoint
from canopy.runtime import invocation, release, session_models
from canopy.runtime.implementation import Version
from canopy.runtime.session_models import private

if TYPE_CHECKING:
    import sqlite3

    from canopy.core.context import Context
    from canopy.runtime.report import AgentOutput, SessionModels


class Evidence(BaseModel):
    """A closed database bound to verified launches in the same home, directory and project."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, defer_build=True)
    session: str = Field(pattern="^ses_[A-Za-z0-9_-]{1,96}$")
    name: str = Field(pattern="^[a-f0-9]{32}$")
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    identity: str = Field(pattern="^[a-f0-9]{64}$")
    replies: tuple[str, ...] = Field(min_length=1)
    #: When the middle launch continued, retain the first boundary too.
    earlier: tuple[str, ...] = ()


@dataclass
class Launch:
    """Which store to start in and which replies belong to this launch, if known."""

    note: str
    name: str = ""
    identity: str = ""
    project: str = ""
    previous: Evidence | None = None
    evidence: Evidence | None = None
    models: SessionModels | None = None
    message: str = ""

    def options(self, env: dict[str, str]) -> list[str]:
        """Return continuation words only for the old session in the newly claimed private store."""
        if self.name:
            env[private.DATABASE] = str(private.path(self.name))
        return invocation.continuing(self.previous.session, version=Version.TWO) if self.previous else []

    def settle(self, ctx: Context, run: records.TaskRun, output: AgentOutput, stdout: str) -> None:
        """Bind the export to this invocation's complete event stream, before the guarded close."""
        if not self.name or not run.model or not output.session_id or not output.usage or output.errors:
            return
        if self.previous and output.session_id != self.previous.session:
            return
        try:
            self.models = session_models.segment(
                ctx.runner,
                cwd=Path(run.slot_path),
                private={private.DATABASE: str(private.path(self.name))},
                session_id=output.session_id,
                project=self.project,
                stdout=stdout,
                model=run.model,
                prompt=self.message,
                previous=self.previous.replies if self.previous else (),
                earlier=self.previous.earlier if self.previous else (),
            )
            if self.models and (digest := private.seal(self.name)):
                self.evidence = Evidence(
                    session=output.session_id,
                    name=self.name,
                    digest=digest,
                    identity=self.identity,
                    replies=tuple(self.models.replies),
                    earlier=self.previous.replies if self.previous else (),
                )
                if not self.previous:
                    self.note = "verified"
        except (OSError, ValueError):
            self.note = "unverifiable history"

    def record(self, conn: sqlite3.Connection, run_id: int, session_id: str | None) -> None:
        """Freeze the per-launch reply set. No delayed read may replace it with a whole-session total."""
        if self.name and session_id:
            found = self.models
            run_models.record(
                conn,
                run_models.Due("task_runs", run_id, session_id, 0),
                ModelsRead.FOUND if found else ModelsRead.MISSING,
                found.models if found else (),
                replies=found.replies if found else {},
                compactions=0 if found else None,
                runtime_version=private.RELEASE,
                launch=True,
            )


def prepare(
    ctx: Context,
    run: records.TaskRun,
    *,
    prompt: str,
    snapshot: Path,
    env: dict[str, str],
    parent: records.TaskRun | None,
    previous: Evidence | None,
    reason: str | None,
) -> Launch:
    """Choose the one allowed launch. Claim the store before recording the choice, before starting the worker.

    Returns:
        The launch, with a reason if the old session cannot be used.

    Raises:
        checkpoint.SetupError: the claim was revoked.
    """
    try:
        launch = _choose(
            ctx,
            run,
            prompt=prompt,
            snapshot=snapshot,
            env=env,
            parent=parent,
            previous=previous,
            reason=reason,
        )
    except (OSError, ValueError, RuntimeError, checkpoint.SetupError):
        launch = Launch("unverifiable context")
    if parent:
        if not launch.previous:
            launch.note = f"fresh ({launch.note})"
        updated = (
            records.update(records.TaskCheckIn)
            .set(session_note=launch.note, changed_at=db.now())
            .where(
                "child_id = ? AND status = ?",
                run.id,
                CheckInStatus.CLAIMED,
            )
            .run(ctx.conn)
        )
        if updated.rowcount != 1:
            raise checkpoint.SetupError("the check-in was revoked")
    return launch


def _choose(
    ctx: Context,
    run: records.TaskRun,
    *,
    prompt: str,
    snapshot: Path,
    env: dict[str, str],
    parent: records.TaskRun | None,
    previous: Evidence | None,
    reason: str | None,
) -> Launch:
    if parent and (previous is None or parent.slot_path != run.slot_path):
        return Launch((reason or "no verified session") if previous is None else "different slot")
    context = _identity(ctx, run, prompt, snapshot, env)
    if context is None:
        return Launch("no isolated store or fixed model")
    identity, project = context
    if not parent or not previous:
        return Launch("incomplete session evidence", private.allocate(), identity, project)
    if previous.identity != identity or parent.model != run.model or parent.session_id != previous.session:
        return Launch("launch context changed")
    if parent.cost_usd is None or set(run_models.replies_of(ctx.conn, "task_runs", parent.id)) != set(previous.replies):
        return Launch("missing launch charges")
    name = private.take(previous.name, previous.digest)
    return Launch("continued", name, identity, project, previous) if name else Launch("store missing or changed")


def _identity(
    ctx: Context,
    run: records.TaskRun,
    prompt: str,
    snapshot: Path,
    env: dict[str, str],
) -> tuple[str, str] | None:
    runtime = ctx.config.runtime
    slot = Path(run.slot_path)
    if not run.model or agent_models.is_router(run.model, runtime.routers) or runtime.sandbox or runtime.sandbox_repos:
        return None
    if (slot / attachments.RUN_DIR).exists() or release.installed(
        ctx.runner,
        version=runtime.version,
    ).found != private.RELEASE:
        return None
    external = private.identity(slot, run.model, env)
    if not external:
        return None
    git = checkpoint.Git(ctx.runner, slot)
    common = git.run("rev-parse", "--path-format=absolute", "--git-common-dir")
    # In the plain case the runtime identifies a git project by its single root commit. Do not guess
    # which root a mixed history would pick, even if two worktrees share a directory name.
    roots = git.run("rev-list", "--max-parents=0", "--max-count=2", "HEAD").splitlines()
    if len(roots) != 1:
        return None
    values = (distribution.version(), external, common, roots[0], snapshot.name, prompt, ctx.config.model_dump_json())
    return hashlib.sha256("\0".join(values).encode()).hexdigest(), roots[0]
