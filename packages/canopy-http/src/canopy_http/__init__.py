"""canopy's HTTP client for the programs it ships: the GitHub programs, the Jira connector, and the Slack sink (D130).

Each holds a credential the harness never does (TRUST_MODEL T2) and talks to one service. This is the one way they
talk to it: a client bound to one origin that follows no redirect, so a credential goes nowhere else; the system's
certificates, so an Enterprise host's own CA works; and one account of what went wrong, which says whether the request
may have been carried out, so a caller knows whether sending it again could do it twice.

A request is sent again, after each of `Retry.pauses`, when that cannot do it twice: when it never left, or when the
service refused it for its rate limit and the wait it asked for is no longer than `Retry.longest_wait`. A rate limit is
a 429, or a 403 naming a wait, as GitHub's are: in `Retry-After`, or by saying the quota is spent until a time
(`X-RateLimit-Remaining: 0`, and the reset in `X-RateLimit-Reset`, in seconds since the epoch). One that names no wait
is taken to ask for `Retry.least_wait`. A request its caller marks `again`, as a read is, is also sent again when it
may have been carried out: a server error, or a reply that broke off or is not JSON when JSON was asked for, or that
reports a failure of the service's own though its status is a success. A request that timed out is never sent again:
it has spent its timeout once already, which a connector's run cannot spend many times over. Each pause is moved at
random by up to `Retry.jitter` of it, so that programs that failed together do not all try again at once.

A client keeps to a rate limit for as long as it holds: once a reply says the quota is spent, or a rate limit refused a
request for longer than was waited out, each later request is refused as rate limited before it is sent, until the
limit lifts. A service that is sent more while it refuses may ban the credential, as GitHub warns it does.

It honors the environment's proxy (`HTTPS_PROXY`) and certificates (`SSL_CERT_FILE`), as urllib did: an operator
behind a proxy reaches the service through it, which sees the request as it would any other of theirs.

Each try is a record of what canopy may trace, while the process that started this one traces: the method, the host,
the status or the error's kind, the try's number, and when it started and ended, appended as a line of JSON to the file
`SPANS_ENV` names, which canopy made and reads back as a client span when this program exits (D132). Never the path,
the query, a header, or the body: a credential, a ticket's key, or what the service said is no fact canopy records.

httpx2 for the transport, and nothing from canopy.
"""

from __future__ import annotations

import contextlib
import email.utils
import json
import os
import random
import ssl
import time
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

import httpx2

#: How long a request waits on its reply, between reads of it.
TIMEOUT_SECONDS: Final = 30.0
#: How long it waits to connect: a host that has not answered by then is not going to.
CONNECT_SECONDS: Final = 10.0
#: How much of a reply an error quotes.
MAX_QUOTE: Final = 500
#: The refusals that ask for a wait, when they name one: a rate limit, and GitHub's rate limits, a 403.
_WAIT_STATUSES: Final = frozenset({403, 429})
_TOO_MANY: Final = 429
#: The headers that say how much of a quota is left, and when it is next whole, in seconds since the epoch.
_REMAINING: Final = "X-RateLimit-Remaining"
_RESET: Final = "X-RateLimit-Reset"
#: How far down the errors one was raised from `_untrusted` looks: httpx2's wraps its transport's, which wraps TLS's.
_MAX_CHAIN: Final = 10
#: The variable naming the file each try is recorded in, set by canopy only while it traces; the file is canopy's to
#: make, so a try is recorded only where it already is.
SPANS_ENV: Final = "CANOPY_HTTP_SPANS"


class HttpError(Exception):
    """A request that failed.

    `certain` is whether it is known not to have been carried out: it never left, or the service refused it. A request
    that broke off, timed out, or got a server error may have been carried out.
    """

    def __init__(
        self,
        message: str,
        *,
        certain: bool,
        status: int | None = None,
        wait: float | None = None,
    ) -> None:
        """Make the error; `certain` as the class says, `status` the HTTP status the service answered, if it did.

        `wait` is how long its reply asked to be left before the next try, from its `Retry-After`, if it named one.
        """
        super().__init__(message)
        self.certain = certain
        self.status = status
        self.wait = wait
        #: How many times the request was tried before it was given up on, a try that never left among them.
        self.tries = 1


class RefusedError(HttpError):
    """The service refused it: a 4xx, or a redirect, which is never followed. It is `certain`."""


class RateLimitedError(RefusedError):
    """The service refused it for now: a 429, or a 403 naming a wait, as GitHub's rate limits are.

    So is a request the client held back unsent, while a rate limit it was told of holds; it has no `status`.
    """


