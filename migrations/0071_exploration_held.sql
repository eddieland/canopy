-- When an assigned idea held, remember the files it held against. Older rounds made no such record.
ALTER TABLE exploration_rounds ADD COLUMN held_against TEXT;
