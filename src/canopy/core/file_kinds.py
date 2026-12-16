"""Who wrote each file a run changed: a person, or a tool, as a lockfile, a snapshot, or generated code (DESIGN §45).

A run's size in lines says little when most of them are a lockfile's, a snapshot's, or a generated client's, which no
plan predicts, so a run's change counts the lines written by hand apart from the total. A file's kind is read in turn
from three places, each answering when it has an answer:

1. The repository's `.gitattributes` at the commit counted to, as `git check-attr` reads them (`ATTRIBUTES`):
   `linguist-generated` set or unset says whether a tool wrote it, and failing that `linguist-vendored` or `-diff`
   says a tool did. A file it says a tool wrote takes the kind canopy's own list gives it, else `generated`.
2. canopy's own list: the common lockfiles, snapshots (`*.snap`, syrupy's `*.ambr`, and anything under a
   `__snapshots__/` directory), protobuf's output, and `*.generated.*`.
3. The map's `generated_paths` for the repository, each compared as `high_impact_paths` are (`path_patterns.covers`).

Anything none names was written by hand. The attributes are the branch's text, so a worker can say its own code was
generated: the kinds measure a run's size for the operator, and gate nothing.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Final

from canopy.core.vocab import FileKind
from canopy.core.path_patterns import covers

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

#: The attributes `git check-attr` is asked for, in the order its output names them for each path.
ATTRIBUTES: Final = ("linguist-generated", "linguist-vendored", "diff")
#: The lockfiles canopy knows by name, wherever in the tree they are.
LOCKFILES: Final = frozenset(
    {
        ".terraform.lock.hcl",
        "bun.lock",
        "bun.lockb",
        "Cargo.lock",
        "composer.lock",
        "deno.lock",
        "flake.lock",
        "Gemfile.lock",
        "go.sum",
        "gradle.lockfile",
        "mix.lock",
        "MODULE.bazel.lock",
        "npm-shrinkwrap.json",
        "package-lock.json",
        "Package.resolved",
        "packages.lock.json",
        "pdm.lock",
        "Pipfile.lock",
        "pnpm-lock.yaml",
        "Podfile.lock",
        "poetry.lock",
        "pubspec.lock",
        "uv.lock",
        "yarn.lock",
    },
)
#: The endings of a snapshot file's name: Jest's and insta's, and syrupy's.
SNAPSHOT_SUFFIXES: Final = (".snap", ".ambr")
#: The directory a snapshot test keeps its snapshots in, wherever in the tree it is.
SNAPSHOT_DIR: Final = "__snapshots__"
#: The endings of the name of a file protobuf's compiler writes, for its common languages.
PROTOBUF_SUFFIXES: Final = (
    ".pb.go",
    ".pb.cc",
    ".pb.h",
    ".pb.swift",
    "_pb2.py",
    "_pb2.pyi",
    "_pb2_grpc.py",
    "_pb.js",
    "_pb.d.ts",
    "_grpc_pb.js",
    "_grpc_pb.d.ts",
)
#: What a file's name holds between dots when a tool wrote it, as `client.generated.ts` does.
GENERATED_PART: Final = "generated"


class Said(Enum):
    """What a file's attributes say of who wrote it."""

    #: A tool did.
    TOOL = "tool"
    #: A person did: `linguist-generated` is unset, or false.
    HAND = "hand"
    #: Nothing either way.
    NOTHING = "nothing"


def kind(path: str, said: Said, generated_paths: Iterable[str] = ()) -> FileKind:
    """Return who wrote the file at `path`, from what its attributes said, canopy's own list, and `generated_paths`.

    Returns:
        The kind the first of the three to answer gives.
    """
    listed = listed_kind(path)
    match said:
        case Said.TOOL:
            return listed or FileKind.GENERATED
        case Said.HAND:
            return FileKind.HAND
        case Said.NOTHING:
            pass
    if listed is not None:
        return listed
    if any(covers(entry, path) for entry in generated_paths):
        return FileKind.GENERATED
    return FileKind.HAND


def listed_kind(path: str) -> FileKind | None:
    """Return the kind canopy's own list gives the file at `path`.

    Returns:
        A lockfile, a snapshot, or generated; None when the list names it not.
    """
    *dirs, name = path.split("/")
    if name in LOCKFILES:
        return FileKind.LOCKFILE
    if name.endswith(SNAPSHOT_SUFFIXES) or SNAPSHOT_DIR in dirs:
        return FileKind.SNAPSHOT
    if name.endswith(PROTOBUF_SUFFIXES) or GENERATED_PART in name.split(".")[1:-1]:
        return FileKind.GENERATED
    return None


def attributes(text: str) -> dict[str, Said]:
    """Read what `git check-attr -z` printed of `ATTRIBUTES`, each entry `path<NUL>attribute<NUL>value<NUL>`.

    Returns:
        What each path's attributes said, for each path every one of `ATTRIBUTES` was printed for.
    """
    fields = text.split("\0")
    values: dict[str, dict[str, str]] = {}
    # What follows the last NUL is an entry cut short, or nothing.
    whole = (len(fields) - 1) // 3 * 3
    for path, attribute, value in zip(fields[0:whole:3], fields[1:whole:3], fields[2:whole:3], strict=True):
        values.setdefault(path, {})[attribute] = value
    return {path: _said(found) for path, found in values.items() if found.keys() >= set(ATTRIBUTES)}


def _said(values: Mapping[str, str]) -> Said:
    # git prints `set`, `unset`, `unspecified`, or the value given; a linguist attribute also takes `true` or `false`.
    generated = values["linguist-generated"]
    if generated in {"set", "true"}:
        return Said.TOOL
    if generated in {"unset", "false"}:
        return Said.HAND
    if values["linguist-vendored"] in {"set", "true"} or values["diff"] == "unset":
        return Said.TOOL
    return Said.NOTHING
