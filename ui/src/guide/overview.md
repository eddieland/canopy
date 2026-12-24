# The web UI

Everything the loop is doing, on one screen, so you can stop tailing `canopy.log` and squinting. `canopy loop` serves
it at `http://127.0.0.1:8765/`, unless `serve.bind` or `serve.port` in your config says otherwise.

## Only trusted tickets

Never point canopy at a tracker where someone you don't trust can file tickets, such as the issues of a public GitHub
repository. A ticket is the task: a worker does what it says, with your credentials, so whoever writes your tickets
steers your agents. Your queue label decides which tickets get worked, not who wrote them, and a ticket's author can
edit it after you label it. [Philosophy](philosophy#agents-are-untrusted) has the rest of the argument. This is the one
paragraph in the guide to read even if you read nothing else.

## Reading this guide

The guide comes in four parts, in the order you'll need them.

- **Getting started**: this page, signing in, [How the loop works](how-the-loop-works), the handful of ideas every
  other page leans on, [Running the loop](running-the-loop), starting and stopping it, and [Philosophy](philosophy),
  why canopy is built the way it is. Read the ideas and the why before anything surprises you, not after.
- **Your work**: the pages where the loop waits on you. [Attention](attention) first, then [Tickets](tickets),
  [Plans](plans), [Tasks](tasks), and [Pull requests and reviews](pull-requests), with [Code review](code-review) on
  how to spend your reviewing time when agents write most of the code, [Checklists](checklists) for the rules you'd
  otherwise keep writing in review comments, and [Personas](personas) for the voice your agents write in.
- **The loop**: the pages where you watch it work. [Runs and worktrees](runs), [Ticks](ticks), [Reports](reports),
  [Chores](chores), [Memory](memory), [Notifications](notifications) and [Slack](slack) for hearing about it away
  from this page, [Telemetry](telemetry) for watching it from your own dashboards, and [Settings](settings).
- **Reference**: [Config files](config-files), the examples canopy ships, and the [Glossary](glossary), every word the
  other pages assume you know, for when one of them does.

You don't have to come in through the front door. Every page of the app has a book at its top right that opens the
part of this guide about that page, so the answer to "what is this?" is one click from the thing you're asking about.

## The pages

The nav on the left lists them, most used first. If you learn only one, learn Attention.

- [Attention](/attention): what needs you, worst first, beside the selected item's conversation and a box to reply in.
  It's the home page.
- [Work](/work): everything you handed canopy, in [one list](#work). Under it, [Tickets](/tickets),
  [Tasks](/tasks), and [Epics](/epics) each have a page of their own, with the form that starts one, and
  [Chores](/chores) has the scheduled agents that look at your CI, PRs, tracker, or anything else they can read, and
  report what needs you. Each chore's runs and findings are there, and Try now on its page runs it at once, whatever
  its schedule. [Explorations](explorations) has the questions canopy works on for weeks, each with its brief;
  those aren't in the one list.
- [Pull requests](/pull-requests): every PR canopy knows about, the ones it opened and the ones it reviewed, with their
  runs and reviews. Under it, [Reviews](pull-requests#the-reviews-page) has canopy's PR reviews, kept in the journal,
  with their findings pinned to the diff. One of a coworker's PR is also a draft you may publish as your own; nothing
  posts until you do.
- [Workspace](/workspace): what the loop is doing, at a glance: the pools, the agents running now, the latest ticks,
  and how full each limit is. Under it, [Runs](runs#the-runs-page) has every agent canopy runs, workers, reviews,
  chores, and tasks alike, the ones running now first. A worker run's page has its session's transcript. When you want
  to know what an agent was thinking, this is the receipt. [Ticks](ticks#the-ticks-page) has the overseer's latest
  ticks, and what each one decided, [Worktrees](runs#worktrees) each repository's pool, its slots, and what's holding
  them, and [Checklists](checklists#the-checklists-page) each repository's checklist, as its workers hear it.
- [Reports](/reports): what canopy cost and got done month by month, in dollars and tokens, and under it the spend
  page: what agent runs cost each day, and what idle ticks spent deciding there was nothing to do. Some of the
  priciest answers are "no".
- [Memory](/memory): what workers remember, the ticket notes and the lessons, and which runs read them. The header's
  `memory:` readout opens it too.

While you're in Work, Workspace, Pull requests, or Reports, the nav opens the pages under that section beneath its name:
Tickets, Tasks, Explorations, Epics, and Chores under Work, Runs and Ticks under Workspace, and so on. The one you're on
is lit, and so is the one your page sits under: a tick's page lights Ticks, so the nav says where you are instead of
leaving you to work it out from the URL. Everywhere else they fold away, and the nav stays six rows.

[System resources](#system-resources), the machine the loop runs on, is in no nav at all: the header's `host`
readout opens it.

[Settings](/settings), for the theme, how times read, the send key, the personas you prefer for a review, a notice
to workers, reloading your config, the fun, and your session, lives at the rail's foot.

The nav counts what waits for you beside four of its pages: Attention's items, by how bad they are; Work's failures
you haven't opened, in red, and its tickets standing still, in gray, neither of which Attention lists; the
[reviews](pull-requests#the-reviews-page) you haven't opened yet, beside Pull requests; and the
[proposals](memory#the-memory-page) workers made for memory.

A list in time order with more than one row has a toggle for its order, newest or oldest first, and this browser
remembers your choice for each list. Tickets, pull requests, and runs are sorted by their latest activity, so theirs
reads `recently updated` instead. Attention, search, and the rail keep their own order.

Where a list has no room for a fact, it keeps it in a tip: a title cut to fit, whole; an age's exact local time; a
word as the CLI spells it, `needs_human` for `needs human`. A tip opens when you hover, when Tab lands on what it is
about, and when you tap that on a touch screen. Tab stops only where a tip has something to say, so a title that
fits costs you no keystroke.

A reference canopy names in a page has a card behind its link: `run:41`, a ticket's key, `tick:2`, `task:4`, `review:6`,
`epic:2`, `chore:deps`, a PR. Hover the link, or Tab to it, and the card says where the thing stands, in its state's
color, with its title, the gist of what it last said, and a few facts such as when it started and what it cost. It's the
page in miniature, so you can tell whether `run:38` is the one you're after without opening four tabs to find out. A
card opens beside its link and stays while your pointer is on either, so you can move onto it and read. There's nothing
to click in a card; a click goes through it to whatever is underneath. The rows of what's working in the rail have cards
as well, opening beside the rail.

## The header

The bar across the top of every page. From the left:

- **The logo.** While the page hears the loop over its stream, the dot beside `canopy` breathes; while a tick runs, an
  arc sweeps its ring. If the dot stops breathing, the page has stopped hearing from the loop. Each new tick sends a
  ripple off the ring and a wash of color through the name, which is purely for morale. Around Halloween a cobweb
  moves in over it, and from the day after Thanksgiving it wears a string of lights; the foot of the rail dresses up
  for each holiday too. **Seasons** in [Settings](settings) puts it all away, if you must.
- **The stream**, in a pill beside the name: `LIVE`, `OPENING`, `RETRYING` just after a drop, or `DOWN · 2M` once it
  has been down a while. Before it, a `mock` pill when the server runs over a sample journal
  (`python -m canopy.serve --mock`) instead of your workspace's. No loop runs behind that one, and nothing you do there
  reaches a ticket.
- **The ticker**, unless you turned it off in [Settings](settings). Joke headlines, and the odd real tip. It stops
  under the pointer, for the ones worth reading twice.
- **Reload**, only when canopy now serves a newer build of the UI than the page you have open. Reloading loses what
  you've typed and not sent, so send it first.
- **Pause**, then **Resume**, as `p` at the loop's terminal, or `canopy pause` and `canopy resume`. While paused, no
  tick starts, and a readout beside the button says for how long, `paused · 3m`, with when and from where on hover. A
  tick already running finishes, and so does every worker: a pause stops new decisions, not the work under way. It's
  kept in the journal, so it outlives a restart of the loop.
- **Tick now**, as `t` at the loop's terminal: it cuts the loop's wait short and starts the next tick at once, even
  while paused. It doesn't unpause anything; a pause stays a pause. The moment you press it, the readout says
  `tick starting` and the logo's arc starts sweeping, so you know it heard you; the tick's own line takes over once the
  loop opens it, after any [poll](how-the-loop-works) already under way. While a tick is running, the button waits for
  it to finish.
- **The readouts.** The last tick, as `tick:12 · 3m ago`, with its status when it didn't end ok and `(dry run)` when
  it was one; hover it for its summary, its decisions, and what it cost, and click it to open the tick. Before the
  first one, it says `no tick yet`. `memory: recording` or `memory: in use` while agent memory is on; hover it for
  each tier's mode and any proposals waiting on you, and click it for the memory page. A wallet while you've set a
  [monthly budget](reports#the-spend-page), with how much of it the month has spent beside it on a wide screen: gray
  while you're on budget, amber once the month's pace heads over it, red once it's over. Hover it for the numbers,
  pace included, and click it for the spend page. It warns, it doesn't stop anything; the loop spends on regardless.
  Then the machine the loop runs on: `host ok`, or the worst thing about it in two words, `disk low`, `memory low`, or
  `host busy`, in amber when it's worth a look and red when it's past what canopy works with. Hover it for the
  machine at a glance, and click it for [the rest](#system-resources).
- **The theme**, at the far right, which flips between light and dark; [Settings](settings#theme) has the rest.

While a notice to workers is in force, a banner above every page shows it until it lapses. **Edit** opens its words
in place, keeping the time it lapses unless you pick another. **Renew** sets it again from now, for as long as it was
set for, for the outage that outlived its estimate, as outages do. **Clear** ends it sooner. Each replaces the notice
as `canopy notice` would, so a run already going keeps the words it started with. You set one on
[Settings](settings#notice-to-workers).

## Work

[Work](/work) is for when you know you handed something over and can't remember what kind of thing you called it. Every
ticket, task, and epic is there, sorted by whose move it is:

- **Failed, not opened yet**: a task that failed, or ended some other way you should look at. Open its page and it
  moves on, and so does the red number in the nav. After a week it moves on by itself. This browser remembers what
  you opened; another one doesn't.
- **Waiting on you**: a question, a plan, replies to send, a run that broke. Each row leads with what to do, and `+1`
  says there is more than one thing. These are on [Attention](attention) too, where you can answer them on the spot,
  though a new plan may take a tick to get there.
- **Standing still**: open tickets nothing has moved for a week, that nothing runs on and Attention doesn't mention.
  Nobody is stuck, exactly. Nobody is doing anything, either.
- **Also open**, what's running first, then what **Ended**, a ticket you stopped included. An epic's age counts from
  the day you submitted it.

A row says its kind and what its agent may do: `ticket · pushes`, `epic · plans`. The chips keep one kind, and the
filter finds any word a row shows, `crashed` included. Chores never end, so they get one line above the list instead of
a place in it. The list holds the 200 tickets with the latest activity, as the Tickets page does.

## The rail

The strip beside the nav, on every page. At the top, a search box over the whole journal (below) and everything
working right now; at the bottom, what the last 24 hours and the last 30 days cost, each a link to the spend page.
Those count every agent session on this machine, canopy's runs and the sessions outside canopy alike; hover one to
see when the outside ones were last read. **Working** lists every
agent on the clock: worker runs by their ticket, reviews by their PR, chore runs by their chore, and task runs as
`task:N#M` over your text's first line, with the runs waiting on you after them. A run or a review whose progress
asks you a question reads `asks you` in amber where its age would be, though it keeps working. A worker run's row says
what it's doing under its ticket's title: `planning`, `implementing`, `fixing CI`. While it works, that comes as a
quip of the ticket's own, `appeasing CI`; hover it for the plain words, or turn the quips off in [Settings](settings).
Each
row opens its run's page. It shows three rows at most, then `+N more`, which opens the page that lists the rest, and
it dims while the loop isn't answering, since what it shows may have ended. The 24 hours open the spend page by the
hour, and the 30 days by the day. A ticket you stopped drops out once its run ends; a question it left behind waits
on nothing, so it is not listed either. Under the spend, the rail's foot names the version canopy is serving, which
links to canopy's releases on GitHub, and under it two buttons: **Guide**, which opens this guide, and **Settings**.
On a narrow window the rail folds to icons; **Open the rail** brings it back.

From the keyboard, the first Tab on any page lands on **Skip to content**, which hides until then. Press Enter and the
next Tab is the page's own, not the rail's dozen or so stops. Your Tab key has better things to do.

## Search

Press `/` from anywhere but a text field to jump to the search box, and type. The results open after a short pause,
or at once on Enter, and Escape leaves the box. A search wants 2 to 200 characters and at most eight words, and finds
what holds every word, in any case, newest first.

It searches tickets by key, title, and branch, tasks by their reference, text, and branch, every conversation, chore
runs, the overseer's decisions, and ticks, each in its own panel, at most 20 of each; a panel that found more says
`newest 20`. A task's hit is `task:N` over the first line you wrote it with, and one of its run's messages opens that
run. It doesn't search transcripts, reviews, a task's report, or agent memory. While the next search loads, the last
one's results stay, dimmed, so the page never blanks between keystrokes. The box's clear button starts over.

With `sessions.search` set to `titles`, two more panels follow the journal's: the agent runtime's sessions outside
canopy, yours, and canopy's own, each the newest 20 whose title holds every word. A subagent's is found too, marked as
one. Yours carries the command that reopens it; canopy's opens the run that made it. At `titles` the search reads
titles only, so a session called `fix it` is found by `fix` and by nothing it fixed; at `text` it finds a session whose
title and one message hold every word between them, the best match first, so a full panel says `best 20`. Such a
hit shows the snippet of its best message under its title, the words marked, and says how many more of its messages
hold them. One marked `indexed in part` is a session too long to index whole: words past the cut aren't found, and
hovering the mark says so. While the index might
miss a session (not built yet, still building, its last read failed, or built before you changed `exclude`), a line at
the panel's foot says how far it has come. If no session is found at all while the index is in that state, a
`Sessions` panel shows up anyway to say so, because "nothing matched" and "nothing indexed yet" look identical
otherwise. Each panel's `find in Sessions` link takes the same words to
[Sessions](sessions), which has the whole list, its filters, and a search field of its own.

A task's reference alone, `task:4`, opens that task on Enter instead of searching for it: faster than remembering
which page it was on.

To get back to a ticket, press `⌘K` (`Ctrl+K` off a Mac) from anywhere, even mid-reply. It lists the tickets you've
opened lately in this browser, newest first, each with where it stands now; Enter opens the top one, which is the
ticket you were on before this one, so `⌘K` Enter flips between two. Type to narrow the list by key or title, or to
find a ticket you haven't opened yet. The list lives in your browser, not the journal: canopy has enough to remember.

## System resources

The machine the loop runs on, read every ten seconds while the page is open: it's the machine serving the page, since
`canopy loop` serves it. The page leads with the answer. Anything under pressure is a band across the top, in amber or
red, saying what it costs and the way out: `412 MiB free where the workspace is, under the tick's floor of 2 GiB: no
tick runs the overseer`, with the key to change under it. With nothing under pressure, a calm line takes its place.
Then three counters: the load over five minutes, with the average itself and which way it's heading, the memory in
use, and the free space on the fullest disk canopy writes to. The load is the processes running or waiting for a core,
averaged; it reads as a share of your cores, so 100% is every core busy and past it work queues.

What comes next depends on what's wrong. A disk under pressure puts the disks right under the counters, since that's
what you came for; otherwise the processes come first.

The processes are a tree: each under the process that started it, the busiest first, so a compiler three levels under
a run's agent shows up under that agent rather than as a stray `rustc`. It's the loop's tree: the loop at the top, the
login it was started from named in one muted line over it, and under it each run's own process, tagged with its run
and what it works on (`run:41 ABC-101`, `review:4 acme/web#88`, a chore's or a task's run), which opens the run. The
journal records the pid of every run's process, so this is canopy's own word on which process is whose, not a guess
from command lines. A run's row adds up everything under it, the agent, the build, every compiler, so you read what
each run is costing you straight off it, and open or fold it for the detail. Whatever else on the machine is busy
sits under **elsewhere**, where a stack of idle parents on the way to it is one muted line of names. If a compiler
you don't recognise is eating the box, this is where you find out it isn't yours.

Each row has the process's name, its pid, its command line, the account it runs as, the processors it kept busy, and
the memory it holds, each over a thin bar: the processors against one core, the memory against all there is, so the
hot rows stand out before you read a digit. CPU reads as `top` does, a share of one core: 100% is one core the whole
time, so a parallel build can show 800%. Click the **cpu** or **memory** head to order each level by it. It's measured
since the server's last read of the processes, ten seconds while the page is open; opening the page takes a second,
since there's nothing to measure against yet. A process the load counts but isn't computing says so: `running` is on a
core or waiting for one, and `waiting on a disk` is stuck on I/O, which raises the load while the processors sit idle.
Only the busy ones show, using 1% of a core or more, with the parents above them, the loop, and every run's process
however idle; **All** shows every one, in one tree. Fold a parent and its row adds up everything under it. The page
remembers **All**, the order, and what you folded in this browser, so it's as you left it when you come back. The
kernel's own threads are left out.

Each disk canopy writes to has a row: the workspace's, where agents check out and build; the journal's, with the runs'
logs; and the temporary directory, which builds fill when nobody's looking. Two on one filesystem share a row, so their
free space isn't counted twice. Beside each is its last hour of free space, naming the hour's low when it was lower
than now. When the free space fell over the hour, the row says when it'll be full at that rate, if that's within a day;
an hour is too short to predict next week from. The workspace's and the journal's carry the floor
`loop.min_free_disk_mib` sets, 2 GiB unless you changed it, drawn on the line too: under it, a tick runs no overseer,
and the row turns red before the tick tells you. A disk turns amber under 10 GiB free, or twice the floor if that's
more, and red under 1 GiB on any disk.

Memory turns amber under 15% available and red under 5%. The load turns amber once the five minutes' average reaches
the number of cores, where work starts queueing for a processor; it never turns red, since a busy machine still works,
only slower.

Under them, the last hour in graphs, in two rows. The first, full height: the load over a minute as a share of your
cores, the memory in use against all there is, and how busy the cores were. The second, half height, since they're
flat nearly always: the swap in use, the stalls, and the loop's own memory. The load counts processes waiting on a disk
as well as those waiting for a core, so a high load with idle cores is a machine stuck on I/O, not short of
processors. The stalls say it outright: the share of each ten seconds some process waited for memory, or on a disk,
which Linux 4.20 and later keep. The swap has no graph on a machine with none. A line under pressure takes its color,
amber or red, and the memory's graph draws where it turns amber, `15% left`, as a disk's draws the tick's floor.

The server takes these readings itself, every ten seconds from the moment it starts, whether or not anyone is looking,
and keeps them in memory only. A restart starts the graphs over, and a gap in a line is a stretch the server wasn't
reading. The panel's header says how long they cover and when the page last read them; if a read again fails, it
turns amber and says so, so a page left open on a laptop that lost its network doesn't pass old figures off as live.
Point at any graph and every one of them points at the same moment, each number turning into that moment's. It's the
quickest way to answer "was it the build at 14:05?" across the load and the stalls at once, without a monitoring stack
you'd have to babysit too.

Last, folded until you open it, **Details**: what nothing above shows, the cores, the three load averages, the swap,
the loop's peak memory, threads, and open files against its limit, and the Python and canopy it runs. The machine's
name, system, and uptime, and how long the loop has been up, are in the line under the title. On Linux every figure is
there. Elsewhere canopy reads what the standard library gives, so the load, the total memory, and the disks are there
everywhere, and one line under the counters says that memory, stalls, and processes are read on Linux only, rather
than a dozen fields saying so one at a time.

## Acting from the UI

Where a page shows you something, it usually lets you act on it with the CLI's own verbs: reply, start and stop,
grant, dismiss, forget, pause and resume, send a notice to workers, try a chore, and approve a plan. Each runs the
same code as the command, so the same guards hold. The browser is a second front door, not a back door. When a guard
refuses, the UI names it exactly as the CLI prints it, as `refused (guard): reason`, so a refusal means the same thing
wherever you meet it. Hover over a button to see the command it stands for.

The loop reads a reply at its next tick, not the moment you send it, and the conversation marks the reply as waiting
until then, and as `seen` after. Patience is a virtue; here it's also the architecture.

Everything else only reads the journal and changes nothing. Pages update as the loop writes, over a single stream,
so there's no need to reload. The worktrees are the one exception: reading them asks every pool, so that page rereads
them every 10 seconds while you're looking at it, and has a Read again button.

When the loop stops, so does the stream, and the header's `live` turns into `down · 2m` and counts. After ten seconds
a band over the page says the loop isn't answering and how to start it again, Pause and Tick now wait, and everything
on screen is what the loop said last. It all clears itself the moment the loop is back, no reload needed. A dashboard
that looks live while nobody is home is how you end up waiting an afternoon on a ticket nothing is working.

When a page can't read what it shows, it says so where the content would be, with the server's answer or the news that
nothing answered at all, and a **Read again** button. A placeholder that shimmers forever is optimism, not a status.

## Signing in

The UI asks for the listener secret once, then keeps this browser signed in for 30 days. [Signing in](signing-in)
covers where the secret comes from and how to sign every browser out at once.
