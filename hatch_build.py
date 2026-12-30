"""Builds the web UI into canopy's wheel (D079), so an installed canopy always has it.

The wheel carries ui/dist as `canopy/_data/ui`, where canopy.infra.resources finds it. When node meets the
`engines.node` floor of ui/package.json, the hook builds it first (`pnpm install --frozen-lockfile`, then `pnpm build`),
with the pnpm that `packageManager` names there: the one on PATH, or else one that npm fetches for the build. Without
either it bundles an existing ui/dist, and fails the build if there is none: a wheel without the UI is never built. So
an install from git needs Node. Editable installs skip all of this: they read ui/dist from the checkout.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class UIBuildHook(BuildHookInterface):
    """Build ui/ with pnpm and force-include the result in the wheel."""

    PLUGIN_NAME = "canopy-ui"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Run before the wheel is assembled.

        Raises:
            RuntimeError: ui/dist/index.html is missing after the build, or with no usable pnpm to build it.
        """
        if self.target_name != "wheel" or version == "editable":
            return
        ui = Path(self.root) / "ui"
        index = ui / "dist" / "index.html"
        package = json.loads((ui / "package.json").read_text())
        engines = package["engines"]["node"]
        pnpm, why = _usable_pnpm(ui, engines, package["packageManager"])
        if pnpm is not None:
            # Always, since it is quick when nothing is missing: uv reuses its git checkout, where an interrupted
            # install, or npm's from an older commit, may have left a node_modules. With CI set, pnpm replaces that
            # without asking.
            env = {**os.environ, "CI": "true"}
            subprocess.run([*pnpm, "install", "--frozen-lockfile"], cwd=ui, env=env, check=True)
            subprocess.run([*pnpm, "build"], cwd=ui, check=True)
        if not index.is_file():
            msg = (
                f"canopy: cannot build the web UI: {why}. Install node {engines} (with nvm: `nvm install 22`) and"
                " retry."
            )
            raise RuntimeError(msg)
        build_data["force_include"][str(ui / "dist")] = "canopy/_data/ui"


def _usable_pnpm(ui: Path, engines: str, pin: str) -> tuple[list[str] | None, str]:
    """Return the command that runs the pnpm `pin` names, else None and why not.

    `pin` is package.json's packageManager, `engines` its engines.node, a floor that node must meet. A machine without
    that pnpm needs only npm, which comes with node and fetches it for this build, installing nothing.
    """
    node = shutil.which("node")
    if node is None:
        return None, "node is not on PATH"
    floor = re.fullmatch(r">=\s*(\d+)(?:\.(\d+))?", engines.strip())
    if floor is not None:
        found = subprocess.run([node, "--version"], capture_output=True, text=True, check=True).stdout.strip()
        have = tuple(int(part) for part in re.findall(r"\d+", found)[:2])
        need = (int(floor[1]), int(floor[2] or 0))
        if have < need:
            return None, f"node {found} is older than the {need[0]}.{need[1]} it needs"
    spec = pin.partition("+")[0]
    pnpm = shutil.which("pnpm")
    if pnpm is not None:
        # In ui/, where a recent pnpm, or corepack in its place, switches to the version packageManager names.
        found = subprocess.run([pnpm, "--version"], cwd=ui, capture_output=True, text=True, check=False).stdout.strip()
        if f"pnpm@{found}" == spec:
            return [pnpm], ""
    npm = shutil.which("npm")
    if npm is None:
        return None, f"neither {spec} nor npm, which would fetch it, is on PATH"
    return [npm, "exec", "--yes", f"--package={spec}", "--", "pnpm"], ""
