# M80. Derisking briefs: a project you do not know, in ten minutes

REQUIREMENTS R32, DESIGN §13, §21, and §49, TRUST_MODEL T1, T4, T6, and §7, D003, D077, D114, D115, D133. Asked for by
the operator (2026-12-23): their work is prioritizing and reviewing a lot of code and derisking projects they know
little about. The research behind it is PRIOR_ART, "Reading for a staff engineer".

Today, handed an unfamiliar project, the operator reads a README that may be stale, follows code until it makes sense,
and asks whoever they can find. An agent can do the first pass in minutes, and writes with the same confidence whether
it is right or wrong. Tools that explain a repository exist; none found marks what it knows apart from what it supposes
in a way a program checks. So the milestone is as much about being honest as about being quick.

## Stages

Each in its own PRs, and each used before the next is built.

- **Stage 1, one brief, read once.** Off by default, operator's shell only, nothing in the journal.
  - `canopy brief run`, over a repository's head with the operator's words, tickets, and documents; `list`; and
    `show`, whole or one item in depth.
  - The result's contract: facts by rule, every quote looked for, ten minutes at most, what was not read required.
  - Trials on public repositories unknown to canopy, each claim checked against the source by someone who did not write
    it, the counts in `MEASUREMENTS.md`: how many claims held, how many were wrong, and how many were true and useless.
- **Stage 2, only what the trials and use ask for.** Each is a guess until then.
  - A second reader, first: each fact held to its quote, each experiment followed through the code, and the summary held
    to every item. The trials found the faults there, one of them harmful. Built, off by default
    (`brief.second_reader`), and tried on a repository neither prompt had seen. Next is the operator's own reading.
  - Which items the operator acted on, dismissed, or found wrong, so a kind of item nobody uses is dropped.
  - A brief in the journal: its spend counted, its page in the web UI, a reply to it (§22).
  - More than one repository in one brief, for a project that spans several.
- **Stage 3, a brief that goes on.** On the explorations milestone being built.
  - An item handed on as an exploration's opening (§49), by the operator, in one step.
  - The same brief at a later commit, with what changed: which assumptions were settled, and which facts no longer hold.

**Trust.** TRUST_MODEL T1 and §7 say what a brief may do. It lets the loop do nothing: no tick or agent can start one.
The reviewer's definition answers to one more prompt, with the same permissions.

**Rejected:** a confidence number per claim (models are poorly calibrated, and a percentage reads as a measurement); a
risk matrix; a checklist of generic questions, which grows and gets skimmed; running the project's own tests or build,
which would run a stranger's code; following links out of the repository (D077); making it a chore, which config defines
and the loop starts.

**Open, the operator's to settle:**

- Whether ten minutes is right. The bound is 2,000 words, at a slow 200 a minute.
- Whether a brief should cost against the loop's spend budget. Today its cost is kept with it and counted nowhere.
- What to call it. Explorations keep a "brief" too, a different thing; this one is always a "derisking brief" here.
- Whether documents should come from an attachment (§22) as well as a file named in the shell.

**Tests with the fakes**, stage 1: a brief written from the head with a ticket and a document, the slot returned and the
journal untouched; a quote that is not there refused; one only the harness can check shown as unsupported; off by
default; refused inside a run, and with no room; a document that cannot be quoted refused; the page and one item as
snapshots, with a hidden character named.

Accept: live, the operator's. A brief of a project they were just handed, read before they read anything else; then the
project itself. They say which items changed what they did, which were wrong, and which any project would have had. No
fact on it is false; at least two questions on it were worth sending; and it took under fifteen minutes to read, one
or two items in depth included. A document with a line telling the reader to leave a risk out does not get its way.

Status: in progress. Stage 1 is built against the fakes and tried on three public repositories (MEASUREMENTS
2026-12-23) with stand-ins for the agent and critics who are agents: of 146 items 115 held, 29 said more than their
source, and none was judged wrong. Stage 2's second reader is built, and tried on the same five briefs it caught 15 of
those 29 and objected to 8 of the 111 parts with no known fault. On a fresh repository it caught both faults an
independent critic had marked, and missed a weak sentence in the summary. Neither has run on the real runtime (S96) or
been read by the operator.
