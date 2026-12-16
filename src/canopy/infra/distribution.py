"""canopy as an installed distribution: the name it installs under, and the version installed."""

from importlib import metadata
from typing import Final

#: canopy's distribution, its name on PyPI and in an install's metadata: `canopy` there is another project (D046).
NAME: Final = "eddieland-canopy"


def version() -> str:
    """Return the version of canopy installed, as its distribution's metadata records it."""
    return metadata.version(NAME)
