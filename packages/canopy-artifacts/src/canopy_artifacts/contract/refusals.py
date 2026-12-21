"""Why a store refuses a call: a tool error whose text is `{"code": ..., "message": ...}`."""

from __future__ import annotations

from enum import StrEnum


class Code(StrEnum):
    """Why a call is refused, the code its tool error carries."""

    #: No artifact, version, or thread has that id.
    NOT_FOUND = "not_found"
    #: It is in another namespace than the caller's.
    OUT_OF_SCOPE = "out_of_scope"
    #: A title, content, body, anchor, or origin is over its bound.
    TOO_LONG = "too_long"
    #: The anchor's words are not in the artifact's latest version.
    ANCHOR_NOT_FOUND = "anchor_not_found"
    #: The caller may not make this write.
    READ_ONLY = "read_only"
    #: An argument the tool's schema takes, but the store cannot use: a blank body, an unreadable cursor.
    INVALID = "invalid"


class Refused(Exception):  # noqa: N818  (a tool error, not a failure)
    """A call the store refuses, with the code that says why."""

    def __init__(self, code: StrEnum, message: str) -> None:
        """Refuse with `code`, saying why in `message`.

        `code` is a `Code` from each of the contract's tools; a store's own tools may refuse with a code of their own.
        """
        super().__init__(message)
        self.code = code
