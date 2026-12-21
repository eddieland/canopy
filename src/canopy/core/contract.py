"""The pieces every agent result contract is built from (D026): bounded text, plain URLs, and the result line.

An agent's result is untrusted, so every field of a contract is bounded and validated before anything reads it. A result
that does not validate is no result: each caller decides what that run's status becomes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from typing import Final, cast, get_args

from pydantic import AfterValidator, BaseModel, ValidationError

#: A PR's title, as a worker or a reviewer reports it: GitHub's own limit.
MAX_PR_TITLE: Final = 256
#: How many closing brackets `last_line` adds to or drops from a result line that is not JSON: a slip's worth, so a
#: line wrong in more than its closing is still no result.
MAX_REPAIRS: Final = 3
#: The most characters `rejection` says of why a result line was refused: a line of a note, not the result.
MAX_REJECTION: Final = 200

_CLOSERS: Final = {"{": "}", "[": "]"}
#: A JSON string, captured so that splitting a line on it keeps it.
_STRING: Final = re.compile(r'("(?:[^"\\]|\\.)*")')


def bounded(limit: int) -> AfterValidator:
    """Cut a string to at most `limit` characters, marking the cut with "...".

    Returns:
        A validator that keeps a string within `limit` unchanged and ends a longer one in "...".
    """
    return AfterValidator(lambda v: cut(v, limit))


def cut(value: str, limit: int) -> str:
    """Cut `value` to at most `limit` characters, marking the cut with "..." as `bounded` does.

    Returns:
        `value`, unchanged within `limit`.
    """
    return value if len(value) <= limit else value[: limit - 3] + "..."


def _one_line(value: str) -> str:
    return " ".join(value.split())


# Every run of whitespace, line breaks included, becomes one space.
one_line = AfterValidator(_one_line)


def plain_url(value: str, limit: int) -> bool:
    """Whether `value` is a plain `https://` URL of at most `limit` characters, with no whitespace.

    Returns:
        True when `value` starts with `https://`, fits in `limit`, and has no whitespace.
    """
    return value.startswith("https://") and len(value) <= limit and not any(c.isspace() for c in value)


def url(limit: int) -> AfterValidator:
    """Refuse a string that is not a plain `https://` URL of at most `limit` characters.

    Returns:
        A validator that passes a plain URL through unchanged and raises `ValueError` on anything else, which pydantic
        reports as a validation error.
    """

    def check(value: str) -> str:
        if not plain_url(value, limit):
            raise ValueError(f"must be a plain https:// URL of at most {limit} characters")
        return value

    return AfterValidator(check)


def last_line[M: BaseModel](model: type[M], text: str) -> M | None:
    """Parse the last line of `text` that starts with `{` as `model`. None if there is none or it is invalid.

    Lines after it that are not JSON objects, such as a runtime plugin's notices, are passed over (DESIGN §13). An
    invalid object is not: a result the agent got wrong is no result, never an earlier line's. One slip is repaired: a
    line that is not JSON only for its closing brackets is read with them put right.

    Returns:
        The validated result, or None when no line starts with `{` or the last one does not validate as `model`.
    """
    line = _result_line(text)
    if line is None:
        return None
    return stored(model, line if _is_json(line) else _rebalanced(line))


def rejection[M: BaseModel](model: type[M], text: str) -> str | None:
    """Why the result line `last_line` reads of `text` is no `model`: the first field it fails, and the rule.

    It names the field's path and the rule, as `findings[1].id: contains characters not allowed in finding ids`, never
    the value, the agent's untrusted text, and is cut to `MAX_REJECTION` characters, so a note can say it.

    Returns:
        Why, or None when `text` has no result line, or its line validates.
    """
    line = _result_line(text)
    if line is None:
        return None
    read = line if _is_json(line) else _rebalanced(line)
    if read is None:
        return "not valid JSON"
    try:
        model.model_validate_json(read)
    except ValidationError as e:
        return _why(e, _field_names(model))
    return None


def stored[M: BaseModel](model: type[M], result_json: object) -> M | None:
    """Read a result the journal stored as `model`. None if there is none: the run ended without a valid result.

    Returns:
        The validated result, or None when `result_json` is not a non-empty string or does not validate as `model`.
    """
    if not isinstance(result_json, str) or not result_json:
        return None
    try:
        return model.model_validate_json(result_json)
    except ValidationError:
        return None


def stored_object(result_json: str | None) -> dict[str, object]:
    """A run's stored result as an object; {} when it has none or it does not parse. Its values are still untrusted.

    Returns:
        The parsed object with its keys as strings, or {} when `result_json` is empty, not JSON, or not an object.
    """
    if not result_json:
        return {}
    try:
        parsed: object = json.loads(result_json)
    except json.JSONDecodeError:
        return {}
    return {str(k): v for k, v in cast("dict[object, object]", parsed).items()} if isinstance(parsed, dict) else {}


def stored_note(result: Mapping[str, object]) -> str:
    """What a stored result says about its run: the harness's note when it wrote one, else the agent's summary.

    An old triage's summary is its reason (M55).

    Returns:
        The note or summary as text, still untrusted and not cut, or "" when the result has neither.
    """
    return str(result.get("harness") or result.get("summary") or result.get("reason") or "")


def stored_prs(result: Mapping[str, object]) -> list[str]:
    """The PRs a stored result names, each a plain printable https:// URL; anything else is left out.

    Returns:
        The values of `prs` when it is an object, otherwise `pr` alone, keeping only the plain URLs among them.
    """
    prs = result.get("prs")
    urls = list(cast("dict[str, object]", prs).values()) if isinstance(prs, dict) else [result.get("pr")]
    return [u for u in urls if isinstance(u, str) and u.startswith("https://") and u.isprintable() and " " not in u]


def _why(error: ValidationError, names: AbstractSet[str]) -> str:
    """The first of `error`'s faults as `rejection` says it, with how many more there are.

    A part of its path that is none of the model's field names, `names`, is a key the result chose, such as one a model
    that forbids extra keys refuses, so it is named `?`.

    Returns:
        The field's path and the rule, cut to `MAX_REJECTION` characters.
    """
    faults = error.errors(include_url=False, include_context=False, include_input=False)
    first = faults[0]
    path = "".join(
        f"[{part}]" if isinstance(part, int) else f".{part if part in names else '?'}" for part in first["loc"]
    )
    rule = first["msg"].removeprefix("Value error, ")
    said = f"{path.removeprefix('.')}: {rule}" if path else rule
    more = f" (and {len(faults) - 1} more)" if len(faults) > 1 else ""
    whole = said + more
    return whole if len(whole) <= MAX_REJECTION else whole[: MAX_REJECTION - 3] + "..."


def _field_names(model: type[BaseModel]) -> frozenset[str]:
    """Every field name of `model` and of the models its fields hold, in a list, a union, or as they are.

    Returns:
        The names, as a fault's path spells them.
    """
    names: set[str] = set()
    seen: set[type[BaseModel]] = set()
    todo: list[type[BaseModel]] = [model]
    while todo:
        found = todo.pop()
        if found in seen:
            continue
        seen.add(found)
        for name, field in found.model_fields.items():
            names.add(field.alias or name)
            todo.extend(_models_in(field.annotation))
    return frozenset(names)


def _models_in(annotation: object) -> list[type[BaseModel]]:
    """The models an annotation names, itself or inside it, as `list[Finding]` names `Finding`.

    Returns:
        Each model, in the order the annotation names them.
    """
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for arg in get_args(annotation) for m in _models_in(arg)]


def _result_line(text: str) -> str | None:
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith("{")]
    return lines[-1] if lines else None


def _is_json(line: str) -> bool:
    try:
        json.loads(line)
    except ValueError:
        return False
    return True


def _rebalanced(line: str) -> str | None:
    """Return `line` with its closing brackets matched to the ones it opens, or None when that is not its only fault.

    A bracket left open is closed before the closer that skips it or at the line's end, and a closer nothing opened is
    dropped. Only brackets outside strings change, at most `MAX_REPAIRS` of them, and only in a line that ends with
    one, so no value is made up and a line cut short stays no result.
    """
    if not line.endswith(("}", "]")):
        return None
    out: list[str] = []
    opened: list[str] = []
    changed = 0
    # Every second piece is a string, kept as it is.
    for i, piece in enumerate(_STRING.split(line)):
        if i % 2:
            out.append(piece)
        elif '"' in piece:
            # A string never closed.
            return None
        else:
            changed += sum(_place(char, opened, out) for char in piece)
    changed += len(opened)
    out.extend(reversed(opened))
    return "".join(out) if 0 < changed <= MAX_REPAIRS else None


def _place(char: str, opened: list[str], out: list[str]) -> int:
    """Add `char`, from outside a string, to `out`, with `opened` the closers still owed, the innermost last.

    Returns:
        How many closing brackets it added or dropped to keep them matched.
    """
    if char in _CLOSERS:
        opened.append(_CLOSERS[char])
    elif char in "}]":
        if char not in opened:
            return 1
        skipped = len(opened) - 1 - opened[::-1].index(char)
        added = opened[skipped + 1 :][::-1]
        del opened[skipped:]
        out.extend(added)
        out.append(char)
        return len(added)
    out.append(char)
    return 0
