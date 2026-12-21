-- Plan runs the operator granted an epic past `policy.max_plan_attempts` (`canopy grant epic:N plan`, DESIGN §22, §43).
-- Only ever added to: the epic's limit is the policy's plus the sum of its grants, and every plan run still counts
-- (D030). The operator's word alone writes a row; no agent canopy runs can add one.
CREATE TABLE epic_grants (
    id          INTEGER PRIMARY KEY,
    epic_id     INTEGER NOT NULL REFERENCES epics(id),
    runs        INTEGER NOT NULL CHECK (runs > 0),
    granted_at  TEXT NOT NULL
);

CREATE INDEX epic_grants_epic ON epic_grants(epic_id);
