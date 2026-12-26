"""canopy's GitHub programs (DESIGN §29): `canopy-connect-github` reads, `canopy-post-github` writes.

canopy runs them as commands, never imports them, so the harness holds no token and opens no connection (TRUST_MODEL
T2, D003). Each reads the token `gh` holds for the host its PR's URL or repository's clone URL names, when it runs,
and talks to that host's GraphQL API, so GitHub Enterprise works as github.com does. This module holds what both
share: reading a PR's or an issue's URL and a clone URL, the token, the GraphQL client, and the JSON lines they print.

The client keeps to GitHub's rate limits, as GitHub asks of a client (docs.github.com, "Rate limits for the GraphQL
API"): a short wait GitHub names is waited out; one longer, or GitHub's quota spent, fails the request as rate limited,
naming when the limit lifts; and nothing more is sent to GitHub in that run until then, as GitHub may ban a token that
keeps sending. A limit that names no wait, as a secondary limit may not, is kept for `RATE_LIMIT_WAIT`.

click for the command lines (D025), canopy-http for every request (D130), and nothing from canopy.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, TextIO

import canopy_http

#: How long `gh` may take to name the hosts it is logged in to, or a token.
TIMEOUT_SECONDS: Final = 30
#: The media type that names the preview a PR's `mergeStateStatus` was introduced under.
MERGE_INFO_PREVIEW: Final = "application/vnd.github.merge-info-preview+json"
#: How much of a comment's or review's body is printed. canopy bounds what it records again.
MAX_BODY: Final = 8000
#: How long a query GitHub answered with a server error, such as its unicorn page, or whose reply was cut off, or that
#: GitHub failed to run, waits before each new try, give or take half at random: one try, then one more for each
#: pause. A mutation is sent again only when it never left or GitHub refused it for its rate limit, as one GitHub failed
#: to answer may have been carried out (canopy-http).
RETRY_PAUSES: Final[Sequence[float]] = (1.0, 3.0)
#: How long a rate limit that names no wait is kept: GitHub asks for at least a minute.
RATE_LIMIT_WAIT: Final = 60.0
#: The type GitHub's GraphQL API gives the error it answers a query over a rate limit with, though with a 200.
_RATE_LIMITED: Final = "RATE_LIMITED"
#: What GitHub says, lower-cased, in the 403 it refuses a request with for a rate limit, its secondary ones among them.
_RATE_LIMIT: Final = "rate limit"
_FORBIDDEN: Final = 403
#: How much of GitHub's reply an error quotes.
_MAX_REPLY: Final = 500
#: How GitHub's GraphQL API starts the error it answers a query it failed to run with, most often one that ran past
#: its time limit, though it answers with a 200. The rest names when, and the request ID GitHub's support asks for.
_FAILED_TO_RUN: Final = "Something went wrong while executing your query"
#: A query, which reads and so may be sent again, as a mutation may not: the operation each document names first.
_QUERY: Final = re.compile(r"\s*query\b")
_HOST: Final = r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::[0-9]{1,5})?"
_NAME: Final = r"[A-Za-z0-9_.-]{1,100}"
_NUMBER: Final = r"[1-9][0-9]{0,9}"
_PR: Final = re.compile(rf"https://({_HOST})/({_NAME})/({_NAME})/pull/({_NUMBER})")
_ISSUE: Final = re.compile(rf"https://({_HOST})/({_NAME})/({_NAME})/issues/({_NUMBER})")
#: A clone URL as `git clone` takes it: https, scp-style SSH, or ssh://, with an optional `.git` and trailing slash. An
#: SSH URL's port is the SSH server's, not the API's, so it is not part of the host.
_HOST_NAME: Final = r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?"
_CLONE: Final = re.compile(
    rf"(?:https://({_HOST})/|ssh://git@({_HOST_NAME})(?::[0-9]{{1,5}})?/|git@({_HOST_NAME}):)"
    rf"({_NAME})/({_NAME}?)(?:\.git)?/?",
)

#: The host a token is for, to the GraphQL endpoint to send it to; and the host to the token.
type Endpoint = Callable[[str], str]
type Token = Callable[[str], str]


class InputError(Exception):
    """What the program was given cannot be used, so it did nothing. Exit 2."""


class GitHubError(Exception):
    """GitHub refused a request, or could not be reached.

    `certain` is whether GitHub is known not to have carried out the request: a reply that refused it, or a request that
    never left. A request that timed out, broke off, or got a server error may have been carried out.
    """

    def __init__(self, message: str, *, certain: bool, types: tuple[str, ...] = ()) -> None:
        """Make the error; `certain` as the class says, `types` the GraphQL errors' types, such as `NOT_FOUND`."""
        super().__init__(message)
        self.certain = certain
        self.types = types


