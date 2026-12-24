"""What a memory's text may hold, and how it is shown (DESIGN §28, Bounds); a draft's is held to the same (§29).

A note or a proposal is worker text that may reach later prompts, so it is checked in code when it is written, never cut
or cleaned: a refused entry is stored nowhere, and why is recorded with its run. A key is a slug. A text is plain text,
its lines broken by line feeds, without the characters that hide text from a person who reads it (control, format, and
separator characters, zero-width, bidi, and tag characters among them, and variation selectors), and without anything
that looks like a secret.

What the journal holds may still have been written past these checks, by hand, so every surface shows a memory's text
through `visible` or `quoted`, with each such character named.
"""

from __future__ import annotations

import itertools
import math
import re
import unicodedata
from collections import Counter
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterator

#: A key: lowercase words joined by single hyphens, at most 40 characters, as a branch's slug is (DESIGN §8).
KEY_RE: Final = re.compile(r"(?=[a-z0-9-]{1,40}\Z)[a-z0-9]+(?:-[a-z0-9]+)*")
#: Unicode's control, format, surrogate, private-use, unassigned, and line and paragraph separator categories. Format
#: takes in the zero-width characters, the bidi controls, and the tag characters, each a way to hide text from a person
#: that a model still reads.
HIDDEN_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
#: The zero-width joiner, which joins emoji into one, such as 👩 and 💻 into 👩‍💻: hidden, but for an emoji's.
_ZWJ: Final = "\u200d"
#: The five skin tone modifiers, which follow an emoji such as 👍 to make 👍🏽.
_SKIN_TONES: Final = frozenset(chr(c) for c in range(0x1F3FB, 0x1F400))
#: The variation selectors that ask for a character's emoji form, as in ❤️, and for its text form, as in ↩︎.
_EMOJI_PRESENTATION: Final = "\ufe0f"
_TEXT_PRESENTATION: Final = "\ufe0e"
#: Every variation selector of Unicode's. Its category is a combining mark's, and it shows nothing of its own, so a run
#: of them after any character is text a model reads and a person never sees: hidden, but for an emoji's.
_SELECTORS: Final = frozenset(
    chr(c)
    for block in ((0x180B, 0x180E), (0x180F, 0x1810), (0xFE00, 0xFE10), (0xE0100, 0xE01F0))
    for c in range(*block)
)
_SELECTOR_RE: Final = re.compile(f"[{''.join(sorted(_SELECTORS))}]")
#: The emoji that are punctuation, letters, or mathematical symbols to Unicode, where every other is a symbol (`So`):
#: ‼, ⁉, the information letter, ↔, ⤴, ⤵, ◻, ◼, ◽, ◾, 〰, and 〽.
_OTHER_EMOJI: Final = frozenset("\u203c\u2049\u2139\u2194\u2934\u2935\u25fb\u25fc\u25fd\u25fe\u3030\u303d")
#: What makes a keycap such as 1️⃣ of the characters it stands for, each before its selector and this mark.
_KEYCAP: Final = "\u20e3"
_KEYCAPS: Final = frozenset("0123456789#*")
#: Known shapes of credentials: a private key, cloud and VCS tokens, chat and model API keys, a JWT, a bearer header,
#: and a password or key assigned a value that is not a placeholder (`$VAR`, `<token>`, `{secret}`).
_SECRET_RES: Final = tuple(
    re.compile(pattern)
    for pattern in (
        r"-----BEGIN [A-Z ]*PRIVATE KEY",
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{30,}",
        r"\bgithub_pat_[A-Za-z0-9_]{20,}",
        r"\bglpat-[A-Za-z0-9_-]{20,}",
        r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
        r"\bxapp-[A-Za-z0-9-]{10,}",
        r"\bsk-[A-Za-z0-9_-]{20,}",
        r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}",
        r"\bAIza[0-9A-Za-z_-]{35}",
        r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
        r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{16,}",
        r"(?i)\b(?:password|passwd|api[_-]?key|secret|token|access[_-]?key)\s*[:=]\s*(?![$<{])\S{6,}",
    )
)
#: A word that may be a random token: at least 20 characters of a base64 or URL-safe alphabet.
_WORD_RE: Final = re.compile(r"[A-Za-z0-9+/=_-]{20,}")
_HEX_RE: Final = re.compile(r"[0-9a-fA-F]+")
#: How often a random token changes between upper case, lower case, and digits from one character to the next, and how
#: varied its characters are: identifiers in CamelCase change about once a word, and repeat their letters.
_MIN_CLASS_CHANGES: Final = 0.45
_MIN_ENTROPY_BITS: Final = 3.5


