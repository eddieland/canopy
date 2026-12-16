"""Text from another program made safe to show: on a terminal, in a log, or on a page."""

from __future__ import annotations

from pathlib import Path
from typing import Final

#: Agent-written text is cut to this many characters to fit one terminal line.
SUMMARY_WIDTH: Final = 160


def printable(text: str) -> str:
    """`text` without control characters, line breaks kept: a message shown on a terminal cannot move the cursor.

    Returns:
        `text` with CRLF made LF and every other unprintable character made a space.
    """
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text.replace("\r\n", "\n"))


def quoted(text: str) -> str:
    """`text` as a Markdown quote for a prompt: untrusted text that cannot pass for the prompt's own (TRUST_MODEL T1).

    Every line starts `> `, so no line of it can be a heading, a fence, or a label the harness writes outside it.

    Returns:
        `printable(text)` with `> ` before each line, or a lone `> ` for empty text.
    """
    return "\n".join(f"> {line}" for line in printable(text).splitlines() or [""])


def tail(text: str, *, lines: int, chars: int) -> str:
    """The end of `text`, another program's output, to quote it: its last `lines` lines, at most `chars` characters.

    Returns:
        `printable(text)` without the blank space around it, cut to its last `lines` lines, then to its last `chars`
        characters; empty for text that is all blank space.
    """
    kept = "\n".join(printable(text).strip().splitlines()[-lines:])
    return kept[-chars:]


def one_line(text: str) -> str:
    """Agent-written text, fit for one terminal line: control characters dropped, whitespace collapsed, and cut.

    Returns:
        The flattened text, cut to `SUMMARY_WIDTH` characters and ended with "..." when longer.
    """
    flat = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return flat if len(flat) <= SUMMARY_WIDTH else flat[: SUMMARY_WIDTH - 3] + "..."


def head(text: str, limit: int, *, whole_in: Path | None = None) -> str:
    """`text` cut to at most `limit` characters at a line boundary, saying how many lines it left out, and where.

    A first line longer than `limit` is itself cut, ended with "..." where `limit` leaves room for it, as no line
    boundary falls within it.

    Args:
        text: What a program printed.
        limit: The most characters of `text` to keep.
        whole_in: The file that holds the whole of `text`, named in the marker, if anything keeps it.

    Returns:
        `text` when it fits; else the lines that do, then a line `[N more lines not shown; the whole is in FILE]`.
    """
    if len(text) <= limit:
        return text
    lines = text.splitlines()
    kept: list[str] = []
    size = 0
    for line in lines:
        size += len(line) + bool(kept)  # the newline before every line but the first
        if size > limit:
            break
        kept.append(line)
    if not kept:
        kept = [lines[0][: limit - 3] + "..." if limit >= len("...") else lines[0][: max(limit, 0)]]
    dropped = len(lines) - len(kept)
    said = [f"{dropped} more line{'s' if dropped != 1 else ''} not shown"] if dropped else []
    if whole_in is not None:
        said.append(f"the whole is in {whole_in}")
    return "\n".join([*kept, f"[{'; '.join(said)}]"] if said else kept)
