"""The mock journal's workers' model trial (DESIGN §13): a ticket in its arm, two in its control, one overridden."""

from canopy.core import trials
from canopy.serve.backend import Backend
from canopy.serve.mock import trials as mock_trials
from tests.canopy.web_helpers import client


def test_the_mock_draws_tickets_into_the_trials_arm_and_its_control_and_overrides_one_after(backend: Backend) -> None:
    c = client(None, backend)

    def worker(key: str) -> tuple[str, str | None, object]:
        found = c.get(f"/api/tickets/{key}").json()["models"][0]
        return found["source"], found["model"], found["trial"]

    assert worker("ABC-103") == ("trial", mock_trials.ARM, {"arm": mock_trials.ARM, "until": mock_trials.UNTIL})
    # The control runs on the runtime's default, as the mock's tickets do without a trial.
    assert worker("ABC-085") == ("default", None, {"arm": None, "until": mock_trials.UNTIL})
    # The override set after its draw chooses its workers' model, and the draw stands.
    assert worker("ABC-091") == ("ticket", mock_trials.OVERRIDE, {"arm": None, "until": mock_trials.UNTIL})
    assert worker("ABC-102")[2] is None
    # Its arm's implement asked for the arm's model, and the report reads both tickets within their sizes.
    run = c.get("/api/runs/38").json()
    assert run["model"] == mock_trials.ARM
    with backend.open() as ctx:
        lines = trials.report(ctx.conn, mock_trials.UNTIL).lines
    assert [(line.bucket, line.arm, line.tickets) for line in lines] == [
        ("small", mock_trials.ARM, 1),
        ("medium", trials.CONTROL, 1),
        ("large", trials.CONTROL, 1),
    ]
