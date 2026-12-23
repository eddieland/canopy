# Derisking briefs

Part of the canopy design, normative like all of it: ten minutes' reading on a project the operator does not know,
written by an agent that can only read, each claim marked a fact, inferred, or a guess, and held to its source.
Sections are numbered across the whole design; the [README](README.md) has the map. Previous:
[The comment on a done ticket](DONE_COMMENTS.md).

## 49. Derisking briefs

A **derisking brief** is for someone made responsible for a project before they know it. It says how the project works,
who and what it depends on, its riskiest assumptions, what is not known, what could go wrong at launch, the cheapest
experiment that would settle each, and what to ask the owners. Before the risks it says where the documents and the
code disagree, which nobody who read only one of them would know. The operator asks for one, of one repository, with
whatever they have on it: their own words on what it is for, tickets, and documents such as a design. Off until they
turn it on in private config (§12), and nothing in the loop starts one: no tick, no agent, no text.

It is not a review (§21), which judges a change; nor an epic's plan (§43), which decides what to build; nor a task
(§36), since it writes nothing anywhere. It decides nothing. What it buys is a shorter list of what to go and find out.

### What it promises

- **Fact by rule.** A claim is a fact only when words quoted from a source say it. It is inferred when it follows from
  the lines it cites, so that a reader who opens them would agree. Anything else is a guess, however sure the agent is,
  and both of these say what they rest on. The agent's own confidence decides nothing and is never asked for. With only
  fact and guess, what the code settles over several lines was called a guess, and read as doubt.
- **canopy looks for every quote** where the brief says it is: in the code at the commit read, in the documents, and
  in a commit's own record. A brief with a quote that is not there is refused while the agent can still put it right
  (§13), and the harness looks again when the run ends. A ticket is reached only through the runtime's servers (D003),
  so a fact that rests on one alone is shown as unchecked.
- **canopy says what that proves**: the words are there. Whether they bear the claim out is the agent's word, as is all
  that follows from a claim, its experiment included, and every brief says so.
- **It is short.** What it shows first is bounded to ten minutes' reading, each section to the few items that matter,
  and the bound is enforced, not asked for. Depth is shown an item at a time, on demand.
- **Silence is not safety.** A brief is refused without a line on what was not read, and it says what was looked for
  and not found apart from what is claimed.
- **No score.** No probability, grade, or likelihood by impact: each risk says what happens, how anyone would notice,
  and which result of its experiment means what.

### How one is written

canopy resolves the head of the repository's default branch, takes a slot of its pool only if one is free and the
loop's runs leave room, and runs the reviewer's agent (§21) as a review runs it: in a directory of canopy's own beside
a checkout it can read and not write, with canopy's read-only git tools, the tracker's reads, and copies of the
documents. A brief is no new role: it has the reviewer's permissions, unchanged. It runs in the foreground, for the
operator who asked, one at a time.

A brief is kept in the state directory, private to the operator, with the commit it read, and every source in the
repository is linked at that commit, so it stays checkable after the branch moves. The journal holds nothing of it:
nothing the loop reads changes because one was written, and no agent canopy starts is handed one but its own second
reader. So its cost is kept with it and is in no spend total (§13) yet.

### The second reader

The quote check cannot say whether a claim goes further than its quote, and nothing checks an experiment or the summary.
So, when the operator turns it on (off by default), a second agent, with the same permissions and in the same slot,
reads the finished brief against the code before the operator sees it: each claim against its source, each experiment
through the code, each question against what the repository already answers, and each sentence of the summary against
every item.

- **It judges every part**, those that hold too, or its reading is refused, so what it did not object to was looked at.
- **It shows why.** An objection quotes the words that show it, looked for as a brief's are.
- **It only takes away.** It changes no word of the brief, may lower a claim's mark, and never raises one. What it
  objects to stands beside the part it is about, and first of all under the summary, on top of the ten minutes.
- **The brief stands without it.** A second reading that fails leaves the brief as written, and the page says that
  nobody checked it.
- **It clears nothing.** It is one more agent, and in trials it missed up to half of what critics had found
  (MEASUREMENTS 2026-12-23). The page says it can miss things.

Rejected: a bus factor or an owner read from commits: a recent author is someone to ask. Fetching pages the repository
links to: no agent of the loop browses (D077).

### A brief that becomes an exploration

A brief is one reading, done once. Where an unknown or an assumption turns out to need days, it is the opening of an
exploration, a question researched in rounds (ROADMAP, Explorations). What travels is an item of the brief: its text as
the question, the result that would settle it as the rule for stopping, and the brief and the repository as sources.
Making one is the operator's act, in their words, as opening any exploration is, and the brief is data to every round:
no brief opens one, and what it calls a fact is checked again. An item's name and the commit are kept for this, so what
an exploration found can be read beside the claim it started from.
