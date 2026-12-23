# tests/AGENTS.md

How canopy's Python tests are written: the fakes, the shared fixtures and helpers, and the scenario. The repository's
`AGENTS.md` still applies, its Testing section first, and `src/AGENTS.md` says how to write the Python.

## Where a test goes

- A test module sits parallel to the package it tests: `tests/canopy/runs/` holds the tests of `canopy.runs`, and
  `tests/canopy_sandbox/` those of the workspace member `canopy_sandbox`. A feature's tests go with the package that
  owns it, even when they drive it through the CLI; only tests of canopy as a whole (its layers, its models, its
  property tests, the OpenCode canary) sit in `tests/canopy/` itself. `tests/canopy/test_layers.py` fails on a test
  module anywhere else.
- What two test modules share lives in one place, never in a test module: `tests/canopy/conftest.py` for fixtures
  (`conn`, the workspace's journal; `ctx`; the web UI's mock `backend`; `ws`; `notified` and `sink_script`, notification
  commands that record what they are sent), `tests/canopy/helpers.py` for helpers (`in_tick`, with `ends_ok=True` for a
  tick that ends as the block does; `in_run`; `decisions`, `last_tick`, `dispatch_and_run`, `messages`; `present`, for a
  row the test knows is there; the overseer's moves, each a call of one of its tools, `decides`, `waits`, `raises`,
  `ticket_sets`, or any `calls(...)`, which `overseer_calls` makes in this process; and scripting the fake agents:
  `overseer_does(decides(KEY))`, `worker_does(sleep=60)`, `chore_reports`), and `web_helpers.py`, `review_helpers.py`,
  and `scenario_helpers.py` beside it. A test module imports from no other; `tests/canopy/test_layers.py` fails
  otherwise. Look there before writing a helper, and move one there once a second module needs it. A test that plays
  an overseer, a worker, or another agent scripts it through those helpers, not by patching its `FAKE_*` variables
  itself; `test_procs.py`, which tests the runner rather than a role, sets them directly.
- Every test directory has an `__init__.py`, `tests/` included (D019). ruff's `INP001` fails the lint on one that does
  not. The root one matters most: without it, `tests/canopy/` is imported as a package named `canopy` and shadows
  `src/canopy`.

## Patching

- Patch as a context manager. Import the namespace, `from unittest import mock`, and spell it out:
  `mock.patch.dict(os.environ, {...})` for environment variables (pop a variable inside the block to unset it),
  `mock.patch.object(module, "NAME", value)` for an attribute, and `contextlib.chdir` for the working directory. ruff
  fails the lint on `pytest.MonkeyPatch` and on `from unittest.mock import ...`.
- A mock is specced: `mock.patch.object(module, "fn", autospec=True)`, with `side_effect` or `return_value` for what
  it does, or `mock.create_autospec(...)`, so a call the real thing would refuse fails the test. Never a bare
  `Mock()` or `MagicMock()`; ruff fails the lint on them. Patching a plain value (a limit, a constant) needs no spec.
- A patch lasts as long as its `with` block. A fixture that patches yields inside the block. A helper that sets up
  state for the code after it is a context manager (`with in_tick(conn) as tick_id:`, `with worker_does(...):`), and
  a helper that needs a patch only while it runs opens and closes its own. `hermetic_agent_env` restores the whole
  environment after every test, as a backstop, not a license to set `os.environ` directly.

## Fakes and fixtures

- `tests/fakes/treehouse` is an executable fake that speaks the same CLI (`status --json`, `get --lease --json`,
  `return`) and keeps its state in a temp file. It is put on `PATH` by fixtures.
- The fake agent command is `tests/fakes/agent`, a script that prints a configurable final JSON line. Tests configure
  it through an env var.
