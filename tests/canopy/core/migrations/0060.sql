-- sha256 of 0060_exploration_round_said.sql: 929b1dabd4da844f71c6a0756a9996ee716d33d3371fcd95086b2073e5515f6e

-- Creates no table, so seeds no row; a round that asked the operator a question shows the column taken.
UPDATE exploration_rounds SET said = 'Which cluster do the builds run on?'
WHERE id = (SELECT min(id) FROM exploration_rounds);