class ServerError(GitHubError):
    """GitHub answered with a server error, as when it shows its unicorn, or with what is not JSON, or broke off.

    It may have carried the request out, so it is never `certain`. A query too heavy to answer in time gets one, whether
    as a 502 or as the error GitHub's GraphQL API answers a query it failed to run with, and so does one whose
    connection was reset, closed, or cut off before its reply came whole.
    """


class RateLimitedError(GitHubError):
    """GitHub refused it for its rate limit, or it was held back unsent while one holds. It is `certain`.

    `until` is when the limit lifts, in UTC, when known. The client's later requests are held back until then.
    """

    def __init__(self, message: str, *, until: datetime | None) -> None:
        """Make the error, naming `until` in its message."""
        lifts = f"until {until:%Y-%m-%d %H:%M:%S} UTC" if until is not None else "for now"
        super().__init__(
            f"GitHub's rate limit refuses this token {lifts}: {message}",
            certain=True,
            types=(_RATE_LIMITED,),
        )
        self.until = until


@dataclass(frozen=True)
class Ref:
    """A PR or an issue, as its URL names it."""

    url: str
    host: str
    owner: str
    name: str
    number: int


@dataclass(frozen=True)
class Repository:
    """A repository canopy names, and where its clone URL says it is on GitHub."""

    #: canopy's name for it, which its `branch` lines carry.
    name: str
    host: str
    owner: str
    repo: str


def parse_repository(name: str, url: object) -> Repository:
    """Read where a repository is from its clone URL: `https://HOST/OWNER/REPO`, `git@HOST:OWNER/REPO`, or `ssh://`.

    Returns:
        The repository.

    Raises:
        InputError: `url` is not such a URL.
    """
    match = _CLONE.fullmatch(url) if isinstance(url, str) else None
    if match is None or match[5] in {".", ".."}:
        raise InputError(f"its clone URL {url!r} names no repository on a GitHub host")
    host = next(h for h in match.groups()[:3] if h is not None)
    return Repository(name=name, host=host.lower(), owner=match[4], repo=match[5])


def parse_pr(url: object) -> Ref:
    """Read a PR's URL, `https://HOST/OWNER/REPO/pull/N`.

    Returns:
        The PR it names.

    Raises:
        InputError: `url` is not such a URL.
    """
    return _parse(_PR, url, "a PR's URL, https://HOST/OWNER/REPO/pull/N")


def parse_issue(url: object) -> Ref:
    """Read an issue's URL, `https://HOST/OWNER/REPO/issues/N`.

    Returns:
        The issue it names.

    Raises:
        InputError: `url` is not such a URL.
    """
    return _parse(_ISSUE, url, "an issue's URL, https://HOST/OWNER/REPO/issues/N")


def _parse(pattern: re.Pattern[str], url: object, what: str) -> Ref:
    match = pattern.fullmatch(url) if isinstance(url, str) else None
    if match is None:
        raise InputError(f"{url!r} is not {what}")
    host, owner, name, number = match.groups()
    return Ref(url=match.group(0), host=host.lower(), owner=owner, name=name, number=int(number))


def endpoint(host: str) -> str:
    """The GraphQL endpoint for `host`: github.com's API host, or an Enterprise server's own `/api/graphql`.

    Returns:
        The endpoint's URL.
    """
    return "https://api.github.com/graphql" if host == "github.com" else f"https://{host}/api/graphql"


def gh_token(host: str) -> str:
    """The token `gh` holds for `host`, read now, once `gh` names `host` as one it is logged in to. It is never printed.

    `gh auth token` alone is not enough: with `GH_ENTERPRISE_TOKEN` set, it answers that token for any host but
    github.com, so a PR's URL naming a host of its writer's choosing would be sent it (TRUST_MODEL T2).

    Returns:
        The token.

    Raises:
        InputError: `gh` is not installed, is not logged in to `host`, or holds no token for it.
    """
    status = _gh(["auth", "status", "--json", "hosts", "--hostname", host], host)
    try:
        hosts: object = json.loads(status.stdout).get("hosts")
    except (json.JSONDecodeError, AttributeError) as e:
        raise InputError(f"cannot read the hosts gh is logged in to: {status.stderr.strip()[:_MAX_REPLY]}") from e
    if status.returncode != 0 or not isinstance(hosts, dict) or host not in hosts:
        raise InputError(f"gh is not logged in to {host}; run: gh auth login --hostname {host}")
    done = _gh(["auth", "token", "--hostname", host], host)
    token = done.stdout.strip()
    if done.returncode != 0 or not token or any(c.isspace() or not c.isprintable() for c in token):
        raise InputError(f"gh holds no token for {host}; run: gh auth login --hostname {host}")
    return token


