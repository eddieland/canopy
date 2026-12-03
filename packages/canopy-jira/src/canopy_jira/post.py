"""`canopy-post-jira`: posts one comment on a Jira ticket, word for word (DESIGN §29, §46).

Run as `canopy-post-jira --site acme.atlassian.net`, with the email and API token where `canopy-connect-jira` reads
them (`--credentials-file`, by default `$XDG_CONFIG_HOME/canopy/jira-credentials`, one line `EMAIL:API_TOKEN`, mode
600). The comment is posted as that account.

On stdin, one JSON object: canopy's own comment on a ticket it marked done (§46), `{"ticket": KEY, "body": TEXT}`, or
a ticket's draft the operator approved (§29), `{"issue": URL, "ticket": KEY, "body": TEXT}`, whose URL must be that
ticket's page at the site, `https://SITE/browse/KEY`. Either is posted as one comment on the ticket the key names, at
the site `--site` names and nowhere else. The text goes as it is, in plain paragraphs: a blank line starts a new one,
a line break stays a line break, and each `https://` URL is made a link to itself. Markdown is not rendered.

It writes nothing else to Jira: no transition, no edit of a ticket or a comment, no label.

On stdout, one JSON line each: `comment`, the new comment's id and URL, once Jira has it; last, `end`, saying whether
it posted: `"submitted": true` once Jira has the comment, `"submitted": false` when nothing was posted, because the
request, the site, or the credentials file is not usable, or because Jira refused. No `end` line means the outcome is
unknown: the comment may have reached Jira, as when its reply broke off or it did not answer in time, and it is not
sent again.

Exit codes: 0 posted; 1 Jira refused, or the outcome is unknown, as the `end` line says; 2 the site, the credentials
file, or stdin is not usable, and nothing was posted.
"""

from __future__ import annotations

import re
import sys
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import click

from canopy_jira import (
    Client,
    InputError,
    JiraError,
    Sites,
    default_credentials_file,
    emit,
    parse_site,
    read_credentials,
    read_input,
    site_options,
    text,
)

#: Jira's own limit on a comment's text, by default.
MAX_TEXT: Final = 32767
#: A Jira ticket's key: its project's, a hyphen, its number.
_KEY: Final = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}-[1-9][0-9]{0,17}")
#: A URL in a comment's text, which is made a link to itself.
_URL: Final = re.compile(r"https://[^\s<>\"'`]+")
#: What ends a sentence or a clause after a URL, and is not part of it.
_AFTER_URL: Final = ".,;:!?"
#: A closing bracket after a URL, and the one that would have opened it inside the URL.
_CLOSERS: Final = {")": "(", "]": "["}
#: A blank line, which starts a new paragraph.
_BLANK: Final = re.compile(r"\n[ \t]*(?:\n[ \t]*)+")


@dataclass(frozen=True)
class Comment:
    """One comment to post: the ticket it goes on, and its text."""

    key: str
    body: str


@click.command("canopy-post-jira", context_settings={"help_option_names": ["-h", "--help"]})
@site_options
@click.pass_context
def main(ctx: click.Context, site: str, credentials_file: Path | None) -> None:
    """Post one comment on a Jira ticket, word for word: a draft the operator approved, or canopy's done comment.

    What to post is one JSON object on stdin; what was posted is JSON lines on stdout, the `end` line last.
    """
    sites = ctx.find_object(Sites) or Sites()
    try:
        host = parse_site(site)
        comment = parse_request(read_input(sys.stdin), host)
        email, token = read_credentials(credentials_file or default_credentials_file())
    except InputError as e:
        # Refused before anything was sent, so nothing was posted.
        emit(sys.stdout, {"kind": "end", "submitted": False})
        _say(str(e))
        ctx.exit(2)
    client = Client(sites.endpoint_of(host), email, token)
    path = f"/rest/api/3/issue/{urllib.parse.quote(comment.key, safe='')}/comment"
    try:
        posted = client.write(path, {"body": document(comment.body)})
    except JiraError as e:
        if e.certain:
            emit(sys.stdout, {"kind": "end", "submitted": False})
            _say(f"cannot comment on {comment.key}: {e}")
        else:
            # No `end` line: it may have reached Jira.
            _say(f"the outcome is unknown, {comment.key} may hold the comment: {e}")
        ctx.exit(1)
    emit(sys.stdout, _comment_line(posted, host, comment.key))
    emit(sys.stdout, {"kind": "end", "submitted": True})


