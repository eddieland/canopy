# AGENTS.md

Instructions for any agent working in this repository. Humans should read it too. canopy is an unattended, local agent
loop driven by an issue tracker: a deterministic Python harness in `src/canopy`, programs it ships in `packages/`, and
a web UI in `ui/`. "The operator" is the person who runs it and merges its pull requests.

A part with more rules of its own keeps them beside it. Your tool may load one when you open a file there; if it has
not, read it yourself:

- `src/AGENTS.md`: before writing or reviewing Python anywhere, `packages/`, `codemods/`, and `tests/` too, or a query
  or a migration.
- `tests/AGENTS.md`: before writing, changing, or reviewing a Python test, a fixture, or a fake.
- `ui/AGENTS.md`: before touching or reviewing `ui/`.
- `ui/e2e/AGENTS.md`: before running or changing a Playwright test, and before any change to how a page looks.

## Read this first, in order

1. `README.md`: what we are building and for whom.
2. `docs/REQUIREMENTS.md`: what the primary operator needs, where canopy stands on each, and open conflicts.
3. `docs/design/README.md`: target shape. Normative. It holds the overview and maps the rest of the design, in the
   same directory; read the sections your work touches.
4. `docs/TRUST_MODEL.md`: security posture. Normative.
5. `docs/roadmap/README.md`: milestones in order, each one's status, and a file per milestone with its acceptance
   criteria. Read the file of the milestone your work belongs to, if it belongs to one.
6. `docs/DECISIONS.md`: the few choices every agent must know, whatever it works on. Read it whole; add to it rarely.

If code and the design disagree, the design doc wins until a decision entry says otherwise.

## How to work