- Fixtures live in `tests/conftest.py`: `fakes_on_path`, `treehouse_state` (the fake pool's state file), `agent_log`
  (what each fake agent run saw), and `canopy_env` (a workspace of one repository, `repo`, and a user config in a temp
  directory, with HOME pointed there; commands that name a repository pass `--repo repo`; `append_user` and
  `append_shared` add to its config files). Each fake's docstring lists the env vars and state keys it reads. The fake
  agent can call canopy's tools through the server its inline config names (`FAKE_AGENT_TOOLS`), which is how a test
  plays an overseer calling `canopy_decide`, and run commands (`FAKE_AGENT_COMMANDS`). Beside them are the plain
  helpers every test may need: `git`, and `executable` for a script a test puts on a path.
- A test opens a journal through `canopy_env.journal()`, or the `journals` fixture for one outside a workspace, never
  `db.connect` directly: those close it when the test ends. A connection, file, or pipe left open raises a
  ResourceWarning, which fails the test like any other warning.
- A test's workspace runs the runtime version `--runtime` names, 2 by default (`make test RUNTIME=1`), and CI runs the
  suite under each, so the deprecated OpenCode 1 meets the whole suite until it is dropped. An expectation that differs
  by version follows `canopy_env.runtime`, as the helpers that know each shape take it (`given_server`,
  `model_list`). A test that tells OpenCode 1's own story, its commands or the shapes its fakes play, is marked
  `opencode1` and runs on 1 under either; those marked are what is left to port before 1 is dropped.

## Scenarios

- A test that tells a ticket's story, ticks and runs and the operator's commands in turn, tells it through the
  `scenario` fixture (`scenario_helpers.py`): `scenario.tick(dispatches(kind=RunKind.RESUME, ...), worker=pushes())`
  checks the tick's exit and waits for the runs it started, and `scenario.run(...)` runs one without the overseer. The
  workers of a tick that dispatches several tickets each play their script as made for their own ticket, so `pushes()`
  pushes that ticket's branch, and `workers={"PROJ-2": fails()}` gives one ticket a script of its own. The
  overseer is played whole: `scenario.tick(queried=["PROJ-9"], code=1)` is a tick that leaves a duty undone, and
  `result=` and `exit_code=` one it fails. A run comes back as a `Ran`, with its `reasons`, its worker's `prompt`, and,
  from `scenario.run`, what its `canopy _run` printed (`.printed`), the run log among it; `runner=` gives that run a
  runner of its own, one that times its worker out. `scenario.refuses(...)` is a dispatch canopy turns down, as the
  decisions it made instead, and `scenario.time_passes(minutes=31)` moves the journal's times into the past, never an
  `UPDATE` of one table's times.
- A review is the overseer's move as a dispatch is: `scenario.review(reviews(sha, ticket=KEY), reviewer=...)` starts one
  in a tick of its own and does it in this process, giving back a `Reviewed`, and `scenario.refuses(reviews(...))` is
  one canopy turns down.
- The config is set the same way: `scenario.configures(policy={"max_resume_attempts": 2})` merges keys into the user
  file, or into the `"workspace"` or `"private"` file named first, never TOML appended to whatever table is last.
- A run the story goes on around is held at work, `scenario.starts(...)` or `scenario.tick(..., hold=True)`, whatever
  role its agent plays, and a review the same way, `scenario.starts_review(reviews(...))`, until the test says it
  `finishes()` or `dies()`, rather than an agent left to sleep or a row with a made-up pid.
- The operator is played whole too: `scenario.operator("grant", KEY, "fix-ci", code=1)` is a command canopy refuses,
  and it and a tick give back what canopy printed (`.out`, `.err`; a tick's `.printed`), and a refusal what it said,
  read from the move rather than from `capsys`. So is one of the overseer's calls outside a tick it runs:
  `scenario.overseer(ticket_sets(KEY, phase="approved"), error=True)`, in a tick of its own, or in one shared with
  the others inside `with scenario.ticking():`, giving back what it came back with (`.text`, `.error`). A key the
  story drops is set to None, `configures(notify={"sinks": {"slack": None}})`, and a worker that sends drafts
  `sends_drafts([...])`.
- A story in the workspace of two repositories, `api` and `web`, is told the same way through `ws_scenario`, whose
  pools are seeded: each dispatch names its repositories, `dispatches(repo=("api", "web"))`, and a joint run's worker
  `pushes(repos=("api", "web"))` in each.
- A scenario keeps the story as it played, and a failed test's report prints it, a numbered step for each move; a step
  the scenario cannot record stays out of it, so prefer a verb where one fits. A step the verbs do not cover is written
  with the helpers above, in the same test; a verb two tests need goes there.

## Whole-canopy tests

- One end-to-end test runs `canopy tick --dry-run` against the fakes and asserts on the `decisions` and `ticks`
  tables.
- What canopy renders whole, such as the overseer's state block, is held by a snapshot test: a journal written by hand,
  the output compared with syrupy's `snapshot` fixture, or `markdown_snapshot` for a file a person can read whole,
  recorded in the test's `__snapshots__/` directory.
- When a test is suspected of being flaky, run it many times over: `make burn-in` runs the tests a branch changed, or
  every test with `ALL=1` (`make ui-e2e-burn-in` for a Playwright spec), and the Flaky tests workflow does the same on
  CI's runners, on demand. Nothing runs them for you.
- `tests/soak/` is the soak machine: seeded plans of trouble (dying ticks and workers, outages, red CI, clock jumps)
  played against the real loop over a fake world, with canopy's promises checked after every tick. CI plays a few short
  seeds; `make soak` plays many long ones, by hand. A guard added to canopy gets an invariant in
  `tests/soak/invariants.py` where one can be read from the journal, and a sabotage case in `tests/canopy/test_soak.py`
  that takes the guard out and shows the machine sees it. A bug it finds is fixed with a test beside the code it was in.
- `canopy tick --dry-run` writes the overseer's plan to the `decisions` table; that table is the evaluation corpus for
  prompt changes, not a test. A prompt's size in `.agents/sizes.toml` shows in the diff by how much it grew or shrank:
  `tests/canopy/test_prompt_sizes.py` names the line to update, and `make prompt-sizes` prints the sizes with estimated
  tokens.
- `make bench-loop` prints the loop's latency over the fakes, with a queue as large as a live one: where a tick's time
  goes by step, and how long one event on one ticket waits for its ask and for its run's start, read from the journal.
  It is for the before and after of a change to that path, the same command on the change's base and on the change,
  at its default scale: `SCALE=0.01` is a quick look, too noisy to quote.
  `tests/canopy/loop/test_loop_bench.py` says what it models and what it cannot show. Nothing runs it for you: CI
  runs only a small cycle of it, to keep it working.
