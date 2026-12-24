# Attention

What needs you, by ticket, worst first, as `canopy status` lists it. It's the home page, and on a good day it's empty:
"Nothing needs you", and a little canopy swaying in a breeze.

Under the canopy, a short digest for the tab you leave open all day: `Today: 2 PRs opened · 5 runs ended`, then
`Working now: 5`, the same number as the rail, with a link to [Workspace](/workspace), and when the last tick ran,
with a link to it. A tick that went badly says so, in color. The day is your browser's, from midnight, and the counts
come from the journal, so a reload doesn't reset them; `runs ended` means ticket runs, not chores, reviews, or tasks. A
figure of zero stays off the page, and a day with nothing in it drops the line. If you paused the loop, a line says so:
no tick starts until you resume, so a calm page might just be one you told to wait.

The away note further down counts items cleared. The digest doesn't, because the journal keeps no record of an item
leaving; only an open tab sees one go, and a number that resets on reload isn't a number.

The canopy is earned. In a fresh workspace, before the journal holds a single ticket, the page says so instead,
`no tickets yet`, and names the first step: give a ticket your queue label in the tracker, or start one privately on
[Tickets](/tickets), then **Tick now**, and what needs you lands here. A quiet inbox and one nobody has filled yet look
alike from a distance, and only one of them is good news.

So do a quiet inbox and a dead loop. While the loop isn't answering, an empty list grows no canopy: it says
`Nothing needed you as of 14:05`, and that the list can't change until the loop is back, and the digest stays away too.
An all-clear from a loop that stopped at lunch is a timestamp, not a verdict.

## The list

