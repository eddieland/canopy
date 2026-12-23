"""Replays `weeks` through today's Slack sink and through four designs, against a Slack that only keeps what it is sent.

`uv run python docs/ui-explorations/2026-12-23-slack/replay.py` prints the counts and writes `replay.js`, the posts
`mockups.html` draws. Nothing here reaches the network.
"""

# A sketch, run by hand and imported by nothing.
# ruff: noqa: ANN401, INP001, PLR0911
from __future__ import annotations

import json
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final

import canopy_notify_slack as sink
import designs
import weeks

HERE: Final = Path(__file__).parent
#: The day of each stretch the mockups draw.
SHOWN: Final = {"busy week": "2026-10-06", "quiet week": "2026-10-06", "bad day": "2026-10-07"}
#: What a post is worth to the operator: whether they must do something, would want to know, or neither.
ACT, KNOW, NEITHER = "act", "know", "neither"
#: The setups of today's sink that the guide and the README give.
TODAY: Final = {
    "attention and loop alone": (("attention", "loop"), False, frozenset[str]()),
    "one post per delivery": (("attention", "loop", "run", "plan", "ci", "follow_ups"), False, frozenset[str]()),
    "threads": (("attention", "loop", "run", "plan", "ci", "follow_ups", "review"), True, frozenset[str]()),
    "threads, broadcasting": (
        ("attention", "loop", "run", "plan", "ci", "follow_ups", "review"),
        True,
        frozenset(sink.BROADCASTS),
    ),
}


@dataclass
class Told:
    """What the operator has been told, so a second telling of the same thing counts as neither."""

    open: set[tuple[str, str]] = field(default_factory=set)

    def worth(self, item: Mapping[str, Any]) -> str:
        """What one attention item or event is worth when it lands.

        Returns:
            `ACT`, `KNOW`, or `NEITHER`.
        """
        ticket = str(item.get("ticket") or "")
        kind = item.get("kind")
        if kind is None and "since" in item:
            slot = designs.slot_of(str(item["reason"]))
            if slot in {"reviewer", "finding"}:
                return KNOW
            return self._first(ticket, slot)
        if kind is None:
            self.open.discard((ticket, designs.slot_of(str(item["reason"]))))
            return NEITHER
        if kind == "run.started":
            self.open -= {(ticket, s) for s in ("question", "plan", "broken", "limit", "untrusted", "flaky")}
            return NEITHER
        if kind == "plan.proposed":
            return self._first(ticket, "plan")
        if kind == "run.ended" and item["status"] != "done":
            return self._first(ticket, "question" if item["status"] == "blocked" else "broken")
        if kind == "ci.flaky" and not item["kicked"]:
            return self._first(ticket, "flaky")
        if kind == "loop.failing":
            return ACT
        opened = kind == "run.ended" and item["run_kind"] == "implement"
        return KNOW if opened or kind in {"loop.recovered", "follow_ups.filed"} else NEITHER

    def _first(self, ticket: str, slot: str) -> str:
        if (ticket, slot) in self.open:
            return NEITHER
        self.open.add((ticket, slot))
        return ACT


def today(sent: Sequence[Mapping[str, Any]], setup: str) -> designs.Slack:
    """Deliver `sent` through the sink as it ships, in one of `TODAY`'s setups.

    Returns:
        The Slack it posted to, each post marked with what it was worth.
    """
    groups, threaded, broadcast = TODAY[setup]
    slack, told = designs.Slack(), Told()
    with tempfile.TemporaryDirectory() as tmp:
        threads = sink.Threads(Path(tmp) / "threads.json", "scope", {}, set())
        for message in sent:
            events = [e for e in message["events"] if e["kind"].split(".")[0] in groups]
            cut = {**message, "events": events}
            if not events and not (message["attention"]["added"] or message["attention"]["resolved"]):
                continue
            slack.now = datetime.fromisoformat(message["sent_at"])
            if not threaded:
                slack.worth = worst(told.worth(i) for p in sink.split(cut) for i in p.items())  # type: ignore[arg-type]
                slack.post(sink.render(cut), sink.blocks(cut))
                continue
            for part in sink.split(cut):
                slack.worth = worst(told.worth(i) for i in part.items())  # type: ignore[arg-type]
                ok, reply = sink.post_threaded(part.message(cut), slack.as_sink, threads, broadcast)
                assert ok, reply  # noqa: S101  (the fake takes every post)
    return slack


