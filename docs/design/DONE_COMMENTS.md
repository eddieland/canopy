# The comment on a done ticket

Part of the canopy design, normative like all of it: the one comment canopy posts of its own, on a public ticket it
marks done. Sections are numbered across the whole design; the [README](README.md) has the map. Previous:
[What a run changed](RUN_CHANGES.md). Next: [Explorations](EXPLORATIONS.md).

## 46. The comment on a done ticket

canopy marks a ticket done in its journal and never moves it in the tracker (§7, TRUST_MODEL §6), so a ticket whose
PRs merged stays open with nothing on it that says so. With `trust.done_comment`, private (§12) and off by default,
canopy comments on it once, so whoever closes tickets knows.

- **When.** A live tick's done mark notes the comment only where the harness's own journal bears the mark out: the
  ticket is public (§22), the `tracker` source last saw it open, and each of its units has a PR the `vcs` source saw
  merged (§30). Where the done mark is the overseer's word, the comment never rests on it alone. A ticket the tracker
  closed needs none.
- **What.** The harness's own fixed words, naming the PRs, with the workers' marks (D069): it posts as the operator
  (D010), and the marks keep any reader, canopy included, from taking it for their reply. No model writes it, and
  nothing in it is a command a tracker acts on.
- **How.** Through the `tracker` source's `post_cmd`, as a run's comment on its ticket posts (§29), so the key needs
  one, and the harness opens no connection (D003). A ticket gets one comment, ever: a post that does not say how it
  ended is never run again, and one that says nothing was posted is tried on a few later ticks, then left.

Rejected: a notification sink that comments (it holds no marks, and a delivery tried again posts twice); a worker or
the overseer writing it (a model's words in the operator's name, where fixed ones do).
