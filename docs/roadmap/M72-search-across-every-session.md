# M72. Search across every session the runtime keeps

DESIGN §12, §13, §22, §26, and §28, TRUST_MODEL T1, T3, T4, T6, T7, and T8. Every session the runtime keeps, canopy's
and the operator's own in any directory, listed on a Sessions page and found from the search page and
`canopy sessions [WORDS]`: by its title at `sessions.search = "titles"`, and at `text` by what it said, through an FTS5
index at `.canopy/sessions.db` that keeps no text of its own, kept in step in the loop's waits, over the `read` cut;
`sessions.exclude` keeps a directory out, and `off`, the default, reads and serves nothing more.

Status: done 2026-12-01.
Learned: closed on the operator's live check, run on their real record. Stage 0 measured before anything was built
(MEASUREMENTS 2026-11-10): every cut passed, the widest searched in 0.027 s with an index 0.6% of the runtime's
database where a plain scan took about 70 s, so the index holds the `read` cut. Telling canopy's sessions from the rest
had to read only the sessions a page holds, by an index of each run table's sessions, once the spend's read was seen
growing with every run recorded. The reopen command, `opencode --session ID` in the session's directory, assumed of
OpenCode 2 from 1, held. The index's size and a search's time on the real record, beside stage 0's, are not yet
recorded: SCENARIOS S86.
Next: canopy's sessions out of the runtime's own list stays on the deferred list, with its trigger.
