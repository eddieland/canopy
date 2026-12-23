"""Four designs for canopy's Slack posts, each a function of the messages canopy sends, and the Slack they post to.

They render real Block Kit, which `mockups.html` draws. They are sketches to count and to look at: the one that goes
forward is built in `packages/canopy-notify-slack`, with the failures these leave out.
"""

# A sketch, run by hand and imported by nothing.
# ruff: noqa: ANN401, C901, INP001, PLR0917
from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import canopy_notify_slack as sink

ME: Final = "<@U0OPERATOR>"
#: How long an ask may wait to be settled before it pings, where a design waits.
GRACE: Final = timedelta(minutes=10)
#: Where a design keeps quiet hours, when they start and end.
QUIET_FROM, QUIET_TO = 18, 9
#: Slack refuses to take back a scheduled post this close to its time.
TOO_LATE: Final = timedelta(seconds=60)
_PR: Final = re.compile(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)")

type Block = dict[str, Any]


def slot_of(reason: str) -> str:
    """What an attention item's reason asks of the operator, whichever event told of the same thing first.

    Returns:
        The slot, `other` for a reason not named here.
    """
    slots = {
        "awaiting_reply": "question",
        "plan_review": "plan",
        "worker_failed": "broken",
        "crashed": "broken",
        "unknown_result": "broken",
        "unpushed": "broken",
        "attempt_limit": "limit",
        "untrusted_review": "untrusted",
        "flaky_rerun": "flaky",
        "ready_to_merge": "merge",
        "needs_reviewer": "reviewer",
        "disk_low": "disk",
    }
    return slots.get(reason, "finding" if reason.startswith("advisory") else "other")


#: What waits on the operator with nothing standing still meanwhile: shown, never pinged.
CALM: Final = frozenset({"merge", "reviewer", "finding"})


@dataclass
class Post:
    """One message in the channel or a thread, and each way it has read."""

    at: datetime
    ts: str
    thread: str | None
    broadcast: bool
    worth: str
    #: When it came to read so, its notification text, and its blocks; no blocks once deleted.
    versions: list[tuple[datetime, str, list[Block]]]

    @property
    def mentions(self) -> bool:
        """Whether it named the operator as it was posted: an edit that names them notifies nobody."""
        return ME in self.versions[0][1]


