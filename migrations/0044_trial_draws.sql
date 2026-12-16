-- A ticket drawn into a model trial (DESIGN §13): the arm it was drawn into, which its runs of the trial's agent keep
-- for the ticket's life, or NULL for the control, whose runs take their model as any other ticket's do. A trial is
-- named by its agent and the date it ends, `until`, as configured when the ticket was drawn; `bucket` is the plan size
-- it was drawn within, its planner's effort or `unsized`, so each arm is compared with the control on plans of one
-- size. A ticket is drawn at most once per agent, at its first implement after its plan is approved, and never after
-- an implement has run. Never removed, so a trial's report reads after its config is gone.
CREATE TABLE trial_draws (
    ticket_key  TEXT NOT NULL REFERENCES tickets(key),
    agent       TEXT NOT NULL CHECK (agent IN ('worker')),
    until       TEXT NOT NULL,
    bucket      TEXT NOT NULL,
    arm         TEXT,
    plan_id     INTEGER REFERENCES plans(id),
    drawn_at    TEXT NOT NULL,
    PRIMARY KEY (ticket_key, agent)
) WITHOUT ROWID;
