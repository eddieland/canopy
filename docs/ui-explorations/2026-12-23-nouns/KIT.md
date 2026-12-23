# The shared kit

Every model in this study is one HTML file on the same four files: `demo-data.js` (the mock journal, untouched),
`kit.css`, `kit.js` (which sets `window.K`), and `verify.mjs`. The kit owns the data model, the detail pages, the
actions, the palette and the journey HUD, so the models differ only where the study wants them to: the shell, the
navigation, the list pages, and the words.

## A model file

Copy `0-today.html` and change five things, in its order:

1. `K.configure({name, home, words, href, pages, commands})`: the model's name, its home route, its words for the
   nouns (`{ticket: ['item', 'items']}`), where each uid links, and its pages and commands for the palette
   (`{label, href, hint, keywords}`; a command may take `run` in place of `href`).
2. `sidebar()` and `header()`: functions giving nodes, redrawn on every render. Build them from `K.ui`.
3. The list pages: functions giving an Element, built from `K.items`, `K.attention`, `K.runs`, `K.events`.
4. `K.frame({sidebar, header})`, then `K.router(routes, notFound)`: a pattern such as `#/item/:uid` maps to a
   function of its params and `query`. A model with no `href` of its own spreads `K.defaultRoutes` into its routes.
5. `K.hud(paths)`: its declared path for each of the twelve journeys.

A model may change its shell, nav, list pages, words, routes, and which parts a detail page shows (`opts.parts`).
It may not edit `demo-data.js` or a kit file: ask for a kit change in the model's report, and work around it in the
model's own `<script>` or `<style>` until then.

## The model (`K.*`, rebuilt after every action)

- `K.items`: `{uid, kind, ref, title, text, state, intent, since, repos, private, parent, children, attention, runs,
  prs, schedule, cost, phase, invented, raw}`. `kind` is ticket, task, epic, chore, pr (only the three PRs canopy
  reviewed for the operator), or exploration (three, invented). `state` is needs-you, working, waiting, queued, done,
  stopped or failed; `intent` is needs, moving, waiting, scheduled or done. `phase` is the journal's own word.
- `K.attention` (open) and `K.attentionAll`: `{id, uid, reason, severity, verb, text, since, ask, blocking, raw}`.
  `severity` is failed, waiting or other; `ask` is question, plan, drafts, review, finding, failed, changed or note.
- `K.runs`: every run of every family, newest first: `{uid, family, kind, of, ref, state, asks, started, ended, cost,
  summary, raw}`. Uids are `run:41`, `taskrun:5`, `chorerun:deps:2`, `review:6`, `epicrun:1:5`.
- `K.events`: one timeline, newest first: `{at, type, actor, uid, run, text}`; a decision's carries `decision`.
- `K.decisions`, `K.reviews`, `K.prs` (all 32), `K.proposals` (lessons waiting), `K.lessons`, `K.session`.
- `K.byUid(uid)`, `K.runsOf(uid)`, `K.attentionOf(uid)`, `K.eventsOf(uid)` (oldest first), `K.prsOf(uid)`.

Three things in the model are not the mock's own rows, and say so where they show:

- ABC-105's plan waits (`plan_waits`), but the mock has no attention row for it: the kit derives one (`derived`).
- No tick decided anything about ABC-107: the kit derives a hold from its `epic_changed` attention row (`derived`).
- The explorations and one `exploration_changed` attention row are invented, to the other session's shape.

Memory proposals are not attention rows, as in canopy today: a model that wants them in its inbox lists
`K.proposals` there itself.

## Functions

- `K.h(tag, attrs, ...children)`: an element. `text` sets textContent, `onClick` listens; nothing sets innerHTML.
- `K.fmt.age(iso)`, `.until(iso)`, `.usd(n)`, `.time(iso)`, `.dur(from, to)`; `K.rich(text)` (backticks to code).
- `K.word(key, n)`, `K.Word(key, n)`: the model's word for a noun. `K.href(uid)`: the model's link for anything.
- `K.where()`: `{path, query}` of the hash. `K.setQuery({k: v})`. `K.render()`. `K.enc(uid)` for a uid in a route.
- `K.act.answer(id, text)`, `.approvePlan(id)`, `.sendDrafts(id)`, `.dismiss(id)`, `.fileTicket(id)`: by attention
  id. `.publishReview(reviewId)`, `.promote(proposalId)`, `.reject(proposalId)`, `.advise(uid, text)`,
  `.submit({kind, text, repo})` (gives the new uid), `.reset()`. State lives in sessionStorage, per file.
- `K.ui.nav(...items)`, `.navGroup(title, ...items)`, `.navSub({hidden}, ...items)`.
- `K.ui.navItem({label, href, icon, count, countTone, hint, nav, match, exact, dense, open})`: sets `data-nav`.
- `K.ui.row(item, {kind, cost, parent, note, indent, meta, href})`: an item's row (or a run's); sets `data-uid`.
- `K.ui.row(item, {asks: true, askHref})`: the same, with each open ask of the item as a link of its own under it
  (verb and one line), carrying `data-attn` and `data-uid`. It goes where `askHref(a)` says, or to the item. The
  row is then a `div` holding the links, so none nests in another; an item with no open ask keeps the plain row.
- `K.ui.split({rows, selected, detail, param, title, count, empty, first})`: a list beside the detail of its chosen
  row, as today's Attention has it. `rows` is `[{id, row: (href) => Element}]`, with `{head, count}` entries for
  group heads; `selected` is normally `query.at`; `detail(id)` gives the pane's nodes. The choice lives in the
  hash's query (`?at=<id>`), so a row is a link and Back works. When the chosen row leaves after an action, the
  row that took its place is chosen and the link rewritten in place. The list stays put and scrolls in itself.
  `0-today.html`'s Attention page is the example; `K.part.head(uid, {pane: true})` heads a pane.
