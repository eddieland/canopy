# Slack notifications exploration, 2026-12-23

How canopy's Slack messages could be much better, when the operator's token can only post: it reads nothing, and no
reply, reaction, or button ever comes back. It is a record of ideas, not normative: DESIGN §20 still governs
notifications, and no default changes here.

Open `mockups.html` in a browser from a checkout: a stretch of time, a slider through its day, and a design, drawn
beside today's threads as a desktop window, a lock screen, and a phone's channel. It draws the very blocks each design
posted in the replay, so what it shows and what is counted are the same thing. `SLACK_API.md` holds what Slack
documents, with links and scopes, and `check.sh` tries the parts that matter with a real token.

## Outcome

**Direction 3, the day's board, is what this study recommends**; the choice is the operator's: one post a day, edited in
place, and under it a short reply only when something stands still until they act. In the busy week that is 5 posts and
54 pings where today's threads make 1,233 messages. It needs no scope beyond `chat:write`, and a lost state file costs
one stale post.

It is prototyped as an option of the sink, `--board`, off by default: `packages/canopy-notify-slack/README.md`. Fed the
same stretches, the prototype makes the same posts and pings as the drawing.

The most urgent finding needs no new design. **With threads on, as the guide suggests for a bot token, all 125 asks of
the busy week landed as silent replies**, under a post that names only the ticket. What reached the phone was that post.
On Slack's default for a channel, mentions only, today's sink never reaches the phone at all, for it mentions nobody.

## 1. What lands today

`weeks.py` makes up three stretches, and `replay.py` runs them through today's sink, its real code, and through each
design. The busy week's rates come from the two weeks measured in `docs/MEASUREMENTS.md` (M38): 70 tickets, 311 runs,
955 deliveries. The quiet week has 8 tickets. On the bad day CI's runners fail all morning, the agents' sign-in lapses
after lunch, so that six runs crash and the loop fails with them, and then the disk fills.

| Today's sink, busy week | Messages | In the channel | Pings, "All new posts" | Pings, "Mentions" | Asks nobody hears |
|---|---|---|---|---|---|
| `attention` and `loop`, the default | 442 | 442 | 442 | 0 | 0 |
| every event, a post for each delivery | 850 | 850 | 850 | 0 | 0 |
| every event, `--threads` | 1,233 | 187 | 187 | 0 | **125 of 125** |
| the same, every `--broadcast` | 1,233 | 478 | 478 | 0 | 5 |

The last column assumes the channel is on "All new posts". On "Mentions", every ask in every row goes unheard. The quiet
week has the same shape: with threads, 147 messages, 24 in the channel, and 13 of 13 asks unheard. The bad day: 93
messages, 15 in the channel, 14 of 16 unheard.

### What each message was worth

Each was marked as it landed: the operator had to act, would want to know, or neither. Being told a second time of the
same need counts as neither. Of the 1,233, 125 were to act on, 188 to know, and 920 were neither.

| Kind, busy week | How many | Worth |
|---|---|---|
| a plan proposed, a run that blocked on a question, a run that failed | 54 | act |
| `ready_to_merge` | 54 | act, whenever it suits: nothing else waits for it |
| `untrusted_review` | 17 | act |
| `needs_reviewer`, a finished run that opened a PR, a finding, a filed follow-up | 192 | know |
| a resume that started, or that ended done | 310 | neither |
| "resolved" lines | 228 | neither, as messages; as the state of something, yes |
| a review that ended, a plan or implement run that started | 252 | neither |
| a plan run that ended, a plan approved | 52 | neither |
| `plan_review`, `awaiting_reply`, `worker_failed` after the event that said the same | 54 | neither: told twice |

- **Earn their place**: a question, a plan to approve, a run that broke or ran out of tries, a comment from someone not
  trusted, a flaky check to rerun, and the loop or the disk in trouble.
- **Worth knowing, never worth a ping**: what is ready to merge, what waits on a reviewer, findings, PRs opened.
- **Hide the ones that do**: every start and every happy end, every review that ended, every "resolved" line, and the
  second telling of a need. They are three messages in four. Resolved lines hurt most: a struck-through line lands as
  loudly as the ask it cancels.

## 2. What a token that only posts can do

`SLACK_API.md` has the detail. **Read its first section first: Slack's own pages were blocked by this session's network
settings.** What it quotes comes from Slack's repositories on GitHub, read directly, or from a search tool's reading of
Slack's pages, which was not checked against them.

| What | Scope | What Slack says | If it is refused |
|---|---|---|---|
| Edit an own post, `chat.update` | `chat:write` | needs the `channel` and `ts` that posting returned | post anew: at once if the post is gone, else hourly at most |
| Delete an own post, `chat.delete` | `chat:write` | its replies stay, under a placeholder | leave it |
| Post later, `chat.scheduleMessage` | `chat:write` | returns no `ts`, so what posts is never edited | post at once |
| Take that back | `chat:write` | not in its last 60 seconds | it pings: a needless ping, not a lost one |
| Ping one person, `<@U…>` | `chat:write` | in a post or a reply, not in an edit | broadcast the reply |
| Name and icon of its own | `chat:write.customize` | an edit cannot set them | leave `--username` out |
| Post where the app was not invited | `chat:write.public` | public channels only | invite the app |
| Open a direct message | `im:write` | posting to a `U…` id also works; where it lands is unclear | a private channel |
| Pin, bookmark, canvas, react | one scope each | none is needed here | do without |