def _gh(args: Iterable[str], host: str) -> subprocess.CompletedProcess[str]:
    argv = ["gh", *args]
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired) as e:
        raise InputError(f"cannot run gh to read the token for {host}: {e}") from e


class Client:
    """GitHub's GraphQL API at one endpoint, with one token, sent to that endpoint's host alone (canopy-http)."""

    def __init__(self, url: str, token: str) -> None:
        """Talk to the endpoint at `url` with `token`."""
        self._url = url
        self.rate_limit_until: datetime | None = None
        headers = {
            "Authorization": f"bearer {token}",
            # A PR's `mergeStateStatus` was a preview; asking for it names the preview, which GitHub otherwise ignores.
            "Accept": f"{MERGE_INFO_PREVIEW}, application/json",
            "User-Agent": "canopy-github",
        }
        retry = canopy_http.Retry(pauses=RETRY_PAUSES, least_wait=RATE_LIMIT_WAIT)
        self._http = canopy_http.Client(url, name="GitHub", headers=headers, retry=retry)

    def query(self, document: str, variables: Mapping[str, object]) -> Mapping[str, object]:
        """Send one query or mutation, which GitHub must answer whole.

        Returns:
            The reply's `data`.

        Raises:
            GitHubError: GitHub refused it, answered with errors, or could not be reached.
        """
        reply = self.ask(document, variables)
        if reply.errors:
            raise GitHubError(refusal(reply.errors), certain=True, types=error_types(reply.errors))
        return reply.data

    def ask(self, document: str, variables: Mapping[str, object], *, retry: bool = True) -> Reply:
        """Send one query, which GitHub may answer in part: an error about one field leaves the rest of `data`.

        A query GitHub answers with a server error, or whose reply breaks off, or that GitHub failed to run, is sent
        again, after each of `RETRY_PAUSES`, unless `retry` is false.

        Returns:
            The reply's `data`, and its errors.

        Raises:
            ServerError: GitHub answered with a server error, or its reply broke off or is not JSON, or it failed to run
                the query, each time it was sent.
            RateLimitedError: GitHub's rate limit refused it, or holds, so it was not sent.
            GitHubError: GitHub refused it whole, or could not be reached.
        """
        reading = _QUERY.match(document) is not None
        again = retry and reading
        request = {"query": document, "variables": dict(variables)}
        try:
            parsed = self._http.json(
                "POST",
                self._url,
                body=request,
                again=again,
                failed=_read_failed_to_run if reading else _failed_to_run,
            )
        except canopy_http.FailedError as e:
            raise ServerError(f"{e} (tried {e.tries} times)" if e.tries > 1 else str(e), certain=False) from e
        except canopy_http.RateLimitedError as e:
            # One with no status was held back, the limit found by a request before it.
            said = str(e) if e.status is not None else "not sent, as an earlier request found the limit reached"
            raise self._limited(said) from e
        except canopy_http.RefusedError as e:
            if e.status == _FORBIDDEN and _RATE_LIMIT in str(e).lower():
                # A secondary rate limit that named no wait: kept for a minute, as GitHub asks.
                self._http.hold(RATE_LIMIT_WAIT)
                raise self._limited(str(e)) from e
            raise GitHubError(str(e), certain=e.certain) from e
        except canopy_http.HttpError as e:
            raise GitHubError(str(e), certain=e.certain) from e
        body = obj(parsed, "reply")
        errors = items(body.get("errors"))
        if _rate_limited(errors) if reading else _RATE_LIMITED in error_types(errors):
            if reading and self._http.retry_after is not None:
                self._http.hold(self._http.retry_after)
            if not reading:
                self._http.hold(RATE_LIMIT_WAIT)
            raise self._limited(refusal(errors))
        data = body.get("data")
        if errors and not isinstance(data, dict):
            raise GitHubError(refusal(errors), certain=True, types=error_types(errors))
        return Reply(obj(data, "data"), tuple(errors))

    def _limited(self, message: str) -> RateLimitedError:
        """Remember the refusal for the connector, using GitHub's reset when it named one.

        Returns:
            The error naming when the limit lifts.
        """
        if self._http.limited_until is None:
            self._http.hold(RATE_LIMIT_WAIT)
        self.rate_limit_until = self._http.limited_until
        return RateLimitedError(message, until=self.rate_limit_until)


