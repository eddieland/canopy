# Reports

What canopy cost and what it got done, month by month, what agent runs cost each day, and how they ended. Every
dollar and token here is what the agent runtime reported, so if a runtime under-reports, so does this page. It is a
mirror, not an audit. Beside them, the checklist page counts how workers answered your checklists, item by item, the
CI page says which checks fail, the Connectors page says how reliably canopy reads your tracker and your PRs, the
Reviews page says who reviews canopy's PRs and how soon, the Plans page says how you approve plans and what their
PRs needed after, the Trials page says how a model trial's arms are doing against its control, the Skills page says
which skills your agents are offered, which they load, and what the rest cost you, and the Tools page says the same
of their MCP servers and tools. The Changes page says what changed of canopy's own setup, and what the figures did
around it.

Every report keeps its window in the same place, at the top right beside its title, so changing it from the bottom of
a long page is one scroll up rather than a hunt. A column name with a dotted underline has more to say about what it
counts: hover it, tab to it, or tap it. A chart's numbers are under it too, folded: **Show 7 days as a table** opens
them, and a screen reader reads them whether or not you do.

A report's headline figures each say how they moved since the window before it, as many days or hours ending where
this one starts: `+3 on the 7 days before`. A move the wrong way, more failures or a slower first review, is in red.
Spend never is: whether more of it bought enough is your call, not the page's.

## The reports page

[Reports](/reports) opens on a card for each report under it: **Spend**, **Checklist**, **Health**, **CI**,
**Connectors**, **Reviews**, **Plans**, **Skills**, and **Tools**, each with that page's own line for the last 30 days
(`3 of 46 runs failed over 30 days`) and, where the page draws one, a small line of its days, so a bad week shows
before you open anything.
Click a card for its page on those 30 days; hover it for what the page holds.

Under the cards, the calendar months sit side by side. The page opens on the months since the first one with anything
in it, a year at most, and the panel says from when (`since April 2026`), so a workspace that's a few months old isn't
padded out with a year of zeros. **6 months**, **12 months**, and **24 months** in the header draw that many whole,
empty ones included, and pressing the one that's on goes back to fitting. A month runs midnight to midnight on the
clock of the machine canopy runs on, like the spend page's days. The line under the title is the month so far: what it
cost, the tickets it landed, its PRs, and what the month before cost, for the comparison you were about to make anyway.

**Month by month** is the bill, the whole of it: canopy's runs and the sessions outside canopy alike, so a month you
spent pairing with an agent by hand doesn't pass for a cheap one. It's the spend page's chart a month to a bar: each
month stacked by kind in the same colors, the sessions outside canopy on top, the dearest month's total over its bar,
and the month you're looking at shaded. Click a bar to look at that month. The table folded under it has, for each
month: what it **spent**, with how that moved on the month before on hover; its **runs**, a tick each for the overseer;
the tokens the models were **sent** and **wrote**; the **cache hit**, the share of what was sent that came from the
cache; the runs that **failed**, counted as the health page counts them, with how many ended and what the failures cost
on hover; **green first**, the share of PR heads whose first run of every check wasn't red, as the CI page counts it;
the tickets **landed** and **closed**; the **PRs** a run first named in it; and the cost **per landed** ticket, the
overseer and chores included, but not your own sessions, which landed nothing canopy knows of, against the month
before on hover too. A cache hit that drops from one month to the next is the first place to look when the bill grows
and the work didn't: a changed prompt or a new tool list can turn every run cold. A month that landed more while
failing more and going green first less often may have been bought, not earned.

**Delivery** is what the months got done, as medians: four per landed ticket, then the first reviews'. Each median is
drawn across the months over its own column, the latest month the line's right end and the table's first row, so a
review wait creeping up reads as a line going the wrong way rather than a column of numbers you have to remember. Hover
a point for its month:

- **iterations**: the worker runs, implement and resume, a ticket took before it landed. One means the first attempt
  shipped; five means somebody had opinions.
- **PR comments**: comments on its PRs from people other than the PR's author, on a line of the diff or in the PR's
  conversation. canopy posts as you, the author, so its own replies and reviews never count as feedback it received.
  Bots are left out too. canopy doesn't read a merged PR again, so one that merged before canopy read conversation
  comments counts only its comments on lines.
- **to land**: from its first worker run to its PR's merge, on GitHub's clock. A PR canopy read before it kept
  GitHub's times has no merge time, so the tick that marked the ticket done stands in, which can add up to one tick's
  wait.
- **review wait**: from when its PR started waiting on a reviewer to the first review after that, on GitHub's clock:
  the first review asked for once the PR was ready, or the moment it was ready if nobody was asked. A PR opened ready
  was ready when it was opened; a draft, when it was last marked ready. Without GitHub's times, the end of the
  ticket's first worker run that ended done stands in for ready. A ticket nobody reviewed has none, and isn't counted.
- **first review**: the median wait of every first review that came in the month, landed ticket or not, timed as the
  reviews page times it, on GitHub's clock alone. Hover it for how many first reviews it's of. Where review wait asks
  how long the work that shipped waited, this asks how long anything did, so a PR still sitting in review counts the
  moment somebody looks at it.

To land and review wait are GitHub's own times wherever canopy has them, and a proxy only where it doesn't: an older
PR, read before canopy kept them, is never filled in after the fact. Hover or tap either median for how many of its
tickets ran on GitHub's clock, and a ticket's figure under **Landed** for which clock it ran on. A month of mostly
proxies reads a little slow, by a tick here and a worker's wrap-up there.

Click a month in the table, or its bar in the chart, to see it in detail below; the page opens on the latest.

**By kind** splits the month by who spent it, the same kinds as the spend page: the overseer, dry runs included, then
workers, plans, chores, reviews, and your tasks, each with its runs, cost, tokens, and cache hit. A bar beside each
cost, in its kind's color, is its share of the month; hover it for the percent, and spare yourself the division. Under
them, **outside canopy** is the runtime's sessions none of canopy's runs started, counted in sessions, not runs: yours,
and another workspace's canopy, as of when `canopy loop` last read them (hover it for when). **By model** is what each
model's replies cost over every kind of run, the dearest first, with the runs no session named a model for last:
**unread** for those whose sessions canopy hasn't read yet, then **none** for those it read and found no model in. Its
bars are each model's share of what the runs spent, which is the number to read before you change the workspace's model.

**Landed** lists the month's tickets the loop marked done as merged, the latest first, with each one's iterations, PR
comments, reviews (the ones that asked for changes in brackets), time to land, review wait, what its own runs cost with
a bar against the dearest, and its PRs, each opening its page here.
Hover a time to land or a review wait to see whether it's GitHub's or a proxy's. A ticket still counts in the month the
loop marked it done, whenever GitHub says it merged. A ticket closed without a merge is counted in **closed** above, not
here.

## The spend page

The spend page, which **Spend by day** on [Reports](/reports) opens, as do the rail's counters, shows what agent runs
cost, as the runtime reported it, over the last **24 hours**, **7 days**, or **30 days**. The line under the title is
the window at a glance, `$10.51 over 7 days · 2 tickets done`; hover the title for what the page holds.

