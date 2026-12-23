-- What a round that ended `stuck` asked the operator, or one that ended `done` concluded, as it reported it (DESIGN
-- §47): the round's own words, kept on the round, so where its exploration stands is told in canopy's.
ALTER TABLE exploration_rounds ADD COLUMN said TEXT;