def parse_request(request: Mapping[str, object], host: str) -> Comment:
    """Read the request: the ticket's key, the text, and, for a draft, the page that must be that ticket's at `host`.

    Returns:
        The comment to post.

    Raises:
        InputError: The key is not a Jira ticket's, the text is blank or longer than Jira takes, or the `issue` is
            not the ticket's page at the site.
    """
    key = request.get("ticket")
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise InputError(f"{key!r} is not a Jira ticket's key, such as PROJ-1")
    body = request.get("body")
    if not isinstance(body, str) or not body.strip():
        raise InputError("the body must be text that is not blank")
    if len(body) > MAX_TEXT:
        raise InputError(f"the body is longer than Jira takes, {MAX_TEXT} characters")
    if "issue" in request:
        _check_page(request["issue"], host, key)
    return Comment(key=key, body=body)


def document(body: str) -> dict[str, object]:
    """`body` as an Atlassian Document Format document, the form Jira's v3 API takes a comment in.

    Each run of lines between blank lines is a paragraph, each line break in one a hard break, and each `https://` URL
    a link to itself. The words are not changed.

    Returns:
        The document.
    """
    paragraphs: list[dict[str, object]] = []
    for block in _BLANK.split(body.replace("\r\n", "\n").strip()):
        content: list[dict[str, object]] = []
        for n, line in enumerate(block.split("\n")):
            if n:
                content.append({"type": "hardBreak"})
            content.extend(_inline(line))
        if content:
            paragraphs.append({"type": "paragraph", "content": content})
    return {"type": "doc", "version": 1, "content": paragraphs}


def _check_page(issue: object, host: str, key: str) -> None:
    """Refuse a draft whose `issue` is not ticket `key`'s page at `host`: it would be posted somewhere else.

    Raises:
        InputError: It is not `https://HOST/browse/KEY`.
    """
    expected = f"https://{host}/browse/{key}"
    if not isinstance(issue, str):
        raise InputError(f"the issue must be the ticket's page, {expected}")
    parts = urllib.parse.urlsplit(issue.strip())
    if (parts.scheme, parts.netloc.lower(), parts.path.removesuffix("/")) != ("https", host, f"/browse/{key}"):
        raise InputError(f"the issue {issue!r} is not {key}'s page at the site, {expected}")


def _inline(line: str) -> list[dict[str, object]]:
    """One line's text nodes, each URL in it marked as a link to itself.

    Returns:
        The nodes, none of them empty.
    """
    nodes: list[dict[str, object]] = []
    at = 0
    for found in _URL.finditer(line):
        url = _trimmed(found.group())
        if found.start() > at:
            nodes.append({"type": "text", "text": line[at : found.start()]})
        nodes.append({"type": "text", "text": url, "marks": [{"type": "link", "attrs": {"href": url}}]})
        at = found.start() + len(url)
    if at < len(line):
        nodes.append({"type": "text", "text": line[at:]})
    return nodes


def _trimmed(url: str) -> str:
    """A URL as found in running text, without what follows it there.

    Returns:
        The URL without the punctuation that ends its sentence, or a bracket that closes one opened before it.
    """
    while len(url) > len("https://"):
        last = url[-1]
        opener = _CLOSERS.get(last)
        if last in _AFTER_URL or (opener is not None and url.count(opener) < url.count(last)):
            url = url[:-1]
        else:
            break
    return url


def _comment_line(posted: Mapping[str, object], host: str, key: str) -> dict[str, object]:
    """The `comment` line for what Jira said it posted on ticket `key`.

    Returns:
        The line, with the comment's id as a number and its page where Jira named an id, and neither where it did not.
    """
    found = text(posted.get("id"))
    if found is None or not (found.isascii() and found.isdigit()):
        return {"kind": "comment"}
    url = f"https://{host}/browse/{key}?focusedCommentId={found}"
    return {"kind": "comment", "id": int(found), "url": url}


def _say(message: str) -> None:
    click.echo(f"canopy-post-jira: {message}", err=True)
