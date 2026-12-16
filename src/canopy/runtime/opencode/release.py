"""Which release of OpenCode 1 is installed (DESIGN §13), as `opencode --version` prints it, for `canopy doctor`.

OpenCode 1 is deprecated, so canopy asks no release of it: any that prints its version passes.
"""

from __future__ import annotations

import re
from typing import Final

#: The words that print the installed release: its version alone, `1.19.3`.
ARGV: Final = ("opencode", "--version")
#: The oldest release canopy runs, or None when any will do.
LEAST: Final[tuple[int, int, int] | None] = None
#: What installs a release canopy runs.
UPGRADE: Final = "install OpenCode 2.1.4 or later and remove `version = 1` from [runtime]"
#: A release, as the first `major.minor.patch` printed.
_RELEASE_RE: Final = re.compile(r"\b(\d+)\.(\d+)\.(\d+)\b")


def parse(printed: str) -> tuple[int, int, int] | None:
    """Read the release `opencode --version` printed in `printed`.

    Returns:
        Its major, minor, and patch numbers, or None when it printed none.
    """
    found = _RELEASE_RE.search(printed)
    return (int(found[1]), int(found[2]), int(found[3])) if found is not None else None
