"""How long a plan is, measured from its Markdown (DESIGN §25), for the Plans report.

Reads only: a plan's text in, its measurements out. `lines` estimates how far the operator scrolls through the plan in
the web UI's plan editor: each block's rendered text, wrapped at the editor's width and weighted by how tall the editor
draws it. The weights were fitted to the heights the editor drew for 110 Markdown files (the repository's own docs and
the mock's plans); held out, the estimate came within 6% of the drawn height for nine files in ten. A diagram counts a
fixed `DIAGRAM_LINES`, since how tall it draws depends on what it draws.

The scan is line by line, not a full CommonMark parser: fenced code, headings, lists, tables, quotes, rules, and
paragraphs, which is what a planner writes. Whatever it does not recognize counts as a paragraph.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence

#: The model's version, kept with each plan's cached measurements (`plan_lengths`): raise it when a change to the model
#: below, or to where a plan's text is found, would measure a plan differently, and every plan is measured again.
VERSION: Final = 3
#: A plan of this many `### Step` headings or more is large (DESIGN §25): marked so where the operator reviews it, and
#: never approved on its planner's word alone. Three steps held 25 of the 31 plans whose PR passed 400 hand-written
#: lines, and marked about one plan in three (MEASUREMENTS 2026-12-01). The planner's prompts name it in words.
LARGE_STEPS: Final = 3
#: The characters of body text the plan editor fits on a line, at its widest.
LINE_CHARS: Final = 100
#: The characters of a table's row the editor fits on a line: its smaller type takes more.
TABLE_CHARS: Final = 120
#: How many of the editor's lines a diagram counts, whatever it draws.
DIAGRAM_LINES: Final = 15

type _Kind = Literal["para", "quote", "item", "h12", "h34", "code", "diagram", "table", "rule"]

#: How tall each kind of block draws, in the editor's lines, per line of its wrapped text, and once per block: fitted to
#: the editor's drawn heights (module docstring). A heading is larger type with space above it; a code block is smaller
#: type in a padded box; an item carries its list's gap.
_PER_LINE: Final[dict[_Kind, float]] = {
    "para": 1.05,
    "quote": 1.05,
    "item": 1.15,
    "h12": 2.0,
    "h34": 1.75,
    "code": 0.85,
    "table": 1.1,
}
_PER_BLOCK: Final[dict[_Kind, float]] = {"code": 1.5, "diagram": DIAGRAM_LINES}


@dataclass(frozen=True)
class Metrics:
    """How long a plan is, and how much of it is not prose."""

    #: Its words outside code blocks and diagrams, tables' cells included.
    words: int
    #: How many of the plan editor's lines it fills, estimated: what the operator scrolls through.
    lines: int
    #: Its fenced code blocks, diagrams aside.
    code_blocks: int
    tables: int
    #: Its Mermaid diagrams.
    diagrams: int
    #: Its `### Step` headings: the work, as its planner divided it.
    steps: int
    #: Its `### Decision` headings: the choices its planner left to the operator.
    decisions: int

    def large(self) -> bool:
        """Whether the plan is large, by the steps its planner divided the work into.

        Returns:
            True for `LARGE_STEPS` steps or more.
        """
        return self.steps >= LARGE_STEPS


def measure(text: str) -> Metrics:
    """Measure the plan `text`.

    Returns:
        Its words, its estimated lines in the plan editor, its code blocks, tables, and diagrams, and its steps and
        decisions.
    """
    blocks = _parse(text)
    lines = 0.0
    words = 0
    for block in blocks:
        wrapped = sum(_wrap(t, _width(block)) for t in block.texts)
        lines += _PER_LINE.get(block.kind, 0.0) * wrapped + _PER_BLOCK.get(block.kind, 0.0)
        if block.kind not in {"code", "diagram"}:
            words += sum(len(t.split()) for t in block.texts)
    return Metrics(
        words=words,
        lines=round(lines),
        code_blocks=sum(1 for b in blocks if b.kind == "code"),
        tables=sum(1 for b in blocks if b.kind == "table"),
        diagrams=sum(1 for b in blocks if b.kind == "diagram"),
        steps=sum(1 for b in blocks if b.level == 3 and _STEP.match(b.texts[0])),  # noqa: PLR2004
        decisions=sum(1 for b in blocks if b.level == 3 and _DECISION.match(b.texts[0])),  # noqa: PLR2004
    )


def pieces(text: str) -> int:
    """Count the `### Piece` headings of the plan `text`: the PRs its `## Split` divides the work into.

    Returns:
        How many there are, whatever its planner's result said of a split.
    """
    return sum(1 for b in _parse(text) if b.level == 3 and _PIECE.match(b.texts[0]))  # noqa: PLR2004


def split_pieces(text: str) -> int:
    """Count the distinct pieces the plan `text`'s `## Split` section lists, by its `### Piece N` headings.

    What the operator approves as a split, and its worker divides the work by (ROADMAP M74): a `### Piece` heading
    outside that section is none of its pieces, and one repeated, by its number or, with none, its text, counts once.
    `pieces`, which counts every one anywhere, is what holds a plan from its planner's approval.

    Returns:
        How many it lists; 0 for a plan with no such section.
    """
    seen: set[str] = set()
    inside = False
    for b in _parse(text):
        if 0 < b.level <= 2:  # noqa: PLR2004
            inside = b.level == 2 and _SPLIT.match(b.texts[0]) is not None  # noqa: PLR2004
        elif inside and b.level == 3 and _PIECE.match(b.texts[0]):  # noqa: PLR2004
            shown = " ".join(b.texts[0].split()).casefold()
            numbered = _PIECE_NUMBER.match(shown)
            seen.add(numbered.group(1) if numbered is not None else shown)
    return len(seen)


# The characters a block's text fits on a line: a top heading's larger type fits fewer, and an item or a quote is
# indented, an item three characters more for each list it is nested in.
def _width(block: _Block) -> int:
    match block.kind:
        case "table":
            return TABLE_CHARS
        case "h12":
            return LINE_CHARS * 4 // 5
        case "item":
            return LINE_CHARS - 3 - 3 * block.depth
        case "quote":
            return LINE_CHARS - 3
        case _:
            return LINE_CHARS


_FENCE: Final = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([\w+-]*)")
_HEADING: Final = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM: Final = re.compile(r"^(\s*)(?:[-*+]|\d{1,9}[.)])\s+(?:\[[ xX]\]\s+)?(.*)$")
_RULE: Final = re.compile(r"^ {0,3}([-*_])(?:\s*\1){2,}\s*$")
_TABLE_SEPARATOR: Final = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_LINK: Final = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MARKS: Final = re.compile(r"\*\*|__|\*|_|`|~~")
#: A step's or a decision's heading as the planner writes it, `### Step 2: <what it does>`, by its shown text.
_STEP: Final = re.compile(r"Step\b")
#: A piece's heading under `## Split`, `### Piece 2: <what it delivers>`, by its shown text.
_PIECE: Final = re.compile(r"Piece\b")
#: A piece's number in its heading's shown text, casefolded: `piece 2: <what it delivers>`.
_PIECE_NUMBER: Final = re.compile(r"piece\s+0*(\d+)\b")
#: The plan's `## Split` heading, by its shown text.
_SPLIT: Final = re.compile(r"Split\s*$")
_DECISION: Final = re.compile(r"Decision\b")


@dataclass(frozen=True)
class _Block:
    """A block of a plan's Markdown, and its text as the editor shows it."""

    kind: _Kind
    #: A paragraph's or heading's text, an item's, each line of a code block, or each row of a table, its cells joined.
    texts: Sequence[str]
    #: How deep an item's list is nested; 0 for any other block.
    depth: int = 0
    #: A heading's level, 1 to 6; 0 for any other block.
    level: int = 0


