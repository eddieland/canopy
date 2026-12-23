"""A brief as the operator reads it (DESIGN §49): the whole in ten minutes, one item in depth when they ask.

Every word but canopy's own headings is the agent's or its sources', so untrusted: it is plain text with each character
that hides text named, and the only addresses set apart as links are those canopy made from the repository's URL.
"""

from __future__ import annotations

import textwrap
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Final

from canopy.briefs import result, second, sources
from canopy.briefs.kept import Brief, Mark, Quote, Status
from canopy.core.memory_text import visible
from canopy.core.workspace import github_lines_url

#: Words a minute, slow for prose, for a page about something its reader does not know (`result.MAX_WORDS`).
_WORDS_A_MINUTE: Final = 200
_WIDTH: Final = 100
_INDENT: Final = "      "


def page(brief: Brief) -> list[str]:
    """The whole brief, but what each item says in depth.

    Returns:
        Its lines, without line ends: what it was written from, the summary, and each section.
    """
    head = [f"Brief {brief.number}: {brief.repo} at {brief.commit[:12]} ({brief.branch}), {brief.started_at[:10]}"]
    head.extend(_wrap(f"About: {brief.about}") if brief.about else [])
    head.extend([f"Tickets: {', '.join(brief.tickets)}"] if brief.tickets else [])
    head.extend([f"Documents: {', '.join(map(visible, brief.documents))}"] if brief.documents else [])
    report = brief.report
    if report is None or report.status != "done":
        said = [
            *(["", *_wrap(report.summary)] if report is not None else []),
            *(["", *_wrap(brief.note)] if brief.note else []),
        ]
        return [*head, "", f"No brief: its run ended {brief.status}.", *said]
    marks = brief.marks()
    lines = [*head, "", *_wrap(report.summary)]
    # Straight under the summary, which most people act on, and before any item.
    for ref, said in second.given(report).summary.items():
        if objection := _objection(brief, ref):
            lines.extend(("", *_wrap(f'"{said}" {objection}', first="  ", rest="  ")))
    lines.extend(("", *_wrap(_standing(brief, marks.values()))))
    named = dict(result.items(report))
    for letter, title in _SECTIONS:
        found = [(ref, item) for ref, item in named.items() if ref.startswith(letter)]
        if found:
            lines.extend(("", title))
            for ref, item in found:
                lines.extend(_item(brief, ref, item, marks.get(ref)))
    lines.extend(("", "QUESTIONS FOR THE OWNERS"))
    for number, question in enumerate(report.questions, 1):
        about = f" ({', '.join(question.about)})" if question.about else ""
        lines.extend(_wrap(f"{question.whom}: {question.text}{about}", first=f"  Q{number}  ", rest=_INDENT))
        if objection := _objection(brief, f"Q{number}"):
            lines.extend(_wrap(objection, first=_INDENT, rest=_INDENT + "  "))
    lines.extend(("", "NOT READ", *_wrap(report.unread, first="  ", rest="  ")))
    lines.extend(
        ("", *_wrap(f"`canopy brief show {brief.number} A1` shows an item in depth, each quote whole with its link.")),
    )
    return lines


def item(brief: Brief, ref: str) -> list[str] | None:
    """One item in depth: all the brief says of it, every quote whole, and what canopy found of each.

    Returns:
        Its lines, or None when the brief has no item of that name.
    """
    found = dict(result.items(brief.report)).get(ref) if brief.report is not None else None
    if found is None:
        return None
    lines = _item(brief, ref, found, brief.marks().get(ref), quotes=False)
    if isinstance(found, result.Claim):
        for source, quote in _quotes(brief, ref):
            lines.extend(("", f"  {source.kind} {visible(source.at)}: {_said(quote)}"))
            lines.extend(_wrap(f'"{source.quote}"', first="    ", rest="    "))
            lines.extend([f"    {url}"] if (url := _url(brief, source)) else [])
    for reason in verdict.sources if (verdict := brief.verdicts().get(ref)) is not None else ():
        lines.extend(("", f"  the second reader quotes {reason.kind} {visible(reason.at)}: quote found there"))
        lines.extend(_wrap(f'"{reason.quote}"', first="    ", rest="    "))
        lines.extend([f"    {url}"] if (url := _url(brief, reason)) else [])
    if found.detail:
        lines.append("")
        for paragraph in found.detail.split("\n"):
            lines.extend(_wrap(paragraph, first="  ", rest="  ") if paragraph.strip() else [""])
    return lines


#: What the second reader's verdict is called beside its reason, and how the verdicts are counted.
_SAID: Final[Mapping[second.Holds, str]] = {
    "holds": "it holds, with less behind it",
    "overstated": "it says too much",
    "wrong": "it is wrong",
    "cannot tell": "nothing it could read settles it",
}
_COUNTED: Final[Sequence[tuple[second.Holds, str]]] = (
    ("holds", "hold"),
    ("overstated", "say too much"),
    ("wrong", "wrong"),
    ("cannot tell", "it could not settle"),
)
#: Each section's letter and heading, in the order the page shows them.
_SECTIONS: Final = (
    ("W", "HOW IT WORKS"),
    ("C", "WHERE THE DOCUMENTS AND THE CODE DISAGREE"),
    ("A", "RISKIEST ASSUMPTIONS, WORST FIRST"),
    ("L", "WHAT COULD GO WRONG AT LAUNCH"),
    ("U", "WHAT IS NOT KNOWN"),
    ("D", "WHO AND WHAT IT DEPENDS ON"),
)


