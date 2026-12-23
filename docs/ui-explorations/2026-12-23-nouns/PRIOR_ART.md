# Prior art: how other tools squashed or split their nouns

A synthesis for the sidebar study. The models it refers to are in `NOTES.md`: **A** one work item, **B** by intent,
**C** one timeline, **D** nouns behind search, **E** outline by subject.

**How to read the links.** A link with no mark was opened and read for this study. **(from search)** means a web search
returned the page and a summary of it, and nobody here opened it, because the session's network refused the host. What
such a link is said to hold is second-hand, its quotations included. Only `paseo.sh`, `code.claude.com` and one
`www.microsoft.com` page could be opened. **(memory)** marks a claim with no source found.

## 1. In short

1. **Merge the piece of work; leave its container and its schedule alone.** Linear has no issue types, and Jira's story,
   task and bug are types of one record. They part over epics: a type in Jira, a separate object (a project) in Linear.
   So ticket and task are good candidates for one noun, an epic could go either way, and a chore is a schedule.
   [Linear, coming from Jira](https://linear.app/enablement/guide/coming-from-jira.md) (from search)
2. **One noun does not shorten a sidebar.** Everything in ClickUp is a task, and users of its 4.0 still say the sidebar
   is cluttered and the tree hard to reach. Model A needs a navigation idea from B, C or D beside it.
   [ClickUp feedback](https://feedback.clickup.com/tabs-new-layout/p/its-hard-to-get-to-spaces-folders-and-lists)
   (from search)
3. **Give a recurring definition one quiet entry, and make each run of it the ordinary noun.** A Claude Code scheduled
   task's run opens as a full session, and a Paseo schedule's run creates a workspace, archived when it finishes. That
   is the pattern for chores. [Claude Code](https://code.claude.com/docs/en/routines.md),
   [Paseo](https://paseo.sh/docs/schedules.md)
4. **Group by what the operator must do, and let nothing fold over it.** Claude Code's agent view puts what needs input
   on top and says its groups do not match the run states one to one. Paseo had to fix a row that hid a waiting
   permission request behind a newer chat. [Agent view](https://code.claude.com/docs/en/agent-view.md),
   [Paseo changelog, 0.22.2](https://paseo.sh/changelog)
5. **Search carries the long tail, not the daily places.** Nielsen Norman Group measured hidden navigation used 27% of
   the time against 48% for visible, and GitHub nearly removed its command palette for low use.
   [NN/g](https://www.nngroup.com/articles/hamburger-menus/) (from search),
   [GitHub](https://github.blog/changelog/2025-07-15-upcoming-deprecation-of-github-command-palette-feature-preview)
   (from search)
6. **Keep the machine's record under the person's work.** PagerDuty has alerts, which a person cannot make, and
   incidents, which must have an owner. Runs, ticks, worktrees and sessions are canopy's alerts: reached from the work,
   or from one page for diagnosis. [Alerts](https://support.pagerduty.com/main/docs/alerts) (from search),
   [incidents](https://support.pagerduty.com/main/docs/incidents) (from search)
7. **Rename the label everywhere at once, and keep the old word working for good.** Atlassian kept "issue" in its API
   and query language when the UI moved to "work item"; the loud complaint was that the rename was left half done.
   Claude Code lists in its docs every place an old name survives.
   [Atlassian](https://community.atlassian.com/forums/Jira-articles/It-s-here-Work-is-the-new-collective-term-for-all-items-you/ba-p/2954892)
   (from search), [Claude Code](https://code.claude.com/docs/en/routines.md)

## 2. Tool by tool

Dates and versions are as the sources gave them. One link each; more are in the sections below.

| Tool | Primary noun | Other nouns | What the sidebar holds | Collapsed or split, and when | Link |
|---|---|---|---|---|---|
| Linear | issue | project, initiative, cycle, view, agent session | Inbox, My Issues, Reviews; workspace nouns; teams; favorites; a More menu | No types and no epic from the start. Roadmaps became initiatives (June 2024). Each person may hide and reorder entries (December 2024) | [personalized sidebar](https://linear.app/changelog/2024-12-18-personalized-sidebar) (from search) |
| GitHub | issue; pull request | sub-issue, type, project, discussion, workflow run, agent session | Tabs per repository; a global menu; a home page of sections | A pull request is an issue in the API, with a list of its own. Epics became sub-issues and tasks a type (April 2025) | [issues and projects](https://github.blog/changelog/2025-04-09-evolving-github-issues-and-projects/) (from search) |
| Things | to-do | project, area, heading, checklist, tag | Inbox, Today, Upcoming, Anytime, Someday, Logbook; then areas with projects | "Next" became Anytime, "Scheduled" became Upcoming (2017). Repeating to-dos have no entry | [default lists](https://culturedcode.com/things/support/articles/4001304/) (from search) |
| Todoist | task | project, section, label, filter | Inbox, Today, Upcoming, Filters & Labels; favorites; projects; hidden views under More | Upcoming replaced Next 7 Days (2020, memory). Two nouns share the entry Filters & Labels | [customize the sidebar](https://www.todoist.com/help/articles/customize-the-sidebar-in-todoist-S9JLTYqZV) (from search) |
| Height (closed September 2025) | task | list, smart list, attribute | Inbox; the user's lists and saved searches; pinned tasks | Project, epic and subtask were all tasks or lists. A task sits on many lists | [overview](https://intercom.help/height/en/articles/3606831-height-overview) (from search) |
| Notion | page (a block) | database, data source, teamspace | Search, Home, Inbox; Favorites, Teamspaces, Shared, Private | Everything a page from the start; Home and My tasks added (February 2024); database split from data source (2025) | [Home and My tasks](https://www.notion.com/releases/2024-02-26) (from search) |
| Asana | task | project, portfolio, goal | Home, My Tasks, Inbox; starred items, projects, teams | Reporting, Portfolios and Goals grouped under Insights (2023); then modes that swap the sidebar (2025 on) | [new navigation](https://help.asana.com/s/article/new-navigation-in-asana) (from search) |
| Jira | work item (was issue) | type, space (was project), board, filter, plan | For you, Recent, Starred, Apps, Spaces, Filters, Dashboards; More | Epic, story, task and bug are types of one record. Issue became work item, and project became space (both 2025) | [new navigation](https://support.atlassian.com/navigation/docs/what-is-the-new-navigation-in-jira/) (from search) |
| Sentry | issue | event, monitor, alert, issue view, dashboard | Issues, Explore, Dashboards, Insights, each with a second level of pages and starred views | Slow queries, failed crons, outages and feedback all became issues (2022 on). "Alert" split into monitor and alert (2026) | [stacked navigation](https://github.com/getsentry/sentry/issues/84016) (from search) |
| PagerDuty | incident | event, alert, service, schedule | Incidents, Services, People, Analytics, Status | Not collapsed: alerts group into incidents. Five entries chosen by card sort (2020) | [alerts](https://support.pagerduty.com/main/docs/alerts) (from search) |
| Datadog | monitor | event, case, incident, dashboard | Most used products at top and bottom; recent pages; quick search | Kept four nouns for trouble. One noun, two pages: all monitors, and triggered ones | [navigation redesign](https://www.datadoghq.com/blog/datadog-navigation-redesign/) (from search) |
| Slack | channel, message | thread, mention, saved item, reminder, canvas | Home, DMs, Activity, Later, More | Threads, mentions and reactions became Activity; saved items and reminders became Later (August 2023) | [design story](https://slack.design/articles/how-our-biggest-redesign-yet-came-to-be/) (from search) |
| Microsoft Teams | chat | team, channel, meeting | One Chat entry: Favorites, the user's sections, a mentions view | Chat and Teams entries became one list (from October 2024), with a setting to keep them apart | [announcement](https://www.microsoft.com/en-us/microsoft-365/blog/2024/10/28/streamline-collaboration-with-the-new-chat-and-channels-experience-in-microsoft-teams) |
| Gmail | conversation | label, category, filter | Inbox, Starred, Snoozed, Sent, Drafts; More; labels | Labels instead of folders (2004, memory); category tabs (2013); Inbox by Gmail's bundles ended with it (2019) | [Inbox shutdown](https://workspaceupdates.googleblog.com/2018/09/inbox-by-gmail-shutdown.html) (from search) |
| Devin | session | automation, skill, playbook, knowledge, wiki | Sessions with filters, tags and folders; Automations; Ask and Wiki; Customize | Knowledge and playbooks are moving into skills; scheduled sessions became automations (2026) | [release notes](https://docs.devin.ai/release-notes/2026) (from search) |
| Paseo | workspace | project, agent session, schedule, heartbeat | Search and New on top; Pinned; Workspaces by project or status; Schedules in the footer | The list of agents became a list of workspaces (March 2026); History and the home screen went (December 2026) | [workspaces](https://paseo.sh/docs/workspaces.md) |
| Codex | thread (cloud: task) | project, automation, Triage, environment | Projects with threads under them; Automations; Triage | Task and thread name one thing in two places. Quiet automation runs archive themselves | [automations, a third party's copy](https://doc.jarvisuni.com/openai/codex/app/automations) (from search) |
| Cursor (Grok Build since November 2026) | agent | automation, project, worker, rule | One list of local and cloud agents | Background agents became cloud agents (2025); Bugbot's page moved into Automations (2026) | [cloud agents](https://cursor.com/docs/release-notes/cloud-agents) (from search) |
| Jules (closing December 2026) | task (API: session) | plan, scheduled task, suggested task, repo | Tasks; a repository's name opens its view | "Scheduled" and "suggested" are kinds of task, not nouns with pages (December 2025) | [scheduled tasks](https://jules.google/docs/scheduled-tasks/) (from search) |
| Claude Code | session | scheduled task (was routine), environment | Sessions; Scheduled, in the desktop app | Each run of a scheduled task is a session. Routines became scheduled tasks | [in the cloud](https://code.claude.com/docs/en/claude-code-on-the-web.md) |
| Copilot's agents page | session (earlier: task) | agent, pull request, issue | Sessions; an Agents tab per repository | One list, at least five ways in, added over about a year (2025 to 2026) | [the Agents tab](https://github.blog/changelog/2026-01-26-introducing-the-agents-tab-in-your-repository) (from search) |
| Conductor | workspace | repo, status, section, routine | Workspaces in status groups or the user's sections; ten each, then Show more | Grouping changed four times in a year; the noun did not | [changelog](https://www.conductor.build/changelog) (from search) |
| Vibe Kanban (company closed April 2026) | task, then workspace | attempt, issue, project | A board per project, later workspaces across projects | The attempt was promoted over the board, and the board came back (early 2026) | ["Bring back old UI"](https://github.com/BloopAI/vibe-kanban/issues/2687) (from search) |

## 3. Five moves

### One noun with types (model A)

- **Who.** Linear: "a story, task, or bug is an issue", with a label where a type is wanted. GitHub: an epic is an issue
  with sub-issues, and a task is an issue of type Task. Sentry: a slow query or a failed cron job is an issue, because
  the same verbs apply (resolve, assign, archive). [Linear](https://linear.app/enablement/guide/coming-from-jira.md)
  (from search), [GitHub](https://github.blog/changelog/2025-04-09-evolving-github-issues-and-projects/) (from search),
  [Sentry](https://sentry.io/changelog/rage-click-issues) (from search)
- **What it bought.** One key space, one page, one set of verbs, and a kind that is a filter rather than a place.
- **What it cost.**
  - The argument moves into the facet. Sentry's first categories named the product that found the problem; they are
    deprecated for ones that name the problem. [Docs change](https://github.com/getsentry/sentry-docs/pull/20511)
    (from search)
  - A noun stretched too far promises fields it lacks. Trello's link card is a card that is not meant to hold comments
    or due dates. [Trello](https://support.atlassian.com/trello/docs/link-cards/) (from search). The object-oriented UX
    writing calls this a masked object: two different things given one design.
    [OddBird](https://www.oddbird.net/2023/11/09/unintuitive-objects/) (from search)
  - One record may still need two lists. GitHub's pull request is an issue in the API and keeps its own tab.
    [REST docs](https://docs.github.com/en/rest/issues/issues) (from search)
- **For canopy.** Shortcut's *chore* is a type of story, which looks like a precedent and is not: it is a one-off piece
  of upkeep, so it matches canopy's task. Canopy's chore recurs, has no row and never ends. By `INVENTORY.md`, a merged
  row must still show whose words started it, whether it can push, whether strangers' text reaches it, and whether it
  comes back. [Shortcut](https://www.shortcut.com/help/stories/stories-overview) (from search)

### A sidebar by intent or time (model B)

- **Who.** Things: six lists computed from dates and state, none of them a kind of thing. GitHub's pull requests page:
  sections named for the action (needs your review, needs fixing, ready to merge). Slack: Activity and Later.
  [Things](https://culturedcode.com/things/support/articles/4001304/) (from search),
  [GitHub](https://github.blog/changelog/2026-07-09-new-pull-requests-dashboard-is-now-generally-available)
  (from search), [Slack](https://slack.design/articles/no-small-task-evolving-the-way-millions-catch-up-in-slack/)
  (from search)
- **What it bought.** The first screen answers a question. Slack calls Activity its second most used surface and plans
  to fold more into it. Notion, where everything is a page, still had to add Home and My tasks.
  [Notion](https://www.notion.com/releases/2024-02-26) (from search)
- **What it cost.**
  - Loose buckets. Things users still ask where Anytime ends and Someday starts.
    [One user's account](https://www.laroquephoto.com/blog/2024/1/28/things-anytime-vs-someday) (from search)
  - Merged piles. Basecamp put direct messages into one inbox, then split them out again.
    [Basecamp](https://signalvnoise.com/svn3/the-pings-menu-is-back/) (from search)
  - Lost landmarks. Asana's modes, which swap the sidebar, drew complaints that Home and Inbox were buried, and the
    modes' names changed three times. [Asana forum](https://forum.asana.com/t/asanas-new-navigation-experience/1104749)
    (from search)
- **For canopy.** Every bucket needs a rule the journal can compute, and an item leaves it once dealt with. GTD's
  "waiting for" is a bucket of its own, which Things lacks and users fake with a tag: it is the line between *needs me*
  and *waiting on CI or a reviewer*. [GTD](https://gettingthingsdone.com/2017/02/getting-started-with-context-lists/)
  (from search)

### One stream with saved views (model C)

- **Who.** Honeycomb: one stored noun, the event, and queries over it. Linear's Pulse: a feed of written updates, with
  custom feeds. Superhuman: one inbox, with saved searches as tabs.
  [Honeycomb](https://docs.honeycomb.io/reference/honeycomb-ui) (from search),
  [Pulse](https://linear.app/changelog/2025-04-16-pulse) (from search),
  [Superhuman](https://help.superhuman.com/hc/en-us/articles/38449611367187-Split-Inbox-Basics) (from search)
- **What it bought.** A new question gets a view, not a page. Sentry turned its fixed Insights pages into built-in
  dashboards in one list, which is close to what canopy's ten report pages could become.
  [Sentry](https://blog.sentry.io/dashboard-updates) (from search)
- **What it cost.**
  - An event stream leaves the reader to work out what is still true. GitHub's notifications draw that complaint, and
    years of requests for negative filters. [Filters](https://github.com/orgs/community/discussions/88749)
    (from search), [exclusion](https://github.com/orgs/community/discussions/5601) (from search)
  - It does not say what needs a person. Honeycomb still has entries for triggers and SLOs beside the stream.
  - A view is only as good as its filter language, and writing queries is work: Superhuman had to add a library of
    ready-made splits.
- **For canopy.** Best as the audit page (runs, ticks, decisions, notices) and as the shape of Reports. As the front
  door it is the most exposed to runs that found nothing.

### Search and pins over a long tail (model D)

- **Who.** Linear: hide an entry, or put it behind More. Datadog: recent pages and a quick search over a product list
  too long to show. Amp: pinned threads first, the full list on an Activity page whose filters live in the address.
  [Linear](https://linear.app/changelog/2024-12-18-personalized-sidebar) (from search),
  [Datadog](https://www.datadoghq.com/blog/datadog-quick-nav-menu/) (from search),
  [Amp](https://ampcode.com/docs/threads) (from search)
- **What it bought.** The cheapest change: no noun is renamed and no address moves.
- **What it cost.**
  - What lost its click was missed. After GitHub's 2023 redesign the threads were about items now "hidden behind the
    logo". [GitHub feedback](https://github.com/orgs/community/discussions/52083) (from search)
  - Hiding by the tool's choice failed. Asana ordered projects by visits and rolled it back, because people wanted to
    curate the list and scan all of it. [Asana, 2015](https://asana.com/inside-asana/rolling-back-sidebar) (from search)
  - Search needs the word. An operator unsure whether a thing is a task or a ticket is the one it fails.
    [NN/g](https://www.nngroup.com/articles/search-not-enough/) (from search)
  - A removed page can be the only answer to a question. Sentry's Projects page was still being asked for about eighteen
    months later. [Sentry](https://github.com/getsentry/sentry/issues/132494) (from search)
- **For canopy.** Good for diagnosis pages and reports. Four work nouns hidden are still four nouns.

### An outline by subject (model E)

- **Who.** Things: areas and projects, under the fixed lists. Basecamp: every kind of work lives inside a project, as
  the same set of tools. ClickUp: the tree of spaces, folders and lists is the sidebar.
  [Things](https://culturedcode.com/things/guide/) (from search), [Basecamp](https://basecamp.com/features)
  (from search), [ClickUp](https://help.clickup.com/hc/en-us/articles/13856392825367-Intro-to-the-Hierarchy)
  (from search)
- **What it bought.** Many nouns pass without a merge, because each sits inside its subject. It is also the axis people
  miss first: Vibe Kanban's users objected that the new view "mixes tasks across projects".
  [Vibe Kanban](https://github.com/BloopAI/vibe-kanban/issues/2687) (from search)
- **What it cost.**
  - The view across subjects has no natural place. Basecamp's "what is mine" moved several times, and is now a bar at
    the foot of the screen. [Basecamp 5](https://basecamp.com/5) (from search)
  - Some work has no subject. Paseo added a "No project" group in 0.22.0. [Changelog](https://paseo.sh/changelog)
  - Containers must earn their upkeep. The Browser Company says 5.52% of Arc's daily users regularly used more than one
    space. [Its letter](https://browsercompany.substack.com/p/letter-to-arc-members-2025) (from search)
- **For canopy.** Strongest as the second block under B's fixed lists, or as a grouping of one list. No tool here
  supports it as the whole sidebar for one person.

## 4. Renames that kept old links and habits working

- **The old name stays valid for good.**
  - *Claude Code, routines to scheduled tasks.* The web address is still `claude.ai/code/routines`, `/routines` is an
    alias of `/schedule`, and the API keeps its paths and response type. The docs list these under "Where the name
    routines still appears". [Docs](https://code.claude.com/docs/en/routines.md)
  - *Jira, issue to work item.* Existing APIs keep "issue", saved filters and the query language go on accepting it, and
    the new word is added as an alias. Even the help pages' addresses still say `issue-type`.
    [Atlassian](https://community.atlassian.com/forums/Jira-articles/It-s-here-Work-is-the-new-collective-term-for-all-items-you/ba-p/2954892)
    (from search)
  - *Shortcut, Teams to Story Workflows.* The label changed and the API endpoint did not.
    [Shortcut](https://www.shortcut.com/blog/teams-are-now-story-workflows) (from search)
  - *Sentry, ignored to archived.* Webhooks still send `ignored`.
    [Webhooks](https://docs.sentry.io/integrations/integration-platform/webhooks/issues/) (from search)
- **The old address redirects.**
  - *GitHub, a renamed repository.* Web and git traffic follow to the new name until somebody reuses the old one.
    [GitHub](https://docs.github.com/en/repositories/creating-and-managing-repositories/renaming-a-repository)
    (from search)
  - *Paseo.* When the History page went, old `/sessions` links went to the host or workspace view, and the archive got
    its own button and shortcut. [Changelog, 0.21.0 to 0.21.3](https://paseo.sh/changelog)
- **The old command points on.**
  - *Paseo.* `paseo archive` is an alias of `paseo agent archive`; `--background` is deprecated in favor of `--no-wait`;
    removed daemon flags "fail with migration instructions". `paseo chat` and `paseo loop` were removed in 0.4.0 with no
    replacement named in the entry, and a release around December still offered to clear away leftover `paseo-loop`
    skill copies. [Changelog](https://paseo.sh/changelog), [CLI reference](https://paseo.sh/docs/reference/cli.md)
  - *Devin, playbooks to skills.* `!playbook` macros and the Playbooks API keep working on the new skill underneath, and
    the old Knowledge page stays, read-only, pointing to the new place.
    [Playbooks](https://docs.devin.ai/product-guides/using-playbooks) (from search),
    [Knowledge](https://docs.devin.ai/onboard-devin/knowledge-onboarding) (from search)
- **Both names run side by side to a stated date.**
  - *GitHub, Copilot coding agent to cloud agent.* A new metrics field carried the same value as the old one, which was
    kept until 1 August 2026.
    [Changelog](https://github.blog/changelog/2026-04-23-copilot-cloud-agent-fields-added-to-usage-metrics/)
    (from search)
  - *GitHub, the old Projects.* The old thing was relabelled "Projects (classic)" during the overlap; the sunset was
    announced three months ahead. [Notice](https://github.blog/changelog/2024-05-23-sunset-notice-projects-classic/)
    (from search)
- **The old layout is one switch away.**
  - *Microsoft Teams.* Old pins became Favorites, and people can keep chat and channels separate, during onboarding or
    later.
    [Microsoft](https://www.microsoft.com/en-us/microsoft-365/blog/2024/10/28/streamline-collaboration-with-the-new-chat-and-channels-experience-in-microsoft-teams)
  - *Paseo.* A plugin may offer another sidebar view, chosen in settings; installing one leaves the current view
    selected. [Sidebar views](https://paseo.sh/docs/plugins/sidebar-views.md)
  - *Slack* offered no old layout, got a petition, and brought back the workspace switcher as an option.
    [TidBITS](https://tidbits.com/2023/09/21/how-to-restore-the-slack-workspace-sidebar/) (from search)
- **What failed.**
  - *Half a rename.* After project became space, Jira users found both words on screen.
    [Community thread](https://community.atlassian.com/forums/Jira-articles/Jira-Spaces-have-landed/ba-p/3117620)
    (from search)
  - *A redirect with no signpost.* Old Bugbot links opened the right page in Cursor, and people who navigated by habit
    still asked where the settings had gone.
    [Forum](https://forum.cursor.com/t/where-are-the-settings-for-bugbot/171414) (from search)
  - *A conversion that changes the number.* Turning a GitHub issue into a discussion closes the issue and makes a new
    record. [Thread](https://github.com/orgs/community/discussions/2861) (from search)
  - *Old links "for now".* Todoist's old task links are due to stop working, and users must remake their shortcuts.
    [Todoist](https://www.todoist.com/help/articles/update-outdated-task-links-in-todoist-S3mZ9RGxo) (from search)

**For canopy.** The web half exists: twelve old addresses redirect, and notifications still use some of them, so they
must stay. The other half does not: no command has an alias, and a removed config key is an error that says what to
write. The order the evidence suggests: add the new entry beside the old; make search and the palette answer to both
names; add command aliases that print the new name; rename the label in the UI, guide, CLI help and prompts in one pass;
keep journal tables and `task:N`-style references as they are; write one page listing where the old word survives.

## 5. What agent tools do

**Which noun leads.** In most of them it is the attempt, not the intent: session (Claude Code, Devin, Copilot), thread
(Codex, Amp, Zed), workspace (Paseo, Conductor), agent (Cursor), task (Jules). They can do that because the intent lives
elsewhere, in a chat message or an issue tracker. Vibe Kanban, which owned the intent too, is the one that promoted the
attempt over it and was asked to go back. Linear, which owns the intent, hangs the agent's session on the issue and
keeps a person as assignee with the agent as delegate. [Linear](https://linear.app/docs/agents-in-linear) (from search).
Canopy owns intent and attempt both, so its ticket should lead and its run should be found inside it.

**Scheduled work.** Definitions are kept apart, runs are joined to everything else, and then hidden again:

- Paseo: Schedules in the footer; each run is a workspace; archive on finish is on by default, whatever the run found.
  [Schedules](https://paseo.sh/docs/schedules.md)
- Claude Code: a run is a session. Three features share the name scheduled task, and the docs need a nine-row table to
  tell them apart. Archiving a succeeded run's session turns the run "Cancelled", one noun's state leaking into another.
  [Comparison](https://code.claude.com/docs/en/scheduled-tasks.md), [runs](https://code.claude.com/docs/en/routines.md)
- Codex: a run adds its findings to an inbox, or archives itself when it has none. This is the closest to a chore.
  [A third party's copy](https://doc.jarvisuni.com/openai/codex/app/automations) (from search)
- Factory and Devin hide scheduled sessions with a filter; OpenHands offers All, Hide or Only.
  [Factory](https://docs.factory.ai/changelog/release-notes) (from search),
  [Devin](https://docs.devin.ai/release-notes/2026) (from search),
  [OpenHands](https://docs.openhands.dev/openhands/usage/agent-canvas/conversations) (from search)

**Reviews.** Two shapes. Work ready for a person's review is a *status* of the one list in Paseo and in Claude Code's
agent view, and a separate entry in Linear. Review done by an agent is attached to the pull request (Codex) or is a
built-in automation (Cursor's Bugbot). No tool was found that lists an agent's reviews beside its other runs, as
canopy's Reviews page does; Devin has a review product whose place in its sidebar was not established.
[Agent view](https://code.claude.com/docs/en/agent-view.md), [Linear reviews](https://linear.app/docs/reviews)
(from search), [Bugbot](https://cursor.com/docs/release-notes/web) (from search)

**One-off work.** It is the default: a prompt becomes a session. Devin makes the origin (Slack, web, Jira, Linear) a
filter on one list, which supports folding tasks in with tickets. Two tools point the other way: Linear added an Agents
entry for work that has no issue yet, and Vibe Kanban kept "task" for local work and "issue" for cloud work.
[Devin](https://docs.devin.ai/release-notes/2026) (from search),
[Linear](https://linear.app/changelog/2026-06-11-coding-sessions) (from search),
[Vibe Kanban](https://www.vibekanban.com/docs/cloud/issues) (from search)

**When nothing ran.** Paseo Hub lists the runs events started on one page, and events that started none on another, each
with a reason code. Canopy's Ticks page answers the same question. [Activity](https://paseo.sh/docs/hub/activity.md)

**Where a long-term exploration would sit.** None of these tools has it as a noun. Three have a part of it:

- Paseo separates a *schedule*, which starts a new session each time, from a *heartbeat*, which sends a prompt back into
  one existing session; Codex splits its automations the same way
  ([a third party's copy](https://doc.jarvisuni.com/openai/codex/app/automations), from search). An exploration is of
  the second kind: one thing, returned to. [Schedules](https://paseo.sh/docs/schedules.md)
- Cursor's cloud *project* has a coordinator with workers under it: a parent that holds rounds of work.
  [Cloud agents](https://cursor.com/docs/release-notes/cloud-agents) (from search)
- Linear's Pulse shows how it should speak: a written update now and then, not every event.
  [Pulse](https://linear.app/changelog/2025-04-16-pulse) (from search)

So its rounds should not show as runs, its brief is the page, and it reaches the operator through the "needs me" entry.
GitHub's lesson on a new noun applies: agent sessions gained about five ways in, and their home section had to be hidden
for people who had none. Give an exploration one home, shown only when there is one.
[GitHub home](https://github.blog/changelog/2026-11-10-a-more-informative-github-dashboard/) (from search)

## 6. What the evidence does not show

- **Most of it was not read at the source.** Everything marked (from search) rests on a search engine's summary. That
  includes every claim about Linear, GitHub, Jira, Sentry, Slack, Things, Devin, Codex and Cursor.
- **Vendors describe their own work.** Slack's figures for Activity, Atlassian's reasons for "work item" (its navigation
  study was 16 interviews) and Linear's "less cluttered" are the maker's word. No independent before-and-after
  measurement of any of these redesigns was found.
- **Complaints are self-selected.** The ClickUp, Asana, Jira, Cursor and Vibe Kanban criticism is forum posts and
  issues. It shows that a complaint exists, not how many share it. Vibe Kanban's reversal rests on a few threads, and
  the Things bucket confusion here on one blog post.
- **Few failures found is not few failures.** The search found little criticism of Things, Superhuman, Conductor and
  Linear's sidebar. The triage of OpenHands' plan for a "Needs you" grouping notes that no user report stood behind it.
  [Issue](https://github.com/OpenHands/OpenHands/issues/20634) (from search)
- **Closures prove nothing about nouns.** Height gave no reason for closing; Jules, Vibe Kanban's company and Terragon
  also closed or are closing, and no source ties that to their models.
- **The NN/g figures** (27% and 48%) come from secondary accounts of a 2016 study of websites. A daily tool for one
  expert is a different case, and one where a palette may do better.
- **From memory, not confirmed:** the exact order of Linear's default sidebar, the year Gmail's labels arrived, the
  Things 3 date, the early dates for Codex and Cursor, and that old Jira addresses and moved keys still resolve. No
  source says whether Linear's `/roadmap` or Sentry's `/insights` links redirect, so neither is cited as doing it.
- **None is quite canopy's case:** one operator, a loop that picks its own work, an outside tracker, and strangers' text
  in some of it. No tool was found to show on a row whose words started the work or whether it can push, so
  nothing here says how that should look.
