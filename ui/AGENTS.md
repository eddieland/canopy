# ui/AGENTS.md

Rules for any agent working in `ui/`, the web UI (D079). The repository's `AGENTS.md` still applies; this adds what is
specific here. Read `DESIGN.md` in this directory before changing anything visible. Read `e2e/AGENTS.md` before running
or changing a Playwright test, and before any change to how a page looks.

## Stack

Pinned exactly in `package.json`. Check the current docs for these versions before using an API; do not code from
memory, and do not upgrade in passing.

- Vite single-page app. No Next.js, no server rendering.
- React 19.3 with the React Compiler, through Oxc's port of it, still experimental. `<ViewTransition>` and
  `useEffectEvent` are stable in 19.3: never install `react@canary`.
- Tailwind v4, configured in CSS (`src/index.css`, `src/styles/tokens.css`). There is no `tailwind.config.js`.
- shadcn/ui on Radix, Vega style (`components.json`). Add components with `npx shadcn add <name>` and read
  `npx shadcn docs <name>`. If the registry is unreachable, port the source from shadcn's repository by hand as
  `src/components/ui/button.tsx` was: style classes inlined, `dark:` overrides replaced with tokens. Those wrappers are
  the only code that imports Radix, from the one `radix-ui` package; the lint refuses it, and any `@radix-ui/*`,
  elsewhere. A control Radix has a primitive for uses its wrapper, never hand-written ARIA state (`DESIGN.md`).
- TanStack Router (file-based, `src/routes/`) and TanStack Query.
- Tiptap on ProseMirror for the plan editor alone (D120): only `src/lib/plan-*.ts` and
  `src/components/plan-editor.tsx` import it, and only the pages that show a plan load it: a ticket's plan page, an
  epic's, the sample editor, a task's page, whose report it lays out read only (`PlanDocument`), an exploration's
  page, whose brief it lays out the same way, and a PR's page once its feedback plan's file is opened, which loads
  it then; never the ticket's page, whose plan card does not import it.
- Shiki for a review's diff and the code blocks of the guide and rich text alone (D121): only `src/lib/highlight.ts`
  and `src/lib/languages.ts`, its grammars, import it, and only on demand, each grammar its own chunk.
- mermaid for a plan's diagrams and the guide's alone (D131): only `src/lib/diagram.ts` imports it, and only on
  demand, from `src/lib/plan-diagram.ts` and `src/hooks/use-diagram.ts`, which show what it draws only as an image
  (mermaid lays the SVG out off screen while it draws, sanitized).
- jsdiff (`diff`) for a plan's word diff alone: only `src/lib/plan-diff.ts` imports it.
- cmdk for the repository, model, and author pickers' and the jump palette's searchable lists, which Radix has no
  primitive for: only `src/components/ui/command.tsx` imports it, and the lint refuses it elsewhere.

Add a library as the repository's `AGENTS.md` says, when it clearly beats the code we would write instead, and pin it
exactly like the rest. One that only a few files need is held to them, as Tiptap (D120) and Shiki (D121) are.

## Commands

From `ui/` (or `make ui-check`, `make ui-e2e`, `make ui-fmt` from the root):