class TextRefused(ValueError):  # noqa: N818  (an outcome recorded with the run, not an error)
    """A memory's key or text is not one canopy stores. Its message is the harness's words, never the text."""


def check_key(value: object) -> str:
    """Return a memory's key, refusing one that is not a slug.

    Returns:
        The key as given.

    Raises:
        TextRefused: The key is not a string of lowercase words joined by hyphens, at most 40 characters.
    """
    if not isinstance(value, str) or KEY_RE.fullmatch(value) is None:
        raise TextRefused("its key is not lowercase words joined by hyphens, at most 40 characters")
    return value


def check_text(value: object, limit: int) -> str:
    """Return a memory's text, trimmed, refusing what canopy never stores (DESIGN §28, Bounds).

    Line feeds and tabs are allowed: a memory may break its lines, and a draft's reply (DESIGN §29) may hold paragraphs
    and code. Every other character `first_hidden` finds is refused.

    Returns:
        The text without surrounding spaces.

    Raises:
        TextRefused: The text is not a string, is blank or over `limit` characters, holds a hidden character, or
            looks like a secret.
    """
    if not isinstance(value, str):
        raise TextRefused("its text is not a string")
    text = value.strip()
    if not text:
        raise TextRefused("its text is blank")
    if len(text) > limit:
        raise TextRefused(f"its text is {len(text)} characters, over {limit}")
    hidden = first_hidden(text, allowed="\n\t")
    if hidden is not None:
        raise TextRefused(f"its text holds {_name(hidden)}, a character that hides text")
    if looks_secret(text):
        raise TextRefused("its text looks like it holds a secret")
    return text


def hidden_char(c: str) -> bool:
    """Whether `c`, whatever is around it, is a character that can hide text: `first_hidden` reads it where it stands.

    Returns:
        True for a control, format, surrogate, private-use, unassigned, or line or paragraph separator character, and
        for a variation selector.
    """
    return unicodedata.category(c) in HIDDEN_CATEGORIES or c in _SELECTORS


def first_hidden(text: str, *, allowed: str = "") -> str | None:
    """Return the first character of `text` that hides text from a person, which what canopy stores may not hold.

    An emoji's own variation selector, as in ❤️, hides none. A joiner is refused even between two emoji, where `visible`
    keeps it.

    Returns:
        The character, never one of `allowed`; None when there is none.
    """
    return next(
        (c for i, c in enumerate(text) if hidden_char(c) and c not in allowed and not _emoji_selector(text, i)),
        None,
    )


def shows_as_written(text: str) -> bool:
    """Whether `text` surely holds nothing `visible` names, told without reading it a character at a time.

    Returns:
        True only when `visible` would return `text` as it is; False when it may not.
    """
    return text.isprintable() and (text.isascii() or _SELECTOR_RE.search(text) is None)


def find_hidden(text: str) -> Iterator[tuple[int, str]]:
    """Find each character of `text` that hides text from a person who reads it, as `visible` would name it.

    Line feeds and tabs are not hidden, nor is a carriage return before a line feed, nor an emoji's joiner or
    variation selector.

    Yields:
        The character's line, counted from 1, and its name: its code point, and what Unicode calls it.
    """
    line = 1
    for i, c in enumerate(text):
        if c == "\n":
            line += 1
        elif c != "\t" and hidden_char(c) and not _of_an_emoji(text, i) and text[i : i + 2] != "\r\n":
            yield line, _name(c)


def looks_secret(text: str) -> bool:
    """Whether `text` holds a known credential's shape, or a word that looks like a random token.

    A random token is a word of at least 20 characters mixing upper case, lower case, and digits, that changes between
    them often and repeats few characters. Hexadecimal words, such as commit ids, are never taken for one: notes name
    commits.

    Returns:
        True if any pattern matches, or any word looks random.
    """
    if any(r.search(text) for r in _SECRET_RES):
        return True
    return any(_random(word) for word in _WORD_RE.findall(text))


