# Getting a ticket worked

Add the operator's queue label (`tracker.labels`, `agent-ready-<user>` by default) to an open ticket that
`tracker.query` finds. The next live tick with free capacity that runs the query dispatches it: every tick, unless
`tracker.query_every_minutes` spaces the query out. To preview, run `canopy tick --dry-run`, then `canopy decisions`.

Or start it privately with `canopy start KEY`. Workers read a started ticket but never comment on, label, or edit it;
its conversation stays in canopy's journal. A worker's question shows as `awaiting_reply` on the attention list and in
`canopy show KEY`; `canopy reply KEY 'answer'` answers it, and the next tick resumes the work. Tracker comments on a
started ticket are never instructions. A started ticket stays private whatever labels it carries, and `stop` does not
change that: to have a ticket worked publicly, label it and never start it.

To give a ticket's runs a text file, such as a design doc or an SVG figure, `canopy attach KEY FILE`, even before any
tick has seen the ticket: its first run then gets it, whether the label or `canopy start` brings it in.
`canopy detach KEY NAME` removes one.

## Steering a worker

- **Answers and retries.** A worker that needs an answer posts its question as a ticket comment and adds
  `tracker.needs_human_label`. A comment from an account in `trust.authorized_repliers` resumes it on a later tick, or
  retries after a run went wrong; anyone else's comment is ignored.
- **Splits.** An authorized replier's comment asking for a split (such as one ticket per repository) makes the
  ticket's next run file the pieces as linked follow-up tickets with no labels; label or `canopy start` each one to
  have it worked. Without such a comment a ticket is never split.
- **PR reviews.** Only reviewers in `trust.trusted_reviewers` (GitHub logins, and `canopy:review` for canopy's own
  reviewer) send a worker to their PR comments unasked. Anyone else's wait as `untrusted_review` until the operator
  answers in canopy, with `canopy reply KEY 'use your judgement on the bot's review'` or the web UI: the reply is the
  worker's instruction, the comments stay data, and nothing of the reply reaches the ticket. A reply saying to leave
  them lets the ticket move on.
- **Comment marks.** Workers post as the operator, so each comment they post starts with `trust.comment_prefix`
  (`CANOPY:` by default) and ends with `trust.comment_suffix`, whichever are set. A comment carrying those marks is a
  worker's: it never resumes, asks for a split, or asks for changes, whoever wrote it. Do not start a reply meant to
  steer a worker with the prefix.