class NotSentError(HttpError):
    """The request never left: no connection could be made to the service. It is `certain`."""


class UntrustedError(HttpError):
    """No connection was made: the service's certificate is not one the system trusts. It is `certain`.

    Sending again would not change that, so it is not sent again.
    """


class FailedError(HttpError):
    """The service may have carried it out: it answered with a server error, or its reply broke off or is not JSON.

    So is a success whose JSON its caller's `failed` reads as a failure of the service's own.
    """


class TimedOutError(HttpError):
    """The service did not answer in time. It may have carried the request out."""


@dataclass(frozen=True)
class Retry:
    """When a request is sent again."""

    #: The pause before each new try: one try, then one more for each pause.
    pauses: Sequence[float] = (1.0, 3.0)
    #: The longest `Retry-After` a refusal may ask for and be waited out; one asking longer is the refusal it is.
    longest_wait: float = 10.0
    #: How far each pause is moved at random, as a share of it either way, from 0 to 1: half by default, so a pause of
    #: 1 second is one of 0.5 to 1.5. Programs that failed together, as at an outage, then do not all try again at once.
    #: A `Retry-After` is only ever moved later, never cut short.
    jitter: float = 0.5
    #: The wait a rate limit is taken to ask for when it names none: GitHub asks for at least a minute.
    least_wait: float = 0.0

    def __post_init__(self) -> None:
        """Refuse a jitter outside 0 to 1, which could draw a pause below none.

        Raises:
            ValueError: `jitter` is below 0 or above 1.
        """
        if not 0.0 <= self.jitter <= 1.0:
            msg = f"jitter must be from 0 to 1, not {self.jitter}"
            raise ValueError(msg)


@dataclass(frozen=True)
class Reply:
    """The service's answer to one request, a 2xx."""

    status: int
    #: The whole reply, decoded, with what is not UTF-8 replaced.
    text: str
    #: Whether it is a web page (HTML), as a service's error pages are: naming one says more than quoting it.
    page: bool


