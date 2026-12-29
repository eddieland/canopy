# Explorations

An exploration is a question you hand canopy to work on for weeks: why checkout conversion fell, which vendor fits,
what the interviews keep saying. You name the files it may read. It works a round at a time, each round revising one
short brief, and you read the brief instead of a month of transcripts.

## An exploration, a task, and a chore

- **A task** runs once and leaves a report. See [Tasks](tasks).
- **A chore** recurs and reports findings, and remembers nothing between runs. See [Chores](chores).
- **An exploration** recurs and remembers. Every round starts from the brief the last one left, so the fortieth round
  knows what the first thirty-nine ruled out. That's the whole trick, and it's why the brief has rules.

Like a task, an exploration is yours alone. Your question is the instruction, and the overseer never sees it.

## Opening one

Start with as little as `canopy exploration open "Checkout feels slow"`. The first round spends one round of
your budget to draft a question and stopping rule, explain gaps and suggest sources. It can start with no files.
In **Scoping draft**, edit the wording if needed and press **Accept draft**. Work waits for that click even if you
send advice. Addresses from model memory are unverified. Accepting the draft leaves every source decision to you.

To scope a prompt with opening sources, add `--scope`. To start with your own defined question and sources,
omit that option and run the following command in your shell.

```sh
canopy exploration open "Why did checkout conversion drop?" --source notes=~/notes/checkout
```

Open the exploration under **Work → Explorations**. In **Sources**, check the path, who proposed it and why.
**Preview file** shows the size and up to five lines from the first 2 KiB just to you. A directory includes files
added later. Press **Yes** or **No** for each proposal, including your own. Tab to a button and press Enter or
Space, or tap it. Each decision is final. The eight places include declined proposals.

The attention list counts the decisions left. Even one holds the next round. A round already running finishes
with the copy it started with. A new Yes brings the next round forward within budget.

You can add a source later, for example
`canopy exploration add exploration:1 manual=https://example.org/manual --why "Check the warranty"`.
Check the full address before saying Yes. It can carry private information. A Yes lets canopy check the site's
robots rules and read that exact public HTTPS page. Redirects need their own decision. Only plain text or HTML
fits, up to 512 KiB and 128 KiB of extracted text. The model sees the text as a file named `page.txt`.

**Refresh page** checks again. **Check daily** asks live ticks to check while the exploration is open.
The page shows the last successful time and hash, and the latest attempt. Checks of one host are a minute apart.
A failure keeps the previous copy. An unchanged copy spends no round. Attention counts changed pages and
overdue checks. Run `canopy show exploration:1` to see which ones. A changed page goes first in the next
round, marked as changed. If several change together, any that do not fit keep their place for the next round.

Set the pace and budget with `--every`, `--rounds` and `--usd`. Change the budget later with
`canopy exploration budget`.

To change course, run `canopy exploration edit exploration:1 --question "Why only on phones?"`. Give `--until` to
change the stopping rule too, or on its own. The next round rechecks the same brief. `canopy show exploration:1`
keeps the earlier wording and dates.

Explorations are off until you turn them on. While `capacity.max_explorations` is 0, opening one records it and no
round starts; the Explorations page, under [Work](/work) in the rail, says so in the panel at its top.

A round can't be talked into much, whatever a line planted in a file says. Its agent has one tool, the one that hands
in its result: it can't open a file, run a command, search the web, or call your MCP servers. canopy puts the text of
your sources in its message instead, and that message goes to your model provider, so name only files you'd send there.

## From your agent session

On your own `canopy mcp` server, the `explorations` tool lists explorations or shows one by numeric id.
Keep your harness asking before each `act`. With the `explore` verb it can open, edit, propose a source,
change a budget or ask canopy to refresh an accepted page. Use `reply` for advice. MCP defaults to a scoping
round. Review the draft and every proposal yourself here in the web UI.

## The list

**Explorations**, under [Work](/work) in the rail, lists every one, newest first: where it stands, the question, how
many rounds of its budget it has used, and the leading idea of its brief. A row says **new since you last read** when
the brief has a version you haven't read. Where one stands is one of five words:

- **open**: a round starts when one is due.
- **stuck**: its rounds stopped finding anything new or kept failing, its leading idea went back and forth, its
  sources couldn't be read, or a round asked you something. If a round found nothing new and the next would get
  the same materials and assignment, canopy stops before spending that round. Reply, edit the question or add a
  source to help it along.
