# Editing standing instructions

Each agent's standing instructions (`paths.<agent>_instructions`, or `<agent>.md` in `paths.instructions`) are in every
run of that agent, and a file a run cannot take refuses every one of them: a worker's dispatch as `bad_prompt`, the
overseer's whole tick. A run takes at most 4096 bytes of UTF-8. The bound counts bytes, not characters: `…` is three.

Before any edit to one of these files, check the whole text you mean to save, not only what you add:

```sh
canopy instructions check worker proposed.md      # or `-` for stdin, or --text '...'
```

Exit 0 means a run would read it, and the line says how many bytes are left. On exit 1, trim and check again; never
save a file that fails. A `warning` names a character that hides text from a person, by line: take it out unless the
operator put it there on purpose. After saving, `canopy instructions check worker` checks the file as it stands.