class Client:
    """A service at one origin, with the headers each request carries, its credentials among them.

    A request goes to that origin alone: a URL naming another is refused before it is sent, and a redirect is never
    followed. Each request opens a connection of its own, so one the service closed while idle is never reused.
    """

    def __init__(
        self,
        origin: str,
        *,
        name: str,
        headers: Mapping[str, str] | None = None,
        retry: Retry | None = None,
    ) -> None:
        """Talk to `origin`, a URL whose path is ignored, as `name`, such as `GitHub`, in what errors say.

        Raises:
            ValueError: `origin` is not an http or https URL.
        """
        parts = urllib.parse.urlsplit(origin)
        if parts.scheme not in {"https", "http"} or not parts.netloc:
            raise ValueError(f"{origin!r} is not an http or https URL")
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.name = name
        self._headers = dict(headers or {})
        self._retry = retry or Retry()
        self._ssl: ssl.SSLContext = httpx2.create_ssl_context()
        #: When the rate limit the client was last told of lifts, in seconds since the epoch; 0 for none.
        self._held_until = 0.0
        #: The delay named on the most recent successful HTTP response, if any.
        self.retry_after: float | None = None

    @property
    def limited_until(self) -> datetime | None:
        """When the rate limit the client keeps to lifts, in UTC; None when none holds."""
        if self._held_until <= time.time():
            return None
        return datetime.fromtimestamp(self._held_until, UTC)

    def hold(self, seconds: float) -> None:
        """Send nothing for `seconds` from now, as a rate limit asks: a hold already longer is kept."""
        self._held_until = max(self._held_until, time.time() + seconds)

    def send(
        self,
        method: str,
        url: str,
        *,
        body: object = None,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        again: bool = False,
    ) -> Reply:
        """Send one request to `url`, a path or a URL at the client's origin, with `body` as JSON if it is given.

        `again` is whether it may be sent again though the service may have carried it out, as a read may be.

        Returns:
            The service's 2xx reply.

        Raises:
            ValueError: `url` is at another origin.
            HttpError: The request failed, each time it was sent.
        """
        request = self._request(method, url, body=body, params=params, headers=headers, defaults={})
        return self._retrying(request, again=again, read=lambda reply: reply)

    def json(
        self,
        method: str,
        url: str,
        *,
        body: object = None,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        again: bool = False,
        failed: Callable[[object], str | None] | None = None,
    ) -> object:
        """Send one request as `send` does, whose reply must be JSON: one that is not fails the try, as a page does.

        `failed` reads the parsed reply and names a failure the service reports in a success, as GitHub's GraphQL API
        does for a query it could not run; that try fails as a server error does, so `again` sends it again.

        Returns:
            The reply, parsed.

        Raises:
            ValueError: `url` is at another origin.
            HttpError: The request failed, or its reply was not JSON, each time it was sent.
        """
        request = self._request(
            method,
            url,
            body=body,
            params=params,
            headers=headers,
            defaults={"Accept": "application/json"},
        )
        return self._retrying(request, again=again, read=lambda reply: self._parse(reply, failed))

    def _retrying[T](self, request: httpx2.Request, *, again: bool, read: Callable[[Reply], T]) -> T:
        """Send `request` and `read` its reply, and again after each pause while what went wrong allows it.

        Returns:
            What `read` makes of the service's 2xx reply.

        Raises:
            HttpError: It failed, or `read` raised one, each time it was sent; its `tries` says how many times.
        """
        pauses = list(self._retry.pauses)
        tries = 0
        while True:
            tries += 1
            started = time.time_ns()
            try:
                self._held()
                reply = self._once(request)
                result = read(reply)
            except HttpError as e:
                _record(request, started, tries, e.status, type(e).__name__)
                wait = self._wait(e, pauses, again=again)
                if wait is None:
                    e.tries = tries
                    if isinstance(e, RateLimitedError):
                        self.hold(self._asked(e))
                    raise
                time.sleep(wait)
            else:
                _record(request, started, tries, reply.status, None)
                return result

    def _request(
        self,
        method: str,
        url: str,
        *,
        body: object,
        params: Mapping[str, str] | None,
        headers: Mapping[str, str] | None,
        defaults: Mapping[str, str],
    ) -> httpx2.Request:
        """Build the request, refusing a URL at another origin, so a credential in its headers goes nowhere else.

        Its headers are `defaults`, then the client's, then `headers`, each overriding the one before.

        Returns:
            The request.

        Raises:
            ValueError: `url` is at another origin.
        """
        target = urllib.parse.urljoin(self.origin + "/", url)
        parts = urllib.parse.urlsplit(target)
        if f"{parts.scheme}://{parts.netloc}" != self.origin:
            raise ValueError(f"{url!r} is not at {self.origin}")
        merged = {"User-Agent": "canopy", **defaults, **self._headers, **(headers or {})}
        content = None if body is None else json.dumps(body).encode()
        if content is not None:
            merged.setdefault("Content-Type", "application/json")
        return httpx2.Request(method, target, params=dict(params or {}), headers=merged, content=content)

    def _held(self) -> None:
        """Refuse to send while a rate limit the client was told of holds.

        Raises:
            RateLimitedError: One holds, for as long as its `wait` says.
        """
        until = self.limited_until
        if until is not None:
            message = f"{self.name}'s rate limit holds until {until:%H:%M:%S} UTC, so it was not sent"
            raise RateLimitedError(message, certain=True, wait=(until - datetime.now(UTC)).total_seconds())

    def _once(self, request: httpx2.Request) -> Reply:
        """Send `request` once, on a connection of its own.

        Returns:
            The service's 2xx reply.

        Raises:
            RefusedError: It answered with a refusal or a redirect.
            RateLimitedError: It refused it for now, as a rate limit does.
            NotSentError: No connection could be made.
            UntrustedError: The service's certificate is not trusted.
            FailedError: It answered with a server error, or the connection broke before its reply came whole.
            TimedOutError: It did not answer in time.
        """
        timeout = httpx2.Timeout(TIMEOUT_SECONDS, connect=CONNECT_SECONDS)
        try:
            with httpx2.Client(verify=self._ssl, timeout=timeout, follow_redirects=False) as client:
                response = client.send(request)
        except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.ProxyError) as e:
            if _untrusted(e):
                raise UntrustedError(f"{self.origin}'s certificate is not trusted: {e}", certain=True) from e
            raise NotSentError(f"cannot reach {self.origin}: {e}", certain=True) from e
        except httpx2.TimeoutException as e:
            raise TimedOutError(f"{self.name} did not answer in time: {e!r}", certain=False) from e
        except httpx2.TransportError as e:
            # A reply cut off, a connection reset or closed with no reply, or one that is not HTTP.
            raise FailedError(f"the connection to {self.origin} broke: {e!r}", certain=False) from e
        page = "html" in response.headers.get("Content-Type", "")
        text = response.content.decode(errors="replace")
        spent = _spent_for(response)
        if response.is_success:
            self.retry_after = _retry_after(response)
            if spent is not None:
                # It answered this one with the last of the quota: the next would be refused.
                self.hold(spent)
            return Reply(response.status_code, text, page)
        quote = f"{self.name}'s error page" if page else text[:MAX_QUOTE]
        message = f"HTTP {response.status_code}: {quote}"
        status, wait = response.status_code, _retry_after(response)
        if status >= 500:  # noqa: PLR2004
            # A server error may come after the request was carried out; a refusal comes before.
            raise FailedError(message, certain=False, status=status, wait=wait)
        if status in _WAIT_STATUSES and (status == _TOO_MANY or wait is not None or spent is not None):
            raise RateLimitedError(message, certain=True, status=status, wait=spent if wait is None else wait)
        raise RefusedError(message, certain=True, status=status)

    def _parse(self, reply: Reply, failed: Callable[[object], str | None] | None) -> object:
        """`reply` as JSON, which `failed`, if given, finds no failure in.

        Returns:
            It, parsed.

        Raises:
            FailedError: It is not JSON, as a service's error page answered with a 200 is not, or `failed` named one.
        """
        try:
            parsed: object = json.loads(reply.text)
        except json.JSONDecodeError as e:
            quote = f"{self.name}'s error page" if reply.page else reply.text[:MAX_QUOTE]
            raise FailedError(f"{self.name}'s reply is not JSON: {quote}", certain=False, status=reply.status) from e
        why = None if failed is None else failed(parsed)
        if why is not None:
            raise FailedError(why, certain=False, status=reply.status)
        return parsed

    def _wait(self, error: HttpError, pauses: list[float], *, again: bool) -> float | None:
        """How long to wait before sending again after `error`, taking a pause from `pauses`; None to send no more.

        Returns:
            The seconds to wait, or None.
        """
        asked = self._asked(error)
        if not pauses or asked > self._retry.longest_wait:
            return None
        # Sent again whatever it asks: it cannot have been carried out. A timeout is never sent again.
        harmless = isinstance(error, NotSentError | RateLimitedError)
        if not harmless and not (again and isinstance(error, FailedError)):
            return None
        spread = self._retry.jitter
        # Not a secret: a pause moved at random so that tries spread out.
        drawn = random.uniform(1.0 - spread, 1.0 + spread)  # noqa: S311
        # The wait a refusal asked for is moved too, so clients it refused together do not all try again at once, but
        # only later: never shorter than it asked.
        return max(pauses.pop(0) * drawn, asked * max(drawn, 1.0))

    def _asked(self, error: HttpError) -> float:
        """The wait `error` asked for: the one it named, or `Retry.least_wait` for a rate limit that named none.

        Returns:
            The seconds; 0 for none.
        """
        if error.wait is not None:
            return error.wait
        return self._retry.least_wait if isinstance(error, RateLimitedError) else 0.0