@dataclass
class Slack:
    """A channel that keeps what it is sent, and posts what was scheduled when its time comes."""

    now: datetime = field(default_factory=lambda: datetime.min.replace(tzinfo=UTC))
    posts: list[Post] = field(default_factory=list)
    edits: list[datetime] = field(default_factory=list)
    worth: str = "act"
    due: dict[str, tuple[datetime, str, list[Block], str | None]] = field(default_factory=dict)
    ids: Any = field(default_factory=lambda: itertools.count(1))

    def post(self, text: str, blocks: list[Block], thread: str | None = None, *, broadcast: bool = False) -> str:
        """Post a message.

        Returns:
            Its `ts`.
        """
        ts = f"{int(self.now.timestamp())}.{next(self.ids):06}"
        self.posts.append(Post(self.now, ts, thread, broadcast, self.worth, [(self.now, text, blocks)]))
        return ts

    def as_sink(
        self,
        text: str,
        blocks: list[Block],
        *,
        thread_ts: str | None = None,
        reply_broadcast: bool = False,
    ) -> tuple[bool, str]:
        """Post for the sink as it ships (`canopy_notify_slack.Send`). A thread's first post is worth nothing itself.

        Returns:
            That Slack took it, and its reply.
        """
        starter = blocks[0]["type"] == "header"
        worth, self.worth = self.worth, "neither" if starter else self.worth
        ts = self.post(text, blocks, thread_ts, broadcast=reply_broadcast)
        self.worth = worth
        return True, json.dumps({"ok": True, "ts": ts})

    def edit(self, ts: str, text: str, blocks: list[Block]) -> None:
        """Replace a message, unless it would read the same."""
        post = next(p for p in self.posts if p.ts == ts)
        if post.versions[-1][2] != blocks:
            post.versions.append((self.now, text, blocks))
            self.edits.append(self.now)

    def schedule(self, at: datetime, text: str, blocks: list[Block], thread: str | None) -> str:
        """Have Slack post a message at `at`.

        Returns:
            The scheduled message's id, which is no `ts`.
        """
        name = f"Q{next(self.ids)}"
        self.due[name] = (at, text, blocks, thread)
        return name

    def unschedule(self, name: str) -> bool:
        """Take back a scheduled message.

        Returns:
            Whether it was not too late.
        """
        if name not in self.due or self.due[name][0] - self.now < TOO_LATE:
            return False
        del self.due[name]
        return True

    def reach(self, at: datetime) -> None:
        """Let time pass until `at`, posting what comes due."""
        for name, (when, text, blocks, thread) in sorted(self.due.items(), key=lambda d: d[1][0]):
            if when <= at:
                self.now = when
                self.post(text, blocks, thread)
                del self.due[name]
        self.now = at

    def drawn(self, day: str) -> list[dict[str, Any]]:
        """What the mockups draw: the posts of `day`, each as it last read in every quarter of an hour.

        Returns:
            The posts.
        """

        def quarter(version: tuple[datetime, str, list[Block]]) -> int:
            return int(version[0].timestamp() // 900)

        return [
            {
                "ts": p.ts,
                "at": p.at.isoformat(),
                "thread": p.thread,
                "broadcast": p.broadcast,
                "mentions": p.mentions,
                "worth": p.worth,
                "versions": [
                    [v[0].isoformat(), v[1], v[2]]
                    for v in (list(found)[-1] for _, found in itertools.groupby(p.versions, quarter))
                ],
            }
            for p in self.posts
            if p.at.date().isoformat() == day
        ]


@dataclass
class Need:
    """One thing the operator is asked for."""

    ticket: str
    slot: str
    title: str
    detail: str
    since: datetime
    pr: str
    page: str

    @property
    def name(self) -> str:
        """The PR's short name, or the ticket's key."""
        match = _PR.search(self.pr)
        return f"{match[1]}#{match[2]}" if match else self.ticket

    def asked(self) -> str:
        """What is asked, a verb first: what a phone shows, and the first line of the ask.

        Returns:
            The plain words.
        """
        words = {
            "question": f"Answer {self.ticket}",
            "plan": f"Approve the plan for {self.ticket}",
            "broken": f"See why {self.ticket} broke",
            "limit": f"Grant {self.ticket} another try",
            "untrusted": f"Decide on a comment on {self.name}",
            "flaky": f"Rerun a check for {self.ticket}",
            "merge": f"Merge {self.name}",
            "reviewer": f"{self.name} waits on a reviewer",
            "disk": "Free some disk",
            "loop": "The loop is failing",
        }
        return words.get(self.slot, self.ticket or "canopy")

    def push(self) -> str:
        """The ask on a lock screen: what is asked, then why.

        Returns:
            The plain words.
        """
        return f"{self.asked()}: {self.detail or self.title}"

    def lines(self, *more: str) -> str:
        """The ask in a message: what is asked, one link, then `more`, and the words that let the operator decide.

        Returns:
            The Slack text.
        """
        link = f"<{self.pr}|{self.name}>" if self.slot in {"merge", "untrusted", "flaky"} and self.pr else ""
        link = link or (f"<{self.page}|open>" if self.page else "")
        first = " · ".join(x for x in (f"*{self.asked()}* {sink.escape(self.title)}".strip(), link, *more) if x)
        return first + (f"\n> {sink.escape(self.detail)}" if self.detail else "")


@dataclass
class Loop:
    """What the messages so far say of the loop: what a sink that edits its posts has to remember."""

    needs: dict[tuple[str, str], Need] = field(default_factory=dict)
    working: dict[str, str] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    prs: dict[str, str] = field(default_factory=dict)
    opened: int = 0
    settled: int = 0

    def hear(self, message: Mapping[str, Any]) -> tuple[list[Need], list[Need]]:
        """Take in one message.

        Returns:
            What the operator is newly asked for, and what they no longer are.
        """
        before = dict(self.needs)
        at = datetime.fromisoformat(message["sent_at"])
        for e in message["events"]:
            self._event(e, at)
        for r in message["attention"]["resolved"]:
            self.needs.pop((r["ticket"] or "", slot_of(r["reason"])), None)
        for a in message["attention"]["added"]:
            self._item(a, at)
        gone = [n for k, n in before.items() if k not in self.needs]
        self.settled += sum(n.slot != "reviewer" for n in gone)
        return [n for k, n in self.needs.items() if k not in before], gone

    def _ask(self, ticket: str, slot: str, detail: str, at: datetime, page: str, pr: str = "") -> None:
        if (ticket, slot) not in self.needs:
            title = self.titles.get(ticket, "")
            self.needs[ticket, slot] = Need(ticket, slot, title, detail, at, pr or self.prs.get(ticket, ""), page)

    def _event(self, e: Mapping[str, Any], at: datetime) -> None:
        ticket, kind, page = str(e.get("ticket") or ""), e["kind"], str(e.get("ui") or "")
        self.titles[ticket] = str(e.get("title") or self.titles.get(ticket, ""))
        if kind == "run.started":
            self.working[ticket] = e["run_kind"]
            for slot in ("question", "plan", "broken", "limit", "untrusted", "flaky"):
                self.needs.pop((ticket, slot), None)
        elif kind == "run.ended":
            self.working.pop(ticket, None)
            if e["pr"]:
                self.opened += ticket not in self.prs
                self.prs[ticket] = e["pr"]
            if e["status"] == "blocked":
                self._ask(ticket, "question", e["question"], at, page)
            elif e["status"] != "done":
                self._ask(ticket, "broken", e["summary"] or f"its {e['run_kind']} run {e['status']}", at, page)
        elif kind == "plan.proposed":
            self._ask(ticket, "plan", "", at, page)
        elif kind == "ci.flaky" and not e["kicked"]:
            self._ask(ticket, "flaky", e["estimate"], at, page)
        elif kind == "loop.failing":
            self._ask("", "loop", f"{e['count']} ticks in a row ended {e['status']}.", at, page)
        elif kind == "loop.recovered":
            self.needs.pop(("", "loop"), None)

    def _item(self, a: Mapping[str, Any], at: datetime) -> None:
        ticket, slot = str(a["ticket"] or ""), slot_of(a["reason"])
        self.titles[ticket] = str(a.get("title") or self.titles.get(ticket, ""))
        said = "" if slot in {"plan", "merge", "reviewer"} else a["detail"]
        pr = _PR.search(a["detail"])
        if slot == "untrusted" and pr:
            said = said.replace(f" on {pr[0]}", "")
        self._ask(ticket, slot, said, at, str(a.get("ui") or ""), pr[0] if pr else "")

    def of(self, *slots: str) -> list[Need]:
        """What is asked for in `slots`, or with none given all that pings, the oldest first.

        Returns:
            The needs.
        """
        found = [n for n in self.needs.values() if (n.slot in slots if slots else n.slot not in CALM)]
        return sorted(found, key=lambda n: (n.slot not in {"loop", "disk"}, n.since))


def section(text: str) -> Block:
    """A block of text.

    Returns:
        The block.
    """
    return {"type": "section", "text": {"type": "mrkdwn", "text": text, "verbatim": True}}


def small(*parts: str) -> Block:
    """A line in small type.

    Returns:
        The block.
    """
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": " · ".join(parts), "verbatim": True}]}


#: How several asks of one kind read as one, once there are `ALIKE` of them.
TOGETHER: Final = {
    "question": "Answer {} questions",
    "plan": "Approve {} plans",
    "broken": "See why {} runs broke",
    "limit": "Grant {} tickets another try",
    "untrusted": "Decide on {} comments",
    "flaky": "Rerun {} checks",
}
ALIKE: Final = 3


def listed(needs: Sequence[Need], *more: str) -> list[Block]:
    """Each ask in full, but `ALIKE` or more of one kind as one, a line of it each.

    Returns:
        The blocks, the first one's first line ending in `more`.
    """
    out: list[Block] = []
    for slot in dict.fromkeys(n.slot for n in needs):
        alike = [n for n in needs if n.slot == slot]
        tail = more if not out else ()
        if len(alike) < ALIKE or slot not in TOGETHER:
            out += [section(n.lines(*(tail if i == 0 else ()))) for i, n in enumerate(alike)]
            continue
        head = " · ".join([f"*{TOGETHER[slot].format(len(alike))}*", *tail])
        out.append(section("\n".join([head, *(_short(n) for n in alike[:8])])))
    return out


def _short(n: Need) -> str:
    said = f": {sink.escape(n.detail)}" if n.detail else ""
    return f"• <{n.page}|{n.ticket}> {sink.escape(n.title)}{said}"


def pushed(needs: Sequence[Need]) -> str:
    """One ping for `needs`: the ask itself when there is one, else how many and which.

    Returns:
        The plain words, the operator named after them.
    """
    if len(needs) == 1:
        return f"{needs[0].push()} {ME}"
    words: list[str] = []
    for slot in dict.fromkeys(n.slot for n in needs):
        alike = [n for n in needs if n.slot == slot]
        if len(alike) < ALIKE or slot not in TOGETHER:
            words += [n.asked() for n in alike]
        else:
            words.append(f"{TOGETHER[slot].format(len(alike))} ({', '.join(n.ticket for n in alike[:4])})")
    return f"{', '.join([words[0], *(w[0].lower() + w[1:] for w in words[1:])])} {ME}"


def ping(needs: Sequence[Need]) -> tuple[str, list[Block]]:
    """The reply that pings for `needs`.

    Returns:
        Its notification text, and its blocks.
    """
    return pushed(needs), listed(needs, ME)


def each(sent: Sequence[Mapping[str, Any]], slack: Slack, loop: Loop) -> Any:
    """Each message, once Slack's clock has reached it.

    Yields:
        Its time, what is newly asked for, and what no longer is.
    """
    for message in sent:
        at = datetime.fromisoformat(message["sent_at"])
        slack.reach(at)
        new, gone = loop.hear(message)
        yield at, new, gone


def asks_only(sent: Sequence[Mapping[str, Any]]) -> Slack:
    """Design 1: a post for each thing the operator has to do, and nothing else. No edits, so a webhook will do.

    Returns:
        The channel.
    """
    slack, loop = Slack(), Loop()
    for _, new, _ in each(sent, slack, loop):
        if needs := [n for n in new if n.slot != "reviewer"]:
            slack.post(*ping(needs))
    return slack


def cards(sent: Sequence[Mapping[str, Any]]) -> Slack:
    """Design 2: one card per ticket for its whole life, edited as it moves; a ping in its thread when it is stuck.

    Returns:
        The channel.
    """
    slack, loop, posted = Slack(), Loop(), dict[str, str]()
    for (at, new, _), message in zip(each(sent, slack, loop), sent, strict=True):
        heard = [*message["events"], *message["attention"]["added"], *message["attention"]["resolved"]]
        for ticket in dict.fromkeys(str(i.get("ticket") or "") for i in heard):
            text, blocks = card(loop, ticket, at)
            if ticket in posted:
                slack.edit(posted[ticket], text, blocks)
            else:
                slack.worth = "neither"
                posted[ticket] = slack.post(text, blocks)
                slack.worth = "act"
            if loud := [n for n in new if n.ticket == ticket and n.slot not in CALM]:
                slack.post(*ping(loud), posted[ticket])
    return slack


def card(loop: Loop, ticket: str, at: datetime) -> tuple[str, list[Block]]:
    """A ticket's card: its state, what is asked, its PR, and when that was.

    Returns:
        The notification text, and the blocks.
    """
    needs = [n for n in loop.needs.values() if n.ticket == ticket]
    asks = [n for n in needs if n.slot != "reviewer"]
    name = f"*{ticket or 'canopy'}* {sink.escape(loop.titles.get(ticket, ''))}"
    if asks:
        emoji = ":large_green_circle:" if asks[0].slot == "merge" else ":red_circle:"
        lines = [f"{emoji} {n.lines()}" for n in asks]
    elif ticket in loop.working:
        lines = [f":large_blue_circle: {name} · {loop.working[ticket]} running"]
    elif needs:
        lines = [f":white_circle: {name} · waits on a reviewer"]
    elif ticket in loop.prs:
        lines = [f":white_circle: {name} · checks running, or merged"]
    else:
        lines = [f":white_circle: {name}"]
    pr = _PR.search(loop.prs.get(ticket, ""))
    about = [f"<{pr[0]}|{pr[1]}#{pr[2]}>"] if pr else []
    return ticket, [*(section(x) for x in lines), small(*about, f"updated {at:%H:%M}")]


def board(sent: Sequence[Mapping[str, Any]]) -> Slack:
    """Design 3: one board a day, edited in place; each ask that pings is a reply under it.

    Returns:
        The channel.
    """
    return _board(sent, timedelta(0), quiet=False)


def board_patient(sent: Sequence[Mapping[str, Any]]) -> Slack:
    """Design 3 with patience: a ping waits ten minutes, or for morning, and is taken back once nothing needs it.

    Returns:
        The channel.
    """
    return _board(sent, GRACE, quiet=True)


def _board(sent: Sequence[Mapping[str, Any]], grace: timedelta, *, quiet: bool) -> Slack:
    slack, loop = Slack(), Loop()
    day, ts = "", ""
    waiting: tuple[str, datetime, list[Need]] | None = None
    for at, new, gone in each(sent, slack, loop):
        if at.date().isoformat() != day:
            if ts:
                text, blocks = closed(loop, day)
                slack.edit(ts, text, blocks)
            loop.opened = loop.settled = 0
            day, slack.worth = at.date().isoformat(), "know"
            ts = slack.post(*day_board(loop, at))
            slack.worth = "act"
        else:
            slack.edit(ts, *day_board(loop, at))
        loud = [n for n in new if n.slot not in CALM]
        if not grace:
            if loud:
                slack.post(*ping(loud), ts)
            continue
        if waiting is not None and (waiting[0] not in slack.due):
            waiting = None
        held = waiting[2] if waiting else []
        wanted = [n for n in held if n not in gone and n.slot not in CALM] + loud
        if wanted == held or (waiting and not slack.unschedule(waiting[0])):
            # Too late to take back: what is new gets a ping of its own.
            wanted, waiting = loud if wanted != held else [], waiting if wanted == held else None
        when = waiting[1] if waiting else morning(at + grace, quiet=quiet)
        if wanted:
            waiting = (slack.schedule(when, *ping(wanted), ts), when, wanted)
    return slack


def morning(at: datetime, *, quiet: bool) -> datetime:
    """`at`, or when the quiet hours it falls in end.

    Returns:
        The time.
    """
    if not quiet or (QUIET_TO <= at.hour < QUIET_FROM and at.weekday() < 5):  # noqa: PLR2004  (Saturday)
        return at
    day = at if at.hour < QUIET_TO else at + timedelta(days=1)
    while day.weekday() >= 5:  # noqa: PLR2004  (Saturday)
        day += timedelta(days=1)
    return day.replace(hour=QUIET_TO, minute=0, second=0)


def day_board(loop: Loop, at: datetime) -> tuple[str, list[Block]]:
    """The day's board: what needs the operator, what is theirs to merge, then the rest in small type.

    Returns:
        The notification text, and the blocks.
    """
    needs = loop.of()
    calm = loop.of("finding")
    merges, readers = loop.of("merge"), loop.of("reviewer")
    head = f"{len(needs)} need{'s' if len(needs) == 1 else ''} you" if needs else "Nothing needs you"
    out = [section(f"*{head}* · as of {at:%H:%M}")]
    out += listed(needs)[:12]
    if merges:
        lines = [f"• <{n.pr}|{n.name}> {sink.escape(n.title)}" for n in merges[:8]]
        lines += [f"and {len(merges) - 8} more"] if len(merges) > 8 else []  # noqa: PLR2004  (as many as are listed)
        out += [{"type": "divider"}, section("\n".join([f"*{len(merges)} ready to merge*", *lines]))]
    out.append({"type": "divider"})
    rest = [
        f"{len(loop.working)} working: {', '.join(sorted(loop.working))}" if loop.working else "",
        f"{len(readers)} with a reviewer" if readers else "",
        f"{len(calm)} finding{'s' if len(calm) != 1 else ''}" if calm else "",
    ]
    if any(rest):
        out.append(small(*(r for r in rest if r)))
    out.append(small("*canopy* · acme", *_today(loop)))
    return head, out


def _today(loop: Loop) -> list[str]:
    return [f"{loop.opened} PRs opened", f"{loop.settled} settled"]


def closed(loop: Loop, day: str) -> tuple[str, list[Block]]:
    """A past day's board, folded to a line: today's holds what is still open.

    Returns:
        The notification text, and the blocks.
    """
    named = datetime.fromisoformat(day)
    return day, [small(f"*{named:%a, %b} {named.day}*", *_today(loop), "what is open moved to the next day")]


def digests(sent: Sequence[Mapping[str, Any]]) -> Slack:
    """Design 4: a digest in the morning and one in the afternoon; only what is on fire comes apart from them.

    Returns:
        The channel.
    """
    slack, loop = Slack(), Loop()
    due = datetime.fromisoformat(sent[0]["sent_at"]).replace(hour=9, minute=0, second=0)
    for at, new, _ in each(sent, slack, loop):
        if fire := [n for n in new if n.slot in {"question", "broken", "limit", "flaky", "loop", "disk"}]:
            slack.post(*ping(fire))
        if at < due:
            continue
        text, blocks = day_board(loop, at)
        slack.post(f"{text} {ME}", [*blocks, small(ME)])
        loop.opened = loop.settled = 0
        while due <= at:
            due = due.replace(hour=16) if due.hour == 9 else (due + timedelta(days=1)).replace(hour=9)  # noqa: PLR2004
            while due.weekday() >= 5:  # noqa: PLR2004  (Saturday)
                due += timedelta(days=1)
    return slack


DESIGNS: Final[Mapping[str, Callable[[Sequence[Mapping[str, Any]]], Slack]]] = {
    "1 · asks only": asks_only,
    "2 · a card per ticket": cards,
    "3 · the day's board": board,
    "3 · the day's board, patient": board_patient,
    "4 · two digests": digests,
}
