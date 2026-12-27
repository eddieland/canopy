"""Fetch one public HTTPS page on stdin for canopy (DESIGN §47).

Separate process with a hard deadline in the parent. Use httpx2's transport directly, with no proxy, cookie jar,
auth, redirect handling or decoding. Connect to the numeric address we checked, preserving Host and TLS identity.
"""

from __future__ import annotations

import ipaddress
import json
import socket  # noqa: TID251  (only this transport resolves the public destination)
import sys
import time
from contextlib import closing
from fnmatch import fnmatchcase
from html.parser import HTMLParser
from typing import Final, override
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx2

AGENT: Final = "Canopy/1.0 (+https://github.com/eddieland/canopy; operator-approved research)"
MAX_BODY: Final = 512 * 1024
MAX_TEXT: Final = 128 * 1024
MAX_ROBOTS: Final = 64 * 1024
MAX_DELAY: Final = 5
NOT_FOUND: Final = frozenset({404, 410})
OK: Final = 200
REDIRECT: Final = frozenset({301, 302, 303, 307, 308})


class PageError(Exception):
    """A fixed explanation, safe to return to the operator."""


def fetch(address: str) -> dict[str, str]:
    """Read just the approved address and its origin's robots policy.

    Returns:
        The extracted text or a redirect target, never followed.

    Raises:
        PageError: policy, size or format refused the request.
        ValueError: the URL or text is malformed.
        OSError: resolution failed.
        HTTPError: transport failure.
    """
    parts = urlsplit(address)
    host = parts.hostname
    if not host or parts.scheme != "https" or parts.netloc.lower() != host or "#" in address or not address.isascii():
        raise PageError("expected an HTTPS address without credentials or port")
    if not parts.path.startswith("/") and parts.path:
        raise PageError("invalid path")
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    with httpx2.HTTPTransport(trust_env=False) as transport:
        _robots(transport, host, address)
        with closing(_get(transport, host, target)) as reply:
            if reply.status_code in REDIRECT:
                return {"redirect": urljoin(address, reply.headers["location"])}
            kind, text = _read(reply, MAX_BODY)
    if kind == "text/html":
        parser = _Text()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    if not text.strip() or len(text.encode()) > MAX_TEXT:
        raise PageError("page text empty or over 128 KiB")
    return {"text": text}


def _robots(transport: httpx2.HTTPTransport, host: str, address: str) -> None:
    delay = 1
    with closing(_get(transport, host, "/robots.txt")) as response:
        if response.status_code not in NOT_FOUND:
            kind, text = _read(response, MAX_ROBOTS)
            if kind != "text/plain":
                raise PageError("unreadable robots policy")
            policy = RobotFileParser()
            policy.parse(_rules(text, address))
            delay = max(delay, int(policy.crawl_delay(AGENT) or 0))
            rate = policy.request_rate(AGENT)
            if rate:
                delay = max(delay, int(rate.seconds))
            if not policy.can_fetch(AGENT, address) or delay > MAX_DELAY:
                raise PageError("robots policy prevents this fetch")
    time.sleep(delay)


def _rules(text: str, address: str) -> list[str]:
    # RobotFileParser understands prefix matches alone. Reduce wildcard and end matches to this one target.
    # Ignore Allow exceptions conservatively, including an Allow before a more specific Disallow.
    parts = urlsplit(address)
    target = unquote((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
    rules: list[str] = []
    for line in text.splitlines():
        key, _, value = line.partition("#")[0].partition(":")
        directive = key.strip().lower()
        if directive == "allow":
            continue
        if directive == "disallow" and value.strip():
            path = unquote(value.strip())
            pattern = path.removesuffix("$").replace("[", "[[]").replace("?", "[?]")
            if fnmatchcase(target, pattern if path.endswith("$") else pattern + "*"):
                rules.append("Disallow: /")
                continue
        rules.append(line)
    return rules


def _get(transport: httpx2.HTTPTransport, host: str, target: str) -> httpx2.Response:
    addresses = [ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    if not addresses or not all(_public(ip) for ip in addresses):
        raise PageError("destination is not public")
    ip = addresses[0]
    numeric = f"[{ip}]" if isinstance(ip, ipaddress.IPv6Address) else str(ip)
    request = httpx2.Request(
        "GET",
        f"https://{numeric}{target}",
        headers={"Host": host, "User-Agent": AGENT, "Accept-Encoding": "identity", "Connection": "close"},
        extensions={"sni_hostname": host, "timeout": {"connect": 3.0, "read": 3.0, "write": 3.0, "pool": 3.0}},
    )
    if request.url.raw_path != target.encode("ascii") or request.url.host != str(ip):
        raise PageError("address would be rewritten")
    return transport.handle_request(request)


def _public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        return ip in ipaddress.IPv6Network("2000::/3") and not (ip.sixtofour or ip.teredo or ip.scope_id)
    return True


def _read(reply: httpx2.Response, limit: int) -> tuple[str, str]:
    if reply.status_code != OK:
        raise PageError("server refused or failed the request")
    kind = reply.headers.get("content-type", "").partition(";")[0].strip().lower()
    if kind not in ("text/plain", "text/html") or reply.headers.get("content-encoding", "identity") != "identity":
        raise PageError("expected uncompressed plain text or HTML")
    body = bytearray()
    for block in reply.iter_raw():
        if len(body) + len(block) > limit:
            raise PageError("response too large")
        body.extend(block)
    if b"\0" in body:
        raise PageError("not text")
    return kind, body.decode("utf-8-sig")


class _Text(HTMLParser):
    """Extract text only. No rendering, scripts or secondary resources."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden: list[str] = []

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template", "noscript", "head"}:
            self.hidden.append(tag)
        elif not self.hidden and tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "section"}:
            self.parts.append("\n")

    @override
    def handle_endtag(self, tag: str) -> None:
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()

    @override
    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


if __name__ == "__main__":
    try:
        result = fetch(sys.stdin.read(1001))
    except PageError as e:
        result = {"problem": str(e)}
    except (ValueError, OSError, KeyError, httpx2.HTTPError):
        result = {"problem": "could not fetch UTF-8 text securely"}
    sys.stdout.write(json.dumps(result))
