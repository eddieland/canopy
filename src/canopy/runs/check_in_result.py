"""A task's optional result fields for one timed return (DESIGN §50). The tool writes nothing."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator

from canopy.core import db, run_result
from canopy.infra import procs
from canopy.runs import checkpoint

if TYPE_CHECKING:
    from collections.abc import Mapping

GROUP: Final = "check_in"
SLOT: Final = "CANOPY_CHECK_IN_SLOT"
WARNING: Final = "CANOPY_CHECK_IN_WARNING"
MINIMUM: Final = timedelta(minutes=3)
MAXIMUM: Final = timedelta(days=1)
_LIMIT: Final = 240
_INSTANT: Final = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?"
    r"(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
)


class Request(BaseModel):
    """The time and intent of the return. Only the harness chooses what runs."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)
    by: StrictStr = Field(
        max_length=64,
        description="RFC 3339 time with offset, 3 minutes to 24 hours from close. Leave time for cleanup.",
    )
    next: StrictStr = Field(
        max_length=_LIMIT,
        description="What to check then, one printable line up to 240 characters.",
    )


class Group(BaseModel):
    """Only the first run of a task with permission may report waiting."""

    model_config = ConfigDict(frozen=True, defer_build=True)
    status: Literal["done", "blocked", "failed", "waiting"] = Field(
        description=f"Use `done` when finished. {run_result.ENDED} Use `waiting` only for an outside result that can "
        "arrive without you. Name it in summary (one printable line up to 240 characters).",
    )
    check_in: Request | None = Field(
        default=None,
        description="Required only with waiting. One return within this run's remaining time. Save a report, commit "
        "and push changes, leave a clean slot and ask before the clock warns. No question or tickets.",
    )

    @model_validator(mode="after")
    def validate_wait(self) -> Self:
        """Refuse partial requests and anything that could ask for more than a return.

        Returns:
            This result, unchanged.

        Raises:
            ValueError: the request or its summary is invalid.
        """
        if self.status != "waiting":
            if GROUP in self.model_fields_set:
                raise ValueError("only waiting takes check_in")
            return self
        if self.check_in is None or self.model_fields_set - {"status", "summary", GROUP, "checklist"}:
            raise ValueError("waiting requires summary and check_in alone, with checklist answers if asked")
        for line in (self.model_dump().get("summary", ""), self.check_in.next):
            if not line.strip() or not line.isprintable() or len(line) > _LIMIT:
                raise ValueError("summary and next must each be one nonempty printable line of at most 240 characters")
        instant(self.check_in.by)
        return self


def instant(value: str) -> datetime:
    """Parse an unambiguous RFC 3339 time with an explicit offset.

    Returns:
        The UTC instant.

    Raises:
        ValueError: no such time, or an absent or unknown offset.
    """
    if not _INSTANT.fullmatch(value) or value.endswith("-00:00"):
        raise ValueError("use an RFC 3339 time with a known offset")
    try:
        return datetime.fromisoformat(value.upper()).astimezone(UTC)
    except OverflowError as e:
        raise ValueError("time outside UTC range") from e


def bounded(by: datetime, now: datetime) -> bool:
    """Return whether the deadline is within the allowed window, inclusive."""
    return MINIMUM <= by - now <= MAXIMUM


def clean(git: checkpoint.Git) -> bool:
    """Return whether the index, tracked files and nonignored untracked files are clean, including submodules."""
    status = git.result("status", "--porcelain", "-uall", "--ignore-submodules=none", max_stdout=1)
    return status.ok and not status.stdout


def check(result: BaseModel, environ: Mapping[str, str]) -> str | None:
    """Give the worker a chance to correct its result before it exits. Close checks independently.

    Returns:
        A refusal or None when the result can stand.
    """
    if not isinstance(result, Group) or result.check_in is None:
        return None
    now = db.parse_time(db.now())
    if not bounded(instant(result.check_in.by), now):
        return "check_in.by must be 3 minutes to 24 hours from close"
    try:
        if now.timestamp() >= int(environ[WARNING]):
            return "too late to request a check-in, the clock is winding down"
        if clean(checkpoint.Git(procs.SubprocessRunner(), Path(environ[SLOT]))):
            return None
    except (KeyError, ValueError, OSError, checkpoint.SetupError):
        return "could not verify the clock or checkout"
    return "commit and push your changes before requesting a check-in"
