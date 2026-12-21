"""The contract's bounds: how long what a caller sends may be, and how much a page of a list or the feed holds."""

from __future__ import annotations

from typing import Final

#: The most characters of an artifact's title, a version's content, and a comment's body.
MAX_TITLE: Final = 200
MAX_CONTENT: Final = 2_000_000
MAX_BODY: Final = 4000
#: The most characters of an anchor's passage: a whole section of a page, as a plan's may be.
MAX_EXACT: Final = 4000
#: The most of the text either side of a passage an anchor keeps.
CONTEXT: Final = 32
#: The most origin pairs an artifact carries, and the most characters of a pair's key and value.
MAX_ORIGIN: Final = 16
MAX_ORIGIN_KEY: Final = 64
MAX_ORIGIN_VALUE: Final = 256
#: How many artifacts a page of `artifact_list` holds, and the most changes a page of `comment_feed` may.
LIST_PAGE: Final = 50
MAX_FEED: Final = 200