The loop rebuilds the list at the end of every tick, so an item leaves when its cause is gone: the question answered,
the PR merged, the failed ticket granted another run and dispatched. An item about a PR waiting on its reviewer or a
plan waiting on you leaves only when a fresh read shows it so: a GitHub outage keeps it on the list rather than
announcing it resolved, then raising it again an hour later. A judgment call the loop made stays until what it's
about is settled: a comment that `needs author` until it's handled or you reply on the ticket, a ticket split across
repositories (`multi repo`) until you reply, a check a notice held (`notice rerun`) until it runs again. You can't clear
an item by hand, only its cause, and chore findings are the one exception. A running agent's question doesn't wait for a
tick at all: it's read as the list is, so it arrives with the update that asks it and leaves the moment you answer, the
agent drops it, or the run ends. When an item leaves while you're looking, it folds shut and a leaf drifts off (under
Pulp, it goes off in a starburst instead; see [Settings](settings#theme)), and
if it was the one you had open, the row that took its place opens, so dismissing your way down a list of findings
doesn't send you back to the top each time.

A ticket's items sit together, the later ones set in under the first, which is the one to act on: it's what the others
wait behind. An approved PR with a flaky check lists `flaky rerun`, then `ready to merge`, because rerunning the check
is what makes the second one true. The ticket with the worst item leads the list, and between two as bad, the one that
has been that bad longest. How bad an item is comes in four kinds, in this order:

1. **Broken**, in red: a run that `crashed`, ended `unpushed`, or left an `unknown result`; a `worker failed`; a
   ticket or PR at its `attempt limit` or `review limit`; a chore or review that failed; a run refused because the
   runtime no longer lists its model (`model missing`) or its list couldn't be read (`model list failed`);
   `canopy unavailable`, when the overseer couldn't run canopy at all; `disk low`, when the disk was too full for
   the overseer to run; or `runtime failing`, once the last few runs all died in the agent's runtime and until one gets
   to work, while canopy holds new ones back ([Guards](how-the-loop-works#guards)).
2. **Waiting on you**, in amber: a worker's question (`awaiting reply`), a review from someone the loop doesn't trust
   (`untrusted review`), a comment on one of a ticket's artifacts by someone you haven't listed in
   `artifacts.authorized_authors` (`untrusted artifact comment`), a review's rebuttal of a finding the worker
   declined, which canopy holds for you to settle ([`review rebuttal`](pull-requests#when-canopy-reviews)), a later
   review's finding on code its first review already read ([`review late`](pull-requests#when-canopy-reviews)), a plan
   or a feedback plan to approve (`plan review`), replies a run drafted for you to send (`drafts waiting`), a review
   you asked for that's done with its draft unpublished (`review waiting`), a review you staged on GitHub, or whose
   post never said how it went (`review unsettled`), an exploration that starts no round until you advise it
   (`exploration stuck`), and a running worker, planner, or reviewer asking you something it works around meanwhile
   (`run question`). A failed check a worker judged flaky is here too (`flaky rerun`), once canopy won't rerun it for
   you: rerun it, or reply that it's real.
3. **Other**: things worth knowing that aren't on fire, such as a PR that `needs reviewer` or is `ready to merge`, a
   lesson a worker proposed for [memory](memory), or a worker's report of follow-up tickets canopy couldn't record
   (`follow up unrecorded`), until its ticket is done or forgotten. The follow-ups it did record never land here: [How
   the loop works](how-the-loop-works#public-and-private-tickets) says why. An exploration whose brief changed its
   mind (`exploration changed`), or that concluded or spent its budget (`exploration ended`), is here until you read
   its brief. So is a PR held at `ci_running` by one check still pending an hour after every other check on it
   finished (`check stuck`). It's usually a merge queue's status or a sign-off, neither of which turns green on an
   open PR, however long you wait; the item names the line to add under `[repos.<repo>.checks]` if it isn't CI. If it
   is, the item leaves when the build finally does. Once you've given it a role, `needs reviewer` and `ready to merge`
   name it while it's open: "passes CI; human sign-off pending" or "merge gate pending", and a gate that failed, which
   no worker is sent to fix. Green CI and a red sign-off are different problems, and only one of them is a bug. An
   approved PR whose CI is red says that too: `ready to merge` names the check that failed, and whether it's waiting
   on you to rerun it. The PR's page lists every gate with what it says of itself ([Pull
   requests](pull-requests#the-pull-requests-page)).
4. **Findings**: what your chores found. If you'd rather read them on each chore's page, **Hide chore findings** in
   [Settings](settings#attention) leaves them off the list, its count, and the nav's badge, and a line above the
   list says how many it left out.

Forgot what `review late` is? Hover over a reason, or Tab to it, and its tip says what it means under the CLI's
spelling. Nobody memorizes forty reasons, and nobody should have to.

The list's header counts its items, and says how long the oldest one waiting on your answer has waited:
`oldest waiting 1h · 11`. That's anything in amber, questions, plans, and drafts alike, but for what you've already
answered, which waits on the loop now. With nothing waiting on you, it's the count alone. How the items break down is
the nav's badge, on every page, so the page doesn't say it again; one page saying a number five times doesn't make it
truer. The browser tab's title counts the items that block work, so a glance at the tab says whether to look.
Findings, `needs reviewer`, and `ready to merge` don't count there: they're news, not blockers.

The tab's icon says it too, for when you've pinned the tab and its title is gone: a dot on its corner while anything
blocks, red for something broken, amber for something waiting on your answer, grey for the rest. No dot, no reason to
switch tabs. It's the one notification that never makes a sound.

Leave the tab in the background for ten minutes or more, and when you come back a note at the bottom says what
changed while you were gone: `Since 14:05: 1 new item needs you, 3 items cleared, 2 PRs opened, 5 runs ended`. Every
number is counted after you return, from the list the loop sends again and the runs in the journal, so it's the news,
not a rumor; if the loop doesn't answer within half a minute, you get no note rather than a stale one. When nothing
happened, it says nothing, which is the best news there is. It only knows you left if the browser hid the tab: one
left open on a second monitor was never away.

## An item

Click an item to open it beside the list. The first one open is the worst item about a ticket. The address keeps the
item you picked, so a link to it opens the same item.

On half a monitor there's no room for both, so they take turns: the list gets the whole width, and the item you click
opens in its place, with **Back to the list** at the top to return. The list remembers which one you were on.

Under its head, an item leads with whatever its reason asks of you, so the thing to do is the first thing you see:

- **A run that broke** (`worker failed`, `crashed`, `unpushed`, `unknown result`, `attempt limit`): the ticket's latest
  run, with what it said, its cost, and `run:N` to open its page. When the ticket is out of tries, a red block under it
  says so, with **Allow one more** for each kind of run that's at its limit and the `canopy grant` command it stands
  for, with a button that copies it ([Allowing one more run](tickets#allowing-one-more-run)). Read why it failed, grant
  another go, and never leave the page.
- **A PR waiting on someone else** (`needs reviewer`, `ready to merge`): a button that opens the PR on GitHub, since the
  next move happens there, and someone other than canopy makes it. canopy never merges, however long the PR sits. On
  `ready to merge`, any comments on that PR the overseer moved past with no worker sit right under the button, the
  oldest three with the rows and send buttons the ticket's **Left feedback** panel has, and a link to the ticket's
  page for the rest ([Feedback left with no worker](tickets#feedback-left-with-no-worker)). The merge button is
  where second thoughts get expensive, so they're in front of you before it.
- **A wait on your answer** (`awaiting reply`, `untrusted review`, `untrusted artifact comment`): the reply box is the
  action. A question's head says which message waits and since when; the question itself is in the conversation,
  marked `waiting on you`.
- **A plan to approve** (`plan review`): the plan's card, the same one the ticket's page shows: which plan it is, who
  wrote it, how many comments are open, the decisions it leaves open, **Approve**, and **Open plan**. The row says
  how many decisions that is (`2 decisions`), and the card asks each over the button, the planner's choice picked:
  pick another and your answer goes with the approval. Approve right there if you've already read it;
  open it if you haven't, which is the honest option more often than anyone admits. Once you approve it, skip it, or
  ask for changes, the item shows `answered` until the next tick clears it. See [Plans](plans).
- **A feedback plan to approve** (`plan review` too, for the round of review feedback a ticket's next resume acts on):
  which plan it is, the PR it covers, how many items it has, and whether the PR moved on since it was written, with a
  button to the PR's page, straight to the plan, where you approve it item by item
  ([The feedback plan](pull-requests#the-feedback-plan)). The resume waits on it, so the item stays unanswered until
  you approve it; a plan nobody approves is a very patient way to stall a PR.
- **Replies waiting on you** (`drafts waiting`), all of which [Drafts](pull-requests#the-drafts-page) lists in one
  place: a button to the PR's page, where each reply a run drafted sits on the
  thread it answers, or for a ticket comment canopy could not post, the draft right here, with **Send**. See
  [Pull requests](pull-requests#replying-to-your-coworkers-reviews).
- **A review's draft** (`review waiting`, `review unsettled`): a button to the review's page, where its draft is
  read, edited, and published or staged ([Publishing your review](pull-requests#publishing-your-review)). A review
  you asked for waits until you publish or stage a draft of the PR's newest reviewed commit, the PR merges or closes,
  or you dismiss and delete everything the draft would post, which is how you say "thanks, no". A staged one waits
  until you submit or delete it on GitHub and the next read notices. A review canopy found on its own waits on
  nobody: read it or don't.
- **A running agent's question** (`run question`): named by its run, `run:N` or `review:N`, with the question and its
  lettered options as the run's page shows them
  ([A running agent's progress](runs#a-running-agents-progress)). Click an option and the agent hears it on its next
  tool call; the item leaves at once, and a toast says what you chose. A worker's or a planner's question is about its
  ticket, so the ticket's conversation follows, as a plan's does. This item lives on this page alone: the overseer,
  `attention.md`, and your notification sinks never hear of it, since it's yours to answer and nobody else's to act
  on.
- **A task** (`awaiting reply`, `task ticket unrecorded`): named by the first line of what you asked it, with a button
  to its page, where its question waits, marked, and where you answer it
  ([Replying and stopping](tasks#replying-and-stopping)). The other item, tickets its run reported that canopy
  couldn't record, opens the task too: a reply or a stop clears it.
- **An epic's plan** (`plan review`, on `epic:N`): named by your goal's first line, with the plan's number and how long
  ago it was written, and a button to [its plan's page](epics#an-epics-plan), where you read it and approve it or ask
  for changes. A plan that leaves decisions open says how many, in the row and beside the button, since that page is
  where they're answered. It waits while the plan is proposed and no plan run of the epic is working. Approving clears
  it, a reply clears it until the next plan, and so does [stopping the epic](epics#stopping-one), though you can still
  approve its plan from that page. A plan run that ends without a plan is `epic plan failed` there instead, until your
  reply starts the next one. Your notification sinks hear `epic:N` and the plan's number, never your goal or the plan.
- **A model that's gone** (`model missing`, `model list failed`): the ticket's models, the same menus its page
  shows ([Choosing a model](tickets#choosing-a-model)). The runtime's list is read afresh as the item opens, not the
  one canopy kept, so the agent whose model dropped off it is already red: pick one it lists, or clear the override.
  When the list itself can't be read, the menu says why and offers **Read again**, and the fix is the runtime, not the
  ticket. Replying won't help either way. Nothing runs on a model nobody chose in the meantime, which is the point.
- **A command to run**, like a missing repository's `canopy workspace sync`: the command, with a button to copy it.
  There's nothing to answer here; the item leaves once the command has fixed its cause. The overseer and chores take
  their models from your config alone, so when one of theirs is refused, the command is `canopy models`: it lists what
  the runtime has, or says why it can't, and names any model in `[runtime.models]` or a chore's own `model` it lacks,
  or whose variant it lacks.

An item about a ticket then shows the ticket's conversation and a box to reply in. The conversation's header wears the
ticket's `private` or `public` chip, which says where your reply goes ([below](#replying)). The ticket's own actions
(**Start privately**, **Stop**, **Forget**; see [Tickets](tickets#acting-on-a-ticket)) sit quietly under the box, so
from the keyboard the reply comes right after the conversation and **Forget** is never one Tab too far. On a reason that
asks for none of the above, they come first instead.

Memory's items carry what they're about. A `memory proposal` lists the proposals from the done ticket's runs, each with
**Promote as written** and **Reject**; a `lesson review` lists the lessons due, each with **Renew**; a `lesson wrong`
points you to the memory page, where the lesson a run doubted heads the list. See
[Memory](memory#keeping-lessons-honest).

Any other item about a PR no ticket owns, such as one canopy only reviews, offers **Allow one more** when the PR is
at its review limit. An item about nothing in particular has nothing to answer here: it leaves when you fix its cause.

## Replying

The conversation shows every message on the ticket: the workers' reports and questions, your replies, and, on a public
ticket, the tracker's comments, copied in. A copied comment carries a `data, authorizes nothing` chip, because a
comment on the tracker can be written by anyone who can reach the ticket, and canopy acts only on your word. The
question the ticket waits on is marked `waiting on you`, and while a run works the ticket, a live row at the newest
end shows its latest tool call, what it has cost so far, and its [progress](runs#a-running-agents-progress).

The box under it is always open, whether or not anything waits on you. With nothing waiting, what you write is a note
for the ticket's next worker; the box's placeholder says which one you're writing.

Type in the box and press **Reply**, or your send key (Enter, unless you changed it in
[Settings](settings#replies); Shift+Enter always makes a new line). This is `canopy reply KEY`. A reply answers the
question the ticket waits on, and can say anything else a worker should know: what to try, what to leave alone, that
the flaky test is flaky. A reply holds up to 4000 characters, counted beside the button, and the box takes no more;
from the CLI, a longer one is refused, not cut.

The box takes the Markdown the conversation draws: **bold**, `code`, a `##` heading, bulleted and numbered lists, and
fenced code blocks from the buttons under the text (name the language after the opening fence, as ```` ```python ````,
and the thread colors it), and `*italics*`, `~~strikethrough~~`, `>` quotes, `---` rules, and pipe tables typed by
hand. A labelled link stays as characters, so its address never hides behind friendlier
words. Press ⌘B and ⌘E (Ctrl+B and Ctrl+E) for bold and code; Shift+Enter in a list starts the next item, and on an
empty one ends the list. ⌘Z undoes a button as it undoes typing. **Preview** shows the reply as the thread will,
which is the cheapest way to find the backtick you didn't close; ⌘⇧P switches back and forth.

Until it's sent, what you've written stays with the tab. If your session ends mid-reply, the sign-in page says your
last action wasn't sent, and once you're back in, the reply is still in its box, waiting for you to press **Reply**
again. Sending it twice after an unclear failure records it once. If canopy can't be reached at all, the line under
the box says `canopy did not answer`, which nearly always means `canopy loop` isn't running.

What happens next depends on the ticket:

- On a **private** ticket, your reply is the next worker's instruction.
- On a **public** ticket, it reaches the ticket's workers as an instruction too, and never the ticket itself. It's how
  you tell a worker what to do about an untrusted review, or send on a comment on an artifact from someone you haven't
  listed: say what of it a worker should act on, since the comment itself steers nothing. To answer where the ticket's
  readers can see it, answer on the tracker.

Either way, the loop reads it at its next tick. Until then your message carries `waiting for the next tick`, and the
item shows `answered`, with a line saying it leaves at the next tick. Once a tick has read it, the chip turns to `seen`:
a read receipt, not a promise of a reply. Sending a reply wakes the loop, so the next tick is never far off, unless the
loop is paused. Sending the same reply twice, say after a dropped connection, records it once.

The tick that reads it answers under it, as `canopy`, in a dashed bubble: what it decided about the ticket and why.
`Tick 812 read message 40: started run 57 (resume)` means a worker is on it, and its report follows when it's done.
`waiting: CI is still running` means the loop heard you and has a reason to hold off. You get one note per tick that
reads something new, not one per tick forever. Silence was never golden; it was just ambiguous.

A reply that answers its item moves you on: the next item waiting on you is picked, its row takes the focus, and a
toast at the bottom says what your reply did. Beside the list, it's already open; on half a monitor you're back on the
list, and Enter opens it. When nothing else waits, you stay put, which is as close to inbox zero as this page gets
without the leaves.

## Hiding a ticket

Sometimes you know. The PR waits on a reviewer who is on holiday, and no amount of looking at the item will bring them
back. An item about a ticket has a **hide** button: pick **for an hour**, **for a day**, **for a week**, or **until I
list it again**, and every item of that ticket leaves the list, its count, the nav's badge, and your notifications.
That includes items it raises later, so hide the ticket you're done hearing from, not the one you're merely tired of.

A hide changes what you're shown and nothing else. The loop works the ticket as before: it still dispatches, reviews,
and records what needs you. When the hide lapses, whatever is still open is listed again, and your sinks hear of it as
new, which makes a timed hide a decent snooze. A running run's question is the exception: it's asked of you now, by a
process holding a slot, so it stays on the list.

The list's header counts what you hid: **1 hidden** opens the tickets and until when, each with **list again**, so a
quiet list is never quiet because you forgot. This is `canopy hide KEY --for 1d` and `canopy hide KEY --undo`;
`canopy status` names the hidden tickets too.

## Chore items

An item about a chore shows the chore's notes, with a box under them to add one: your next instruction
to its runs, such as "the deploy check is red on purpose until Friday". A note doesn't wake the loop; the chore's next
run reads it.

A chore's finding has a **dismiss** button. It keeps the finding off the list until the chore stops reporting it, so a
finding that clears and comes back is listed again. Undo a dismissal on [the chore's page](chores#dismissing-a-finding).
[Chores](chores) has the rest.
