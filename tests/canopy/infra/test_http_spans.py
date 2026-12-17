"""The HTTP requests of the programs canopy ships: recorded by `canopy-http`, read back as client spans by `procs`."""

import json
import sys
import time
from pathlib import Path
from typing import Any, Final

from canopy.infra import http_spans, procs, tracing
from tests.canopy.helpers import spans
from tests.conftest import executable

#: A try as `canopy-http` writes one, with the times left for each test to fill.
GOOD: Final[dict[str, Any]] = {
    "method": "GET",
    "host": "api.github.com",
    "status": 429,
    "error": "RateLimitedError",
    "resend": 1,
}


def appends(tmp_path: Path, *lines: str) -> list[str]:
    """A command that appends `lines` to the file canopy names it, and prints the variable that names it."""
    script = executable(
        tmp_path / "appends",
        f"""#!{sys.executable}
import os, sys
path = os.environ.get("{http_spans.SPANS_ENV}", "")
print(path)
if path:
    with open(path, "a") as f:
        for line in sys.argv[1:]:
            f.write(line + "\\n")
""",
    )
    return [str(script), *lines]


def a_try(**fields: object) -> str:
    """A try's line, timed now unless `fields` say otherwise."""
    now = time.time_ns()
    return json.dumps({**GOOD, "start_ns": now, "end_ns": now + 1, **fields})


def test_each_try_a_command_records_is_a_client_span_under_the_commands(traced: Path, tmp_path: Path) -> None:
    ran = procs.SubprocessRunner().run(appends(tmp_path, a_try(), a_try(status=200, error=None, resend=0)), timeout=60)
    first, second, command = spans(traced)
    assert command["name"] == "appends"
    assert first["parentSpanId"] == second["parentSpanId"] == command["spanId"]
    assert (first["name"], first["kind"]) == ("GET", 3)
    assert first["attributes"] == {
        "http.request.method": "GET",
        "server.address": "api.github.com",
        "http.response.status_code": "429",
        "http.request.resend_count": "1",
        "error.type": "RateLimitedError",
    }
    assert first["status"] == {"code": 2}
    assert second["attributes"] == {
        "http.request.method": "GET",
        "server.address": "api.github.com",
        "http.response.status_code": "200",
    }
    # The file is gone once its spans are recorded.
    assert not Path(ran.stdout.strip()).exists()


def test_a_line_that_is_not_a_try_canopy_records_is_dropped(traced: Path, tmp_path: Path) -> None:
    long_ago = time.time_ns() - 3_600 * 10**9
    bad = [
        "not json",
        "[1]",
        a_try(method="BREW"),
        a_try(host="https://evil.example/path"),
        a_try(host="a ticket title"),
        a_try(status="200"),
        a_try(status=True),
        a_try(error="the body said: secret"),
        a_try(resend=-1),
        a_try(start_ns=long_ago, end_ns=long_ago + 1),
    ]
    procs.SubprocessRunner().run(appends(tmp_path, *bad, a_try()), timeout=60)
    *requests, command = spans(traced)
    assert [r["attributes"]["server.address"] for r in requests] == ["api.github.com"]
    assert command["name"] == "appends"
    assert "secret" not in traced.read_text()


def test_only_so_many_tries_are_read(traced: Path, tmp_path: Path) -> None:
    procs.SubprocessRunner().run(appends(tmp_path, *[a_try()] * (http_spans.MAX_SPANS + 5)), timeout=60)
    assert len(spans(traced)) == http_spans.MAX_SPANS + 1


def test_while_tracing_is_off_a_command_is_named_no_file(tmp_path: Path) -> None:
    ran = procs.SubprocessRunner().run(appends(tmp_path), timeout=60)
    assert ran.stdout.strip() == ""
    assert not tracing.enabled()


def test_a_request_canopy_http_sends_from_a_command_is_traced_under_it(traced: Path, tmp_path: Path) -> None:
    # The contract between the two: what canopy-http writes, procs reads back. A server that is not there: a try
    # that never left, recorded all the same.
    program = (
        "import canopy_http\n"
        "try:\n"
        "    client = canopy_http.Client('http://127.0.0.1:9', name='Svc', retry=canopy_http.Retry(pauses=()))\n"
        "    client.send('GET', '/x')\n"
        "except canopy_http.NotSentError:\n"
        "    pass\n"
    )
    procs.SubprocessRunner().run([sys.executable, "-c", program], cwd=tmp_path, timeout=60)
    request, command = spans(traced)
    assert request["parentSpanId"] == command["spanId"]
    assert request["attributes"] == {
        "http.request.method": "GET",
        "server.address": "127.0.0.1",
        "error.type": "NotSentError",
    }
