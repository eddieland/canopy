"""A private standalone store for one permitted task, never a copy of the operator's database (DESIGN §50).

Only use OPENCODE_DB where login does not depend on the shared store. Give a returning process a new,
unpublished database name by moving the closed file, and check its entire contents under that name. No other
canopy launch knows this name. Like unsandboxed runs themselves this trusts the local account (TRUST_MODEL T4).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Final

from canopy.runtime.opencode2 import definitions, project_config, servers, sessions

if TYPE_CHECKING:
    from collections.abc import Mapping

DATABASE: Final = "OPENCODE_DB"
RELEASE: Final = "2.6.7"
_MAX_BYTES: Final = 32 * 1024 * 1024
_KEYS: Final = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "google": "GOOGLE_GENERATIVE_AI_API_KEY"}


def identity(slot: Path, model: str, env: Mapping[str, str]) -> str | None:
    """Return a digest of the launch context outside canopy's snapshot, or None for a nonportable provider or store."""
    if DATABASE in os.environ or "OPENCODE_CONFIG" in os.environ or "OPENCODE_PERMISSION" in os.environ:
        return None
    executable = shutil.which("opencode")
    if not executable or sessions.private_root().resolve() != sessions.private_root():
        return None
    binary = Path(executable).resolve()
    info = binary.stat()
    identity = hashlib.sha256()
    for value in (
        str(binary),
        str((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)),
        str(sessions.private_root()),
        str(Path.home()),
        _environment(),
        str(slot.resolve()),
        env.get(servers.INLINE_CONFIG_ENV, ""),
        model,
    ):
        identity.update(value.encode() + b"\0")
    provider = _provider(model.partition("/")[0])
    if provider is None:
        return None
    identity.update(provider.encode())
    return _instructions(slot, identity.hexdigest())


def _environment() -> str:
    # In particular a provider or endpoint redirect must not receive old answers. Keep only a digest.
    relevant = {
        k: v
        for k, v in os.environ.items()
        if k.startswith(("OPENCODE_", "ANTHROPIC_", "OPENAI_", "GOOGLE_"))
        or k.endswith(("_API_KEY", "_BASE_URL", "_API_URL"))
    }
    return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()


def _instructions(slot: Path, context: str) -> str | None:
    identity = hashlib.sha256(context.encode())
    for directory in (slot, *slot.parents):
        if (directory / project_config.CONFIG_DIR).exists():
            return None
        for path in directory.iterdir():
            if path.name.lower() in project_config.READ_NAMES:
                if path.suffix.lower() != ".md" or path.is_symlink():
                    return None
                identity.update(str(path).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return identity.hexdigest()


def _provider(provider: str) -> str | None:
    identity = hashlib.sha256()
    portable = bool(os.environ.get(_KEYS.get(provider, "")))
    for path in definitions.links().values():
        if path.is_file():
            data = path.read_bytes()
            settings = json.loads(data)
            if not isinstance(settings, dict) or settings.keys() - {"$schema", "provider", "model", "small_model"}:
                return None
            if "{env:" in json.dumps(settings) or "{file:" in json.dumps(settings):
                return None
            identity.update(data)
            try:
                key = settings.get("provider", {}).get(provider, {}).get("options", {}).get("apiKey")
            except AttributeError:
                return None
            if isinstance(key, str) and key and "{" not in key:
                portable = True
    return identity.hexdigest() if portable else None


def allocate() -> str:
    """Return a unique name in the operator's private runtime data, beneath a mode 0700 directory."""
    root = sessions.private_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = secrets.token_hex(16)
    (root / name).mkdir(mode=0o700)
    return name


def path(name: str) -> Path:
    """Return a private store's path from its harness-generated name."""
    return sessions.private_root() / name / "task.db"


def seal(name: str) -> str | None:
    """Return the closed database's digest, or None when the file alone cannot prove its contents."""
    file = path(name)
    if file.resolve() != file or not file.is_file() or file.parent.stat().st_mode & 0o077:
        return None
    if file.stat().st_nlink != 1 or file.stat().st_size > _MAX_BYTES:
        return None
    for suffix in ("-wal", "-journal"):
        side = file.with_name(file.name + suffix)
        if side.exists() and side.stat().st_size:
            return None
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def take(name: str, digest: str) -> str | None:
    """Return the name only the next standalone launch will use, after checking the store in its new location."""
    if seal(name) != digest:
        return None
    new = allocate()
    path(name).rename(path(new))
    with contextlib.suppress(OSError):
        path(name).parent.rmdir()
    return new if seal(new) == digest and not path(name).exists() else None
