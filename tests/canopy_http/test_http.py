"""canopy's HTTP client for the programs it ships, against a local server that answers as each test scripts it."""

import contextlib
import json
import os
import re
import ssl
import threading
from collections.abc import Generator, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar, Final, override
from unittest import mock

import canopy_http
import httpx2
import pytest
from canopy_http import (
    Client,
    FailedError,
    NotSentError,
    RateLimitedError,
    RefusedError,
    Retry,
    TimedOutError,
    UntrustedError,
)

#: Set when a `slow` answer may be given: the server holds it until the test that asked for one is done with it.
RELEASED = threading.Event()
#: No pause between tries, so a test that sends again takes no time over it.
QUICK: Final = Retry(pauses=(0.0, 0.0))


@dataclass
class Answer:
    """What the server does with one request: answer `status`, or `cut` its reply off, `drop` it, or answer `slow`.

    A `slow` answer waits until `RELEASED` is set, which `serving` does as it ends.
    """

    status: int = 200
    body: bytes = b'{"ok": true}'
    headers: dict[str, str] = field(default_factory=dict)
    how: str = "answer"


class _Server(BaseHTTPRequestHandler):
    #: The answers to give, in turn; the last is given to every request after it.
    script: ClassVar[list[Answer]] = []
    #: Each request heard: its method, path, and headers.
    heard: ClassVar[list[tuple[str, str, dict[str, str]]]] = []

    def do_GET(self) -> None:
        self._answer()

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self._answer()

    def _answer(self) -> None:
        _Server.heard.append((self.command, self.path, dict(self.headers)))
        answer = _Server.script.pop(0) if len(_Server.script) > 1 else _Server.script[0]
        if answer.how == "drop":
            self.close_connection = True
            return
        if answer.how == "slow":
            RELEASED.wait()
        self.send_response(answer.status)
        for name, value in answer.headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(answer.body)))
        self.end_headers()
        if answer.how == "cut":
            self.wfile.write(answer.body[: len(answer.body) // 2])
            self.close_connection = True
            return
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            # A client that gave up on a slow answer has closed its end.
            self.wfile.write(answer.body)

    @override
    def log_message(self, format: str, *args: Any) -> None:
        del format, args


@contextlib.contextmanager
def serving(*script: Answer) -> Generator[str]:
    """Serve `script` on a local port until the block ends. Yields its origin."""
    _Server.script = list(script)
    _Server.heard = []
    RELEASED.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Server)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        RELEASED.set()
        server.shutdown()
        server.server_close()
        thread.join()


def tries() -> int:
    return len(_Server.heard)


def test_a_reply_is_read_whole_and_the_headers_go_with_the_request() -> None:
    with serving(Answer(body=b'{"n": 1}')) as origin:
        got = Client(origin, name="Svc", headers={"Authorization": "bearer t"}).json("POST", "/api", body={"q": 1})
    assert got == {"n": 1}
    method, path, headers = _Server.heard[0]
    assert (method, path, headers["Authorization"], headers["Content-Type"]) == (
        "POST",
        "/api",
        "bearer t",
        "application/json",
    )


def test_a_url_at_another_origin_is_refused_before_anything_is_sent() -> None:
    with serving(Answer()) as origin:
        client = Client(origin, name="Svc", headers={"Authorization": "bearer t"})
        with pytest.raises(ValueError, match="is not at"):
            client.send("GET", "https://elsewhere.example/steal")
    assert tries() == 0


def test_a_redirect_is_refused_and_the_credentials_do_not_follow_it() -> None:
    elsewhere = Answer(status=302, headers={"Location": "http://127.0.0.1:1/x"})
    with serving(elsewhere) as origin, pytest.raises(RefusedError, match="HTTP 302") as refused:
        Client(origin, name="Svc", headers={"Authorization": "bearer t"}).send("GET", "/", again=True)
    assert refused.value.certain
    assert tries() == 1


@pytest.mark.parametrize(
    ("how", "message"),
    [("cut", "without sending complete message body"), ("drop", "Server disconnected")],
)
def test_a_read_whose_connection_breaks_is_sent_again(how: str, message: str) -> None:
    with serving(Answer(how=how), Answer()) as origin:
        assert Client(origin, name="Svc", retry=QUICK).json("GET", "/", again=True) == {"ok": True}
    assert tries() == 2
    with serving(Answer(how=how)) as origin, pytest.raises(FailedError, match=message) as failed:
        Client(origin, name="Svc", retry=QUICK).json("GET", "/", again=True)
    assert not failed.value.certain
    assert tries() == 3


@pytest.mark.parametrize("answer", [Answer(how="cut"), Answer(how="drop"), Answer(status=502, body=b"bad gateway")])
def test_a_write_that_may_have_been_carried_out_is_sent_once(answer: Answer) -> None:
    with serving(answer) as origin, pytest.raises(FailedError) as failed:
        Client(origin, name="Svc", retry=QUICK).send("POST", "/", body={"text": "hi"})
    assert not failed.value.certain
    assert tries() == 1


def test_a_server_error_is_quoted_and_an_error_page_named() -> None:
    with (
        serving(Answer(status=503, body=b"down for a bit")) as origin,
        pytest.raises(FailedError, match="HTTP 503: down"),
    ):
        Client(origin, name="Svc", retry=QUICK).send("GET", "/", again=True)
    assert tries() == 3
    page = Answer(status=502, body=b"<html>unicorn</html>", headers={"Content-Type": "text/html"})
    with serving(page) as origin, pytest.raises(FailedError, match=r"HTTP 502: Svc's error page$"):
        Client(origin, name="Svc", retry=QUICK).send("GET", "/", again=True)


def test_a_reply_that_is_not_json_is_a_failed_try() -> None:
    page = Answer(body=b"<html>oops</html>", headers={"Content-Type": "text/html"})
    with serving(page, Answer()) as origin:
        assert Client(origin, name="Svc", retry=QUICK).json("GET", "/", again=True) == {"ok": True}
    with serving(page) as origin, pytest.raises(FailedError, match="Svc's reply is not JSON: Svc's error page"):
        Client(origin, name="Svc", retry=QUICK).json("GET", "/")
    assert tries() == 1


def test_a_success_its_caller_reads_as_a_failure_is_a_failed_try() -> None:
    failure = Answer(body=b'{"errors": ["down"]}')

    def failed(parsed: object) -> str | None:
        return "it failed" if isinstance(parsed, dict) and "errors" in parsed else None

    with serving(failure, Answer()) as origin:
        assert Client(origin, name="Svc", retry=QUICK).json("POST", "/", again=True, failed=failed) == {"ok": True}
    with serving(failure) as origin, pytest.raises(FailedError, match=r"^it failed$") as given_up:
        Client(origin, name="Svc", retry=QUICK).json("POST", "/", again=True, failed=failed)
    assert not given_up.value.certain
    assert (given_up.value.tries, tries()) == (3, 3)
    with serving(failure) as origin, pytest.raises(FailedError) as once:
        Client(origin, name="Svc", retry=QUICK).json("POST", "/", failed=failed)
    assert (once.value.tries, tries()) == (1, 1)


def test_a_request_that_never_left_is_sent_again_even_a_write() -> None:
    with serving(Answer()) as origin:
        pass
    with (
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
        pytest.raises(NotSentError, match=f"cannot reach {origin}") as failed,
    ):
        Client(origin, name="Svc", retry=Retry(jitter=0.0)).send("POST", "/", body={"text": "hi"})
    assert failed.value.certain
    assert [c.args for c in slept.call_args_list] == [(1.0,), (3.0,)]


@pytest.mark.parametrize(("drawn", "pauses"), [("low", [0.5, 1.5]), ("high", [1.5, 4.5])])
def test_each_pause_is_moved_at_random_by_up_to_its_jitter(drawn: str, pauses: Iterable[float]) -> None:
    """A pause of 1 second is one of 0.5 to 1.5 by default, so programs that failed together spread their tries."""

    def draw(low: float, high: float) -> float:
        return low if drawn == "low" else high

    with serving(Answer()) as origin:
        pass
    with (
        mock.patch.object(canopy_http.random, "uniform", autospec=True, side_effect=draw) as uniform,
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
        pytest.raises(NotSentError),
    ):
        Client(origin, name="Svc").send("GET", "/")
    assert [c.args for c in uniform.call_args_list] == [(0.5, 1.5), (0.5, 1.5)]
    assert [c.args for c in slept.call_args_list] == [(p,) for p in pauses]


def test_a_pause_moved_at_random_never_cuts_short_the_wait_a_rate_limit_asks_for() -> None:
    def lowest(low: float, high: float) -> float:
        del high
        return low

    with (
        serving(Answer(status=429, headers={"Retry-After": "2"}), Answer()) as origin,
        mock.patch.object(canopy_http.random, "uniform", autospec=True, side_effect=lowest),
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
    ):
        Client(origin, name="Svc", retry=Retry(pauses=(3.0,))).send("GET", "/")
    assert [c.args for c in slept.call_args_list] == [(2.0,)]


def test_the_wait_a_rate_limit_asks_for_is_moved_later_at_random() -> None:
    """Clients a rate limit refused together do not all try again the moment it lifts."""

    def highest(low: float, high: float) -> float:
        del low
        return high

    with (
        serving(Answer(status=429, headers={"Retry-After": "2"}), Answer()) as origin,
        mock.patch.object(canopy_http.random, "uniform", autospec=True, side_effect=highest),
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
    ):
        Client(origin, name="Svc", retry=Retry(pauses=(0.0,))).send("GET", "/")
    assert [c.args for c in slept.call_args_list] == [(3.0,)]


@pytest.mark.parametrize("jitter", [-0.1, 1.5])
def test_a_jitter_outside_0_to_1_is_refused(jitter: float) -> None:
    with pytest.raises(ValueError, match="jitter must be from 0 to 1"):
        Retry(jitter=jitter)


@pytest.mark.parametrize(
    "limit",
    [Answer(status=429, headers={"Retry-After": "2"}), Answer(status=403, headers={"Retry-After": "2"})],
)
def test_a_rate_limit_is_waited_out_even_for_a_write(limit: Answer) -> None:
    with (
        serving(limit, Answer()) as origin,
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
    ):
        Client(origin, name="Svc", retry=Retry(jitter=0.0)).send("POST", "/", body={"text": "hi"})
    assert [c.args for c in slept.call_args_list] == [(2.0,)]
    assert tries() == 2


def test_a_rate_limit_that_names_a_date_waits_until_it() -> None:
    when = format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    with (
        serving(Answer(status=429, headers={"Retry-After": when}), Answer()) as origin,
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
    ):
        Client(origin, name="Svc", retry=Retry(longest_wait=60.0, jitter=0.0)).send("GET", "/")
    assert 25.0 < slept.call_args.args[0] <= 30.0


def test_a_rate_limit_that_asks_too_long_a_wait_is_the_refusal_it_is() -> None:
    with (
        serving(Answer(status=429, headers={"Retry-After": "3600"})) as origin,
        pytest.raises(RateLimitedError, match="HTTP 429") as limited,
    ):
        Client(origin, name="Svc", retry=QUICK).send("GET", "/", again=True)
    assert limited.value.certain
    assert limited.value.wait == 3600.0
    assert tries() == 1


def spent(seconds: float, status: int = 403) -> Answer:
    """A reply saying the quota is spent until `seconds` from now, as GitHub's are: a refusal, or a success."""
    reset = str(int(datetime.now(UTC).timestamp() + seconds))
    return Answer(status=status, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": reset})


def test_a_refusal_saying_the_quota_is_spent_for_a_moment_is_waited_out() -> None:
    with (
        serving(spent(5), Answer()) as origin,
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
    ):
        Client(origin, name="Svc", retry=Retry(jitter=0.0)).send("POST", "/", body={"text": "hi"})
    assert 3.0 < slept.call_args.args[0] <= 5.0
    assert tries() == 2


def test_a_quota_spent_for_long_is_kept_to_and_nothing_more_is_sent_until_it_lifts() -> None:
    with serving(spent(3600), Answer()) as origin:
        client = Client(origin, name="Svc", retry=QUICK)
        with pytest.raises(RateLimitedError, match="HTTP 403") as limited:
            client.send("GET", "/", again=True)
        with pytest.raises(RateLimitedError, match=r"Svc.s rate limit holds until .* UTC, so it was not sent") as held:
            client.send("GET", "/", again=True)
    assert limited.value.wait is not None
    assert 3590.0 < limited.value.wait <= 3600.0
    assert (held.value.certain, held.value.status) == (True, None)
    assert client.limited_until is not None
    assert tries() == 1


def test_a_success_with_the_last_of_the_quota_holds_the_next_request() -> None:
    with serving(spent(3600, status=200), Answer()) as origin:
        client = Client(origin, name="Svc", retry=QUICK)
        assert client.send("GET", "/").status == 200
        with pytest.raises(RateLimitedError, match="so it was not sent"):
            client.send("GET", "/")
    assert tries() == 1


def test_a_quota_whose_reset_has_passed_holds_nothing() -> None:
    with serving(spent(-10, status=200), Answer()) as origin:
        client = Client(origin, name="Svc", retry=QUICK)
        client.send("GET", "/")
        client.send("GET", "/")
    assert client.limited_until is None
    assert tries() == 2


def test_a_rate_limit_naming_no_wait_is_taken_to_ask_for_the_least_wait_and_kept() -> None:
    with serving(Answer(status=429)) as origin:
        client = Client(origin, name="Svc", retry=Retry(pauses=(0.0, 0.0), least_wait=60.0))
        with pytest.raises(RateLimitedError, match="HTTP 429"):
            client.send("GET", "/", again=True)
    assert tries() == 1
    assert client.limited_until is not None
    assert timedelta(seconds=55) < client.limited_until - datetime.now(UTC) <= timedelta(seconds=60)


def test_a_403_with_quota_left_is_the_refusal_it_is() -> None:
    reset = str(int(datetime.now(UTC).timestamp() + 60))
    answer = Answer(status=403, body=b"no", headers={"X-RateLimit-Remaining": "4", "X-RateLimit-Reset": reset})
    with serving(answer) as origin, pytest.raises(RefusedError) as refused:
        Client(origin, name="Svc", retry=QUICK).send("GET", "/", again=True)
    assert not isinstance(refused.value, RateLimitedError)


def test_a_refusal_is_not_sent_again() -> None:
    with (
        serving(Answer(status=403, body=b"no")) as origin,
        pytest.raises(RefusedError, match="HTTP 403: no") as refused,
    ):
        Client(origin, name="Svc", retry=QUICK).send("GET", "/", again=True)
    assert not isinstance(refused.value, RateLimitedError)
    assert refused.value.status == 403
    assert tries() == 1


def test_a_request_that_times_out_is_not_sent_again() -> None:
    with (
        mock.patch.object(canopy_http, "TIMEOUT_SECONDS", 0.1),
        serving(Answer(how="slow")) as origin,
        pytest.raises(TimedOutError, match="Svc did not answer in time") as failed,
    ):
        Client(origin, name="Svc", retry=QUICK).send("GET", "/", again=True)
    assert not failed.value.certain
    assert tries() == 1


def test_an_origin_must_be_an_http_url() -> None:
    with pytest.raises(ValueError, match="is not an http or https URL"):
        Client("ftp://example.com", name="Svc")
    assert json.dumps(Client("https://example.com/api/graphql", name="Svc").origin) == '"https://example.com"'


def test_a_certificate_that_is_not_trusted_is_not_sent_again() -> None:
    def untrusted(*args: object, **kwargs: object) -> httpx2.Response:
        del args, kwargs
        try:
            raise ssl.SSLCertVerificationError(1, "certificate verify failed: self-signed certificate")
        except ssl.SSLError as e:
            raise httpx2.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]") from e

    with (
        mock.patch.object(httpx2.Client, "send", autospec=True, side_effect=untrusted) as sent,
        mock.patch.object(canopy_http.time, "sleep", autospec=True) as slept,
        pytest.raises(
            UntrustedError,
            match=re.escape("https://ghe.example.com's certificate is not trusted"),
        ) as failed,
    ):
        Client("https://ghe.example.com", name="Svc").send("GET", "/", again=True)
    assert failed.value.certain
    assert sent.call_count == 1
    assert not slept.called


def spans_in(path: Path) -> list[dict[str, Any]]:
    """The tries recorded in `path`, one per line."""
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_each_try_is_recorded_in_the_file_canopy_names_with_its_host_and_never_its_path(tmp_path: Path) -> None:
    spans = tmp_path / "spans"
    spans.touch(mode=0o600)
    with (
        mock.patch.dict(os.environ, {canopy_http.SPANS_ENV: str(spans)}),
        serving(Answer(status=503), Answer(body=b'{"n": 1}')) as origin,
    ):
        assert Client(origin, name="Svc", retry=QUICK).json("GET", "/secret/path?q=key", again=True) == {"n": 1}
    first, second = spans_in(spans)
    assert {k: first[k] for k in ("method", "host", "status", "error", "resend")} == {
        "method": "GET",
        "host": "127.0.0.1",
        "status": 503,
        "error": "FailedError",
        "resend": 0,
    }
    assert {k: second[k] for k in ("status", "error", "resend")} == {"status": 200, "error": None, "resend": 1}
    assert first["start_ns"] <= first["end_ns"] <= second["start_ns"] <= second["end_ns"]
    assert "secret" not in spans.read_text()


def test_a_try_that_never_left_is_recorded_without_a_status(tmp_path: Path) -> None:
    spans = tmp_path / "spans"
    spans.touch(mode=0o600)
    with serving(Answer()) as origin:
        pass
    with mock.patch.dict(os.environ, {canopy_http.SPANS_ENV: str(spans)}), pytest.raises(NotSentError):
        Client(origin, name="Svc", retry=Retry(pauses=())).send("GET", "/")
    [span] = spans_in(spans)
    assert (span["status"], span["error"]) == (None, "NotSentError")


def test_nothing_is_recorded_without_the_variable_nor_a_file_made_where_it_names_none(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with serving(Answer()) as origin:
        with mock.patch.dict(os.environ, {canopy_http.SPANS_ENV: str(missing)}):
            Client(origin, name="Svc").send("GET", "/")
        with mock.patch.dict(os.environ):
            os.environ.pop(canopy_http.SPANS_ENV, None)
            Client(origin, name="Svc").send("GET", "/")
    # The request went through; the file it named was never canopy's to make.
    assert tries() == 2
    assert not missing.exists()
