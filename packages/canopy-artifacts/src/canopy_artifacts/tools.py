"""The contract's eight tools as the local store answers them: each with its text, and its result beside it.

The tools are the contract's (`contract.tools`), listed as they are. The local store lists each one's result as its
output schema, so what the store returned is validated into it too: the tool's structured content.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

import canopy_mcp
from pydantic import BaseModel, ValidationError

from canopy_artifacts.contract import results, tools

if TYPE_CHECKING:
    from canopy_artifacts.store import Store


@dataclass(frozen=True)
class Answer:
    """What a tool answers with."""

    #: What the store returned, as JSON: the tool's text, as the contract gives it.
    text: str
    #: The same, as its result: the tool's structured content.
    result: BaseModel


class ResultError(Exception):
    """What the store returned is not the result its tool lists: a bug of the store's, not the caller's."""


#: One of the store's tools: called in the store, answering with its text and its result.
type Tool = canopy_mcp.Tool[Store, Answer]


def _answering(found: tools.Tool) -> Tool:
    """Make one of the contract's tools answer with its text and its result: the feed's, one object of its lines.

    Returns:
        The tool, listed as the contract's is.

    Raises:
        ResultError: What the store returned is not the tool's result.
    """

    def call(arguments: Mapping[str, object], store: Store) -> Answer:
        returned = found.call(arguments, store)
        shaped = results.feed_page(returned) if isinstance(returned, list) else returned
        assert found.result is not None  # noqa: S101  (each of the contract's tools has one)
        try:
            return Answer(tools.as_text(returned), found.result.model_validate(shaped))
        except ValidationError as e:
            raise ResultError(f"{found.name} returned what its result does not hold") from e

    return canopy_mcp.Tool(found.name, found.description, found.request, call, found.result, found.hints)


#: The contract's eight.
TOOLS: Final[Sequence[Tool]] = tuple(_answering(found) for found in tools.TOOLS)