def _parse(text: str) -> list[_Block]:
    lines = text.splitlines()
    blocks: list[_Block] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif fence := _FENCE.match(line):
            i = _fenced(lines, i, fence, blocks)
        elif heading := _HEADING.match(line):
            level = len(heading.group(1))
            blocks.append(_Block("h12" if level <= 2 else "h34", [_shown(heading.group(2))], level=level))  # noqa: PLR2004
            i += 1
        elif _RULE.match(line):
            blocks.append(_Block("rule", []))
            i += 1
        elif line.lstrip().startswith("|") and i + 1 < len(lines) and _TABLE_SEPARATOR.match(lines[i + 1]):
            i = _table(lines, i, blocks)
        elif line.lstrip().startswith(">"):
            body: list[str] = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                body.append(lines[i].lstrip()[1:].strip())
                i += 1
            blocks.append(_Block("quote", [_shown(" ".join(body))]))
        elif item := _ITEM.match(line):
            i = _item(lines, i, item, blocks)
        else:
            i = _paragraph(lines, i, blocks)
    return blocks


# A fenced block, from its opening fence to its closing one or the end: a diagram when its language is Mermaid.
def _fenced(lines: Sequence[str], i: int, fence: re.Match[str], blocks: list[_Block]) -> int:
    mark = fence.group(1)
    body: list[str] = []
    i += 1
    while i < len(lines) and not lines[i].strip().startswith(mark):
        body.append(lines[i])
        i += 1
    blocks.append(_Block("diagram" if fence.group(2).lower() == "mermaid" else "code", body or [""]))
    return i + 1


# A table: its head, then each row that starts with a pipe; the separator under the head draws nothing.
def _table(lines: Sequence[str], i: int, blocks: list[_Block]) -> int:
    rows = [lines[i]]
    i += 2
    while i < len(lines) and lines[i].lstrip().startswith("|"):
        rows.append(lines[i])
        i += 1
    blocks.append(_Block("table", [" ".join(_shown(c) for c in r.strip().strip("|").split("|")) for r in rows]))
    return i


# A list item, with the lines that continue it: up to a blank line or the next block's start.
def _item(lines: Sequence[str], i: int, item: re.Match[str], blocks: list[_Block]) -> int:
    body = [item.group(2)]
    i += 1
    while i < len(lines) and lines[i].strip() and not _starts_block(lines[i]):
        body.append(lines[i].strip())
        i += 1
    depth = len(item.group(1).expandtabs(4)) // 2
    blocks.append(_Block("item", [_shown(" ".join(body))], depth=depth))
    return i


# A paragraph: its lines, joined as the editor joins them, up to a blank line or the next block's start.
def _paragraph(lines: Sequence[str], i: int, blocks: list[_Block]) -> int:
    body = [lines[i].strip()]
    i += 1
    while i < len(lines) and lines[i].strip() and not _starts_block(lines[i]) and not _RULE.match(lines[i]):
        body.append(lines[i].strip())
        i += 1
    blocks.append(_Block("para", [_shown(" ".join(body))]))
    return i


def _starts_block(line: str) -> bool:
    return bool(_ITEM.match(line) or _FENCE.match(line) or _HEADING.match(line)) or line.lstrip().startswith(("|", ">"))


# Text as the editor shows it: a link's words without its address, and no emphasis or code marks.
def _shown(text: str) -> str:
    return _MARKS.sub("", _LINK.sub(r"\1", text)).strip()


def _wrap(text: str, width: int) -> int:
    return max(1, math.ceil(len(text) / width))
