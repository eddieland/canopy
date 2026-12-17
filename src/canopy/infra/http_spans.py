"""The HTTP requests of the programs canopy ships, read back as client spans under the command that made them (D132).

While tracing is on, `procs` makes a file of the operator's alone for each command it runs and waits for, and names it
to the command in `SPANS_ENV`. `canopy-http`, which every request of canopy's GitHub, Jira, and Slack programs goes
through (D130), appends a line of JSON to it for each try: its method, host, status or error's kind, try number, and
times. When the command exits, each line becomes a client span under the command's own, under OpenTelemetry's HTTP
conventions, so a tick's trace shows each request, its rate limits, retries, and timeouts.

The file passes to whatever the command starts, so a line is read as any other program's output is: each field checked
against a closed set or a shape that holds no text (TRUST_MODEL T2), a line that fails dropped, and only so many read.
No OpenTelemetry in the programs: they write facts, and canopy alone makes spans of them.
"""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, StringConstraints, ValidationError

from canopy.infra import tracing

#: The variable naming the file to a command: `canopy_http.SPANS_ENV`, spelled here as the harness imports no member.
SPANS_ENV: Final = "CANOPY_HTTP_SPANS"
#: The most tries one command's file is read for, and the most bytes: the rest are not recorded.
MAX_SPANS: Final = 500
MAX_BYTES: Final = 256 * 1024
#: The methods a span may name; any other drops its line.
type Method = Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
#: The kinds of `canopy_http.HttpError` a failed try may name, as `error.type`.
type ErrorKind = Literal[
    "HttpError",
    "RefusedError",
    "RateLimitedError",
    "NotSentError",
    "UntrustedError",
    "FailedError",
    "TimedOutError",
]
#: A host name or an IPv4 address, of up to `MAX_HOST` characters: labels of letters, digits, and `-`, joined by `.`.
#: An IPv6 address is dropped.
HOST_PATTERN: Final = (
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$"
)
MAX_HOST: Final = 253
#: The most times one request may say it was sent again: more is no `canopy_http.Retry` canopy makes.
MAX_RESEND: Final = 100
#: How far outside the command's own run a try's times may fall, for clocks read a moment apart.
SLACK_NS: Final = 1_000_000_000


@contextlib.contextmanager
def recorded() -> Iterator[dict[str, str]]:
    """While tracing is on, a file for a command's requests, as the variables to start it with; then their spans.

    Yields:
        `SPANS_ENV` naming the file, to merge into the command's environment; none while tracing is off.
    """
    if not tracing.enabled():
        yield {}
        return
    under = tracing.here()
    started = time.time_ns()
    with tempfile.TemporaryDirectory(prefix="canopy-http-") as directory:
        path = Path(directory) / "spans.jsonl"
        # Made here, readable by the operator alone, so a program only ever appends to a file canopy made.
        path.touch(mode=0o600)
        yield {SPANS_ENV: str(path)}
        ended = time.time_ns()
        for span in read(path, started_ns=started - SLACK_NS, ended_ns=ended + SLACK_NS):
            span.record(under)


class Try(BaseModel):
    """One try of an HTTP request, as a command recorded it, every field checked: a line with any other is dropped."""

    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)

    method: Method
    host: Annotated[StrictStr, StringConstraints(pattern=HOST_PATTERN, max_length=MAX_HOST, to_lower=True)]
    #: The status the service answered, or None when the try never had one.
    status: Annotated[StrictInt, Field(ge=100, le=599)] | None
    #: The kind of error the try failed with, or None for a success.
    error: ErrorKind | None
    #: How many times the request had been sent before this try.
    resend: Annotated[StrictInt, Field(ge=0, le=MAX_RESEND)]
    start_ns: StrictInt
    end_ns: StrictInt

    def record(self, under: tracing.Here | None) -> None:
        """Record this try as a client span under `under`, named for its method, as HTTP's conventions name one."""
        tracing.interval(
            self.method,
            under,
            start_ns=self.start_ns,
            end_ns=self.end_ns,
            failed=self.error is not None,
            client=True,
            standard={
                "http.request.method": self.method,
                "server.address": self.host,
                "http.response.status_code": self.status,
                "http.request.resend_count": self.resend or None,
                "error.type": self.error,
            },
        )


def read(path: Path, *, started_ns: int, ended_ns: int) -> list[Try]:
    """The tries in `path` that pass every check, timed between `started_ns` and `ended_ns`.

    Returns:
        Up to `MAX_SPANS` tries, in the order they were written; none when the file cannot be read as canopy made it.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return []
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            return []
        raw = f.read(MAX_BYTES)
    found: list[Try] = []
    for line in raw.decode("utf-8", errors="replace").splitlines()[:MAX_SPANS]:
        checked = _checked(line, started_ns, ended_ns)
        if checked is not None:
            found.append(checked)
    return found


def _checked(line: str, started_ns: int, ended_ns: int) -> Try | None:
    """`line` as a try, if every field is one canopy records and it ran while the command did.

    Returns:
        The try, or None for a line that is not one.
    """
    try:
        found = Try.model_validate_json(line)
    except ValidationError:
        return None
    return found if started_ns <= found.start_ns <= found.end_ns <= ended_ns else None
