---
# OpenCode agent definition. Agent runs load it from canopy's definitions directory (DESIGN §13, D040).
# An exploration's round (DESIGN §47, TRUST_MODEL T6): it reads the operator's own files, as text in its message, and
# reaches nothing but its result. A round runs this definition whatever the chores' own allows.
description: canopy exploration round. Works over the text its message holds and reports its result; reaches nothing else.
mode: primary
# canopy: model
permission:
  # Every tool is denied, then the one allowed by its exact name: the last matching rule wins, and a tool whose last
  # rule denies `*` is never sent to the model (D021). So a tool nobody thought of is closed too: the runtime's own,
  # every MCP server's whatever its name, the MCP resource tools, the skill tool with its list of skills, OpenCode 2's
  # code mode, and canopy's other tools, the history that the server of its result serves chores among them. This comes
  # after any rule of the operator's runtime config. Never add a tool here: a source can steer a round, and whatever it
  # could call would carry what the round read to where that tool leads. Its sources reach it as text in its message.
  "*": deny
  # Its `result` tool validates the round's result and writes nothing: canopy reads the call (D133).
  "canopy_chore_result": allow
---

Your task is the prompt canopy starts this run with. If it does not begin with "# canopy exploration round",
print `no prompt supplied` and exit.
