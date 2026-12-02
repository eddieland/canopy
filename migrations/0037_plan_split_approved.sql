-- Whether the operator approved the plan's split (DESIGN §25, ROADMAP M74): its `implement` then does the first piece
-- and files the rest as follow-ups. Set or cleared by each approval, and never the planner's: 0 for a plan approved
-- whole, by its planner, or not approved, as for every plan from before canopy asked.
ALTER TABLE plans ADD COLUMN approved_split INTEGER NOT NULL DEFAULT 0 CHECK (
    approved_split IN (0, 1)
    AND (approved_split = 0 OR (approved_channel IS NOT NULL AND approved_channel != 'planner'))
);
