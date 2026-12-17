"""Tests for the headers file a hosted telemetry backend's credential is read from."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Final

import pytest

from canopy.infra import otlp_headers

if TYPE_CHECKING:
    from pathlib import Path

#: A value no error may quote: it stands for the secret.
SECRET: Final = "s3cr3t-value"  # noqa: S105  (a stand-in, sent nowhere)


def written(tmp_path: Path, text: str | bytes, mode: int = 0o600) -> Path:
    """`text` in a headers file in `tmp_path`, with `mode`."""
    path = tmp_path / otlp_headers.FILE_NAME
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def test_no_file_is_no_headers(tmp_path: Path) -> None:
    assert otlp_headers.read(tmp_path / otlp_headers.FILE_NAME) == {}


def test_pairs_are_read_as_otel_exporter_otlp_headers_spells_them_by_commas_or_lines(tmp_path: Path) -> None:
    path = written(tmp_path, "x-honeycomb-team=abc,\n Authorization = Basic%20dXNlcjpwdw%3D%3D \n\nx-scope-orgid=1=2\n")
    assert otlp_headers.read(path) == {
        "x-honeycomb-team": "abc",
        "Authorization": "Basic dXNlcjpwdw==",
        "x-scope-orgid": "1=2",
    }


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (f"no-equals-{SECRET}", r"pair 1 of .* is not `name=value`"),
        (f"a=1\nbad name={SECRET}", r"pair 2 of .* is not `name=value`"),
        (f"Content-Type={SECRET}", r"sets Content-Type, which canopy sets itself"),
        (f"host={SECRET}", r"sets host, which canopy sets itself"),
        (f"x-key=1,X-Key={SECRET}", r"names X-Key again"),
        ("x-key=", r"empty or not one line"),
        (f"x-key={SECRET}%0D%0AInjected: 1", r"empty or not one line"),
        (f"x-key=\u201c{SECRET}\u201d", r"empty or not one line of printable ASCII"),
        (f"x-key={SECRET}%E2%80%9C", r"empty or not one line of printable ASCII"),
    ],
)
def test_a_pair_that_is_no_header_the_post_may_carry_is_refused_without_quoting_it(
    tmp_path: Path,
    text: str,
    error: str,
) -> None:
    with pytest.raises(otlp_headers.HeadersError, match=error) as raised:
        otlp_headers.read(written(tmp_path, text))
    assert SECRET not in str(raised.value)


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620])
def test_a_file_others_may_read_or_write_is_refused(tmp_path: Path, mode: int) -> None:
    with pytest.raises(otlp_headers.HeadersError, match="chmod 600"):
        otlp_headers.read(written(tmp_path, f"x-key={SECRET}", mode))


def test_a_symlink_or_a_directory_is_refused(tmp_path: Path) -> None:
    real = written(tmp_path, f"x-key={SECRET}")
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(otlp_headers.HeadersError, match="not a regular file"):
        otlp_headers.read(link)
    with pytest.raises(otlp_headers.HeadersError, match="not a regular file"):
        otlp_headers.read(tmp_path)


def test_a_file_too_long_or_not_utf8_is_refused(tmp_path: Path) -> None:
    with pytest.raises(otlp_headers.HeadersError, match="longer than"):
        otlp_headers.read(written(tmp_path, "x" * (otlp_headers.MAX_BYTES + 1)))
    with pytest.raises(otlp_headers.HeadersError, match="not UTF-8"):
        otlp_headers.read(written(tmp_path, b"x-key=\xff"))


def test_a_file_that_cannot_be_opened_is_refused(tmp_path: Path) -> None:
    path = written(tmp_path, f"x-key={SECRET}", 0o000)
    if os.access(path, os.R_OK):
        pytest.skip("this user reads any file, as root does")
    with pytest.raises(otlp_headers.HeadersError, match="cannot read"):
        otlp_headers.read(path)