- **An edit is the only silent change.** A mention added by an edit notifies nobody, by Slack's help pages. That a plain
  edit neither notifies nor marks the channel unread is what everyone expects and nobody documents: `check.sh` asks.
- **A mention in a thread makes its reader follow it**, and from then on every reply there notifies. So a thread that
  pings holds pings only, never detail. This is what rules out "a board with a thread for detail".
- **The phone shows `text` alone**, plain words. Since July 2026 the desktop's notification reads the blocks first. So
  both must open with the ask.
- **Scheduling is the way to wait.** canopy counts a sink that exits non-zero as failing, so a sink cannot hold a
  message back. Slack can: schedule the ping, and take it back if its need goes away first.
- **Link buttons are out.** A button with a `url` still sends an interaction to the app, and users report a warning
  beside it where nothing answers. A link in the text does the same job.
- **A webhook returns no `ts`**, so nothing here but direction 1 works with one.
- **Limits are far off.** A post holds 50 blocks, and the largest board had 10. Slack takes a post a second in a channel
  and 50 edits a minute; a delivery comes at most every half minute. Unfurls are turned off, as today.
- **Its scopes can be read without reading Slack**: every reply names them in the `x-oauth-scopes` header, and
  `auth.test` needs none. `check.sh` prints them first.

## 3. Four directions

The same busy week through each. Pings are with the channel on "Mentions", Slack's default; today's threads would make
none there, and 187 empty ones on "All new posts".

| | Posts in the channel | Replies | Edits | Pings, busy week | Quiet week | Bad day |
|---|---|---|---|---|---|---|
| Today, threads | 187 | 1,046 | 0 | 0 | 0 | 0 |
| 1 · Asks only | 127 | 0 | 0 | 127 | 15 | 16 |
| 2 · A card per ticket | 71 | 71 | 976 | 71 | 6 | 16 |
| 3 · The day's board, at once | 5 | 71 | 941 | 71 | 6 | 16 |
| **3 · The day's board, patient** | **5** | **54** | **941** | **54** | **5** | **7** |
| 4 · Two digests | 22 | 0 | 0 | 22 | 10 | 18 |

Directions 2 and 3 show what is ready to merge and do not ping for it, which is most of the distance from 1. Over ten
made-up busy weeks, asks only pinged 124 to 142 times, cards 65 to 79, the patient board 42 to 57, digests 17 to 23.

### 1 · Asks only

