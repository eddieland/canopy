# ui/e2e/AGENTS.md

Rules for the Playwright tests and their screenshots. `ui/AGENTS.md` and the repository's `AGENTS.md` still apply.

## The tests

- They run against the production build served by FastAPI, never the Vite dev server: `npm run test:e2e -- <specs>` from
  `ui/`. The root server needs the listener secret (`e2e/secret.ts`; `signIn` in `e2e/helpers.ts`) and never changes its
  journal; tests that write run against the prefixed one.
- With no network for Playwright's browser, set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to a local Chromium. It tests behavior,
  not looks: a build other than the one the pinned Playwright installs draws differently, so its screenshots fail by the
  dozen. When every screenshot differs, check the browser before the change.
- On CI, Playwright runs a failed test once more, and one that passes then still fails the run, named flaky in the
  report: fix it, as a broken one is. The lint holds `e2e/` to eslint-plugin-playwright's recommended rules, which
  refuse most of what makes a browser test flaky.
- Playwright hides scrollbars in headless Chromium, so those screenshots never show one. `e2e/scrollbars.spec.ts`
  keeps them, for what a scrollbar is part of: a long list scrolling in its panel.

## What gets a screenshot

- Every route gets one in dark in `e2e/screenshots.spec.ts`, of its main pane alone, so a change to the header or the
  rail rewrites a few images rather than every one. A few pages are taken whole (`WHOLE_ROUTES` in `e2e/helpers.ts`),
  and a few in light as well (`LIGHT_ROUTES`): both themes draw from the same tokens, so more would double the images
  LFS keeps for every visual change without catching more. Add a page to either only for what the others cannot show.
- Every screenshot applies `e2e/screenshot.css`, which replaces or hides what changes with the build or the run rather
  than the page: the version, which names the commit, and a path under the mock's temporary directory. A new one goes
  there too.
- The guide's screenshot shows how a page is drawn, not what the guide says, which most UI pull requests edit:
  `placeholderGuide` serves a guide of placeholder Latin in place of the real one, its pages and their list included,
  with `e2e/guide-specimen.md` the page taken, so a guide edit rewrites no image.
- `README.md` shows `attention-dark`: rename it there too.

## The baselines

- They are Git LFS objects (`.gitattributes`), so their versions stay out of git's history: fetch them with
  `git lfs pull`, or Playwright stops before any test and says so. `make hooks` installs LFS's hooks under prek's, so a
  push uploads the images it names.
- A visual change updates them deliberately and the PR says why; look at each new image before it merges.
- They are CI's Chromium and fonts, so regenerate them there: push the branch, then run the Screenshots workflow on it
  (`gh workflow run screenshots.yml --ref BRANCH`, or the Actions tab, or an agent's GitHub tools). That is a workflow
  of its own, not CI started by hand. It pushes a commit with the images that changed, recompressed losslessly with
  oxipng, and starts CI on it, which runs the whole suite; pull before going on.
- It runs only the spec files that call `toHaveScreenshot`, `screenshotMain`, or `screenshotWhole`, so a test that takes
  one through another helper is missed until its file calls one of those.
- It rewrites only the images that fail the comparison, so a change small enough to pass within the 500 pixels
  `playwright.config.ts` allows (a token's small shift) leaves the old images in place: run it with `update` set to
  `all` (`-f update=all`) to rewrite every one.
- It never deletes an image: a PR that stops taking one deletes its baseline.
- `make screenshots` renders the same images locally in Docker, from Playwright's Ubuntu image at the pinned version,
  with the same spec files and oxipng, and writes only the images that changed into the checkout; `UPDATE=all` rewrites
  every one and `UPDATE=check` only compares. `npx playwright test --update-snapshots=changed` outside Docker runs on a
  machine whose rendering may not match.
