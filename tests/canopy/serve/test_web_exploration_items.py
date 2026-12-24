"""An exploration's items on the web UI's attention list (DESIGN §47): each names its exploration, and no ticket."""

from canopy.core import explorations
from canopy.core.context import Context
from canopy.core.vocab import ExplorationStatus
from tests.canopy.exploration_helpers import FLAT, opened
from tests.canopy.web_helpers import signed_in_client


def test_an_exploration_s_item_names_the_exploration(ctx: Context) -> None:
    c, _ = signed_in_client(ctx)
    opened(ctx.conn)
    stuck = opened(ctx.conn)
    explorations.set_status(ctx.conn, stuck.id, ExplorationStatus.STUCK, FLAT)
    [item] = c.get("/api/attention").json()
    assert (item["exploration"], item["reason"], item["subject"]) == (2, "exploration_stuck", "exploration:2")
    assert (item["ticket_key"], item["ticket_title"], item["task"], item["epic"]) == (None, None, None, None)
