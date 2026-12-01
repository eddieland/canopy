-- How many `### Step` and `### Decision` headings a plan has (DESIGN §25): the work as its planner divided it, and the
-- choices it left to the operator. NULL for a plan that could not be measured, and for every row measured before these
-- columns, whose older version the report does not read: the tick measures each plan again.
ALTER TABLE plan_metrics ADD COLUMN steps INTEGER CHECK (steps >= 0);
ALTER TABLE plan_metrics ADD COLUMN decisions INTEGER CHECK (decisions >= 0);