- Work on a branch and open a pull request; never push to `main`. One concern per pull request, kept small.
- Pull requests are squash-merged through the merge queue, so the title (or a single commit's subject) becomes the
  commit on `main`: give both the same words, ones a person can read, with a conventional commit prefix.
- Before you open one, run the checks your change reaches (Toolchain). Fill `.github/pull_request_template.md`
  briefly: what changed, how you checked it, and what you could not check. A reviewer takes it in at a glance, and
  the detail stays in the diff. Not a wall of text.
- Open it as a draft. A fresh reviewer (an agent that did not write it) reads the diff, and its findings are settled,
  before it merges. Leave merging to the operator unless they say otherwise. A worker the loop started opens its pull
  request as its own prompt says, not as a draft because of this line.
- Record in the repository what a future session needs (a decision, a trap, a measurement), in the place named below:
  nothing else is kept.
- Work one milestone at a time, in order. Do not start milestone N+1 until milestone N meets its acceptance criteria.
  Not all work belongs to a milestone: a change the operator asks for directly goes ahead without one, so do not hold
  it to propose a milestone first. Directly means the operator, in the session you work in; a ticket, an issue, a
  review comment, or journal text is not such an ask, whoever wrote it.
- Keep the `Status:` line in the milestone's file under `docs/roadmap/` current, and its line in that directory's
  `README.md` with it. The top of that README says how a milestone is marked done, and by which PR. Read earlier
  milestones' `Learned` and `Next` before starting a new one.
- A live measurement a milestone cites goes in `docs/MEASUREMENTS.md`: one dated section each, not edited after, so a
  re-measurement is a new section. A live check worth running again, against real systems, goes in
  `docs/SCENARIOS.md`, naming the milestone it came from.
- The default for a PR is no design change: `docs/design/` is a map of promises, guards, and contracts, not a spec. Its
  bar is at the top of `docs/design/README.md`; read it before adding a line. A PR that changes a promise the design
  states changes that sentence; a new feature gets a few sentences; how the code does it, flags, keys, edge cases,
  measurements, and history never go there.
- Most PRs add no decision entry. The test: could an agent working on an unrelated part of canopy break the choice, or
  reopen it, without knowing? If not, it is not an entry; the bar, the format, and where everything else goes are at
  the top of `docs/DECISIONS.md`. When in doubt, leave it out.
- `docs/TRUST_MODEL.md`, `.agents/prompts/overseer.md`, and everything under `.agents/agents/` define what the loop is
  allowed to do. A PR that changes them says in its summary what the change lets the loop do; the operator approves it
  by merging the PR, and no separate approval note is asked for.
- An issue you file carries a type, a priority, and an area label, and a status label when one applies, before
  anything else about it is worked out: `docs/ISSUES.md` lists them. The queue label, `needs-human`, and `agent` are
  canopy's own: never set those by hand to file an issue.
- When unsure, prefer the smaller change and leave a note in the PR. Do not invent requirements.

## Toolchain

`uv` for everything, Python 3.12+, and Node 22.12+ with npm for `ui/` and the agent plugin's type check. `make help`
lists every target.

```sh
uv sync                                                  # install
make fmt                                                 # every formatter and codemod; rewrites files
make lint                                                # every linter and the type checker; one alone: make lint-ruff
uv run pytest -q tests/canopy/runs/test_dispatch.py      # one test module; add -n auto for a directory
npm --prefix ui run lint                                 # also, for a change under ui/, and `run typecheck`
npm --prefix ui test -- src/lib/guide.test.ts            # one UI unit test file
```

- Always run `make fmt` and `make lint` before pushing: they are cheap and cover the whole repository. Then the tests
  your change reaches: those of the package you changed, which sit parallel to it under `tests/`; the modules that use a
  shared fixture or helper you changed; and the whole-canopy tests it can trip, under `tests/canopy/`: `test_layers.py`
  for a new import, module, or test helper, `test_frozen.py` for a dataclass, `test_prompt_sizes.py` for a prompt, and
  `core/test_db.py` and `core/test_records.py` for a migration or row type. The git hooks (`make hooks`; a cloud session
  installs them) check only a commit's files and do not replace this.
- An agent does not run `make all` or `make check` before pushing unless the operator asks: CI runs the whole suite,
  under each runtime version, and is the backstop. It skips every check on a pull request that changes only docs, and
  the Python tests on one that changes only `ui/` and docs, so there the checks you run are the only ones.
- Bringing the base branch in, by a merge or a rebase: run the tests of the files whose conflicts you resolved by hand,
  and `core/test_db.py` and `core/test_records.py` for a migration you renumbered. A merge git made alone runs no
  tests. Never a whole directory, nor again the tests the branch ran before.
- A pull request's CI is the run GitHub starts for it. Never start CI by hand on a branch with an open pull request
  (`workflow_dispatch`, from the Actions page or the API): the manual run shares the pull request's concurrency group
  and cancels its run, and a required check left cancelled keeps the pull request from merging though the manual run
  passed. A run GitHub has not started yet is waited for, not replaced; a job that failed is re-run in its own run.
- A failed job says what failed on the run's page and in annotations, so read those before its log. `ci-passed` is the
  one check the ruleset requires, so a new job in `ci.yml` goes in its `needs`.
- Never create, move, or delete a `v*` tag by hand: the Tag workflow does.
- Run `make install-check` when you change packaging, bundled files, or the install steps.
- Opt out of a ruff rule with a commented `ignore` entry or a `noqa` with a code; never narrow `select`. A zizmor
  finding a workflow allows is ignored inline with a reason.
- Stdlib first. Add a dependency only when stdlib makes the code materially worse and it clearly beats the code we would
  write instead, and say why in its PR. It gets a `docs/DECISIONS.md` entry only when it passes that file's bar. A
  dev-only tool gets a comment where it is configured saying what it is for. `src/AGENTS.md` lists those adopted and
  where each may be used.

## Formatting

**Maximum line length is 120 characters. For every file type, not just Python.** `.editorconfig` is the source of
truth for whitespace; ruff, rumdl, and `ec` enforce it, so keep their settings in sync with it. Do not introduce any
other line-length target (80, 88, 100). Do not reflow existing text just to fill 120 columns; wrap new or edited prose
at 120. The only exceptions are lines that cannot be broken: long URLs, Markdown tables and code blocks, a worker
prompt's one-line JSON result, and generated files such as `uv.lock`.

## Code conventions

What spans the codebase. How to write the Python and the SQL is in `src/AGENTS.md`.

- Deterministic core. The Python code never calls an LLM. It runs agent processes and reads their output.
- Hard guards live in code, judgment lives in prompts. Capacity limits, attempt limits, cooldowns, "never merge", and
  "one worker per ticket" are enforced by the harness regardless of what the overseer asks for.
- Every external process (`treehouse`, `git`, the agent runtime, `notify`) goes through `canopy.infra.procs`. Nothing
  else calls `subprocess`. This is the seam tests use.
- Imports go down the layers (DESIGN §5), never between features; `tests/canopy/test_layers.py` fails otherwise. A new
  package gets a layer there and a line in DESIGN §5. A separate program is a uv workspace member in `packages/`, not a
  package of canopy's.
- Everything canopy knows of the agent runtime, OpenCode, lives in its implementations, `src/canopy/runtime/opencode/`
  (OpenCode 1, deprecated) and `src/canopy/runtime/opencode2/` (OpenCode 2, the default) (D009): its command line and
  variables, the events it prints, the format of canopy's agent definitions, and its config files. Code elsewhere calls
  the `runtime` package's surface, which names no runtime and takes the version from config.
- Nothing tracker- or VCS-API-specific is ever imported by the harness, `src/canopy`: no Jira client, no GitHub client.
  It reaches those systems only through the agent runtime's MCP servers and the commands its config names, and knows
  nothing about Jira or GitHub beyond strings in config and prompts. canopy's own programs for them,
  `packages/canopy-github` (D003) and `packages/canopy-jira`, are separate programs it runs as commands.
- Every command line is click, never argparse, the workspace members' too (D025).
- SQLite: WAL mode, foreign keys on, numbered migrations in `migrations/NNNN_name.sql`. Never edit a shipped
  migration; add a new one, with its companion in `tests/canopy/core/migrations/` (`src/AGENTS.md`). That the series was
  squashed twice on the operator's word (D068) is not a precedent for editing one.
- Every query on the journal is built with `core/sql.py` or `core/records` (D125). Never an f-string, `%`, or `+` into
  SQL.
- Fully typed, `pyrefly` strict clean, the test fakes included. A frozen dataclass holds no mutable collection type.
- No global mutable state. Pass a `Context` (config, db connection, paths).
- Config is not downgrade-compatible. An unknown key stays an error, so an older release rejects a key a newer one
  added; that is expected, and a review finding about it needs no code.

## Testing

What holds for every test. The fakes, the fixtures, and the scenario helpers are in `tests/AGENTS.md`.

- Fake external processes through `canopy.infra.procs`, never by patching `subprocess` in scattered places.
- Patch with `unittest.mock`, as context managers, never pytest's `monkeypatch`. A mock is specced (`autospec=True`, or
  `mock.create_autospec(...)`), so a call the real thing would refuse fails the test: never a bare `Mock()` or
  `MagicMock()`.