- **done**: a round found its stopping rule met. Advice or an edit opens it again.
- **budget spent**: its rounds used what you allowed. A larger budget, from the shell, opens it again.
- **stopped**: you stopped it. Nothing starts it again; its brief stays to read.

## An exploration's page

Top to bottom, the page is the order you'd want on a Monday morning.

**Waiting for your answer** comes first when an exploration needs your help. A round can ask for a fact missing
from your files. If another round would repeat the same work, canopy asks what to change before spending
that round. A test that relies on a previous result for the leading idea can uncover new information.
Canopy keeps it and asks for direction before spending more. After either early pause, your input allows
one follow-up within budget. If it doesn't finish, it waits again. You'll see the whole question, why it matters
and what each likely answer would change. Older questions may lack that explanation.
Write your own reply under **Your answer** and use **Send answer**.
If another tab has already answered, canopy refuses the old form. Reload to see what needs an answer now.

In the shell, use the question id from `canopy show exploration:1`, for example
`canopy reply exploration:1 --question-id 42 "Use the runbooks alone."`. Your answer joins the advice in
order, with the question for context. It makes the next round due within the same budget. You can also leave it
waiting. Reading costs no rounds.

**The question** is yours, with the stopping rule if you gave one. The line under the title says where it
stands, what it has used, and how often a round is due. If it stopped for another reason, canopy says why here.

**New since you last read** appears only when something is. It lists what the brief changed since the version you
last read: a new leading idea, a change of confidence, candidates added or ruled out, evidence added, questions opened
and closed, advice answered, then how many rounds ran. canopy builds those lines by comparing two versions, so they're
counted, not summarized by a model. **Mark as read** clears them, for the version the page shows: if a round made a
newer one while the page sat open, canopy refuses the mark and shows what that one changed instead. The page reads
again at each tick, so that is rare. Giving advice marks nothing read: you may not have seen the newest version, and
you should still hear that it changed its mind.

An exploration that concluded or spent its budget since you read it says that here, with the same mark, even when
its brief didn't change. Marking it read takes it off the attention list.

**The brief** is what the exploration thinks now: the answer as it stands, each candidate with the evidence for and
against it, the open questions, and the dead ends. canopy renders it from a structure it checked, and it holds every
revision to a few rules: evidence cites a file a round actually read, a candidate leaves only by becoming a dead end
with a reason, and a dead end never comes back under its old name. Read it as a model's reading of your files, which
is what it is. **Earlier versions** fold beneath it; each loads when you open it.

**Advice** makes the next round due now or as soon as the running round ends. It skips the interval and counts
against your budget. When you answer a question canopy itself asked, the question stays above your words
here. A round's answer appears under your words, and until then it says *not answered yet*.

A round takes the oldest 20 messages. If the queue is full, your answer and its question wait together.
If a round reports that it's done while advice still waits, the exploration stays stuck. Reply or edit
your question to continue.
Advice also opens a done exploration again. A stopped one takes none. **Stop** is under the box and asks
once more, since nothing undoes it. A round that's running finishes.

**Rounds** lists each round, newest first: how it ended, the step it chose and why, and what it says it did. A
*refused* round is one whose revision broke a rule: the brief stayed as it was, and the row says which rule in
canopy's words. When a question leaves the top of the page, you can still read it here with the round that asked
it. A round that said it was done shows its conclusion here too. Both are the model's words.

**Show files** lists what that round received, what it said it used, what waited and what was too large. Entries
skipped during copying count by reason where known. A skipped directory counts once. The shell gives a short list
with `canopy exploration files exploration:1 --round 2`, or every path with `--all`. Neither marks the brief read.

**Sources** lists each proposed file, directory and page. It shows how many files the last round copied and how
many it skipped (hidden files, anything that isn't text, anything past a bound). A round holds 256 KiB of text, so
with a larger source the line also says how many files the last round was given; the rest take their turn in later
rounds. After changed pages, files you name by path in advice go first. A file too large for any round is counted as
that: split it if it matters. A source canopy couldn't read says why.

The age beside a source is its oldest file's, in days since canopy first saw those bytes or an earlier first line
`Fetched: YYYY-MM-DD`. A checkout can reset the modification date. Each citation shows how old the evidence is today.
Use `canopy exploration fresh exploration:N notes=30d` for a reminder when a file passes 30 days. Put it off with
`canopy exploration snooze exploration:N notes=7d`, or clear the limit with
`canopy exploration fresh exploration:N notes=off`.