def _rate_limited(errors: Sequence[Mapping[str, object]]) -> bool:
    """Recognize a rate limit in any GraphQL error, including an error for a single alias.

    Returns:
        True when any error names a rate limit.
    """
    if _RATE_LIMITED in error_types(errors):
        return True
    for error in errors:
        if isinstance(value := error.get("message"), str):
            message = value.lower()
            if _RATE_LIMIT in message and "exceeded" in message:
                return True
    return False


def _read_failed_to_run(parsed: object) -> str | None:
    """Keep rate-limit refusals out of the read retry path.

    Returns:
        Why GitHub failed to run a read of any other kind, if it did.
    """
    if isinstance(parsed, dict) and _rate_limited(items(obj(parsed, "reply").get("errors"))):
        return None
    return _failed_to_run(parsed)


def _failed_to_run(parsed: object) -> str | None:
    """What GitHub said of a query it failed to run, as one past its time limit fails, though it answered with a 200.

    The error is GitHub's, not a refusal of the query or of the token, so the try fails as a server error does: a query
    is sent again, and a mutation may have been carried out. GitHub's words are kept, as they hold its request ID.

    Args:
        parsed: GitHub's reply, parsed from its JSON.

    Returns:
        Why the try failed, or None when GitHub ran the query.
    """
    if not isinstance(parsed, dict):
        return None
    errors = items(obj(parsed, "reply").get("errors"))
    said = [m for e in errors if isinstance(m := e.get("message"), str) and m.startswith(_FAILED_TO_RUN)]
    if not said:
        return None
    why = "; ".join(said)[:_MAX_REPLY]
    return (
        f"GitHub failed to run the query, likely a timeout or a brief outage on its side, not a matter of access: {why}"
    )


@dataclass(frozen=True)
class Reply:
    """GitHub's answer to one query: its `data`, and the errors that left parts of it out."""

    data: Mapping[str, object]
    #: Each error as GitHub sent it; one about a field names it in its `path`.
    errors: Sequence[Mapping[str, object]] = ()


def refusal(errors: Iterable[Mapping[str, object]]) -> str:
    """What GitHub's errors say, for a `GitHubError`.

    Returns:
        Their messages, quoted only so far.
    """
    messages = "; ".join(str(e.get("message")) for e in errors)
    return f"GitHub refused it: {messages[:_MAX_REPLY]}"


def error_types(errors: Iterable[Mapping[str, object]]) -> tuple[str, ...]:
    """The types GitHub's errors name, such as `NOT_FOUND`.

    Returns:
        The types, in order.
    """
    return tuple(t for e in errors if isinstance(t := e.get("type"), str))


def client_for(host: str, endpoint_of: Endpoint, token_of: Token) -> Client:
    """A client for `host`, with its endpoint and token.

    Returns:
        The client.
    """
    return Client(endpoint_of(host), token_of(host))


def pages(fetch: Callable[[str | None], Mapping[str, object]]) -> Iterator[Mapping[str, object]]:
    """Each node of a connection, page by page: `fetch(cursor)` returns one page, `None` for the first.

    Yields:
        Each node, in order.

    Raises:
        GitHubError: The pages never end: GitHub sent a page's cursor twice.
    """
    seen: set[str] = set()
    cursor: str | None = None
    while True:
        page = fetch(cursor)
        yield from items(page.get("nodes"))
        info = obj(page.get("pageInfo"), "pageInfo")
        after = info.get("endCursor")
        if info.get("hasNextPage") is not True or not isinstance(after, str):
            return
        if after in seen:
            raise GitHubError("its pages never end: GitHub sent a page's cursor twice", certain=True)
        seen.add(after)
        cursor = after


def more(first: Mapping[str, object], fetch: Callable[[str], Mapping[str, object]]) -> Iterator[Mapping[str, object]]:
    """Each node of a connection whose first page is in hand, the rest fetched by `fetch(cursor)` as `pages` does.

    Returns:
        The nodes, in order, as `pages` yields them.
    """
    return pages(lambda after: first if after is None else fetch(after))