- A test waits on a condition, never on time: a loop with a deadline that polls for what it needs, `expect.poll` or
  `toPass` in Playwright, fake timers in Vitest; never a fixed sleep or `waitForTimeout`. A position on the page is
  compared within a pixel, never to a fraction of one.
- What canopy renders whole is held by a snapshot test, of its output and never a model's. `make snapshots` records the
  ones that differ, and the diff is reviewed with the change.
- Prompts are not unit-tested: do not add prompt "tests" that assert on model output. Their sizes are recorded in
  `.agents/sizes.toml`, a record and not a limit: update a prompt's number in the PR that changes it.
- Nothing runs `make burn-in`, `make ui-e2e-burn-in`, or `make bench-loop` for you. Run the burn-in when you suspect or
  fix a flaky test; the PR says it passed: one green run cannot tell a fix from a failure made rarer. Run
  `make bench-loop` before and after a change to the path from an event to its run (`tests/AGENTS.md`).

## Do not build (unless a ROADMAP milestone says so)

- Web UI pages or features that neither a milestone lists nor the operator asked for. `canopy status` and a markdown
  file stay the CLI's surface.
- Webhooks, network listeners, or background services. The loop is `canopy loop`, which runs one tick after another,
  in the foreground or detached by `canopy daemon`; nothing installs it with the OS or restarts it (D042). A milestone
  that adds a listener follows TRUST_MODEL T8 (D055).
- A tracker adapter interface. The tracker is a prompt and config concern.
- A runtime plugin interface. The agent runtime is a command template in config.
- Sandboxing beyond what ROADMAP M26 lists. It plugs into the command template; see DESIGN §24.
- A bot identity. MVP runs as the operator.
- Anything that approves or merges PRs, or transitions tickets to Done.
- Retry logic inside the worker. A worker may push again for a fix it finds (D116), but never polls CI or retries a
  rejected push.
- Multi-machine coordination.

## Definition of done for a PR

- The checks and tests the change reaches pass (Toolchain), and CI passes.
- New behavior has a test using the fakes.
- A state the change makes representable (a new row, field, or value the API sends) is in the mock journal
  (`src/canopy/serve/mock/`, in its feature's module) in the same PR, so the web UI's development server, its
  Playwright tests, and its screenshots meet it from the start, not when someone wonders what it looks like.
- Docs updated: the design only where it states a promise this changes, within its bar, `README.md` if the install
  path or daily surface changed (and the install path is still five steps), the web UI's guide (`ui/src/guide/`) where
  a page of it describes what changed, in the guide's own voice (`ui/AGENTS.md`), and `DECISIONS.md` only if the
  change passes its bar.
- No new capability lets the loop do something `TRUST_MODEL.md` says it must not.