| Command | Does |
|---|---|
| `npm run dev` | Vite on 127.0.0.1:5173, proxying `/api` to `npm run dev:api` (FastAPI over a mock journal on :8765) |
| `npm run check` | format check, lint, typecheck, unit tests, build: what CI runs |
| `npm run fmt:check`, `lint`, `typecheck` | its pieces, one at a time; `lint` and `typecheck` run `gen` first, and `typecheck` checks only what changed since its last run |
| `npm test -- <files>` | the Vitest files named |
| `npm run fmt` | remove unused imports (oxlint), then format and sort imports with oxfmt |
| `npm run gen` | write the uncommitted route tree and API types (from `canopy.serve`'s schema) where stale |
| `npm run test:e2e -- <specs>` | build, then Playwright against it, served by FastAPI; every spec when none is named |

## Rules

- **The lint is strict.** oxlint runs with type-aware rules; a rule turned off in `.oxlintrc.json` says why. Fix what
  it finds. A line that must break a rule carries `oxlint-disable-next-line` with the rule's name and a comment saying
  why.
- **Imports go down.** Each directory of `src/` is a layer, and imports only from those below it: `LAYERS` in
  `scripts/check-imports.mjs` says what each may import, and `npm run lint` refuses the rest, a held library outside its
  files (Stack) too. A component a page and the shell both use lives in `components/`. A test may import what sits above
  the code it tests.
- **Tokens only.** No raw colors and no `dark:` in components; a theme difference is a token change. The lint enforces
  it. See `DESIGN.md`.
- **Every export has a JSDoc comment**, and so does each field of an exported interface: what it is or does, in
  prose, with no types in it (`@param {string}`). The lint enforces both; a public member of an exported class needs one
  too, which the lint does not check.
- **No hand-written memoization.** The compiler memoizes. `useMemo`, `useCallback`, and `memo` are banned by the lint.
- **Every component and hook compiles.** The build skips one the compiler cannot compile and leaves it unmemoized
  without a word, so the lint refuses it (`react/todo`, `react/invariant`). Inside one: no `try` with a `finally`, no
  `??=`, `||=`, or `&&=`, no dynamic `import()` (load through a function at the module's top, as
  `src/hooks/use-diagram.ts` does), and a function it declares sits above every function and closure that calls it.
- **Types come from the server.** API types are generated from the pydantic models in `src/canopy/serve/schema/`:
  the shared ones in its `__init__.py`, and each feature's in a module of its own. To change a shape, change the
  pydantic model; `npm run gen` writes the types from it, and they are not committed. Import types from
  `src/api/types.ts`.
- **One place per query.** Keys and fetchers live in `src/api/queries.ts`; components call `useQuery(xQuery)`.
- **Live data comes from the stream, not polling.** Server pushes arrive through `useEventStream`: a list arrives whole
  and is written with `setQueryData`; an event about one thing (`ticket.changed`) marks its query stale, which refetches
  only if a page shows it (`src/api/live.ts` says which event does what). A new event type is a pydantic model in the
  `StreamEvent` union, a case in `applyStreamEvent`, and a check in `parseStreamEvent`. No `refetchInterval`, but for
  two reads that are not on the stream: the worktrees, since each read runs `treehouse status` and briefly takes every
  pool's lock, and the host's resources (`hostQuery`, `hostSamplesQuery`, `hostProcessesQuery`), since none of them is
  in the journal. Both refetch every 10 seconds, only in a visible tab.
- **Writes are mutations in `src/api/mutations.ts`.** Each calls the same server function as the CLI's verb, or, for
  what no command would do, a core function of its own with its guards, which TRUST_MODEL T8 names (D127); the
  client adds the session's token (`writeToken` in `src/api/client.ts`). A refusal is an `ApiError` with its `guard`;
  show it with `Notice`, which names the guard as the CLI does. Say what an action did in the CLI's words
  (`src/lib/outcomes.ts`).
- **Signed out is a state, not a route.** The shell shows the sign-in page whenever the session query says signed
  out, and any 401 sets that (`src/lib/query-client.ts`). Never keep the listener secret in the page: it is sent once,
  to `POST /api/session`.
- **Never blank content.** A skeleton only when `data` is `undefined`, and only while the read is pending: a page's
  main panel uses `PanelLoading`, which says why a failed read failed and reads again. Reserve space for anything
  async.
- **Typed search params.** Validate in the route's `validateSearch` and return every key, `undefined` when invalid:
  the router merges the result over the raw search, so an omitted key keeps the raw string (see
  `routes/runs.index.tsx`).
- **URLs are relative to the base path.** The app may be served under a prefix. Use `apiUrl()` and `basePath` from
  `src/lib/base.ts` and router `Link`s; never write `/api/...` or `/assets/...` as an absolute path.
- **No requests to another origin** at run time: no CDN fonts, icon fonts, analytics, or remote images. Bundle them.
- **Untrusted text stays text.** Journal content (tracker comments, agent output) is rendered as React children, never
  through `dangerouslySetInnerHTML`, which the lint refuses (`react/no-danger`). Free text goes through `LinkedText`
  (`src/components/linked-text.tsx`), which links its http and https URLs and nothing else (D113), except inside an
  element that is already a link. A plan in the plan editor is the one exception, not rendered by React: ProseMirror
  draws it from its schema (`src/lib/plan-schema.ts`), which keeps HTML and images as their characters and draws no
  link, so it stays text all the same. A node added to that schema keeps it so. A Mermaid fence is drawn beside its
  code as an image (D131), which runs no script and fetches nothing.
- **`npm run fmt` arranges** imports (removing unused ones), Tailwind classes, and the rest; do not do it by hand. It
  does not split a long string: split class lists across `cn()` or `cva()` arguments, since the lint fails on a line
  over 120. `cn()` lets a later class override one of its kind; a theme size or shadow off Tailwind's scale is named in
  `src/lib/utils.ts`, or it reads as a color.
- **Mocks are flagged.** `python -m canopy.serve --mock` serves the real API over a journal seeded from
  `canopy/serve/mock/`, a workspace of three repositories; the header shows `mock`. Its times are fixed around
  2026-10-08 12:00 UTC: a screenshot test freezes the browser's clock (`NOW` in `e2e/helpers.ts`). `src/api/mocks.ts`
  holds a few typed rows for unit tests.
- **The guide says what the pages do.** The operator's documentation is Markdown in `src/guide/` (`DESIGN.md`, "The
  guide"). A change to what a page shows or does updates the guide's page about it in the same PR, as a change to a
  behavior updates the design. Its links are checked by `src/lib/guide.test.ts`.
- **The guide has a voice.** World-class developer docs, with the undertone of a funny, sage staff engineer. Talk to
  the operator as `you`, in plain, direct sentences: lead with what a thing does and how to use it. The humor is dry
  and earned, an aside from someone who has seen a few incidents, never a pun for its own sake: it rides on a fact,
  never stands in for one, and stays rare enough to land (a few to a page, not one a line). Use dashes sparingly.
  `src/guide/overview.md` sets the bar; this voice is the guide's alone, not the CLI's, the design's, or a page's.
- **API docs.** The server serves Swagger UI at `/api/docs`, through the dev server too, once `npm run build` has run.

## Python side

Keep it to serving and wiring, in `src/canopy/serve/` (DESIGN §5, §22). The SPA fallback, caching, CSP,
Host and Origin checks, sign-in, and base path are there and tested in `tests/canopy/serve/test_serve.py`; the API
over a real journal and `canopy loop` serving it in `tests/canopy/serve/test_web.py`. A new route under `/api` goes in
its resource's module in `api/`, or in a new one listed on the signed-in router in `api/__init__.py`, and needs no
change to the rest; a write goes through `canopy.core.conversation`, never SQL of its own.

## Tests

- Unit tests (Vitest, happy-dom) sit next to the code as `*.test.ts(x)`. Test behavior, and what a component renders
  when that is the behavior: what shows in each state, its accessible names and roles, and words the CLI shares (a
  refusal's guard). Find elements by role, name, and text, as a person or a screen reader does, never by class, tag, or
  DOM shape; how it looks is the screenshots' job. Each file runs with a page, globals, and modules of its own, in
  worker processes the run keeps (`pool` in `vitest.config.ts`), so a test restores what it changes in `process` or in
  Node's own modules, which the next file in that worker would otherwise see.
- Playwright (`e2e/`) runs against the production build served by FastAPI, never the Vite dev server. Every route gets
  a screenshot. The baselines are Git LFS objects, drawn by CI's Chromium and fonts: `e2e/AGENTS.md` says how to fetch
  and regenerate them.

## Done for a UI pull request

- The checks pass, run as the repository's `AGENTS.md` says (Toolchain): every formatter and linter (`make fmt`,
  `make lint`, `npm run lint`, `npm run typecheck`, which regenerate the API's types from the pydantic models),
  `npm test` for the unit tests of what changed, and `npm run test:e2e` for the Playwright specs that cover it. CI runs
  the rest.
- New behavior has a unit test or a Playwright test; a new route has its screenshots.
- `DESIGN.md` here is updated for any new token, pattern, or rule, and the guide for anything a page of it describes.
  Fun is the exception: what the ticker, Sprig, the rave, and the like do is written in their code, and `DESIGN.md`
  keeps only the rules all fun shares (its Fun section), changed only when one of those changes.
