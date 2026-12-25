-- What each tick derived in shadow for a ticket only `ci_red` held for (DESIGN §37, ROADMAP M38): what the harness
-- would do about the red build of its one unit, so `canopy agreement` measures it against the overseer. The PR's labels
-- are not kept past the next read, so what they said has to be derived in the tick.
CREATE TABLE build_derivations (
    id          INTEGER PRIMARY KEY,
    tick_id     INTEGER NOT NULL REFERENCES ticks(id),
    ticket_key  TEXT NOT NULL,
    repo        TEXT NOT NULL,
    action      TEXT NOT NULL CHECK (action IN ('resume', 'wait', 'leave')),
    -- The checks a resume names, or why it waits or is left to the overseer.
    reason      TEXT NOT NULL,
    -- What holds it, for a wait alone.
    held_by     TEXT CHECK (held_by IN (
        'hold_label', 'failed_run', 'runtime_failing', 'blocker_red', 'attempt_limit', 'cooldown'
    )),
    -- The workers free then: with none left for it, a `resume` says nothing about the overseer's `wait`.
    free        INTEGER NOT NULL,
    CHECK ((action = 'wait') = (held_by IS NOT NULL))
);

CREATE INDEX build_derivations_tick ON build_derivations(tick_id);
