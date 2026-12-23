"""What the tests of briefs share: a small one, whole and as its agent reports it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from canopy.briefs import result, second

#: What the brief's one fact quotes, and the file it is in.
QUOTE: Final = "RETRIES = 3"
#: An experiment as an agent reports one.
EXPERIMENT: Final = {
    "do": "Run the import twice on a copy.",
    "effort": "10 minutes",
    "settles": "Same rows: fine. Twice as many: it is not.",
}


def source(at: str = "app.py:1", quote: str = QUOTE, kind: str = "code") -> dict[str, Any]:
    """A source as an agent reports one."""
    return {"kind": kind, "at": at, "quote": quote}


def conflict(**changes: object) -> dict[str, Any]:
    """A place where a document and the code disagree, as an agent reports one, with `changes` to its fields."""
    return {
        "text": "The design says a failed call is dropped; the code tries it again.",
        "basis": "inferred",
        "because": "The constant bounds the loop around the call.",
        "sources": [source("design.md:2", "never tries again", "document"), source()],
        "so": "A slow service is asked three times as often as planned.",
        **changes,
    }


def report(**changes: object) -> dict[str, Any]:
    """A done brief as its agent reports it, one item to a section, with `changes` to its fields."""
    return {
        "status": "done",
        "summary": "A small importer. What would sink it is an import that runs twice.",
        "works": [{"text": "It tries each call three times.", "basis": "fact", "sources": [source()]}],
        "depends": [
            {"name": "The rates service", "text": "Rates come from it.", "basis": "guess", "because": "Its name."},
        ],
        "assumptions": [
            {
                "text": "An import can run twice.",
                "basis": "guess",
                "because": "Nothing keys a row.",
                "if_wrong": "Rows are doubled.",
                "experiment": EXPERIMENT,
                "detail": "Looked at every insert.\n\nNone has a key.",
            },
        ],
        "unknowns": [{"text": "Who is told when it fails?", "looked": "The README.", "experiment": EXPERIMENT}],
        "launch": [
            {
                "text": "The first import is slow.",
                "basis": "guess",
                "because": "It has no batches.",
                "notice": "Nothing would show it.",
                "experiment": EXPERIMENT,
            },
        ],
        "questions": [{"text": "May an import run twice?", "whom": "The importer's owner", "about": ["A1"]}],
        "unread": "The deploy scripts, which are in another repository.",
        **changes,
    }


def reading(brief: Mapping[str, Any] | None = None, **changes: Mapping[str, object]) -> dict[str, Any]:
    """A done second reading of `brief`, by default `report()`: everything holds, but for `changes`, by item."""
    given = second.given(result.Report.model_validate(brief or report()))
    verdicts = [
        {
            "item": ref,
            "verdict": "holds",
            **({"basis": given.items[ref]["basis"]} if "basis" in given.items.get(ref, {}) else {}),
            **changes.get(ref, {}),
        }
        for ref in given.named()
    ]
    return {"status": "done", "verdicts": verdicts}


def objection(at: str = "app.py:1", quote: str = QUOTE, kind: str = "code") -> dict[str, Any]:
    """What a second reader says of something that says too much."""
    return {"verdict": "overstated", "why": "Only a timeout is tried again.", "sources": [source(at, quote, kind)]}