def _record(request: httpx2.Request, started: int, tries: int, status: int | None, error: str | None) -> None:
    """Append one try of `request` to the file `SPANS_ENV` names, if any: never failing the request it records.

    `tries` counts from 1; `error` is the kind of `HttpError` it failed with, None for a success.
    """
    path = os.environ.get(SPANS_ENV)
    if not path:
        return
    line = json.dumps(
        {
            "method": request.method,
            "host": request.url.host,
            "status": status,
            "error": error,
            "resend": tries - 1,
            "start_ns": started,
            "end_ns": time.time_ns(),
        },
        separators=(",", ":"),
    )
    # Appended only to a file canopy made, in one write, so lines from threads or children never interleave; a file
    # that is gone, or anything else, costs a span, never the request.
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        try:
            os.write(fd, (line + "\n").encode())
        finally:
            os.close(fd)


def _untrusted(error: BaseException) -> bool:
    """Whether `error` came of a certificate the system does not trust, as the TLS error it was raised from says.

    Returns:
        Whether it did.
    """
    seen: BaseException | None = error
    for _ in range(_MAX_CHAIN):
        if seen is None:
            return False
        if isinstance(seen, ssl.SSLCertVerificationError):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


def _spent_for(response: httpx2.Response) -> float | None:
    """How long until the quota a reply says is spent is whole again; None when it says none is, or not until when.

    Returns:
        The seconds, never below zero, or None.
    """
    reset = response.headers.get(_RESET, "").strip()
    if response.headers.get(_REMAINING, "").strip() != "0" or not (reset.isascii() and reset.isdigit()):
        return None
    return max(float(reset) - time.time(), 0.0)


def _retry_after(response: httpx2.Response) -> float | None:
    """The wait a reply's `Retry-After` names, in seconds or as a date; None when it names none.

    Returns:
        The seconds, never below zero, or None.
    """
    value = response.headers.get("Retry-After", "").strip()
    if not value:
        return None
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max((when - datetime.now(UTC)).total_seconds(), 0.0)