def normalized(text: str) -> str:
    """Return `text` as two memories are compared for a repeat: casefolded, its whitespace collapsed."""
    return " ".join(text.casefold().split())


def visible(text: str) -> str:
    """Return `text` with every hidden character named, `<U+200B>`, so a person sees all a model would read.

    A zero-width joiner inside an emoji sequence, such as 👩🏽‍💻, is kept: it hides no text, only joins two emoji into
    one, and naming it breaks every such emoji in a coworker's comment. So is the one variation selector after an emoji,
    as in ❤️ or 1️⃣. Either anywhere else is named.

    Returns:
        `text`, each character `hidden_char` finds but an emoji's own replaced by its code point in angle brackets.
    """
    return "".join(
        f"<U+{ord(c):04X}>" if hidden_char(c) and not _of_an_emoji(text, i) else c for i, c in enumerate(text)
    )


def quoted(text: str, prefix: str) -> str:
    """Return `text` with `prefix` before each of its lines, its tabs kept, every other hidden character named.

    Line feeds and tabs are what `check_text` lets a text hold, so they show as written, as the web UI shows them.

    Returns:
        Each line of `text`, split at its line feeds alone, after `prefix`, each run between tabs through `visible`.
    """
    return "\n".join(prefix + "\t".join(map(visible, line.split("\t"))) for line in text.split("\n"))


def _of_an_emoji(text: str, i: int) -> bool:
    """Whether `text[i]` is an emoji's own joiner or variation selector, which hides nothing.

    Returns:
        True when `_emoji_joiner` or `_emoji_selector` says so.
    """
    return _emoji_joiner(text, i) or _emoji_selector(text, i)


def _emoji_selector(text: str, i: int) -> bool:
    """Whether `text[i]` is the variation selector of the emoji before it.

    Returns:
        True for the emoji or the text presentation selector right after a symbol that may be an emoji, so for one and
        never a run of them, and for the emoji one inside a keycap.
    """
    if text[i] not in (_EMOJI_PRESENTATION, _TEXT_PRESENTATION) or i == 0:
        return False
    before = text[i - 1]
    if before in _KEYCAPS:
        return text[i : i + 2] == _EMOJI_PRESENTATION + _KEYCAP
    return unicodedata.category(before) == "So" or before in _OTHER_EMOJI


def _emoji_joiner(text: str, i: int) -> bool:
    """Whether `text[i]` is a zero-width joiner between two emoji.

    Returns:
        True when it comes after an emoji, its skin tone, or its emoji presentation selector, and before an emoji.
    """
    if text[i] != _ZWJ or i == 0 or i + 1 == len(text):
        return False
    before, after = text[i - 1], text[i + 1]
    ends_emoji = (
        unicodedata.category(before) == "So"
        or (before == _EMOJI_PRESENTATION and _emoji_selector(text, i - 1))
        or before in _SKIN_TONES
    )
    return ends_emoji and unicodedata.category(after) == "So"


def _random(word: str) -> bool:
    if _HEX_RE.fullmatch(word):
        return False
    if not (any(c.isupper() for c in word) and any(c.islower() for c in word) and any(c.isdigit() for c in word)):
        return False
    letters = [c for c in word if c.isalnum()]
    changes = sum(_char_class(a) != _char_class(b) for a, b in itertools.pairwise(letters))
    return changes / max(1, len(letters) - 1) >= _MIN_CLASS_CHANGES and _entropy(word) >= _MIN_ENTROPY_BITS


def _char_class(c: str) -> int:
    return 0 if c.isupper() else 1 if c.islower() else 2


def _entropy(word: str) -> float:
    # Shannon entropy in bits a character.
    n = len(word)
    return -sum(k / n * math.log2(k / n) for k in Counter(word).values())


def _name(c: str) -> str:
    try:
        return f"U+{ord(c):04X} ({unicodedata.name(c)})"
    except ValueError:
        return f"U+{ord(c):04X}"
