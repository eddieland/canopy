import { expect, test } from '@playwright/test'
import type { Locator } from '@playwright/test'

import { expectWhole, NOW, padDecisions, settled, signIn, windowWidth } from './helpers.ts'

test.beforeEach(async ({ page }) => {
    await signIn(page)
})

test('the root redirects to the attention list', async ({ page }) => {
    await page.goto('')
    await expect(page).toHaveURL(/\/attention$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Attention')
})

test('the tab names the page, after what blocks on the operator', async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    // The mock's thirteen items less the PR that waits on a reviewer and the chore's finding, which block nothing.
    await expect(page.getByTestId(/^attention-item-/u)).toHaveCount(13)
    const count = 11
    await expect(page).toHaveTitle(`(${count}) Attention · canopy`)

    const nav = page.getByRole('navigation', { name: 'Main' })
    await nav.getByRole('link', { name: /^Work(?!space|trees)/u }).click()
    await nav.getByRole('link', { name: 'Tickets' }).click()
    await page.getByTestId('tickets').getByRole('link', { name: 'ABC-102', exact: true }).click()
    await expect(page).toHaveTitle(`(${count}) ABC-102 Export reports as CSV · canopy`)
})

test('the nav moves between pages without reloading the shell', async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    await page.evaluate(() => {
        const header = document.querySelector<HTMLElement>('[data-testid=app-header]')
        if (header) {
            header.dataset.marker = 'kept'
        }
    })
    const nav = page.getByRole('navigation', { name: 'Main' })

    await nav.getByRole('link', { name: 'Workspace' }).click()
    await expect(page).toHaveURL(/\/workspace$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Workspace')
    await expect(nav.getByRole('link', { name: 'Workspace' })).toHaveAttribute('data-status', 'active')

    // The runs, the worktrees, and the ticks are under Workspace: the nav opens them under it while Workspace is shown,
    // marking the one shown rather than Workspace, and the runs page links the other two.
    await nav.getByRole('link', { name: 'Runs' }).click()
    await expect(page).toHaveURL(/\/workspace\/runs$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Runs')
    await expect(nav.getByRole('link', { name: 'Runs' })).toHaveAttribute('data-status', 'active')
    await expect(nav.getByRole('link', { name: 'Workspace' })).not.toHaveAttribute('data-status', 'active')
    await page.getByTestId('runs-worktrees-link').click()
    await expect(page).toHaveURL(/\/workspace\/worktrees$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Worktrees')
    await expect(nav.getByRole('link', { name: 'Worktrees' })).toHaveAttribute('data-status', 'active')
    await expect(nav.getByRole('link', { name: 'Runs' })).not.toHaveAttribute('data-status', 'active')
    await nav.getByRole('link', { name: 'Ticks' }).click()
    await expect(page).toHaveURL(/\/workspace\/ticks$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Ticks')
    await expect(nav.getByRole('link', { name: 'Ticks' })).toHaveAttribute('data-status', 'active')

    await nav.getByRole('link', { name: /^Work(?!space|trees)/u }).click()
    await nav.getByRole('link', { name: 'Tickets' }).click()
    // Out of Workspace, its pages fold away again.
    await expect(nav.getByRole('link', { name: 'Ticks' })).toHaveCount(0)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Tickets')
    // A ticket the overseer named shows its title beside its key (DESIGN §7).
    await expect(page.getByTestId('ticket-ABC-102')).toContainText('Export reports as CSV')
    await page.getByTestId('tickets').getByRole('link', { name: 'ABC-102', exact: true }).click()
    await expect(page).toHaveURL(/\/tickets\/ABC-102$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('ABC-102 Export reports as CSV')
    await expect(nav.getByRole('link', { name: 'Tickets' })).toHaveAttribute('data-status', 'active')

    await nav.getByRole('link', { name: 'Chores' }).click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Chores')
    await page.getByTestId('chores').getByRole('link', { name: 'chore:deps' }).click()
    await expect(page).toHaveURL(/\/chores\/deps$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('chore:deps')
    await expect(nav.getByRole('link', { name: 'Chores' })).toHaveAttribute('data-status', 'active')

    await nav.getByRole('link', { name: 'Memory' }).click()
    await expect(page).toHaveURL(/\/memory$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Memory')
    await expect(nav.getByRole('link', { name: 'Memory' })).toHaveAttribute('data-status', 'active')

    await page.getByTestId('rail-settings').click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Settings')
    await expect(page.getByTestId('app-header')).toHaveAttribute('data-marker', 'kept')
})

test('the workspace page sums up its pages: the pools, the runs working now, and the latest ticks', async ({
    page,
}) => {
    await page.goto('workspace')
    await settled(page)
    await expect(page.getByTestId('pool-counters')).toBeVisible()
    await expect(page.getByTestId('counter-free')).not.toHaveText('Free')
    // Every subject whose latest run works now, as the runs page lists them under its running filter.
    const running = page.getByTestId('runs').locator(':scope > li')
    await expect(page.getByTestId('workspace-running-count')).toHaveText(String(await running.count()))
    await expect(page.getByTestId('workspace-ticks').locator(':scope > li')).toHaveCount(2)

    await page.getByRole('link', { name: 'All ticks' }).click()
    await expect(page).toHaveURL(/\/workspace\/ticks$/u)
    await page.goBack()
    await page.getByRole('link', { name: 'All runs' }).click()
    await expect(page).toHaveURL(/\/workspace\/runs$/u)
})

test('every page header opens with a trail back up to its section', async ({ page }) => {
    const trail = page.getByRole('navigation', { name: 'Breadcrumb' })

    // On a section's own page the trail names the section and links nowhere.
    await page.goto('workspace')
    await expect(trail).toHaveText('Workspace')
    await expect(trail.getByRole('link')).toHaveCount(0)

    // On a run, the trail goes back through the runs to the section; the title is not repeated in it.
    await page.goto('workspace/runs/39')
    await expect(trail.getByRole('link')).toHaveText(['Workspace', 'Runs'])
    await trail.getByRole('link', { name: 'Runs' }).click()
    await expect(page).toHaveURL(/\/workspace\/runs$/u)
    await trail.getByRole('link', { name: 'Workspace' }).click()
    await expect(page).toHaveURL(/\/workspace$/u)

    // A chore run's trail passes through its chore, by its name as written.
    await page.goto('chores/deps/runs/2')
    await expect(trail.getByRole('link')).toHaveText(['Chores', 'chore:deps'])
    await trail.getByRole('link', { name: 'chore:deps' }).click()
    await expect(page).toHaveURL(/\/chores\/deps$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('chore:deps')
    await trail.getByRole('link', { name: 'Chores' }).click()
    await expect(page).toHaveURL(/\/chores$/u)

    // A page in no section names itself.
    await page.goto('search?q=csv')
    await expect(trail).toHaveText('Search')
})

test('each nav item says on hover what its page holds', async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const nav = page.getByRole('navigation', { name: 'Main' })
    await expect(nav.getByRole('link', { name: 'Workspace' })).toHaveAttribute('title', /pool of worktrees/u)
    for (const link of await nav.getByRole('link').all()) {
        await expect(link).toHaveAttribute('title', /\w/u)
    }
})

test('the side rail runs the full height of the page and its nav stays in view when scrolled', async ({ page }) => {
    await page.goto('tickets/ABC-102')
    await settled(page)
    const rail = page.locator('aside')
    const scroller = page.locator('[data-scroll-restoration-id=page]')
    const height = await scroller.evaluate((el) => el.scrollHeight)
    expect(height).toBeGreaterThan(await scroller.evaluate((el) => el.clientHeight))
    // From under the header to the page's foot, not just one window.
    expect(await rail.evaluate((el) => el.getBoundingClientRect().height)).toBe(height)

    await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight))
    await expect(
        page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Attention' }),
    ).toBeInViewport()
})

test('the header spans the window and only what is under it scrolls', async ({ page }) => {
    await page.goto('tickets/ABC-102')
    await settled(page)
    const header = page.getByTestId('app-header')
    const scroller = page.locator('[data-scroll-restoration-id=page]')
    // The window never scrolls, so no gutter of its own cuts the header short.
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBe(page.viewportSize()?.height)
    expect(await header.evaluate((el) => el.getBoundingClientRect().right)).toBe(page.viewportSize()?.width)

    await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight))
    await expectWhole(header)
    // A new page starts at its top, and going back returns to where the last one was.
    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Workspace' }).click()
    await expect(page).toHaveURL(/\/workspace$/u)
    await expect.poll(() => scroller.evaluate((el) => el.scrollTop)).toBe(0)
    await page.goBack()
    await expect(page).toHaveURL(/\/tickets\/ABC-102$/u)
    await expect.poll(() => scroller.evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
})

test('the keys scroll the page from a fresh load', async ({ page }) => {
    await page.goto('tickets/ABC-102')
    await settled(page)
    await page.keyboard.press('PageDown')
    await expect
        .poll(() => page.locator('[data-scroll-restoration-id=page]').evaluate((el) => el.scrollTop))
        .toBeGreaterThan(0)
})

test('search params are typed: a known state filters, an unknown one is dropped', async ({ page }) => {
    await page.goto('runs?state=blocked')
    const filters = page.getByRole('navigation', { name: 'Filter by state' })
    await expect(filters.getByRole('link', { name: 'waiting on you' })).toHaveAttribute('data-selected', 'true')
    await expect(filters.getByRole('link', { name: 'all' })).toHaveAttribute('data-selected', 'false')
    // A ticket's worker and task 4's run each asked a question, and run 41 asks one as it runs.
    await expect(page.getByTestId('runs').locator(':scope > li')).toHaveCount(3)
    // The panel is named for its noun and counts what it lists, as every Runs panel does.
    await expect(page.getByTestId('runs-count')).toHaveText('3')

    // The router leaves the URL as typed; what matters is the page never sees the value.
    await page.goto('runs?state=bogus')
    await expect(filters.getByRole('link', { name: 'all' })).toHaveAttribute('data-selected', 'true')
    await expect(page.getByTestId('runs').locator(':scope > li')).not.toHaveCount(3)
})

test('the runs page lists a ticket once, by its latest run, and opens its earlier runs under it', async ({ page }) => {
    await page.goto('workspace/runs')
    await settled(page)
    const rows = page.getByTestId('runs').locator(':scope > li')
    await expect(rows.filter({ has: page.getByRole('link', { name: 'ABC-100', exact: true }) })).toHaveCount(1)
    const ticket = page.getByTestId('run-40')
    await expect(page.getByTestId('run-37')).toHaveCount(0)
    await ticket.getByRole('button', { name: 'Show 1 earlier run' }).click()
    const earlier = ticket.getByTestId('earlier-runs-ABC-100')
    await expect(earlier.getByTestId('run-37')).toContainText('done')
    // Radix's Collapsible ties the toggle to what it opened, for assistive technology.
    const hide = ticket.getByRole('button', { name: 'Hide 1 earlier run' })
    await expect(hide).toHaveAttribute('aria-expanded', 'true')
    await expect(hide).toHaveAttribute('aria-controls', (await earlier.getAttribute('id')) ?? 'no id')
    await hide.click()
    await expect(page.getByTestId('run-37')).toHaveCount(0)

    // The filter goes by where each ticket stands: its latest run failed, so the run that finished before it is no
    // reason to list it as done.
    await page.goto('runs?state=done')
    await expect(page.getByTestId('run-40')).toHaveCount(0)
    await page.goto('runs?state=failed')
    await expect(page.getByTestId('run-40')).toBeVisible()
})

test('the runs page lists the reviews and chore runs beside the workers, and what runs against capacity', async ({
    page,
}) => {
    await page.goto('workspace/runs')
    await settled(page)
    // Two workers run, a task's run, and a chore: both limits are full, so the next dispatch of either waits for one to
    // end.
    await expect(page.getByTestId('capacity-workers')).toHaveText('workers 3 of 3 · full')
    await expect(page.getByTestId('capacity-reviews')).toHaveText('reviews 0 of 1')
    await expect(page.getByTestId('capacity-chores')).toHaveText('chores 1 of 1 · full')
    // The running chore is among the running workers; a PR reviewed twice is one row, by its latest review.
    await expect(page.getByTestId('chore-run-build-health-4')).toContainText('running')
    const pr = page.getByTestId('review-4')
    await expect(pr.getByRole('link', { name: 'acme/web#88', exact: true })).toBeVisible()
    await pr.getByRole('button', { name: 'Show 1 earlier run' }).click()
    await expect(pr.getByTestId('earlier-reviews-4').getByRole('link', { name: 'review:1' })).toBeVisible()

    await page.goto('runs?kind=review')
    const filters = page.getByRole('navigation', { name: 'Filter by kind' })
    await expect(filters.getByRole('link', { name: 'reviews' })).toHaveAttribute('data-selected', 'true')
    await expect(page.getByTestId('runs').locator(':scope > li')).toHaveCount(4)
    await expect(page.getByTestId('runs-count')).toHaveText('6')

    // The two filters keep each other: a state chosen under a kind keeps the kind.
    await page.getByRole('navigation', { name: 'Filter by state' }).getByRole('link', { name: 'running' }).click()
    await expect(page).toHaveURL(/kind=review/u)
    await expect(page.getByText('no reviews running now')).toBeVisible()
    await filters.getByRole('link', { name: 'chores' }).click()
    await expect(page.getByTestId('runs').locator(':scope > li')).toHaveCount(1)
    await expect(page.getByTestId('chore-run-build-health-4')).toBeVisible()
})

test('the runs page lists a task by its newest run, counted in the workers it fills, and opens its run', async ({
    page,
}) => {
    await page.goto('workspace/runs')
    await settled(page)
    // Workers 3 of 3 is runs 41 and 43 and task 6's run: each is listed running, beside the chore that runs apart.
    await expect(page.getByTestId('capacity-workers')).toHaveText('workers 3 of 3 · full')
    await page.getByTestId('capacity-workers').hover()
    await expect(page.getByRole('tooltip')).toHaveText(
        'capacity.max_workers: worker runs, reviews, and task runs at once (0 running a review, 1 a task)',
    )
    await page.goto('runs?state=running')
    await expect(page.getByTestId('runs').locator(':scope > li')).toHaveCount(4)
    for (const id of ['run-41', 'run-43', 'task-run-6-6', 'chore-run-build-health-4']) {
        await expect(page.getByTestId(id)).toBeVisible()
    }

    await page.goto('runs?kind=task')
    const filters = page.getByRole('navigation', { name: 'Filter by kind' })
    await expect(filters.getByRole('link', { name: 'tasks' })).toHaveAttribute('data-selected', 'true')
    // Every task that has run, by its newest run; task 7 is queued and has none.
    await expect(page.getByTestId('runs').locator(':scope > li')).toHaveCount(6)
    const task = page.getByTestId('task-run-6-6')
    await expect(task).toContainText("Add a dark launch screen to match the app's theme.")
    await task.getByRole('link', { name: 'task:6#6' }).click()
    await expect(page).toHaveURL(/\/tasks\/6\/runs\/6$/u)
    await expect(page.getByRole('heading', { level: 1 })).toContainText('task:6#6')
})

test('an unknown route renders the not-found page inside the shell', async ({ page }) => {
    await page.goto('nowhere')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Nothing here')
    await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible()
    // One sentence on one line, its link beside its words rather than a row of its own.
    const sentence = await page.getByText('no page at this address:').boundingBox()
    const link = await page.getByRole('link', { name: 'go to the attention list' }).boundingBox()
    expect(sentence?.height).toBeLessThan(2 * (link?.height ?? 0))
})

test('a ticket the journal does not know offers to start it', async ({ page }) => {
    await page.goto('tickets/ZZZ-9')
    await expect(page.getByText('canopy has no record of it')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Start privately' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'jira.example/browse/ZZZ-9' })).toHaveAttribute(
        'href',
        'https://jira.example/browse/ZZZ-9',
    )
})

test("a split ticket's page lists its pieces in the order filed, each opening its own page", async ({ page }) => {
    await page.goto('tickets/ABC-150')
    await settled(page)
    const pieces = page.getByRole('region', { name: 'Pieces' })
    await expect(pieces.getByTestId('ticket-pieces-left')).toHaveText('2 of 3 not started')
    // ABC-154, the work its worker found outside it, is no piece.
    await expect(pieces.getByRole('listitem')).toHaveText([
        'ABC-151apistarted',
        'ABC-152apinot started',
        'ABC-153apinot started',
    ])
    await pieces.getByRole('link', { name: 'ABC-152', exact: true }).click()
    await expect(page).toHaveURL(/\/tickets\/ABC-152$/u)
})

test("a ticket's page links to it in the tracker, from tracker.ticket_url, under its title", async ({ page }) => {
    await page.goto('tickets/ABC-102')
    // In the page's header, by its title, not down in a panel.
    const links = page.locator('main header').getByRole('navigation', { name: 'Links out' })
    const link = links.getByRole('link', { name: 'jira.example/browse/ABC-102' })
    await expect(link).toHaveAttribute('href', 'https://jira.example/browse/ABC-102')
    await expect(link).toHaveAttribute('target', '_blank')
    await expect(link).toHaveAttribute('rel', 'noreferrer noopener')
})

test("a public ticket's actions say how to stop its worker where Stop would be", async ({ page }) => {
    await page.goto('tickets/ABC-101')
    await settled(page)
    const actions = page.getByTestId('ticket-actions')
    await expect(actions.getByRole('button', { name: 'Start privately' })).toBeVisible()
    await expect(actions.getByRole('button', { name: 'Stop', exact: true })).toHaveCount(0)
    await expect(actions.getByTestId('public-stop')).toHaveText(
        'Public: remove its queue label to stop it, or start it privately.',
    )
    // Whether it is public is its title's chip, and said nowhere else on the page.
    await expect(page.getByText('public', { exact: true })).toHaveCount(1)
    // Every button in the foot is one size.
    const buttons = actions.getByRole('button')
    const heights = await buttons.evaluateAll((all) => all.map((b) => b.getBoundingClientRect().height))
    expect(new Set(heights).size).toBe(1)
})

test("a ticket's page links to its PR and its branch under its title, beside the tracker", async ({ page }) => {
    await page.goto('tickets/ABC-103')
    const links = page.locator('main header').getByRole('navigation', { name: 'Links out' })
    const branch = 'github.com/acme/web/tree/agent/ABC-103-billing-v2'
    await expect(links.getByRole('link')).toHaveText(['jira.example/browse/ABC-103', 'acme/web#91', branch])
    await expect(links.getByRole('link', { name: 'acme/web#91' })).toHaveAttribute(
        'href',
        'https://github.com/acme/web/pull/91',
    )
    // From the web repository's branch_url in the map.
    await expect(links.getByRole('link', { name: branch })).toHaveAttribute('href', `https://${branch}`)
})

test("a ticket's page puts its reply before its runs and decisions in a narrow window", async ({ page }) => {
    await page.setViewportSize({ width: 820, height: 900 })
    await page.goto('tickets/ABC-102')
    await settled(page)
    const box = async (testId: string) => {
        const found = await page.getByTestId(testId).boundingBox()
        if (found === null) {
            throw new Error(`${testId} is not on the page`)
        }
        return found
    }
    const actions = await box('ticket-actions')
    const conversation = await box('ticket-conversation')
    const reply = await page
        .getByTestId('ticket-conversation')
        .getByRole('textbox', { name: /^Reply/u })
        .boundingBox()
    const left = await box('ticket-left-feedback')
    const runs = await box('ticket-runs')
    const decisions = await box('ticket-decisions')
    const memory = await box('ticket-memory')
    // What it is, then the conversation, the reply, and its actions, then the lists that support them, memory last.
    expect(reply).not.toBeNull()
    expect(conversation.y).toBeLessThan(reply?.y ?? 0)
    expect((reply?.y ?? Infinity) + (reply?.height ?? 0)).toBeLessThan(actions.y)
    expect(actions.y).toBeLessThan(left.y)
    expect(left.y).toBeLessThan(runs.y)
    expect(runs.y).toBeLessThan(decisions.y)
    expect(decisions.y).toBeLessThan(memory.y)

    // Wide, the conversation sits beside the rest, its top level with the Work panel's, the actions in its foot, and
    // memory stays in the left column under the decisions rather than spanning the page. Measured once the rail is
    // whole, which it becomes a render after the window widens.
    await windowWidth(page, 1600)
    const wide = await box('ticket-conversation')
    const runsWide = await box('ticket-runs')
    // The left feedback heads the lists, in the column under Work, over the runs.
    const leftWide = await box('ticket-left-feedback')
    expect(Math.abs(leftWide.x - runsWide.x)).toBeLessThanOrEqual(1)
    expect(leftWide.y).toBeLessThan(runsWide.y)
    expect(wide.x).toBeGreaterThan(runsWide.x)
    expect(wide.y).toBeLessThan((await box('ticket-actions')).y)
    const memoryWide = await box('ticket-memory')
    expect(Math.abs(memoryWide.x - runsWide.x)).toBeLessThanOrEqual(1)
    expect(Math.abs(memoryWide.width - runsWide.width)).toBeLessThanOrEqual(1)
    expect(memoryWide.y).toBeGreaterThan((await box('ticket-decisions')).y)
})

test("a ticket's reply is the first stop after its conversation, and Stop and Forget come after it", async ({
    page,
}) => {
    await page.goto('tickets/ABC-102')
    await settled(page)
    const panel = page.getByTestId('ticket-conversation')
    const conversation = panel.getByRole('region', { name: 'Conversation' })
    await conversation.focus()
    // Through the conversation's own stops, at most a few dozen, until the focus leaves it.
    for (let stop = 0; stop < 50; stop += 1) {
        await page.keyboard.press('Tab')
        if (!(await conversation.evaluate((el) => el.contains(document.activeElement)))) {
            break
        }
    }
    await expect(panel.getByRole('textbox', { name: 'Reply to message 5' })).toBeFocused()
    // Its formatting is one stop under it, and the send button waits for something to send, so the next stop after
    // that is the ticket's first verb.
    await page.keyboard.press('Tab')
    await expect(panel.getByRole('toolbar', { name: 'Formatting' }).getByRole('button').first()).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(page.getByTestId('ticket-actions').getByRole('button').first()).toBeFocused()
})

test('the chores page lists each chore as canopy status does, and a chore page what canopy show prints', async ({
    page,
}) => {
    // The fixtures' clock: deps last ran at 08:00 and is due again at 14:00.
    await page.clock.setFixedTime(NOW)
    await page.goto('chores')
    await settled(page)
    await expect(page.getByTestId('chore-build-health')).toContainText('running for 40m')
    const deps = page.getByTestId('chore-deps')
    await expect(deps).toContainText('last ok 4h ago, due in 1h')
    await expect(deps.getByTestId('chore-findings')).toHaveText('1 open finding')
    await expect(deps).toContainText('mon,tue,wed,thu,fri 08:00-18:00 UTC')
    await expect(deps.getByTestId('chore-spend')).toHaveText('$0.47 24h · $0.47 30d')
    await expect(page.getByTestId('chore-build-health').getByTestId('chore-spend')).toHaveText('$0.38 24h · $0.38 30d')

    await page.goto('chores/deps')
    await settled(page)
    // Whether it is healthy is its description: where it stands, as its line in the list says it, then its findings.
    await expect(page.locator('main header p')).toHaveText('last ok 4h ago, due in 1h · 1 open finding')
    // Its schedule names what its config sets, and leaves out a default.
    await expect(page.getByTestId('chore-schedule').getByRole('definition')).toHaveText([
        'every 360 minutes',
        'mon,tue,wed,thu,fri 08:00-18:00 UTC',
        'Skip it when nothing has merged to main since the last run.',
    ])
    await expect(page.getByTestId('chore-spend-24h').getByRole('cell')).toHaveText([
        '2',
        '$0.47',
        '$0.23',
        '$0.26',
        '$0.26',
    ])
    const finding = page.getByTestId('finding-lodash-advisory')
    await expect(finding).toContainText('lodash 4.17.20 has a prototype pollution advisory')
    await expect(finding.getByRole('link')).toHaveAttribute('href', 'https://github.com/advisories/GHSA-35jh-r3h4-6jhm')
    await expect(page.getByTestId('chore-run-2')).toContainText('1 finding')
    await expect(page.getByTestId('chore-run-2')).toContainText('session ses_chore2')
    await expect(page.getByTestId('chore-notes').getByTestId('message-8')).toContainText("docs site's lockfile")
    // Nothing waits on a note, but its form is open all the same, so one is never a click away.
    await expect(page.getByRole('button', { name: 'Show a note for its next runs' })).toHaveCount(0)
    await expect(page.getByRole('form', { name: 'Note' })).toBeVisible()

    // While a run works, the description still says how the last one ended; a chore with no window or condition
    // shows how often it may start alone.
    await page.goto('chores/build-health')
    await settled(page)
    await expect(page.locator('main header p')).toHaveText('running for 40m · last ok 2h ago')
    await expect(page.getByTestId('chore-schedule').getByRole('term')).toHaveText(['at most'])
    await expect(page.getByTestId('chore-notes').getByRole('textbox', { name: 'Note' })).toBeVisible()
})

test("a chore's page puts its open findings and runs first, and wide, in the wide column", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await page.goto('chores/deps')
    await settled(page)
    const box = async (testId: string) => {
        const found = await page.getByTestId(testId).boundingBox()
        if (found === null) {
            throw new Error(`${testId} is not on the page`)
        }
        return found
    }
    // What it is, then where the operator acts, its open findings, and the runs that found them, then the rest.
    const findings = await box('chore-findings')
    expect(findings.y).toBeLessThan(480)
    expect((await box('chore-schedule')).y).toBeLessThan(findings.y)
    expect(findings.y).toBeLessThan((await box('chore-runs')).y)
    expect((await box('chore-runs')).y).toBeLessThan((await box('chore-notes')).y)
    expect((await box('chore-notes')).y).toBeLessThan((await box('chore-spend')).y)

    // Wide, findings and runs fill the wide column, beside the schedule, notes, and spend.
    await page.setViewportSize({ width: 1600, height: 900 })
    const schedule = await box('chore-schedule')
    expect((await box('chore-findings')).x).toBeGreaterThan(schedule.x + schedule.width)
    expect((await box('chore-runs')).x).toBeGreaterThan(schedule.x + schedule.width)
    expect((await box('chore-notes')).x).toBe(schedule.x)
    expect((await box('chore-spend')).x).toBe(schedule.x)
})

test('a chore not defined for this workspace says so', async ({ page }) => {
    await page.goto('chores/nope')
    await expect(page.getByText("no chore 'nope' is defined for this workspace")).toBeVisible()
})

test('the worktrees page shows each pool of the workspace and what holds each slot', async ({ page }) => {
    await page.goto('workspace/worktrees')
    await settled(page)
    // Its command set as code, as an attention item's detail sets it.
    await expect(page.getByTestId('pool-api')).toContainText('no clone; run canopy workspace sync')
    await expect(page.getByTestId('pool-api').getByRole('code')).toHaveText('canopy workspace sync')

    const web = page.getByTestId('pool-web')
    await expect(web.getByTestId('worktrees').locator('li')).toHaveCount(7)
    await expect(web.getByTestId('pool-size')).toHaveText('7 of size 4')
    await expect(web.getByTestId('pool-over')).toContainText('3 slots past the declared size')
    const working = web.getByTestId('worktree-1')
    await expect(working).toHaveAttribute('data-state', 'working')
    await expect(working).toContainText('agent/ABC-101-login')
    // The web repository has a branch_url in the map, so the branch links to its page there.
    await expect(working.getByRole('link', { name: 'agent/ABC-101-login' })).toHaveAttribute(
        'href',
        'https://github.com/acme/web/tree/agent/ABC-101-login',
    )
    // The slots' shared directory is said once, in the header; each slot's path is in its number's tip.
    await expect(web.getByTestId('pool-root')).toHaveText('.treehouse/web-3f9c2a1b/')
    await working.getByText('#1').focus()
    await expect(page.getByRole('tooltip')).toHaveText('.treehouse/web-3f9c2a1b/1/web')
    await expect(working).not.toContainText('.treehouse/web-3f9c2a1b/1/web')
    await expect(working).toContainText('opencode 48211')
    await expect(web.getByTestId('worktree-3')).toHaveAttribute('data-state', 'held')
    await expect(web.getByTestId('worktree-3')).toContainText('detached')
    // An idle slot is its state and number alone.
    await expect(web.getByTestId('worktree-4')).toHaveText('idle#4')
    // A dirty slot says what it blocks and what clears it.
    const dirty = web.getByTestId('worktree-5')
    await expect(dirty).toHaveAttribute('data-state', 'dirty')
    await expect(dirty).toContainText('never reused while it has changes, and counts as busy')
    await expect(dirty).toContainText('discard them in the slot')
    // ABC-103's desk holds the next, on its branch, and says how to close it.
    const desk = web.getByTestId('worktree-6')
    await expect(desk).toHaveAttribute('data-state', 'held')
    await expect(desk).toContainText('agent/ABC-103-billing-v2')
    await expect(desk).toContainText('held by your desk for ABC-103, on its branch; `canopy desk ABC-103 --close`')
    // Epic 3's plan run holds the last.
    await expect(web.getByTestId('worktree-7')).toContainText("held by epic:3's plan run 4, still running")

    // Run 43 holds a slot in two pools; each names it.
    const mobile = page.getByTestId('pool-mobile')
    await expect(mobile.getByTestId('pool-over')).toHaveCount(0)
    await expect(mobile.getByTestId('worktree-1')).toContainText('run:43')
    await expect(web.getByTestId('worktree-2')).toContainText('run:43')

    await working.getByRole('link', { name: 'ABC-101', exact: true }).click()
    await expect(page).toHaveURL(/\/tickets\/ABC-101$/u)
    await page.goBack()

    const reads = page.waitForResponse((r) => r.url().endsWith('/api/worktrees'))
    await page.getByTestId('worktrees-refresh').click()
    expect((await reads).status()).toBe(200)
})

test("a slot a task's run holds names the task and the run, each opening its page", async ({ page }) => {
    await page.goto('workspace/worktrees')
    await settled(page)
    // Task 6's run 6 holds mobile's second slot, as run 43 holds its first.
    const slot = page.getByTestId('pool-mobile').getByTestId('worktree-2')
    await expect(slot).toHaveAttribute('data-state', 'working')
    await expect(slot).toContainText('agent/task/6')
    await expect(page.getByTestId('pool-counters')).toContainText('runs and tasks, in 2 pools')

    await slot.getByRole('link', { name: 'task:6', exact: true }).click()
    await expect(page).toHaveURL(/\/tasks\/6$/u)
    await page.goBack()
    await settled(page)
    await slot.getByRole('link', { name: 'task:6#6', exact: true }).click()
    await expect(page).toHaveURL(/\/tasks\/6\/runs\/6$/u)
})

test('a slot with long text keeps it inside its row', async ({ page }) => {
    // Treehouse can find many processes in one slot, and a branch or a note can be any length: each is cut to fit
    // or wrapped, never past the panel's edge.
    await page.route('**/api/worktrees', async (route) => {
        const response = await route.fetch()
        const pools = (await response.json()) as {
            repo: string
            worktrees: { name: string; branch: string | null; note: string | null; processes: object[] }[]
        }[]
        const slot = pools.find((p) => p.repo === 'web')?.worktrees.find((w) => w.name === '1')
        if (slot === undefined) {
            throw new Error('the mock has no slot web#1')
        }
        slot.processes = Array.from({ length: 12 }, (_, i) => ({ pid: 340928 + i, name: `great_gasdbq_${i}` }))
        slot.branch = `agent/ABC-101-${'a-very-long-branch-name-'.repeat(6)}end`
        slot.note = `left ${'/a/path/with/no/spaces'.repeat(12)}`
        await route.fulfill({ response, json: pools })
    })
    await page.goto('workspace/worktrees')
    await settled(page)
    const slot = page.getByTestId('pool-web').getByTestId('worktree-1')
    await expect(slot).toContainText('great_gasdbq_0 340928')
    const processes = slot.getByTestId('worktree-processes')
    // Every one in its tip, which the keyboard's focus opens as hovering does.
    await processes.focus()
    await expect(page.getByRole('tooltip')).toContainText('great_gasdbq_11 340939')
    const overflow = await slot.evaluate((li) => {
        const edge = li.getBoundingClientRect().right
        return [...li.querySelectorAll('*')].filter((el) => el.getBoundingClientRect().right > edge + 0.5).length
    })
    expect(overflow).toBe(0)
})

test('the worktrees page reads the pools again every 10 seconds, and only while it is open', async ({ page }) => {
    await page.clock.install()
    let reads = 0
    page.on('request', (r) => {
        if (r.url().endsWith('/api/worktrees')) {
            reads += 1
        }
    })
    await page.goto('workspace/worktrees')
    await settled(page)
    expect(reads).toBe(1)

    await page.clock.runFor(9_000)
    expect(reads).toBe(1)
    const next = page.waitForResponse((r) => r.url().endsWith('/api/worktrees'))
    await page.clock.runFor(1_000)
    expect((await next).status()).toBe(200)
    expect(reads).toBe(2)

    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Runs' }).click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Runs')
    await page.clock.runFor(90_000)
    expect(reads).toBe(2)
})

test('the header names the latest tick and how long ago it ended, and shows it at a glance on hover', async ({
    page,
}) => {
    await page.goto('workspace/runs')
    await settled(page)
    const readout = page.getByTestId('last-tick')
    await expect(readout).toHaveText(/^tick:2 · \d+[a-z]+ ago$/u)
    await readout.hover()
    const card = page.getByTestId('tick-card')
    await expect(card).toContainText('tick:2')
    await expect(card).toContainText('mock tick')
})

test("a reference shows its page at a glance on hover: a run's state, ticket, and kind", async ({ page }) => {
    await page.goto('workspace/runs')
    await settled(page)
    await page.getByRole('main').getByRole('link', { name: 'run:41', exact: true }).first().hover()
    const card = page.getByTestId('run-card')
    await expect(card).toContainText('run:41')
    await expect(card).toContainText('Sign in with SSO')
    await expect(card).toContainText('ABC-101')
    await expect(card).toContainText('implement')
})

test("a reference's card never takes a click: a link it covers still opens its page", async ({ page }) => {
    await page.goto('workspace/runs')
    await settled(page)
    await page.getByRole('main').getByRole('link', { name: 'run:41', exact: true }).first().hover()
    const card = page.getByTestId('run-card')
    await expect(card).toContainText('Sign in with SSO')
    const link = await coveredBy(card, 'main a[href^="/tickets/"]')
    // One click where the link is, not the locator's: that scrolls the page while something is in its way, which closes
    // the card, so it could pass with the card taking the click.
    await page.mouse.move(link.x, link.y)
    await expect(card).toBeVisible()
    await page.mouse.click(link.x, link.y)
    await expect(page).toHaveURL(new RegExp(`${link.href}$`, 'u'))
})

test("a link a reference's card covers opens no card of its own over it", async ({ page }) => {
    await page.goto('workspace/runs')
    await settled(page)
    await page.getByRole('main').getByRole('link', { name: 'run:41', exact: true }).first().hover()
    const card = page.getByTestId('run-card')
    await expect(card).toContainText('Sign in with SSO')
    const link = await coveredBy(card, 'main a[href^="/tickets/"]')
    await page.mouse.move(link.x, link.y, { steps: 4 })
    // Past the moment a card opens on the link the pointer rests on, the first card is alone.
    const rested = await page.evaluate(() => performance.now())
    await page.waitForFunction((since) => performance.now() - since > 800, rested)
    await expect(card).toBeVisible()
    await expect(page.getByTestId('ticket-card')).toHaveCount(0)
})

test("a reference's card stays open while the pointer is on it, and closes once it leaves", async ({ page }) => {
    await page.goto('workspace/runs')
    await settled(page)
    const link = page.getByRole('main').getByRole('link', { name: 'run:41', exact: true }).first()
    await link.hover()
    const card = page.getByTestId('run-card')
    await expect(card).toContainText('Sign in with SSO')
    const box = await card.boundingBox()
    expect(box).not.toBeNull()
    const [x, y] = box === null ? [0, 0] : [box.x + box.width / 2, box.y + box.height / 2]
    // Onto the card, in steps as a hand moves, and across it: it is still there to read.
    await page.mouse.move(x, y, { steps: 8 })
    await page.mouse.move(x + 40, y + 20, { steps: 4 })
    // Past the moment a card closes after the pointer leaves its link, it is still open.
    const left = await page.evaluate(() => performance.now())
    await page.waitForFunction((since) => performance.now() - since > 600, left)
    await expect(card).toBeVisible()
    await expect(link).toHaveAttribute('data-state', 'open')
    // Off the card and its link: it closes.
    await page.mouse.move(8, 8, { steps: 4 })
    await expect(card).toBeHidden()
})

test("the header's tick opens its decisions, each about its subject, the overseer's text shown as text", async ({
    page,
}) => {
    await page.goto('workspace/runs')
    await settled(page)
    await page.getByTestId('last-tick').click()
    await expect(page).toHaveURL(/\/workspace\/ticks\/2$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('tick:2')
    // A tick's page is under Ticks, under Workspace: the nav marks Ticks.
    await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Ticks' })).toHaveAttribute(
        'data-status',
        'active',
    )
    const decisions = page.getByTestId('decisions').locator(':scope > li')
    await expect(decisions).toHaveCount(5)
    await expect(decisions.nth(0)).toContainText('awaiting the operator')
    await expect(decisions.nth(1)).toContainText('refused: running')
    // The rationale's markup arrives as the characters, on one line, as `canopy decisions` prints it.
    await expect(decisions.nth(2)).toContainText('The ticket says <b>keep</b> the old route: left for the worker.')
    await expect(decisions.nth(2).locator('b')).toHaveCount(0)
    await expect(decisions.nth(3)).toContainText('ABC-099 (web)')
    await expect(decisions.nth(4)).toContainText('acme/api#12')

    await decisions.nth(0).getByRole('link', { name: 'ABC-102', exact: true }).click()
    await expect(page).toHaveURL(/\/tickets\/ABC-102$/u)
})

test('the ticks page lists the latest ticks, and a ticket page why the loop did or did not work it', async ({
    page,
}) => {
    await page.goto('workspace/ticks')
    await settled(page)
    await expect(page.getByTestId('ticks').locator(':scope > li')).toHaveCount(2)
    // Its six, and the `done` of each ticket the months before the mock's day landed or closed (history.py,
    // insights.py).
    await expect(page.getByTestId('tick-1').getByTestId('tick-decisions')).toHaveText('44 decisions')
    // Its overseer's tokens beside its cost, and the most one model call was sent.
    await expect(page.getByTestId('tick-1').getByTestId('tick-tokens')).toHaveText('12.9k tokens')
    await expect(page.getByTestId('tick-1').getByTestId('tick-peak')).toHaveText('16.8k peak')
    await expect(page.getByTestId('tick-1')).toContainText('dispatched 2, waiting on 1')

    await page.goto('tickets/ABC-102')
    await settled(page)
    const decisions = page.getByTestId('ticket-decisions').getByTestId('decisions').locator(':scope > li')
    await expect(decisions).toHaveCount(2)
    await expect(decisions.nth(0)).toContainText('tick:2')
    await expect(decisions.nth(1)).toContainText('dispatch: implement')
    await decisions.nth(1).getByRole('link', { name: 'tick:1' }).click()
    await expect(page).toHaveURL(/\/workspace\/ticks\/1$/u)
    await expect(page.getByTestId('decisions')).toContainText('chore:deps')
})

test('a long list scrolls inside its panel, so the panels under it stay in reach', async ({ page }) => {
    await padDecisions(page, 'ABC-102', 40)
    await page.goto('tickets/ABC-102')
    await settled(page)
    const region = page.getByRole('region', { name: 'Decisions' })
    await expect(region.locator('li')).toHaveCount(40)
    const { client, scroll } = await region.evaluate((el) => ({ client: el.clientHeight, scroll: el.scrollHeight }))
    expect(scroll).toBeGreaterThan(client)
    // The keyboard scrolls it: it takes focus, and End goes to the last row.
    await region.focus()
    await page.keyboard.press('End')
    await expect.poll(() => region.evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
    // A refetch of the ticket can still be in the padding route when the page closes (padDecisions).
    await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test("a run's summary keeps its lines and lists, its first four shown until the toggle opens the rest", async ({
    page,
}) => {
    // ABC-099's page, since the runs page shows its latest run, 45.
    await page.goto('tickets/ABC-099')
    await settled(page)
    const run = page.getByTestId('run-39')
    await expect(run.getByRole('listitem')).toHaveCount(3)
    await expect(run.locator('code').first()).toHaveText('useSearch')
    await expect(run).not.toContainText('ABC-112 owns it')
    await run.getByRole('button', { name: 'show 2 more lines' }).click()
    await expect(run.getByRole('listitem')).toHaveCount(4)
    await expect(run).toContainText('Left the result cache as it was: ABC-112 owns it.')
    await run.getByRole('button', { name: 'show less' }).click()
    await expect(run).not.toContainText('ABC-112 owns it')
})

test('the worktrees page where it was before Workspace held it leads to where it is, its filter kept', async ({
    page,
}) => {
    await page.goto('worktrees?state=dirty')
    await expect(page).toHaveURL(/\/workspace\/worktrees\?state=dirty$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Worktrees')
})

test('the ticks pages where they were before Workspace held them lead to where they are', async ({ page }) => {
    await page.goto('ticks')
    await expect(page).toHaveURL(/\/workspace\/ticks$/u)
    await page.goto('ticks/2')
    await expect(page).toHaveURL(/\/workspace\/ticks\/2$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('tick:2')
    // Under Workspace, the trail goes back through the ticks.
    const trail = page.getByRole('navigation', { name: 'Breadcrumb' })
    await expect(trail.getByRole('link', { name: 'Workspace' })).toBeVisible()
    await expect(trail.getByRole('link', { name: 'Ticks' })).toHaveAttribute('href', /\/workspace\/ticks$/u)
})

test('the pages where they were under Runs lead to where they are under Workspace, their filters kept', async ({
    page,
}) => {
    await page.goto('runs?state=running')
    await expect(page).toHaveURL(/\/workspace\/runs\?state=running$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Runs')
    await page.goto('runs/39')
    await expect(page).toHaveURL(/\/workspace\/runs\/39$/u)
    await page.goto('runs/ticks/2')
    await expect(page).toHaveURL(/\/workspace\/ticks\/2$/u)
    await page.goto('runs/ticks')
    await expect(page).toHaveURL(/\/workspace\/ticks$/u)
    await page.goto('runs/worktrees?state=dirty')
    await expect(page).toHaveURL(/\/workspace\/worktrees\?state=dirty$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Worktrees')
})

test('a tick that does not exist, or a path that names none, says so', async ({ page }) => {
    await page.goto('workspace/ticks/99')
    await expect(page.getByText('no tick 99')).toBeVisible()
    await page.goto('workspace/ticks/two')
    await expect(page.getByText("not a tick: a tick's id is a positive number")).toBeVisible()
})

test('the worktrees page counts every pool, and each pool shows its slots at a glance', async ({ page }) => {
    await page.goto('workspace/worktrees')
    await settled(page)
    // The mock: web's two runs, a shell, an idle and a dirty slot, ABC-103's desk, and epic 3's plan run; mobile's run
    // 43 slot and a task's; api has no clone.
    await expect(page.getByTestId('counter-working')).toContainText('4')
    await expect(page.getByTestId('counter-held')).toContainText('3')
    // The shell's slot has no lease: a process holds it.
    await expect(page.getByTestId('counter-held')).toContainText('1 in use')
    // The dirty slot and the unread pool both count, and the line names only what there is: its label, the value 2,
    // then the line.
    await expect(page.getByTestId('counter-needs')).toHaveText('Needs a look21 dirty · 1 pool unread')
    await expect(page.getByTestId('counter-free')).toContainText('of 9 slots')
    // The description is the pools' state: how many, and how fresh the read is.
    await expect(page.getByText(/^3 pools · 9 slots · read \d+[smhd] ago$/u)).toBeVisible()
    const strip = page.getByTestId('pool-web').getByTestId('slot-strip').locator('[data-state]')
    await expect(strip).toHaveCount(7)
    await expect(strip.nth(4)).toHaveAttribute('data-state', 'dirty')
    await expect(strip.nth(5)).toHaveAttribute('data-state', 'held')
    await expect(strip.nth(6)).toHaveAttribute('data-state', 'held')
})

/** The first element `selector` matches whose box is inside `card`'s: its middle, and where it links to, if it does. */
async function coveredBy(card: Locator, selector: string): Promise<{ x: number; y: number; href: string | null }> {
    const covered = await card.evaluate((over, matching) => {
        const box = over.getBoundingClientRect()
        for (const element of document.querySelectorAll(matching)) {
            const at = element.getBoundingClientRect()
            if (at.left >= box.left && at.right <= box.right && at.top >= box.top && at.bottom <= box.bottom) {
                return {
                    x: at.left + at.width / 2,
                    y: at.top + at.height / 2,
                    href: element.getAttribute('href'),
                }
            }
        }
        return null
    }, selector)
    if (covered === null) {
        throw new Error(`the card covers no ${selector}`)
    }
    return covered
}