def _standing(brief: Brief, marks: Iterable[Mark]) -> str:
    """How far the page is to be believed, and how long it takes to read.

    Returns:
        One paragraph.
    """
    counts = Counter(marks)
    said = ", ".join(f"{counts[mark]} marked {mark.value}" for mark in Mark if counts[mark])
    words = result.words(brief.report) if brief.report is not None else 0
    words += sum(result.words(verdict.why) for verdict in brief.verdicts().values())
    minutes = max(1, round(words / _WORDS_A_MINUTE))
    return (
        f"About {minutes} minute{'s' * (minutes != 1)} to read. Claims: {said}. canopy found the words quoted for "
        "each fact, and for what is inferred, where the brief says they are; that they bear the claim out is the "
        "agent's word, and so is what follows from a claim: think an experiment through before you run it."
        f"{_second_reader(brief)}"
    )


def _second_reader(brief: Brief) -> str:
    """What a second reader made of the brief as a whole, if one was asked.

    Returns:
        A sentence or two, after a space; "" when none was asked.
    """
    found = brief.second_reading
    if found is None:
        return ""
    if found.status is not Status.DONE:
        return f" A second reader was to check it, and its run ended {found.status}, so nobody has: {found.note}"
    verdicts = brief.verdicts().values()
    counts = Counter(verdict.verdict for verdict in verdicts)
    said = ", ".join(f"{counts[held]} {words}" for held, words in _COUNTED if counts[held])
    return (
        f" A second agent, which did not write it, checked each of its {len(verdicts)} parts: {said}. What it objects "
        "to is said there. It can be wrong too, and may miss what the first missed."
    )


def _objection(brief: Brief, ref: str) -> str:
    """What the second reader says against `ref`, or of the mark it lowered, for the page.

    Returns:
        One paragraph, "" when it holds as it stands.
    """
    verdict = brief.verdicts().get(ref)
    if verdict is None or (verdict.verdict == "holds" and ref not in brief.lowered()):
        return ""
    # Its reason may be the part's own words, whose name the reader has just seen.
    places = ", ".join(dict.fromkeys(reason.at for reason in verdict.sources if reason.at != ref))
    at = f" ({places})" if places else ""
    return f"SECOND READER, {_SAID[verdict.verdict]}: {verdict.why}{at}"


def _item(brief: Brief, ref: str, item: result.Item, mark: Mark | None, *, quotes: bool = True) -> list[str]:
    """An item's lines on the page: the claim and its mark, what follows from it, and with `quotes`, its first quote.

    Returns:
        The lines.
    """
    marked = f" [{mark.value}]" if mark is not None else ""
    name = f"{item.name}: " if isinstance(item, result.Dependency) else ""
    lines = _wrap(f"{name}{item.text}{marked}", first=f"  {ref}  ", rest=_INDENT)

    def add(label: str, text: str) -> None:
        lines.extend(_wrap(f"{label}: {text}", first=_INDENT, rest=_INDENT + "  "))

    if objection := _objection(brief, ref):
        lines.extend(_wrap(objection, first=_INDENT, rest=_INDENT + "  "))
    if isinstance(item, result.Claim) and item.because:
        add("Because", item.because)
    if quotes and isinstance(item, result.Claim):
        found = _quotes(brief, ref)
        shown = 2 if isinstance(item, result.Conflict) else 1
        for source, quote in found[:shown]:
            missing = f" ({_said(quote)})" if quote.check is not sources.Check.FOUND else ""
            add(source.at, f'"{source.quote}"{missing}')
        if more := [source.at for source, _ in found[shown:]]:
            add("Also", ", ".join(more))
    for label, text in _follows(item):
        add(label, text)
    return lines


def _follows(item: result.Item) -> Iterator[tuple[str, str]]:
    """What an item's own kind says after its claim: what follows from it, and what would settle it.

    Yields:
        Each label and its text.
    """
    if isinstance(item, result.Conflict):
        yield "So", item.so
    if isinstance(item, result.Assumption):
        yield "If wrong", item.if_wrong
    if isinstance(item, result.LaunchRisk):
        yield "You would see", item.notice
    if isinstance(item, result.Unknown):
        yield "Looked in", item.looked
    if isinstance(item, result.Assumption | result.LaunchRisk | result.Unknown):
        yield f"To settle it ({item.experiment.effort})", f"{item.experiment.do} {item.experiment.settles}"


def _said(quote: Quote) -> str:
    match quote.check:
        case sources.Check.FOUND:
            return "quote found there"
        case sources.Check.MISSING:
            return f"quote not found: {quote.why}"
        case sources.Check.UNCHECKED:
            return "canopy cannot read it to check"


def _quotes(brief: Brief, ref: str) -> list[tuple[result.Source, Quote]]:
    """The sources `ref` cites, each with what canopy found of its quote.

    Returns:
        The pairs, the deciding source first.
    """
    if brief.report is None:
        return []
    pairs = zip(result.cited(brief.report), brief.quotes, strict=False)
    return [(source, quote) for (cites, source), quote in pairs if cites == ref]


def _url(brief: Brief, source: result.Source | second.Reason) -> str:
    """The page that shows a line of the repository, when its host is one canopy knows the pages of (D115).

    Returns:
        The address, or "" for a source that has none.
    """
    lines = sources.lines_of(source.at) if source.kind == "code" else None
    if lines is None:
        return ""
    return github_lines_url(brief.url, brief.commit, lines.path, lines.first, lines.last)


def _wrap(text: str, *, first: str = "", rest: str = "") -> list[str]:
    """`text`, untrusted, as lines no wider than the page, a long word such as an address left whole.

    Returns:
        The lines, the first after `first` and the others after `rest`.
    """
    return textwrap.wrap(
        visible(" ".join(text.split())),
        _WIDTH,
        initial_indent=first,
        subsequent_indent=rest,
        break_long_words=False,
        break_on_hyphens=False,
    ) or [first.rstrip()]
