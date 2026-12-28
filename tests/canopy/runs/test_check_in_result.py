"""The optional task result is checked both in the tool and on the events the harness reads."""

from collections.abc import Mapping
from pathlib import Path
from typing import Final
from unittest import mock

import pytest
from pydantic import ValidationError

from canopy.core import db, run_result
from canopy.runs import check_in_result as result
from canopy.runs import follow_ups, task_run
from canopy.runtime.report import Called
from tests.conftest import git

ASKED: Final = task_run.CONTRACT.asked([result.GROUP, follow_ups.GROUP])
REQUEST: Final = {"by": "2026-12-28T00:03:00+02:00", "next": "Compare errors."}
WAIT: Final = {"status": "waiting", "summary": "Rollout 91", "check_in": REQUEST}
NOW: Final = "2026-12-27T22:00:00.000Z"


def test_only_a_permitted_task_can_report_waiting() -> None:
    call = Called("canopy_run_result", completed=True, input=WAIT)
    plain = task_run.CONTRACT.asked()
    assert result.GROUP not in plain.input().model_fields
    assert run_result.read_call(call, plain, server="canopy_run") is None
    assert run_result.read_call(call, ASKED, server="canopy_run")
    assert db.format_time(result.instant(REQUEST["by"])) == "2026-12-27T22:03:00.000Z"
    assert ASKED.input().model_validate({"status": "blocked", "question": "Where?"})


@pytest.mark.parametrize(
    "change",
    [
        {"status": "done"},
        {"question": None},
        {"created": []},
        {"command": "start"},
        {"check_in": None},
        {"summary": " "},
        {"summary": "a" * 241},
        {"summary": "line\nbreak"},
        *({"check_in": {**REQUEST, "next": word}} for word in ("", "a" * 241, "bad\x1b")),
        *(
            {"check_in": {**REQUEST, "by": stamp}}
            for stamp in (
                "+15m",
                "2026-12-28T00:03:00",
                "2026-12-28T00:03:00-00:00",
                "2026-12-28T00:03:00+00:60",
                "2026-02-29T00:00:00Z",
                "2026-12-28 00:03:00Z",
            )
        ),
        {"check_in": {**REQUEST, "on": "finished"}},
    ],
)
def test_a_bad_request_buys_nothing(change: Mapping[str, object]) -> None:
    with pytest.raises(ValidationError):
        ASKED.input().model_validate({**WAIT, **change})


def test_the_tool_checks_the_window_warning_and_loose_edits(tmp_path: Path) -> None:
    git("init", cwd=tmp_path)
    env = {result.SLOT: str(tmp_path), result.WARNING: str(int(db.parse_time(NOW).timestamp()) + 60)}
    with mock.patch.object(db, "now", autospec=True, return_value=NOW):
        wait = ASKED.input().model_validate(WAIT)
        assert result.check(wait, env) is None
        assert result.check(wait, {**env, result.WARNING: "0"})
        for by, accepted in (
            ("2026-12-27T22:02:59Z", False),
            ("2026-12-28T22:00:00Z", True),
            ("2026-12-28T22:00:01Z", False),
        ):
            report = ASKED.input().model_validate({**WAIT, "check_in": {**REQUEST, "by": by}})
            assert (result.check(report, env) is None) == accepted
        (tmp_path / "loose").write_text("new")
        assert result.check(wait, env)
        git("add", "loose", cwd=tmp_path)
        assert result.check(wait, env)
