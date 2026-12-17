"""The headers an OTLP post carries: a hosted backend's credential, read from a file of the operator's alone.

A hosted backend takes telemetry only with a header that names the account, such as `x-honeycomb-team` or
`Authorization`. The operator writes it in `telemetry-headers` in the user config directory, next to `config.toml`,
never in config, so no config file, shared or private, the journal, a log, or a prompt holds it (TRUST_MODEL T2). The
file holds what the backend's own guide gives as `OTEL_EXPORTER_OTLP_HEADERS`: `name=value` pairs, split by commas or
lines, each value percent-encoded, so a guide's text pastes in as it is.

Read only while a signal is `otlp`, once per process, by `otlp.Poster`. An error says what is wrong with the file and
where, never what it holds: its text is a secret.
"""

from __future__ import annotations

import os
import re
import stat
from typing import TYPE_CHECKING, Final
from urllib.parse import unquote

if TYPE_CHECKING:
    from pathlib import Path

#: The file's name, in the user config directory.
FILE_NAME: Final = "telemetry-headers"
#: Anything longer is no list of headers, and is refused rather than read whole.
MAX_BYTES: Final = 8192
#: A header's name as HTTP spells one: a token (RFC 9110 §5.6.2).
NAME_RE: Final = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
#: Headers the post sets itself, or that would change how it is sent, which the file may not.
OWN_HEADERS: Final = frozenset({"connection", "content-encoding", "content-length", "content-type", "host", "te"})
#: How the pairs are split: by commas, as `OTEL_EXPORTER_OTLP_HEADERS` splits them, or by lines.
_SEPARATORS: Final = re.compile(r"[,\n]")


class HeadersError(Exception):
    """The headers file is unsafe to use or does not hold headers. The message says which, never what it holds."""


def read(path: Path) -> dict[str, str]:
    """The headers in `path`, after checking the file is the operator's alone.

    Returns:
        Each header's value by its name, as written; none when there is no file.

    Raises:
        HeadersError: The file is a symlink or not a regular file, is someone else's, others may read or write it, is
            too long or not UTF-8, or does not hold `name=value` pairs of headers the post may carry.
    """
    try:
        st = path.lstat()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise HeadersError(f"cannot read {path}: {e.strerror}") from e
    # Checked before it is opened: opening a FIFO would block.
    if not stat.S_ISREG(st.st_mode):
        raise HeadersError(f"{path} is not a regular file (a symlink is refused)")
    if st.st_uid != os.getuid():
        raise HeadersError(f"{path} is not yours; it must be")
    if st.st_mode & 0o077:
        raise HeadersError(f"{path} can be read or written by others; run `chmod 600 {path}`")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise HeadersError(f"cannot read {path}: {e.strerror}") from e
    if len(raw) > MAX_BYTES:
        raise HeadersError(f"{path} is longer than {MAX_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HeadersError(f"{path} is not UTF-8") from None
    return parsed(text, path)


def parsed(text: str, path: Path) -> dict[str, str]:
    """The headers `text` names, as `OTEL_EXPORTER_OTLP_HEADERS` spells them, read from `path`.

    Returns:
        Each value, percent-decoded, by its name.

    Raises:
        HeadersError: A pair is not `name=value`, names no header HTTP allows or one the post sets itself, names one
            twice, or has an empty value or one that is not a line of printable ASCII.
    """
    found: dict[str, str] = {}
    pairs = [pair.strip() for pair in _SEPARATORS.split(text)]
    for number, pair in enumerate((p for p in pairs if p), start=1):
        # Each error names the pair by its place, never by its text, which may be the secret itself.
        where = f"pair {number} of {path}"
        name, equals, value = pair.partition("=")
        name, value = name.strip(), unquote(value.strip())
        if not equals or not NAME_RE.fullmatch(name):
            raise HeadersError(f"{where} is not `name=value`, with a header's name")
        if name.lower() in OWN_HEADERS:
            raise HeadersError(f"{where} sets {name}, which canopy sets itself")
        if name.lower() in {seen.lower() for seen in found}:
            raise HeadersError(f"{where} names {name} again")
        # HTTP sends a header's value as Latin-1, and a pasted curly quote is not; ASCII alone is safe to send.
        if not value or not value.isprintable() or not value.isascii():
            raise HeadersError(f"{where} has a value that is empty or not one line of printable ASCII")
        found[name] = value
    return found