**This month** sits on top whatever the window, and tracks the calendar month so far against the monthly budget you set
under [Loop settings](settings#loop-settings): what it spent of the budget, and what the month will cost if the
rest of it spends like the start did. Spent means every agent session on this machine, not just canopy's: the line under
it splits the month into canopy's runs and the sessions outside canopy, the ones you ran by hand, as of when `canopy
loop` last read the runtime's record. It reads it between ticks, so with the loop stopped your own sessions wait to be
counted, and the month can look thriftier than it is. The bar fills with the budget spent, and the mark across it,
labelled with the day (`day 8 of 31`), is how far through the month you are, so a bar past its mark is spending faster
than the budget allows. The line under the bar says where that pace ends up, `On pace to spend $65.14 of $40`, and the
title's hover keeps the long version for when you forget. It reads **On budget**, then **Headed over** once the pace
passes the budget, then **Over budget**, and the wallet in the [header](overview#the-header) wears the same in its color
on every page, so you needn't come here to check. The pace waits for the month's first day to end, since one morning's
runs would otherwise forecast something dramatic. Nothing stops at the budget: it's a number to watch, not a brake. A
[sink](slack#choosing-what-it-hears) that takes `loop` events hears once when the month reaches it, and again only if
you raise the budget and the month reaches that too. The message splits the month the same way, canopy's runs and
outside canopy, and says when your own sessions were last read.

Want a heads-up before the bill, not after? Add alerts at other percentages of the budget, `50, 80` say, or `150` for
when the month really gets away from you. Each is sent once a month, as the spend reaches it, and the ones short of the
budget show as ticks over the bar, each labelled with its percent. A month that jumps past several at once hears about
the highest one, because one message saying 80% beats two saying 50% and then 80%. The 100% alert always goes out. With
no budget set, the panel says where to set one.

The **Totals** split it by who spent it: the overseer, then the part of that its idle ticks spent, then the workers,
plans, chores, reviews, your one-off tasks, and dry runs, and last **outside canopy**, the sessions none of canopy's
runs started. The total counts them all. A kind that spent nothing in the window gets no tile, just a mention in the
line under them (`No dry runs.`), and the sessions outside canopy read `not read yet` there until `canopy loop` has
read them, since none counted is not the same as none run. Beside them are the tickets the loop marked done in that
window, and what each cost on average, the overseer and chores included and your own sessions not, since they landed
nothing canopy knows of.

Each split has one name everywhere on the page, in the totals, the chart's legend, and the table: **overseer** is all
the overseer spent, idle ticks included, as `canopy spend` counts it, and **idle ticks** is the part of it that went
on deciding there was nothing to do. Hover a name for what it counts.

**By day** stacks each day's spend by the same split, with a table folded under it that also counts the tickets done
that day. Over **30 days**, **by week** beside its label redraws it a bar per week, Monday to Sunday, so the month's
trend is five bars instead of thirty; the weeks at either end hold only the days the window does.
A day runs midnight to midnight on the clock of the machine canopy runs on, so your evening's work lands on today and
not on a UTC tomorrow. The dearest day has its total printed over its bar, so you can read the scale without hovering;
hover any bar for that day's figures. A day that cost nothing is a flat line on the baseline, not a gap. Idle ticks sit
at the bottom of each bar, under the rest of the overseer's spend in a deeper shade of its color, and at real prices
they're a sliver beside a worker's run, so read their trend from the table. The sessions outside canopy sit on top, no
part of canopy's work but very much part of the bill. A window where nothing reported a cost says
so in one line rather than draw you an empty chart.

**24 hours** does the same by the hour: 24 clock hours ending with this one, so the newest bar fills in as the hour
goes. That's the window the rail's **24h** counter opens, for when you want to know what the last hour cost rather than
what the week did. The hour that started 24 hours ago is just outside it, so the total can read a little under the
rail's. Then:

- **By ticket** and **By pull request**: what each one's own runs cost, with a bar of its share of the dearest one's.
  The overseer isn't shared out among them.
- **By model**: what the runs spent on each model, as their own sessions say, the dearest first. It opens on **all**,
  each model summed over every kind of run; the **kind** filter in its header narrows it to the overseer's, the
  workers', or any other kind the window has runs of. A run that switched models counts under both, with its share
  of the cost under each, so the runs column won't add up to the kind's. **per run** is what a model spent over its
  runs, which is how you compare a model that ran twice with one that ran twenty times. **failed** is how many of its
  runs that ended failed, as [Health](#the-health-page) counts them; hover it for `2 of 14 runs failed, 14%`. Read it
  with the sample size, and with the tickets in mind: a model you tried on the three gnarliest tickets of the month
  will look worse than it is, and one that only ever did dependency bumps will look like a genius. A model's runs that
  asked for something else get a row of their own, marked with what they asked for: `via github-copilot/auto` for a
  router, one you [named](runs#the-runs-page) included, which is how you learn what your router has been buying on
  your behalf, and `asked X` for a model that simply
  didn't serve. That scatters a router over every model it picked, so **By router** below adds it back up. The runs
  no session named a
  model for sit last, at what they reported costing, in two rows. **unread** is the ones whose sessions canopy hasn't
  read yet: still running, waiting for a tick to read them, or a read that failed and will be tried again. The header
  says how much of the table that is (`43% unread`), since a big **unread** quietly flatters every model above it.
  Each run's session is read as it ends, and the loop reads the stragglers while it waits between ticks, so
  **unread** shrinks while the loop idles. **none** is the ones canopy read and found no model in: the runtime no
  longer keeps the session, the run reported none to read, or it never called a model. That row stays put, so don't
  wait on it. Click a model to see [its runs](runs#the-runs-page),
  of the kind the table shows, or of every kind under **all**. The overseer's models aren't links: the runs page lists
  ticks apart, under Ticks, and not by model. This is the table to read before and after you change a model in your
  config, which moves the whole workspace. To try one on a single ticket first, read that ticket's line instead
  ([Choosing a model](tickets#choosing-a-model)): its link opens this table narrowed to the ticket, its key in the
  header, on its **workers** rather than **all**, so the reviewer's model doesn't mix in. Each row then counts the
  ticket's own runs and adds **workspace per run**, what every run of that kind on that model cost each, the ticket's
  included. **all** brings its plan and review runs back, and **every ticket** drops the ticket again. Only this table
  narrows: the rest of the page is still the whole workspace's.
- **By router**: what the runs that asked for a router cost, by router, the dearest first. It shows up once a run in
  the window asked for one, and follows By model's **kind** filter and its ticket. By model counts a run under each
  model that served it; here a run counts once, so **runs**, **per run**, and **failed** are the router's own. A
  router you asked for at more than one variant gets a row for each under its total, `@high` over `@low` and
  **default** for the runs that named none, which is the comparison you want before deciding the expensive setting
  earns its keep. **per ticket** is the number to trust for that: what each ticket those runs name cost at that
  variant, resumes and all, because a cheap run that needs three more is not cheap. Hover it for the tickets and the
  runs each took. Narrow the kind to **workers** and **per run** splits in two, **implement** and **resume**, since
  a ticket's first run costs more than one that picks it back up and a variant that got more of one will look
  dearer for it. **sent on to** is the models it picked, each with its share of that row's spend; hover it for the
  ids whole and the dollars. If `@high` and `@low` send everything to the same model, you have learned something
  about your router. The same caution as By model applies: a variant you saved for the hard tickets will look
  worse than it is. A router's name opens [its page](#a-routers-page), for when a share on one line is not enough.
- **By tool**: which tools put the most into the runs' context, by the characters their calls returned, every kind
  summed or one kind's, with the same filter. Every later model call of the run reads those again, so a chatty tool
  costs more than once. The filters stay put when you switch the window, so you can watch the workers' `bash` habit
  across a month without picking it again.
- **First calls by week**: how much of each kind's first model call the cache served, a bar per week, Monday to
  Sunday on canopy's clock. That first call carries the prefix every run of the kind starts with, so a warm cache
  makes it cheap, and a bar that drops is a prefix the cache no longer recognizes. The usual suspects get a rule
  before their week and a line under the chart: a runtime version, or a definitions snapshot (canopy's prompts and
  agent definitions, as a run loaded them), that the week's runs used and no earlier week's did. A kind keeps a
  snapshot for each prompt, persona, and model its runs use, so one change to canopy or your config mints a handful
  at once: the line counts them, and hovering the count names each. A dip with no rule beside it is your cue to look
  elsewhere. Pick the kind in the header, then **all runs**, one chore, or one
  model under it; runs that more than one model served stay in **all runs**. The table holds each week's runs and
  median first call. The 7 days hold one or two weeks, which is not much of a trend, so pick **30 days**; it's what
  `canopy spend --days 30` prints, by week.
- **Every session**: every session the runtime keeps that started in the window, in any directory, as two figures,
  **canopy's runs**, a subagent's counted with the session it ran for, and **outside canopy**, each with how many
  sessions it was, then where the outside ones ran, the costliest directory first. Another workspace's canopy counts as
  outside, since its runs are in another journal. The header says when `canopy loop` last read the runtime's record; it
  reads it between ticks, so with the loop stopped, the list waits.
- **Ticks**: the ticks counted and costed two ways side by side, by what they **bought**, idle or not, and by what
  **woke** them. The header says what share of the overseer's spend went on idle ticks, the number to watch if the
  loop spends its quiet days thinking about nothing. The **no overseer** column counts the ones that ran no overseer,
  because nothing was left for it or the tick halted first. They cost nothing and count as nothing, never as a run
  that forgot to report its cost, so what idle ticks spent is only the overseer runs that bought nothing. **Open the
  idle ticks** under the tables takes you to [the ticks page](ticks#the-ticks-page) with only those showing.

If a run reported no cost, the totals say how many, so a gap in the figures never passes for a quiet week.

### A router's page

Click a router's name in **By router** and you get a page about that router alone, over the same window and kind. By
router tells you what the router cost; this page tells you what it did with your runs, which is the part the provider
decides and you find out about afterwards. It always reads the whole workspace, even if you arrived from a table
narrowed to one ticket.

- **Sent on to**: the runs at each variant you asked for, each over the models that served them. The variant's own
  line counts a run once. A model's line counts the runs it wrote a reply of, what they spent on that model alone, its
  **share** of the group's spend, **per run**, and **failed**. A run the router split across two models is one run of
  the router and a run under each, so the models' runs can add up to more than the router's. Nothing is wrong; the
  router just changed its mind partway. With more than one variant, a first group marked **every variant** sums them.
  Read **failed** with care: the router picks by the work, so the model that gets the hard runs collects the failures,
  and a run that failed after two models served it is a failure under both.
- **Mix by day**: what the router's runs that started each day spent on each model, stacked, the window's dearest
  model at the bottom. Over 24 hours it is by the hour. The dearest four models get a color each and the rest share a
  grey, named for how many they are. This is where you see the provider change what `auto` means: the bars change
  color and nobody sent you an email. Hover a bar for each model's dollars and share of that day, or open the table
  under it for the same numbers.

The window toggle and the **kind** chips work as they do on the Spend page, and **Spend** in the trail takes you back
over the window you were reading. A window with no run of the router's says so; try a longer one before concluding you
never used it.

## The checklist page

A [checklist](checklists) is your list of rules for a repository that no linter checks, one file per repository in
`paths.checklists`. Before a worker's first push, canopy holds it and asks the worker to check its diff against each
item and answer it. The checklist page, which **Checklist** on [Reports](/reports) opens, counts those answers so you
can tell which items earn their place. It's what `canopy checklist` prints; [Tuning the
list](checklists#tuning-the-list) says what to do with the numbers. The figures under the title are the window's
headline over every repository: how many times runs were asked an item, and how many of those were held or unanswered.

**By item** is one table, a group of rows per repository under its name and how many items it has. **reminded** is how
many worker runs were asked the item, a task's among them, by when they started. Runs given the item whose pushes
changed none of its `paths:` were never asked it, and show beside the count, dimmed, as **+N unasked**: they aren't in
the bar or the columns, so an n/a there is a diff that touched the item's paths and still had nothing for it.
**answers** is the same runs as a bar, each answer its share in its own color: green for **pass** (the diff already held
to it), blue for **fixed** (it didn't, and the worker committed the fix), red for **held** (it doesn't, and the worker
left it so for a reason it gave), grey for **n/a** (the diff touches nothing the item is about), and amber for
**unanswered** (the run said nothing of it). The legend is under the table, and the counts follow the bar, one column
per answer, for when you want the numbers rather than the gist. A run still running hasn't answered yet, so it isn't
counted. A zero is dimmed, so the answers that happened stand out. Hover a column's name for what it counts, or a bar
for its answers in words.

You read the bars before the numbers: an item that's one grey bar is about diffs your workers don't make, one solid
green bar is a rule they keep without being asked, and a red band is a rule they keep declining.

**verdict** does the judging the bars invite, by the advice in [Tuning the list](checklists#tuning-the-list). It
reads shares, not counts, of the answers where the item applied (pass, fixed, and held), so a month says no more than a
week of the same answers, and a few out of many say little:

- `argue`: held often, by runs of two tickets or more. Take it up with whoever wrote the rule.
- `earning`: fixed often. Each fix is a review comment nobody had to write.
- `narrow`: no `paths:`, and mostly **n/a** over ten answers or more. Give it the paths it's about.
- `drop?`: never failed in thirty answers or more where it applied. Reword it or drop it, because a rule that never
  fails is a rule the workers are paying tokens to agree with.
- `too few`: no failure yet, in too few answers to tell a rule kept from one not yet met, or most of its runs said
  nothing of it.

The rest fail now and then, and say nothing. Hover a verdict for the answers behind it. A lot of **unanswered**
usually means runs that never pushed, so were never asked: canopy counts every item of a run it gave a list to,
pushed or not, and errs toward too many.

A **held** count is a link: hover it and it shows the runs that held the item, newest first, each with the reason its
worker gave, cut to a line. They stay while the pointer moves onto them, so you can follow one; click the count to keep
them open until you click elsewhere, which is also how a tap or the keyboard opens them. The
[run's page](runs#a-runs-page) has the reason whole, and `canopy show run:ID` prints it, or `task:N` for a task's.
**fixed** opens its runs the same way, which is the list earning its keep. Up to twenty runs each; the count says how
many there were in all.

The order buttons in **By item**'s header sort each repository's items: **list order**, the order of your file, or the
most **held**, the largest **n/a share**, or the most **unanswered** first. With lists in more than one repository,
the picker beside them narrows the table to the ones you choose.

**By week** answers the question the page exists for: did the rewrite take? Click an item's name and it shows that
item's answers in each week of the window, a bar a week stacked in the same colors, so the week you reworded it is the
week its red band should shrink. With no item picked, it's the whole list's answers by week; **every item** in its
header goes back to that. Its numbers fold under it, like every chart's.

Pick **7 days**, **14 days**, or **30 days** in the header; a day runs midnight to midnight on canopy's clock, as the
spend page's do. The page opens on two weeks, the measurement the checklist was built to take. `canopy checklist`
opens on a week, as every report command does, so pass `--days 14` for the page's numbers. With no list answered in
the window, the page says so, and names `paths.checklists`, where the lists live.

## The health page

The health page, **Health** under [Reports](/reports) in the nav, is `canopy health` with a chart: how the runs of the
last **7 days** or **30 days** ended, the failures among them, and what the guards refused. A day runs midnight to
midnight on the clock of the machine canopy runs on, as on the spend page, and a run counts on the day it started. The
line under the title is the window at a glance, `3 of 140 runs failed over 7 days`, and the figures under it are its
headline: the runs that ended, how many failed, their share, and what the failures cost. The failure rate is the one
to watch.

A failure is a run that didn't do what it was started for: a tick that didn't close `ok`, or a run that ended
`failed`, `unknown`, `unpushed`, `crashed`, or `timeout`. A worker that stopped to ask you a question did its job, and
so did one you stopped yourself. Neither counts, however much the question annoyed you.

- **How runs ended**: a group of rows per kind, the overseer's ticks first. The kind's own row has its runs, what
  they cost, and a red bar of how many of them failed; under it, a row per sort with how its runs ended as chips,
  `done 3` `failed 1`, a failed ending in red. A tick's sort is `live`, `dry run`, or `no overseer`; a worker's is its
  run kind; a chore's is its name. Under the table, which runs reported no cost, so a gap in the dollars never passes
  for a cheap week.
- **Failures by day**: a bar per day of the failed runs, stacked by kind in the spend page's colors, so a kind is one
  color across Reports. Hover a bar for that day's failures of each kind out of the runs that ended. The table folded
  under it holds the same numbers, with each day's ended runs and its failure rate beside its failures, because three
  failures out of four runs and three out of three hundred are different afternoons.
- **Failures by cause**: the window's failures grouped by the note the harness left on them, the most runs first, with
  the kinds of run among them and the newest to open. Twelve runs that all say `the reviewer's last line was not a
  valid result` are one problem, and this is where it stops pretending to be twelve. Failures an agent explained in its
  own words never repeat, so they're counted together as `other` at the end.
- **Newest failures**: the latest twenty, each with how it ended, its id to open (`tick:`, `run:`, `chore:`,
  `review:`, or `task:`), what it was about, its sort, the note it left, what it cost, and when it started. The note is
  the harness's word on what went wrong, or else the agent's summary, cut to a line; open the run for the rest.
- **What the guards refused**: each guard that turned the overseer down, the most often first, with how many asks it
  refused, the latest tick to open, and in how many ticks. Under each, what it refused most often: the ticket, chore,
  or PR the ask named, the kind of run it wanted, how often, and the latest tick that asked. A guard refusing the same
  ticket tick after tick is the overseer stuck on it, asking for something your limits don't allow;
  [Loop settings](settings#loop-settings) is where that argument is settled.
- **How long runs take**: each sort of run, grouped by kind, against the timeout it's held to: its runs, the median,
  the length nine in ten came in under (`p90`), the longest, the timeout, and how many ended `timeout`. The spread is a
  bar of its runs by their share of the timeout, the quickest lightest and the ones at the limit in red; hover it for
  the counts. A median at three quarters of the timeout or more is in amber: that sort wants more time, or less work,
  before it starts timing out for a living. A run counts here when it started in the window and has ended.

## The CI page

The CI page, **CI** under [Reports](/reports) in the nav, says which checks fail on canopy's PRs, what fixing them
cost, and whether rerunning the flaky ones worked, over the last **7 days** or **30 days**. A check run counts on the
day a source first saw it finish, on the clock of the machine canopy runs on. The line under the title is the window
at a glance, `71% of PR heads green first time · 4 flaky kicks over 7 days`: a head is green first time when the
first run of every check on it passed, before anyone reran anything. The figures under it are the window's headline:
the PR heads checked, the share green first time, the red runs, the fix-CI resumes and how many of them went green,
and the median time to green.

Red means `failure`, `error`, `timed_out`, or `startup_failure`; green means `success`. `cancelled`, `skipped`,
`neutral`, `stale`, and `action_required` count as neither, so a check you cancelled never passes for one that broke.
A check your workspace map gives a role other than CI under `[repos.<repo>.checks]` is in no count here, as it holds no
PR in the loop: a sign-off (`human`), a merge queue's status (`merge`), a job that only waits on the others and goes
red when one of them does (`rollup`), an optional test that only recommends itself (`advisory`), unless you set its
`failure = "ci"`, which makes its red CI's and so counts it here, or one you ignore. So a rollup's red counts once, in
the job that failed.

- **Checks by name**: each check, the worst first, with its failure rate (red out of red and green) as a red bar, its
  red runs and its runs, and how often the next run on a new head of the same PR passed after a red one. **Same-head
  reruns** counts its runs on a head it had already gone red on, with no new commit, and how many passed. That is
  flakiness measured rather than alleged: two or more passes earn the check a `flaky` chip, whatever any worker said
  about it. It's also the number to read before you turn on `trust.max_flaky_kicks`.
- **Green first time by day**: a bar per day of the PR heads first checked, the ones green first time at the bottom,
  so a bad week shows as a dip rather than as a number lower than you remember. Hover a bar for the day's rate; the
  table folded under it holds the same numbers.
- **Red checks by day**: a bar per day of the red runs, a color per check for the few most often red and the rest
  summed as `other`. Hover a bar for that day's checks; the table folded under it holds the same numbers.
- **Fix-CI resumes**: each resume for `ci` (and each old `fix-ci`), with how it ended, what it cost, the checks red on
  its PR when it started, each with how its first run on the next head went (`green`, `red`, or `not yet`), and how
  long its PR took to go green, or `still red`. The panel's header sums the red-to-green rate.
- **Time to green**: each PR with a check run in the window, from the first red check canopy saw on it to its first
  head with every check green, the ones still red first; the median is in the header. It runs on when canopy saw each
  run finish, not when it did, and a head whose other checks are still running reads green until one is seen red, so
  treat it as a good estimate, not a stopwatch.
- **Reruns**: the flaky kicks, each PR canopy rebased and pushed to rerun a check a worker called flaky, with its kicks,
  the most one head of work had against `trust.max_flaky_kicks`, and how many came back red anyway; under it, each
  kick that did. With the limit at 0, kicks are off and the panel says so in a line: a flaky check waits for you, as it
  always has. Its foot says how often the `cooldown` guard held a resume for `ci` while the checks ran again, with the
  latest tick. The [health page](#the-health-page) has every guard's refusals; this one just points there.

The page sees only the PRs canopy observed, and only their check runs from M36 on, when canopy started keeping every
one. It counts commit statuses too, the way Jenkins, Buildkite, and friends report, but a status has no run id: GitHub
keeps only its latest state at a head. So canopy tells a status's runs apart by what it saw: seen running again, or
done with a different result, is a new run. A rerun that went the same way as the last, finished between two reads,
looks to canopy like nothing happened, which is also what it looks like on GitHub. Statuses count from the day you
upgrade: the ones already finished at your PRs' heads then come in as their first runs.

## The Connectors page

The Connectors page, **Connectors** under [Reports](/reports) in the nav, says how reliably canopy reads the world:
each source it reads (your tracker, GitHub, an artifact store, Slack), how its runs ended over the last **7 days** or
**30 days**, how long they took, and how fresh what it read is right now. A source runs every tick and on each poll
between ticks, so a week is a few thousand runs; this is where you find out whether the tracker fails once a month or
once an hour, and whether it's getting slower. The line under the title is the window at a glance, `6 of 4,210 runs
read less than asked over 7 days · jira stale`, and the figures under it are its headline: the runs, how many read less
than they were asked, their share, and the lines canopy refused.

A run ends one of three ways: `ok` read everything it was asked, `partial` finished but read less (a ticket it
couldn't get, a line canopy refused), and `failed` recorded nothing at all: it didn't start, timed out, or stopped
without its `end` line.

- **Sources now**: what `canopy status` prints under Connectors. Each source, in the order a tick runs them, with how
  its latest run ended and how long ago, the tick that made it or `poll`, and how old the oldest thing it observed is.
  Past `connect.max_age_minutes`, or with a subject never observed at all, the source is `stale`: the loop is deciding
  on what it read a while ago. An artifact store's source says which change of its feed it has read through instead.
- **Runs by source**: each source's runs, split into a tick's and each poll's, how many ended `ok`, `partial`, and
  `failed`, a red bar of the share that read less, the median and nine-in-ten lengths against its `timeout_minutes`,
  and the lines it recorded and canopy refused, by kind. A median at three quarters of the timeout is in amber: one
  slow afternoon of the tracker's away from failing every run. **fetch** and **record** split a read's time, as means:
  how long the connector took to print what it read, and how long canopy took to check and record it. **changed** is
  what of it was news: the rows each read left different from what canopy held, new and removed ones among them. Set
  beside **recorded**, it says how much of every read is the same thing again. Only a tracker's or GitHub's read
  measures these, and only since canopy began to, so an older run, or an artifact store's or Slack's, shows a dash.
- **Read less than asked by day**: a bar per day, a color per source, `partial` and `failed` together, so a bad day or
  a flapping source shows. Hover a bar for that day's sources; the table folded under it holds the same numbers.
- **Newest runs that read less than asked**: the latest twenty, each with how it ended, its source, its tick or
  `poll`, how long it ran, what it missed in canopy's words, and under that what the connector wrote to stderr.
  Long output shows the beginning and end. The connector's own words are shown as plain text.
- **Refused lines**: each kind of line canopy turned down, by source, with how many and in how many runs. A refused
  line leaves its subject not read whole, so a kind refused run after run isn't bad luck: it's a connector and canopy
  disagreeing about the contract, and one of them needs an upgrade.

A run counts what it read, not what changed: a source that reads everything and finds nothing new is `ok`, and
should be. A tick that reads less can raise `connector_failed` on the [attention list](attention). When a poll hits
GitHub's rate limit, the next live tick tells you when the limit lifts, once per episode. Canopy caps a distant reset at
two hours and says so in the item. You can find each skipped read here, with the time it can run again. Garbage
collection removes connector runs older than `retention.journal_days` (90 days unless you set it), keeping each
source's newest, so a window that reaches past it isn't whole. The page
runs no source and changes no config: to read again now, run a tick.

## The Reviews page

The Reviews page, **Reviews** under [Reports](/reports) in the nav, says where feedback on canopy's PRs comes from, how
long it takes to arrive, what answering it cost, and how canopy's own reviewer did, over the last **7 days** or
**30 days**. The line under the title is the window at a glance, `38 reviews on 15 PRs · median first review 4.0h over
30 days`. The figures under it are its headline: the reviews, the PRs, the first reviews and their median wait, the
feedback rounds, and canopy's **median turnaround**, how long it takes to answer a round of feedback (below). A PR is
in the window when anything happened to it there: a run named it, someone reviewed or commented, it became ready, a
review was asked for, or it merged.

Feedback is counted the way the [reports page](#the-reports-page) counts it: reviews and comments from people other
than the PR's author, bots left out. canopy posts as you, so its own replies never count as feedback it received.

- **First reviews by day**: how long each PR waited for its first review, on GitHub's clock: from the first review
  asked for once the PR was ready, or from ready if nobody was asked, to the first review after that. Each bar is a
  day of first reviews, stacked by wait (under an hour, up to four, up to a day, longer); hover it for the day's
  median, and the table folded under it holds the same numbers. The median for the whole window is the **median first
  review** tile above. A PR canopy read before it kept GitHub's times, or one still a draft, has no start, so its
  reviews are counted apart rather than drag the median somewhere imaginary; the tile's tip says how many.
- **Who did what by day**: a lane for each reviewer, their name over the window's days, with a bar on every day they
  left something, stacked by what it was: an approval, a review that asked for changes, a review that only commented,
  or a plain comment. The days line up with the first reviews chart above, so you can drop your eye from a slow first
  review to who was around that day. Every lane shares one scale, so a tall bar is a busy day whoever's lane it's in,
  and the tallest says its count. A day far busier than the rest, the reviewer who left forty comments in one sitting,
  is drawn to the top with a notch through it and its real count, rather than squash everyone else's week into a row
  of dashes. Each lane's total is at the end of its line; hover a bar for its counts. The eight busiest reviewers get
  a lane each and the rest share one, because a chart with forty lanes is a spreadsheet with ambitions. **Export** in
  the panel's header takes it with you: the picture as a PNG or an SVG, in the theme you're looking at, or copied as
  an image, and the numbers as CSV, a row for each reviewer's day. The files are made in your browser; nothing is sent
  anywhere.
- **Who reviews**: each reviewer with their reviews, the ones that asked for changes and the ones that **approved**,
  comments, the PRs they reviewed, and their median wait from a PR's start to their own first review of it. Their
  reviews have a bar against the busiest reviewer's and their wait one against the slowest's, so you can tell the
  reviewer who carries the load from the one who answers fast without doing arithmetic. A reviewer in
  `trust.trusted_reviewers` is marked **trusted**: a worker acts on their feedback without asking you.
- **Estimates**: the planner's estimates beside what followed them. For each effort, its plans, the resumes that went
  ahead on them, the resumes **per plan** with a bar against the most, and what those resumes cost. If `small` plans
  keep needing three resumes, the planner is an optimist, and now you have the receipts.
- **Feedback rounds**: each feedback plan written in the window, with its ticket, who approved it (you on the web, you
  from the CLI, or the planner when it judged the plan needs no review), its effort, the resumes that went ahead on it
  with what the round spent, and its **turnaround**. With `policy.feedback_plan` off, canopy answers feedback with no
  plan, so each resume that started for a review or a reply is a round of its own, marked **no plan**; a resume for red
  checks or a conflict alone is not a round. Hover a turnaround for its parts, or a dash for the step its clock still
  waits on.
- **canopy's reviewer**: its review **runs**, what they **cost**, the **findings dismissed**, and the **drafts
  published** as figures across the top; hover the last for where every draft stands. Under them, its runs by purpose
  (`own` for a ticket's PR, `request` for one you asked for) and how they ended, with what they cost, and the findings
  you dismissed by reason, each with a bar. The last line says whether `canopy:review` is in
  `trust.trusted_reviewers`, which decides whether workers act on its findings without you.
- **By pull request**: each PR with its ticket, time to first review with a bar against the slowest PR's, reviews,
  changes requested, **approved**, comments, feedback rounds, the **rounds to approval**, what those rounds cost, and
  the time from ready to merge. Rounds to approval counts the rounds that went ahead before its first approval, a plan
  approved or a resume without one: `0` means a reviewer approved it before canopy had to answer anything, and a dash
  that nobody has approved it yet.

The rest of the page times your reviewers; **turnaround** times canopy. It runs from the review that started a round
to the push that answered it, in four parts: review to plan, plan to your approval (or the planner's), approval to
the resume starting, and the resume to its push. A round with no plan has two: review to the resume starting, and the
resume to its push. A push is seen as the first check run on a new head, so a PR whose
checks no source watches never stops the clock, and its round goes untimed rather than guessed at. The tile is the
median of the rounds answered in the window, and its tip has each part's own median, which is where you learn
whether a round takes four hours because the planner is slow or because the plan sat waiting on you over lunch. Each
part's median is its own, so they need not add up to the whole.

The page sees only the PRs canopy's runs named and a source observed. canopy keeps no history of a ticket's phases, so
time a PR spent red in CI or conflicted with its base isn't here; the [CI page](#the-ci-page) has the red part.

## The Plans page

The Plans page, **Plans** under [Reports](/reports) in the nav, says how the plans written over the last **30 days**
or **90 days** were approved, and whether the PR that followed each one needed a `resume`. Read it before you loosen
[`policy.planner_may_approve`](plans#when-the-planner-says-a-plan-needs-no-review): a plan you approved in a minute
without a word says little about the plan, and a lot about your Tuesday. Whether its PR then needed three resumes says
more. The line under the title is the window at a glance, `9 plans · 5 approved, 2
by the planner · 2 of 5 PRs needed a resume over 30 days`. `canopy plans` prints the same tables in the terminal, and
`canopy plans --json` every plan as data, for when the numbers are going into a write-up rather than a glance. The
terminal goes further than the page: it counts resumes over done tickets alone, so an open ticket's still-growing count
doesn't flatter its row; it counts a plan you sent back by a reply on its ticket, not only by a comment on the plan;
and, at a level where the planner approved any, it splits the first plans by the planner's effort estimate. The planner
mostly approves small plans, and small plans need fewer resumes whoever approves them, so compare at equal effort.

Each plan went one of six ways: approved **by the planner**, on its word that it needs no review; approved by you
**as written**, the ticket's first plan with no edit and no comment; **revised**, approved after you edited it,
commented on it, or sent an earlier plan back; **sent back**, replaced by a newer plan before you approved it;
**dropped**, superseded with nothing after it (a skip, or a forget); or still **waiting on you**.

- **Approvals by level**: the approved plans, by the level of `policy.planner_may_approve` their plan run was offered
  and how each went ahead, with the median time from written to approved, the median length and words, how many of the
  PRs that followed needed at least one resume, every resume after them, and how many of their tickets are done. A
  planner's approval takes no time, so it shows a dash. The level is the one the planner was actually asked at. A
  replan, written after an earlier plan of its ticket, was asked nothing while that plan was current, so replans get
  rows of their own, `off, replan`, after the first plans: otherwise they would pad out `off` and make it look like the
  days before you set the key. Under the table,
  the level the key is at now, and how many plans were sent back or wait on you.
- **Time to approve by length**: the plans you approved, by length (under a page, one to two, two to four, four to
  six, six to eight, eight to ten, and ten and up), with the median time you took and how many went as written. If the
  long ones go through as fast as the short ones, either the long ones are easy or you're skimming.
- **Each plan**: every plan written in the window, with its run, its ticket, its level, how it went and what changed
  first, its length, its words, what of it is **not prose** (code blocks, tables, and diagrams), how long approving it
  took, and the resumes its ticket started after, their reasons on hover.

A ticket's resumes after its plan's approval are its PR's, since canopy never plans a ticket that has a branch. They
keep coming until the ticket is done, so an open ticket's count can still grow; the **done** column says how many are
final. A plan run from before canopy kept the level it was offered shows as **not recorded**. Feedback plans are on
the [Reviews page](#the-reviews-page), which says who approved each.

### How a plan is measured

canopy measures each plan from its file as its planner wrote it, the copy it keeps beside the one you edit, so your
edits never make a plan look longer or shorter than it was when you were asked to read it.

- **Words** are the words you read: headings, paragraphs, list items, quotes, and table cells. Code blocks and diagrams
  aren't words, so they're left out; they show under **not prose** instead.
- **Length** is how far you scroll through the plan on its page, in the plan editor at its full width. A page is 50 of
  the editor's lines, about a screen on a display 1440 pixels tall, and a length is rounded to the nearest half page.
  The hover has the lines, the words, and the file's size.

Length is an estimate, not a reading of your screen: canopy wraps each block of the plan's Markdown at the editor's
width and weighs it by how tall the editor draws it, a heading taller than a line of prose, a line of code shorter.
The weights were fitted to the heights the editor actually drew for 110 Markdown files, and checked on files they
weren't fitted to: nine in ten came within 6%, and the worst within about a fifth, a short plan a few lines off. Two
things it can't know. A diagram counts as 15 lines whatever it draws, so a plan built around a big one scrolls longer
than it says. And it assumes the editor at its widest: in a narrow window prose wraps sooner and every plan scrolls
longer, the wordy ones most.

canopy measures a plan once, when its run records it, and keeps the figures, so the page doesn't read every plan again
each time you open it. Plans from before canopy kept them are measured by the loop, a few each tick, and the page
measures any it hasn't reached yet itself, so the report is complete from your first plan either way. When the way
canopy measures changes, every plan is measured again the same way. A plan from before canopy kept that copy is
measured from its own file, as long as you never edited it. A plan with no file left as its planner wrote it shows a
dash, and stays out of the length table.

## The Trials page

The Trials page, **Trials** under [Reports](/reports) in the nav, is where a
[model trial](tickets#a-model-trial) reports back: the tickets `[runtime.trials.worker]` drew at random into its arms
and its control, and what their worker runs came to. It shows the same figures as `canopy trial report worker`, which
also takes `--json` when the numbers are headed for a write-up. The line under the title is the trial at a glance,
`trial until 2026-10-31 · 12 tickets drawn, 3 into an arm · still drawing`. A trial is named by its last day. The page
opens on the one that drew most recently, and once there have been several, a toggle beside the title picks among
them.

- **Arms against the control**: a group for each plan size (`small`, `medium`, `large`, or `unsized` where the planner
  gave no estimate), its control first, then each arm by its model. Each line has its tickets, its worker **runs per
  ticket** and **resumes per ticket**, the share of its runs that **failed** (ended failed, crashed, timed out,
  unpushed, or unknown, so they pushed nothing a reviewer could read), and its cost **per ticket**. Hover a rate for
  the counts behind it. A cost that leaves out a run whose cost is unknown says so on its hover.
- **Each ticket**: every ticket the trial drew, newest draw first, with its size, its arm, its runs, resumes, failed
  runs, and cost, and when it was drawn. The key opens the ticket.

Read each arm against the control of its own size, never across sizes: the draw is balanced within a size, so a large
plan in one arm is answered by a large plan in the control, and comparing a small arm to a large control compares
nothing. A line with fewer than 10 tickets is marked **too few**. Believe it. One ticket per arm will crown any model
you like, and the page has no way to stop you reading it that way except to say so.

Under the table, the page says where the trial stands in your config: still drawing, and what share into how many
arms; past its last day, in which case remove the table from your private config once you've read this, which also
clears the `trial_ended` item on [Attention](attention); or no longer named there at all. A ticket keeps its draw for
life, so a trial's report reads the same long after its config is gone, and its numbers keep moving until its last
ticket is done. An override you set on a drawn ticket takes its runs off the arm but not out of these lines, which is
why the ticket's page calls that a thumb on the scale.

## The Skills page

The Skills page, **Skills** under [Reports](/reports) in the nav, says what your agents' skills cost and whether they
earn it: which skills each agent was offered over the last **7 days** or **30 days**, which it loaded, and what each
one's front matter added to every model call along the way. It is not [Settings' Skills page](settings#skills), which
lists the skills the runtime finds now and what each says of itself; this one counts what the runs did with them. The
line under the title is the window at a glance, `8 skills offered over 7 days · 4 never loaded · front matter ~348
tokens a call in 8 of 19 runs offered a skill`, and the figures under it are its headline: the skills offered, how
many no run loaded, and what their front matter adds to a model call and came to over the window.

Two columns count front matter, and they are easy to mix up. **~tokens a call** is a size: what the list adds to one
model call. **~tokens, all calls** is that size added up over every model call the counted runs made, which
**model calls** counts between them. A list of two thousand tokens over six hundred calls reads 1.2M there, and no
skill of yours is a novella: the big number is a small one, sent often.

Three words do the work. A skill is **offered** to a run when it is in the list the runtime sends it: its name and
description, its **front matter**, ride in every model call of that run whether the agent wants them or not. That is all
of the front matter that travels: the runtime lists a skill by those two, in a few tags of its own, and keeps a license
or metadata to itself. The page counts the entry as the runtime writes it, tags and all. A skill is **loaded** when the
agent calls the skill tool and reads its text. Offering is cheap and paid on every call; loading is dear and paid once,
and then each later call of the run reads the text again.

- **Agents**: each agent that ran, the heaviest list first. Its runs, how many have no offer on record, the skills
  it was offered, how many of those none of its runs loaded, and its loads, then what the whole list adds to one of
  its model calls, the model calls counted, and what that came to over all of them. The overseer's list is empty,
  on purpose: its skill tool is denied, since it reads no tracker. Click an agent's name and the table under it
  becomes that agent's own; **every agent**, in that table's header, widens it again.
- **Skills**: a row per skill, over every agent or the one you picked. The runs offered it and the share that loaded it,
  its front matter in tokens a call, the model calls counted, and its tokens over all of them, its loads, the calls for
  it that failed, and what its text put into context. A skill offered and loaded in no run says `never` where its rate
  would be. The toggle orders the rows: **front matter** is the costliest first, **least loaded** the never-loaded first
  with the costliest leading, **most loaded** the other end. Pick an agent and press **least loaded**, and you are
  looking at the list of skills to deny it, in the order that saves the most.

Read both ends of the load rate with care. Every worker, plan, and review prompt tells its agent to load the
tracker's skill first, so that one is loaded by nearly every run because it was told to be: the prompt at work, not a
skill with boundary issues. And `never` over a week is thinner than it sounds. The page can't tell a skill nobody
needs from one whose kind of work didn't come up, so check how many runs it was offered to, and try 30 days, before
you deny anything on the strength of a quiet Tuesday. A failed call is usually good news: it is what an agent asking
for a skill you denied looks like.

Every count of tokens here is an estimate, characters over four, and a count of front matter is not a bill: most of
those tokens are read from the model's cache, which is cheaper than sending them fresh. They are context carried all
the same, in every call, so a long description on a skill nobody loads is worth a second look. The remedy is the one
[Settings](settings#skills) names: deny the skill to the agent, by name, in your runtime config, or shorten what it
says of itself. A deny shows here slowly, since the runs from before it stay in the window; `canopy agents` says what
an agent is offered right now.

What the page can't see, it counts apart rather than as zero, and says so under each table:

- A skill counts as offered to a run only when the runtime answered for that run. A task's run and an epic's plan run
  are never asked, and a run from before canopy asked has nothing on record. Those runs count under the agent canopy
  ships for their kind, and their loads count all the same.
- Front matter is a skill's length at each run for each of that run's model calls, so it is counted over the runs
  whose offer recorded the skills' lengths and whose session names its model calls. A run from before canopy kept the
  length is left out, the figures show a dash until one is counted, and the line under the title says how many runs
  they cover.
- The runtime counts a load under a name of lowercase letters, digits, and single hyphens. A skill named any other way
  has its loads counted under no name, so its row shows dashes rather than accuse it of never loading. A load that
  named no skill at all could be of any of them, which the line under the table admits.

A day runs midnight to midnight on the clock of the machine canopy runs on, and a run counts on the day it started,
once it has ended. The page reads the journal alone: it starts no runtime and changes no skill.

## The Tools page

The Tools page, **Tools** under [Reports](/reports) in the nav, asks the Skills page's question of the other thing
every model call carries: tool definitions. It says which MCP servers and which of the runtime's own tools each agent
was offered over the last **7 days** or **30 days**, which it called, how many of those calls failed, and what they
returned into context. The line under the title is the window at a glance, `3 servers and 7 tools offered over 7 days
· 4 never called · 292 calls, 15 failed`, and the figures under it are its headline, each beside the window before's.

A server or a tool is **offered** to a run when the runtime said so as the run started, and **called** when the run
called it, whether or not the call worked. Offered is where the weight is: a tool's **definition**, its name,
description, and input schema, rides in every model call of a run offered it, called or not.

- **Agents**: each agent that ran, the busiest first. Its runs, how many have no offer on record, the servers and
  the tools it was offered, how many of those none of its runs called, then its calls, those that failed, and what
  they returned. Click an agent's name and the table under it becomes that agent's own; **every agent**, in that
  table's header, widens it again.
- **Servers and tools**: a row per MCP server, per tool built into the runtime, and per tool of a server that a run
  called, over every agent or the one you picked. The runs offered it and the share that called it, its calls, those
  that failed, and what they returned. A server's figures are its tools' together. One offered and called in no run
  says `never` where its rate would be. The toggle orders the rows: **most called**, **least called** with the
  never-called first, **returned** for what fills your context, and **failed**. Pick an agent and press **least
  called**, and you are looking at what you could deny it.

Three things the page can't tell you, so you don't go looking:

- **What a definition costs.** Nothing records how long a tool's definition is, so no figure here is the price of
  being offered. `never` tells you where to look; how much you'd save is still a guess. A server with forty tools is
  a bigger guess than one with three.
- **A server's tools it never called.** An offer names a server, not its tools, so a tool of a server shows up here
  the first time a run calls it, under the name the runtime gives it, `github_pull_request_read`, with a dash where
  its runs offered would be. The ones no run called are invisible, which is a shame, since they are the ones you
  came for.
- **What a run was offered when nobody asked.** A task's run and an epic's plan run are never asked, and a run the
  runtime couldn't answer for has nothing on record. Those runs count under the agent canopy ships for their kind,
  and their calls count all the same; the line under the agents says how many there are.

Read `never` as you would on the [Skills page](#the-skills-page): a week can't tell a tool nobody needs from one whose
kind of work didn't come up, so try 30 days before you take the error tracker away from an agent on the strength of
a week without errors. A server whose rules leave an agent only some of its tools says so on its rate's tip. And a
server the runtime reaches through code mode has no call under its own name, so it reads `never` however hard it
works. A failed call is not always bad news: a refusal is what a deny looks like from the inside. The loads of skills
all count as calls of the one `skill` tool here; which skill is the Skills page's business.

The remedy is your runtime config's: deny a tool to an agent by name, or keep a server out of canopy's runs with
`runtime.mcp_servers`. A deny shows here slowly, since the runs from before it stay in the window; `canopy agents`
says what an agent is offered right now. Every count of tokens is an estimate, characters over four. A day runs
midnight to midnight on the clock of the machine canopy runs on, and a run counts on the day it started, once it has
ended. The page reads the journal alone: it starts no runtime and changes nothing.

## The runs behind a figure

A number on a report is a claim, and you are allowed to ask for its sources. An underlined figure, or a status chip
with a count on it, opens the **run explorer**: the very worker and plan runs it counted, over the same days, so the
total at the top is the number you pressed. On [the Health page](#the-health-page) that's each worker's and plan's
count, each status, and each kind's failure rate, which opens the runs that failed.

The line under the title says which runs these are, in one sentence, days included. Under it, how many matched, how
many failed, what they cost, and a failure rate once ten have ended; before that it says `too few to say` and how many
there are, because one failure out of two is an anecdote with a percent sign. Filter by status and the rate goes away:
failed runs fail 100% of the time.

- **Which runs**: every filter that's on, each with an X to take it off, then the whole match by status and by kind.
  Press `failed 2` to keep those two. Take off a filter, or press a chip, and you've left the figure you came from, so
  the line stops quoting it.
- **Runs**: each run, newest first, 200 to a page: how it ended, what it was and why a resume ran, its ticket, the
  repositories it held a worktree in, the model that served it, how long it took, what it cost, and when it started.
  Its id opens its page, and its ticket's key the ticket's.

The address is the whole question, so you can bookmark it, send it, or write one by hand:
`/reports/runs?repo=web&status=failed,timeout&from=2026-10-01`. The filters are `ids`, `tickets`, `from` and `to`,
`kind`, `status`, `repo`, `model`, `reason`, and `effort`, the size its planner gave the plan. A list takes commas and
means any of them; two filters mean both. Leave out `ids`, `tickets`, and `from`, and you get the 30 days ending
today, or on `to`.

It holds worker and plan runs alone. A tick's, a chore's, a review's, and a task's runs have pages of their own, so
their figures don't open here. It isn't in the nav either: you get to it by doubting something.

## What changed

The first thing on [Reports](/reports) is the panel that has already read the rest for you. It takes the last 7, 14,
or 30 days, sets them against the four times as many days before, and says what is different, in sentences: `Tickets
resumed for CI rose to 67% in 30 days, from 17% in the 120 before`. The surest come first, six at most until you press
`show all`. Each says whether that is **better** or **worse**, or just **changed** where it's yours to say, as with
what a ticket costs, what a reply sends back, the share of runs that were resumes, which rises by itself in a week you
start fewer tickets, and the failed share of all worker runs, which rises with more of the kind that fails most. Each
kind's own share does take a side.

The counts beside a sentence open [the runs behind them](#the-runs-behind-a-figure), for either side. Where more than
500 runs would have to be named one by one, it opens the latest 500, and says so. **More on** opens the report with
the detail.

It reads the share of worker and plan runs that failed, all together and by kind; the share of runs that were resumes;
the tickets that landed in one run, and those that needed a resume for CI, for review, or for each other reason; what
a landed ticket cost, and how long it took to merge; and how long a worker's question waited for your answer. Then the
failures the harness explained, those it put the same way counted as one: a **new** one, and one seen before that
comes far more often, or stopped. A run counts on the day it started, a landed ticket on the day it landed, and a
question on the day you answered it.

Mostly, it should say **nothing moved**, because mostly nothing has. To make the list, a difference has to:

- have at least 10 samples on both sides. With fewer it's `too few to say`, which is not the same as fine.
- be bigger than chance would make it. The figures are held together to 1 chance in 20 of a false alarm, not each, or
  a panel that checks a dozen would find something every other week. One ticket that failed eight times counts as one
  ticket's trouble, not eight signs of a trend.
- be big enough to care: 3 points of a share, a fifth of a median, or twice as many of a failure.

A **new** failure is counted rather than tested, so it's outside that 1 in 20. It makes the list by turning up on at
least 3 tickets, and never in the days before, when there were at least as many runs to turn up in. That's a fact, not
proof: a failure that was always rare may just have had its bad month. One seen before is tested, once it came at
least 5 times over both sides; with fewer it isn't listed at all.

Until you pick, it reads the shortest of the three windows that has enough to say something, so a quiet workspace
opens on 30 days. **Show 15 figures checked** has every figure it read, moved or not. It tells you what is different,
never why: the days your resumes doubled may be the days CI broke, or the days you were on holiday. It has no way to
know.

## The Changes page

You changed a setting on Tuesday and things feel better. The **Changes** page has two questions for you:
what else changed on Tuesday, and better than what?

It sets the 7, 14, or 30 days before a day against as many from that day on, and compares the figures of [What
changed](#what-changed) by the same rules: 10 samples on both sides, a difference bigger than chance would make it,
and big enough to care. Both sides are as long here, so a failure that only turned up after is tested like the rest. The
top right holds the day and the window. Until you pick a day, it's the newest change with
that many days behind it, since yesterday's change has nothing to show for itself yet, or, when none is that old, the
last days against those before them. Pick one all the same and the page says how many days it has so far.

- **Before and after**: what moved, in sentences, then every figure: both sides with the counts that open [the runs
  behind them](#the-runs-behind-a-figure), the difference, and whether it **moved**. A share's difference is in
  points; a median's is in its unit and as a percent of what it was.
- **What changed in these days**: each change on record in either window, the one you came for included, and which side
  it fell on. Two changes in one week means the figures can't tell you which one to thank.
- **Changes on record**: the last year of them, newest first. Press a day to compare the days around it.

A change is one of three things, each against the last tick before it, so setting something back is a change too.
**settings** are the keys `canopy config show` lists, with the old value and the new. **models** are the model a role or
a chore asks for. **definitions** is the snapshot of canopy's agent definitions and prompts the overseer loaded:
something in it changed, and the journal kept a digest, not what.

Some changes leave no line here: a worker's own prompt, a model you picked for one ticket, model rules, trials, canopy's
version, and the commands, paths, and other text of your config, since that's where tokens live. The first setup a
journal recorded isn't a change either; it has to have been something else before.

Now the small print, which the page prints large. The day itself counts as after, the hours before you touched anything
included. A ticket that landed after the change may have been planned, written, and argued over before it. And a
comparison isn't proof of cause: it says what is different, never why. Your figures also improved the week after you
bought a better chair.