def worst(found: Any) -> str:
    """The most that any of `found` is worth.

    Returns:
        `ACT`, `KNOW`, or `NEITHER`.
    """
    seen = set(found)
    return next((w for w in (ACT, KNOW) if w in seen), NEITHER)


def counts(slack: designs.Slack, until: datetime) -> dict[str, Any]:
    """What reached Slack before `until`, and what of it reached the operator's phone.

    Returns:
        The posts in the channel, the replies in threads, the edits, and the pings under each channel setting.
    """
    posts = [p for p in slack.posts if p.at < until]
    channel = [p for p in posts if p.thread is None or p.broadcast]
    return {
        "messages": len(posts),
        "channel": len(channel),
        "threads": len({p.thread for p in posts if p.thread}),
        "replies": sum(p.thread is not None for p in posts),
        "edits": sum(at < until for at in slack.edits),
        "pings_all": sum(p.thread is None or p.broadcast or p.mentions for p in posts),
        "pings_mentions": sum(p.mentions for p in posts),
        **{w: sum(p.worth == w for p in posts) for w in (ACT, KNOW, NEITHER)},
        "act_unheard": sum(p.worth == ACT and not (p.thread is None or p.broadcast or p.mentions) for p in posts),
        "channel_worth": dict(Counter(p.worth for p in channel)),
    }


def kinds(sent: Sequence[Mapping[str, Any]]) -> list[tuple[str, int, str]]:
    """How many of each kind of thing canopy tells a sink, and what the first telling of each is worth.

    Returns:
        Each kind, its count, and the counts of what it was worth, the most common first.
    """
    told = Told()
    seen: dict[str, Counter[str]] = {}
    for message in sent:
        for part in sink.split(message):
            for item in part.items():
                assert isinstance(item, dict)  # noqa: S101
                if "kind" in item:
                    more = f" {item['status']}" if item["kind"] == "run.ended" else ""
                    name = item["kind"] + (f" ({item['run_kind']}{more})" if item["kind"].startswith("run.") else "")
                else:
                    name = f"{item['reason'] if 'since' not in item else 'item ' + item['reason']}"
                    name = name if "since" in item else "resolved item"
                seen.setdefault(name, Counter())[told.worth(item)] += 1
    rows = [(k, c.total(), ", ".join(f"{n} {w}" for w, n in c.most_common())) for k, c in seen.items()]
    return sorted(rows, key=lambda r: -r[1])


def main() -> None:
    """Replay each stretch through each design, print the counts, and write what the mockups draw."""
    week = weeks.MONDAY + timedelta(days=7)
    stretches = {"busy week": weeks.week(2, 70), "quiet week": weeks.week(3, 8), "bad day": weeks.bad_day()}
    drawn: dict[str, Any] = {}
    counted: dict[str, Any] = {}
    for name, world in stretches.items():
        sent = [m for m in weeks.messages(world) if datetime.fromisoformat(m["sent_at"]) < week]
        print(f"\n## {name}: {dict(weeks.summary(world))}, {len(sent)} deliveries")  # noqa: T201
        runs: dict[str, Callable[[], designs.Slack]] = {
            **{f"today, {s}": (lambda s=s, sent=sent: today(sent, s)) for s in TODAY},
            **{n: (lambda d=d, sent=sent: d(sent)) for n, d in designs.DESIGNS.items()},
        }
        for title, run in runs.items():
            slack = run()
            counted.setdefault(name, {})[title] = found = counts(slack, week)
            print(f"{title:32} {found}")  # noqa: T201
            if "broadcasting" not in title and "alone" not in title:
                drawn.setdefault(name, {})[title] = slack.drawn(SHOWN[name])
        if "--kinds" in sys.argv:
            for kind, n, worth in kinds(sent):
                print(f"  {n:4} {kind:40} {worth}")  # noqa: T201
    data = json.dumps({"posts": drawn, "counts": counted}, separators=(",", ":"))
    (HERE / "replay.js").write_text(f"window.REPLAY = {data}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