![Asks only, beside today's threads](screenshots/1-asks-only.jpg)

A post, with a mention, for each thing to do, and nothing else. It keeps no state, needs no edits, and a webhook can do
it. *Against:* the channel is a list of asks that never says which are done. By afternoon most are, and each has to be
opened to find out. Merges, which wait happily, ping as loudly as a question that stops a worker.

### 2 · A card per ticket

![A card per ticket, beside today's threads](screenshots/2-a-card-per-ticket.jpg)

One post per ticket, which changes state in place, and a reply with a mention when it turns to needs you. The closest to
what was asked for, and the best way to follow one ticket. *Against:* an edited post stays where it was posted, so the
card that needs you is above the fold with the finished ones around it: 71 cards in a week, and no place that says "two
things need you". A lost state file strands every live card, about twenty, each claiming something no longer true.

### 3 · The day's board

![The day's board, beside today's threads](screenshots/3-the-days-board.jpg)

One post a day: what needs you, with the words to decide by, then what is ready to merge, then everything else in two
lines of small type. Each delivery edits it. An ask that stops work also gets a reply that names you, and that reply is
the ping. The next morning's board carries over what is still open, and yesterday's folds to a line.

The patient version waits ten minutes before it pings. What you settle first never pings, asks close together share one
ping, and quiet hours hold everything until nine.

![The bad day on the board](screenshots/3-the-days-board-bad-day.jpg)

The bad day is where it earns its keep. Six crashes and the failing loop are three pings instead of seven, and the board
says it in one line, "See why 6 runs broke", above the six.

*Against:* it leans on one thing Slack does not document, that an edit is silent. If a workspace forbids editing, a new
board for each delivery would be worse than today, so there the prototype posts one an hour at most, and that is a poor
board. The history of a ticket is not in Slack any more, only in canopy's own page. An urgent ask comes up to ten
minutes later. And nothing marks the channel unread, so someone who works by unread channels sees only the pings.

### 4 · Two digests

![Two digests, beside today's threads](screenshots/4-two-digests.jpg)

At nine and at four, what needs you; only a question, a broken run, or the loop itself comes apart from them. The fewest
pings by far. *Against:* a plan proposed at ten waits until four, and nothing is built meanwhile: 42 plans in the week,
the commonest thing that waits on you. A digest is also stale as soon as something in it is settled. The board is a
digest that stays true.

### The words

Every ask opens with a verb and what it is about, then why, then one link. The mention closes the first line. With
threads, a phone shows only the ticket's name today, whatever happened; this is what it shows with a post for each
delivery.

| | Today, on the phone | Proposed |
|---|---|---|
| A plan | canopy · acme: 2 events 📋 ABC-135 Export button on … | Approve the plan for ABC-135: Export button on the orders page |
| A question | 🙋 ABC-136 SSO callback route · implement run 491 ended blocked | Answer ABC-136: The vendor's sandbox rejects our key. Can you renew it, or … |
| A failure | ❌ ABC-134 Feature flags … · implement run 479 ended failed | See why ABC-134 broke: The test database never came up, so … |
| Three failures | three posts, then three more for their attention items | See why 3 runs broke (ABC-185, ABC-186, ABC-190) |

- The question itself is missing from what a phone shows today; only the blocks hold it.
- Run numbers, attempts, branches, and counts of events are gone from what a phone shows. They are in canopy's page.
- One link: a link to canopy's page is `127.0.0.1` and opens only on the machine canopy runs on, so the words must be
  enough to decide by. A link to a PR opens anywhere, and is preferred where the PR is what to look at.

### Quiet hours, several at once, and settled before seen

- **Quiet hours** belong to the ping, not the post: the board stays true all night, and the pings wait for morning, as
  one. Slack's own notification schedule does the same for one person without any of this, and holds back everyone
  else's pings with it.
- **Several events about one ticket** are one line, for the board shows a state, not events. Several asks within the
  grace are one ping, and three or more alike are one line in it.
- **Settled before it is seen**: inside the grace, the ping never comes. After it, the board no longer lists the ask,
  but the reply stays in the thread, and its notification on the phone. Deleting the reply is possible; the study leaves
  it, because a ping that leads nowhere is worse than one the board answers.

## 4. What canopy sends, and what the sink must keep

An event carries enough to update a board: the ticket, its title, the ask's words, the PR, a link, and the time. These
are missing, in the order they would help:

1. **The whole open list.** A message carries what was added and resolved, and only a count of what is open. So a sink
   must remember every item, and after a lost state file it can say "and 4 more open" and not which. An additive
   `attention.items`, all that is open, would make any sink heal itself at the next delivery. *Do this first.*
2. **How urgent an item is.** `core/items.py` knows; the message does not say, so the sink keeps a list of reasons,
   which a new reason will miss.
3. **One telling of each need.** A question comes as `run.ended` and as `awaiting_reply`, a plan as `plan.proposed` and
   as `plan_review`, a failure as `run.ended` and as `worker_failed`. A sink has to know the pairs. No setting of
   `events` today gives "only what needs you".
4. **Why an item was resolved.** Merged, approved, and changes requested all read "resolved", so the board says
   "settled", never "merged".
5. **What was cut.** Past 20 lines a message only counts what it leaves out, and canopy takes those as delivered. A sink
   that keeps state never hears of them; the whole list would fix that too.

The sink keeps, for each channel and workspace: the day, the board's `channel` and `ts`, what is open, who is at work,
and the pending ping's id and time. If the file is lost it posts a new board. If the post is deleted, the edit says
`message_not_found` and it does the same. Two sinks that share a file take turns with a lock.

## Trying it

**The two-minute check**, in a channel of one's own that the app is in. It posts, edits, replies, schedules, takes back,
and deletes, and says what to look for on the phone after each:

```bash
docs/ui-explorations/2026-12-23-slack/check.sh C0123ABCD U0123ABCD
```

The first id is at the foot of the channel's details; the second is in one's own profile, "Copy member ID". It was run
against a fake Slack only.

**The config**, with the prototype installed and the channel left on "Mentions":

```toml
[notify.sinks.slack]
cmd = "canopy-notify-slack --channel C0123ABCD --board --mention U0123ABCD --ping-after 10 --quiet 18:00-09:00"
events = ["attention", "loop", "runs"]
digest_every_minutes = 60
```

`runs` is there because a question or a plan is first told as a run's event. The hourly digest posts nothing: it keeps
the board's "as of" honest on a quiet afternoon.

**In this order**: run the check; if "edit" says yes and the phone stays silent, put the config on a test channel for a
few days beside the current sink; then add `attention.items` to the message, before the board becomes anyone's only
sink. If editing is refused, take direction 1 with patience instead: the same pings, no board.

Until then, `--broadcast attention --broadcast plan --broadcast blocked` on today's command makes the asks heard, at 478
posts in the channel a busy week, with the channel on "All new posts".

## How far to trust the numbers

- The weeks are made up. Their rates come from a measurement, but the busy week has fewer resumes for each implement run
  than was measured (2.2 against 3.5), so today's counts are low if anything.
- How fast the operator answers is a guess, 15 minutes at the median. The patient board pings 33 to 38 times a week if
  it is 5 minutes, and 53 to 62 if it is 45.
- "Act", "know", and "neither" are this study's judgment, written down in `replay.py`.
- The drawn week was picked so that the drawn day holds a question. Its counts sit inside the ranges above.
- The mockups imitate Slack's look. Nothing was posted to a real Slack.
