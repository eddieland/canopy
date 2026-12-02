-- How many notes, and lessons, the cap left out of a run's prompt (DESIGN §28): the digests' counts as the prompt was
-- rendered, which a search reaches and the run did not read. NULL for a tier the run was not served at `use`, and for
-- every run rendered before these columns.
ALTER TABLE run_memory ADD COLUMN notes_left_out INTEGER CHECK (notes_left_out >= 0);
ALTER TABLE run_memory ADD COLUMN lessons_left_out INTEGER CHECK (lessons_left_out >= 0);

-- How many kinds of work a tick's state block left its overseer after the harness's decisions (DESIGN §39), each one
-- of tickets to decide, chores to run or wait on, and reviews to start or wait on: with none, it runs no overseer. NULL
-- for a tick that ended before its block was rendered, and for every tick before this column.
ALTER TABLE ticks ADD COLUMN left INTEGER CHECK (left >= 0);