- `K.ui.attentionRow(a)`: sets `data-attn` (the reason) and `data-uid`. `K.ui.need(a)`: the card with its action.
- `K.ui.runRow(run)`, `.eventRow(e)`, `.decisionRow(d)`, `.reviewRow(r)`, `.prRow(pr)`, `.proposalRow(p)`.
- `K.ui.chip(text, tone)`, `.stateDot(state)`, `.stateChip(state)`, `.kindChip(kind)`, `.invented()`.
- `K.ui.panel(title | {title, count, actions, flush, k}, ...children)`, `.list(rows, emptyText)`, `.empty(text)`.
- `K.ui.pageHead({title, sub, actions, eyebrow})`, `.tabs([{id, label, href, count}], current)`.
- `K.ui.filterBar({facets: [{key, label, options: [{value, label, count}]}], value, onChange})`.
- `K.ui.button({label, act, tone, size, href, icon, onClick})`, `.icon(name)` (names in `K.icons`).
- `K.ui.searchButton()`, `.working({limit, more, families})` (the rail's list), `.spend({href})`, `.barChart(rows)`.
- `K.view.item(uid, {parts})`: the one detail page. Parts are `head`, `needs`, `about`, `children`, `thread`,
  `facts`, each also `K.part.<name>(uid)`; a part may be a function of the uid giving a node.
- `K.view.run(uid)`, `.runs(filter)`, `.tick(id)`, `.ticks()`, `.review(id)`, `.pr(uid)`, `.drafts()`.
- `K.view.memory()`, `.reports(page)`, `.worktrees()`, `.sessions()`, `.checklists()`, `.settings()`.
- `K.view.submit({kinds: [{kind, label}], title, placeholder, button})`: the form's panel, for a list page.
- `K.palette.open()`, `.close()`: also Ctrl+K, Cmd+K, and `/` outside a field.

## Hooks (`data-*`) a journey path may name

- Nav: `[data-nav="Label"]`. Rows: `a[data-uid="task:5"]`, `a[data-attn="worker_failed"][data-uid="ticket:ABC-100"]`.
- Actions: `[data-act="answer"]`, `approve-plan`, `send-drafts`, `publish-review` (with `data-review`),
  `file-ticket`, `promote` (inside `[data-proposal="5"]`), `submit`, `dismiss`, `mark-read`, `advise`, `reject`.
- Fields: `[data-k="answer-box"]`, `[data-k="submit-text"]`, `[data-k="say-box"]`, `[data-k="palette-input"]`.
- Links: `[data-k="open-run"][data-uid="run:40"]`, `open-review`, `run-item`, `run-tick`, `parent`, `search`.
- Pages: every view's root is `[data-k="view"][data-view="item"][data-uid="…"]`; the title is `[data-k="page-title"]`.
- J10 needs `[data-k="running-now"]` and `[data-k="spend-today"]` on screen together: `K.ui.working()`,
  `K.ui.spend()`, `K.view.runs()` and `K.view.reports()` carry them. J12 needs a `[data-k="decision"]` row with
  `data-subject="ABC-107"`: the item's thread, `K.view.ticks()` and `K.ui.decisionRow` carry it.
- Palette results carry `data-uid` or `data-page`; tabs `data-tab`; filter buttons `data-filter="key:value"`.
- A split is `[data-k="split"]`, its list `[data-k="split-list"]` (the chosen row has `aria-current="true"`), its
  pane `[data-k="split-detail"]`. Its rows keep their own hooks, so a path clicks them as it would on a plain list.

## Journey paths

`K.hud({J1: {steps, concepts}, …})` takes the shortest honest path for each journey, from the model's home page.
A step is `{click: selector}`, `{type: text, into: selector}` or `{key: 'Control+k'}`. Two examples:

```js
J1: { steps: [{ click: 'a[data-attn="awaiting_reply"][data-uid="ticket:ABC-102"]' },
              { type: 'Blue, to match the toolbar.', into: '[data-k="answer-box"]' },
              { click: '[data-act="answer"]' }],
      concepts: ['Attention', 'ticket', 'question'] },
J3: { steps: [{ key: 'Control+k' }, { type: 'run 40', into: '[data-k="palette-input"]' }, { key: 'Enter' }],
      concepts: ['search', 'run'] },
```

The counting rule, from NOTES.md: a step is one click, one key chord, or one typed query, so typing an answer is one
step and sending it another. A concept is a noun the operator must already know to take the path: the page they go
to, the kind of thing they pick, the word on the button. Count honestly: a path through search still needs the
operator to know what to type. A journey the home page already answers has no steps (`steps: []`). The Rulings in
NOTES.md bind every model: the page or list a path goes through is a concept whatever its name, so is the kind
chosen in a form, and J7 may not go through task:5's row in an inbox. A step does not show whether the page
changed, so a model's paper says separately which asks are settled beside the list, as a split does.

The HUD (bottom right, hidden with `?shot=1`) lists the journeys. Picking one resets the demo and counts your own
steps; it turns green when `K.journeys[i].done(K)` holds; Show me plays the declared path.

## Checking a model

```sh
node verify.mjs A-work.html --shots
```

It opens the file by `file://` at 1720x1000, walks each declared path on a fresh page, and asserts the journey is
done. It prints the table, writes `journeys/<file>.json` (`{model, sidebar: {top, total}, journeys}`), and with
`--shots` saves `screenshots/<file>-home.jpg` and `<file>-item.jpg` (ABC-102's page). It fails on a step that finds
nothing, a journey not done, and any console or page error. `sidebar.top` counts the `[data-nav]` entries showing
on the home page, `total` all of them, so give every nav entry its `data-nav` (`navItem` does).
