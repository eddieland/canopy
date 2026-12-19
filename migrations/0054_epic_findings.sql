-- What a member's worker found of its epic's approved plan that could not hold (DESIGN §43): a requirement or a
-- contract, by its id, and why, in the worker's words, from its `implement` or `resume`. `epic_plan_id` is the approved
-- plan the run worked within, whose ids the harness held the finding to; a finding is open while that plan is still
-- the epic's latest approved one. `provisional` is 1 for a contract that plan marked provisional, which raises no
-- attention item. The run's result alone writes a row, as the harness closes it: the finding is data (TRUST_MODEL T1).
CREATE TABLE epic_findings (
    id            INTEGER PRIMARY KEY,
    epic_id       INTEGER NOT NULL REFERENCES epics(id),
    epic_plan_id  INTEGER NOT NULL REFERENCES epic_plans(id),
    run_id        INTEGER NOT NULL REFERENCES runs(id),
    ticket_key    TEXT NOT NULL,
    ref           TEXT NOT NULL CHECK (ref GLOB 'R[1-9]*' OR ref GLOB 'C[1-9]*'),
    why           TEXT NOT NULL,
    provisional   INTEGER NOT NULL CHECK (provisional IN (0, 1)),
    at            TEXT NOT NULL,
    UNIQUE (run_id, ref)
);

CREATE INDEX epic_findings_epic ON epic_findings(epic_id, epic_plan_id);
