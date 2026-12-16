"""The `canopy` console script and `python -m canopy`: `canopy --version` answered without loading the CLI.

Scripts and checks run `canopy --version` to see that canopy starts, such as the install check. The CLI's imports,
click, the config, and pydantic, are most of a start's cost, so the check pays only for an interpreter and a metadata
read. Any other arguments go to `canopy.cli.main`.
"""

import sys

from canopy.infra import distribution


def main() -> int:
    """Print canopy's version for `--version` alone, as click's version option does; otherwise run the CLI.

    Returns:
        The process exit code.
    """
    if sys.argv[1:] == ["--version"]:
        sys.stdout.write(f"canopy {distribution.version()}\n")
        return 0
    # Imported here: it is what `--version` skips.
    from canopy.cli.main import main as run  # noqa: PLC0415

    return run()
