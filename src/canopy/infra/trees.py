"""Removing a directory tree that something made read-only inside, never following a link out of it.

Go's module cache makes its directories read-only, and a copy of a read-only directory keeps its mode, so
`shutil.rmtree` alone cannot empty either: each entry of a directory the operator cannot write fails to go. `remove`
gives such a directory its owner's write permission back and removes the entry again.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


def remove(path: Path) -> None:
    """Remove the directory at `path` and everything in it, a read-only directory inside it included.

    A link inside it goes, never what it names, as with `shutil.rmtree`.

    Raises:
        OSError: something in it could not be removed for any other reason than a read-only directory.
    """
    shutil.rmtree(path, onexc=unlocked)


def unlocked(function: Callable[..., object], path: str, error: BaseException) -> None:
    """Make the directory that holds `path` writable and remove `path` again, when something made it read-only.

    `shutil.rmtree`'s `onexc` handler.

    Raises:
        BaseException: `error`, for any other failure, or when what holds `path` is not a directory.
    """
    if not isinstance(error, PermissionError) or function not in {os.unlink, os.rmdir}:
        raise error
    parent = Path(path).parent
    info = parent.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise error
    parent.chmod(stat.S_IMODE(info.st_mode) | stat.S_IRWXU)
    function(path)
