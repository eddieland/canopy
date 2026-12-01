"""Who wrote each file a run changed: the repository's attributes, then canopy's own list, then the map's paths."""

from __future__ import annotations

import pytest

from canopy.core import file_kinds, review_diff, run_changes
from canopy.core.file_kinds import Said
from canopy.core.vocab import FileKind


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("package-lock.json", FileKind.LOCKFILE),
        ("ui/pnpm-lock.yaml", FileKind.LOCKFILE),
        ("services/api/go.sum", FileKind.LOCKFILE),
        ("uv.lock", FileKind.LOCKFILE),
        ("src/__snapshots__/view.test.ts.snap", FileKind.SNAPSHOT),
        ("tests/__snapshots__/test_state.ambr", FileKind.SNAPSHOT),
        ("tests/__snapshots__/page.md", FileKind.SNAPSHOT),
        ("src/Button.snap", FileKind.SNAPSHOT),
        ("api/orders.pb.go", FileKind.GENERATED),
        ("api/orders_pb2.py", FileKind.GENERATED),
        ("web/orders_pb.d.ts", FileKind.GENERATED),
        ("src/client.generated.ts", FileKind.GENERATED),
        ("src/generated.ts", FileKind.HAND),
        ("src/generated/client.ts", FileKind.HAND),
        ("docs/lockfile.md", FileKind.HAND),
        ("package.json", FileKind.HAND),
        ("src/snapshot.py", FileKind.HAND),
    ],
)
def test_canopys_own_list_names_lockfiles_snapshots_and_generated_code(path: str, expected: FileKind) -> None:
    """A file the attributes say nothing of takes the kind canopy's list gives it, and is by hand when it gives none."""
    assert file_kinds.kind(path, Said.NOTHING) is expected


def test_the_attributes_answer_first_and_the_list_names_the_kind_of_a_file_a_tool_wrote() -> None:
    """A file the attributes say a tool wrote is generated, unless the list knows better; one they say not is hand."""
    assert file_kinds.kind("src/models.py", Said.TOOL) is FileKind.GENERATED
    assert file_kinds.kind("yarn.lock", Said.TOOL) is FileKind.LOCKFILE
    assert file_kinds.kind("src/client.generated.ts", Said.HAND) is FileKind.HAND
    assert file_kinds.kind("openapi/spec.yaml", Said.HAND, ["openapi/"]) is FileKind.HAND


def test_the_maps_paths_answer_last() -> None:
    """A path the map names is generated, compared as `high_impact_paths` are; the list still names its own kind."""
    paths = ["openapi/", "src/**/*.api.ts"]
    assert file_kinds.kind("openapi/v1/spec.yaml", Said.NOTHING, paths) is FileKind.GENERATED
    assert file_kinds.kind("src/orders/client.api.ts", Said.NOTHING, paths) is FileKind.GENERATED
    assert file_kinds.kind("openapi.md", Said.NOTHING, paths) is FileKind.HAND
    assert file_kinds.kind("openapi/package-lock.json", Said.NOTHING, paths) is FileKind.LOCKFILE


def attr(path: str, generated: str = "unspecified", vendored: str = "unspecified", diff: str = "unspecified") -> str:
    """What `git check-attr -z` prints of `file_kinds.ATTRIBUTES` for `path`."""
    return "".join(
        f"{path}\0{name}\0{value}\0"
        for name, value in zip(file_kinds.ATTRIBUTES, (generated, vendored, diff), strict=True)
    )


def test_the_attributes_say_a_tool_wrote_a_file_marked_generated_vendored_or_without_a_diff() -> None:
    """`linguist-generated` decides either way; failing it, `linguist-vendored` or `-diff` says a tool wrote it."""
    printed = "".join(
        (
            attr("a", generated="set"),
            attr("b", generated="true"),
            attr("c", generated="unset", vendored="set"),
            attr("d", generated="false", diff="unset"),
            attr("e", vendored="true"),
            attr("f", diff="unset"),
            attr("g", diff="set"),
            attr("h"),
        ),
    )
    assert file_kinds.attributes(printed) == {
        "a": Said.TOOL,
        "b": Said.TOOL,
        "c": Said.HAND,
        "d": Said.HAND,
        "e": Said.TOOL,
        "f": Said.TOOL,
        "g": Said.NOTHING,
        "h": Said.NOTHING,
    }


def test_a_path_whose_attributes_were_cut_short_is_left_out() -> None:
    """A path not named with every attribute, as at the end of output cut off, has no answer."""
    printed = attr("a", generated="set") + attr("b")[:-12]
    assert file_kinds.attributes(printed) == {"a": Said.TOOL}


def test_the_lines_written_by_hand_are_totalled_apart_over_every_file_counted() -> None:
    """The hand totals count every file, those past the bound of the files kept included; a binary file counts none."""
    found = [
        review_diff.Count("package-lock.json", None, 900, 400),
        review_diff.Count("src/app.py", None, 10, 2),
        review_diff.Count("logo.png", None, None, None),
        *(review_diff.Count(f"src/m{n}.py", None, 1, 1) for n in range(review_diff.MAX_FILES)),
    ]
    kinds = [FileKind.LOCKFILE, FileKind.HAND, FileKind.HAND, *[FileKind.HAND] * review_diff.MAX_FILES]
    counted = run_changes.counted(found, kinds)
    assert (counted.lines_added, counted.lines_removed) == (910 + review_diff.MAX_FILES, 402 + review_diff.MAX_FILES)
    assert (counted.hand_added, counted.hand_removed) == (10 + review_diff.MAX_FILES, 2 + review_diff.MAX_FILES)
    assert counted.kinds is not None
    assert len(counted.kinds) == len(counted.files) == review_diff.MAX_FILES
    unclassed = run_changes.counted(found)
    assert (unclassed.kinds, unclassed.hand_added, unclassed.hand_removed) == (None, None, None)