def backward(
    last: Mapping[str, object],
    fetch: Callable[[str], Mapping[str, object]],
) -> Iterator[list[Mapping[str, object]]]:
    """Each page of a connection read from its end, its last page in hand and each earlier one fetched by its cursor.

    Yields:
        Each page's nodes, the newest page first, each page in GitHub's order.

    Raises:
        GitHubError: The pages never end: GitHub sent a page's cursor twice.
    """
    seen: set[str] = set()
    page = last
    while True:
        yield items(page.get("nodes"))
        info = obj(page.get("pageInfo"), "pageInfo")
        cursor = info.get("startCursor")
        if info.get("hasPreviousPage") is not True or not isinstance(cursor, str):
            return
        if cursor in seen:
            raise GitHubError("its pages never end: GitHub sent a page's cursor twice", certain=True)
        seen.add(cursor)
        page = fetch(cursor)


def obj(value: object, what: str) -> Mapping[str, object]:
    """`value` as a JSON object.

    Returns:
        The object, with string keys.

    Raises:
        GitHubError: `value` is not an object, so GitHub's reply is not the shape asked for.
    """
    if not isinstance(value, dict):
        raise GitHubError(f"GitHub's reply has no {what}", certain=False)
    return {str(k): v for k, v in value.items()}


def items(value: object) -> list[Mapping[str, object]]:
    """`value` as a JSON array of objects: what is not an object is left out, and anything but an array is empty.

    Returns:
        The objects.
    """
    if not isinstance(value, list):
        return []
    return [{str(k): v for k, v in item.items()} for item in value if isinstance(item, dict)]


def text(value: object) -> str | None:
    """`value` if it is a string.

    Returns:
        The string, or None.
    """
    return value if isinstance(value, str) else None


def parse_time(value: object) -> datetime | None:
    """A time as GitHub writes it, `2026-10-18T10:00:00Z`, or as canopy does, in ISO 8601.

    Returns:
        The time, in UTC when it names no offset; None for anything else.
    """
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def number(value: object) -> int | None:
    """`value` as a positive integer: GitHub sends a BigInt id as a string of digits.

    Returns:
        The integer, or None.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value) or None
    return None


def login(author: object) -> str | None:
    """An author's login as GitHub's REST API names it, so a bot's ends `[bot]`, which GraphQL leaves off.

    `trust.trusted_reviewers`, the agents, and GitHub's own pages name a bot as `name[bot]`, and match logins in full,
    so a bare `name` from GraphQL would match no entry.

    Args:
        author: A GraphQL `Actor` as a reply holds it, `{"__typename": ..., "login": ...}`; null for no author.

    Returns:
        The login; None for content with no author, as a deleted account's has.
    """
    if not isinstance(author, dict):
        return None
    fields = obj(author, "author")
    found = text(fields.get("login"))
    if found is None:
        return None
    bot = fields.get("__typename") == "Bot" and not found.endswith("[bot]")
    return f"{found}[bot]" if bot else found


def cut(body: object) -> str:
    """`body` cut at `MAX_BODY` characters; anything but a string is empty.

    Returns:
        The text.
    """
    return body[:MAX_BODY] if isinstance(body, str) else ""


def read_input(stdin: TextIO) -> Mapping[str, object]:
    """The one JSON object on `stdin`.

    Returns:
        The object.

    Raises:
        InputError: `stdin` is not one JSON object.
    """
    try:
        parsed: object = json.loads(stdin.read())
    except json.JSONDecodeError as e:
        raise InputError(f"stdin is not JSON: {e}") from e
    if not isinstance(parsed, dict):
        raise InputError("stdin is not a JSON object")
    return {str(k): v for k, v in parsed.items()}


def emit(stdout: TextIO, line: Mapping[str, object]) -> None:
    """Print `line` as one JSON line, and flush it, so what was printed survives a kill."""
    stdout.write(json.dumps(dict(line), ensure_ascii=False, separators=(",", ":")) + "\n")
    stdout.flush()


@dataclass(frozen=True)
class Hosts:
    """How a program reaches a GitHub host: as GitHub's own are reached, unless a test gives its own."""

    #: A host to its GraphQL endpoint.
    endpoint_of: Endpoint = endpoint
    #: A host to its token.
    token_of: Token = gh_token
