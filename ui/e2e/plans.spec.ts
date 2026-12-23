import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

import { expectWhole, plan, select, settled, signIn } from './helpers.ts'

// A ticket's plan on its own page (docs/design/PLANNING.md §25), over the mock journal's ABC-105: its newest plan
// waits on the operator, with three comments on it, one resolved, and an earlier plan it superseded. The root server's
// journal never changes, so these only read; the writes are in prefixed.spec.ts.

test.beforeEach(async ({ page }) => {
    await signIn(page)
    await page.goto('tickets/ABC-105/plan')
    await settled(page)
})

test('with comments open, the foot says they go with Ask for changes, or with Approve to the implement', async ({
    page,
}) => {
    await expect(page.getByTestId('plan-bar')).toContainText(
        '2 open comments go with Ask for changes. Approve sends them to the implement instead, and resolves them.',
    )
    await expect(page.getByTestId('plan-actions').getByRole('button', { name: 'Approve with notes' })).toBeVisible()
})

test("the plan's open decisions are answered under it, the planner's choice picked until another is", async ({
    page,
}) => {
    const decisions = page.getByRole('region', { name: 'Open decisions' })
    const group = decisions.getByRole('radiogroup', { name: 'Decision 1: Where a schedule keeps its hour' })
    await expect(group.getByRole('radio', { name: /^A: As the owner's local hour/u })).toBeChecked()
    // Under the plan, above its foot, so it is read after the plan and answered over the actions that send it.
    const doc = await plan(page).boundingBox()
    const box = await decisions.boundingBox()
    expect(box?.y ?? 0).toBeGreaterThan((doc?.y ?? 0) + (doc?.height ?? 0) - 1)
    await group.getByText('As an hour in UTC').click()
    await expect(group.getByRole('radio', { name: /^B: As an hour in UTC/u })).toBeChecked()
    await expect(decisions).toContainText('1 answer goes with Approve, to the implement, or with Ask for changes')
})

test('the foot says open decisions wait under the plan, and goes to them clear of its header and foot', async ({
    page,
}) => {
    await page.setViewportSize({ width: 1280, height: 600 })
    const bar = page.getByTestId('plan-bar')
    const jump = bar.getByRole('button', { name: '1 open decision' })
    const decisions = page.getByRole('region', { name: 'Open decisions' })
    // Said from the top of the page, before any scrolling, while the panel itself is out of sight.
    await expectWhole(jump)
    await expect(decisions).not.toBeInViewport()
    const header = page.getByRole('heading', { level: 2, name: 'Plan', exact: true }).locator('..')
    // Not under the sticky header, whatever its modes wrap to, nor under the foot, which keeps its height for the line.
    async function inTheClear() {
        await expectWhole(decisions)
        await expect(async () => {
            const [head, box, foot] = await Promise.all([header, decisions, bar].map((at) => at.boundingBox()))
            expect(box?.y ?? 0).toBeGreaterThanOrEqual((head?.y ?? 0) + (head?.height ?? 0) - 1)
            expect((box?.y ?? 0) + (box?.height ?? 0)).toBeLessThanOrEqual((foot?.y ?? 0) + 1)
        }).toPass()
    }
    await jump.click()
    await expect(decisions).toBeFocused()
    await inTheClear()
    // From half under the sticky header, too, where the window alone would call it in view.
    await decisions.evaluate((panel) => panel.scrollIntoView({ block: 'start' }))
    await jump.click()
    await inTheClear()
})

test("a ticket's newest plan opens in the editor, its comments on their passages", async ({ page }) => {
    const section = page.getByTestId('ticket-plan')
    // In words, as everything that waits on you reads; nothing says a plan that waits is not needed.
    await expect(section.getByText('waiting on you', { exact: true })).toBeVisible()
    await expect(page.getByRole('main')).not.toContainText('needed')
    await expect(plan(page).getByRole('heading', { level: 3 })).toHaveText('Schedule report exports')
    await expect(page.getByRole('article')).toHaveCount(2)
    await expect(page.getByRole('button', { name: 'Show 1 resolved' })).toBeVisible()
    await expect(page.getByTestId('plan-actions').getByRole('button', { name: 'Approve with notes' })).toBeVisible()
    await expect(page.getByTestId('plan-actions').getByRole('button', { name: 'Save' })).toBeDisabled()
    await expect(page.getByRole('form', { name: 'Ask for changes' })).toBeVisible()
    // It replaced plan 1, so it opens with what changed since marked, and counted: a mode of the Plan panel's header.
    await expect(page.getByRole('button', { name: 'Changes since plan 1' })).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByTestId('plan-bar').getByRole('button', { name: 'Changes since plan 1' })).toHaveCount(0)
    await expect(page.getByText(/^\d+ changes$/u)).toBeVisible()
    await expect(plan(page).locator('.plan-cell-add').filter({ hasText: 'owner_timezone()' })).toBeVisible()
})

test("the plan's foot sits in its panel, with one primary, and at 820px takes two lines", async ({ page }) => {
    // Measured on a plan with no split to approve, whose foot holds no button more.
    await page.route('**/api/tickets/ABC-105/plans', async (route) => {
        const plans = (await (await route.fetch()).json()) as { newest: { split_approvable: boolean } }
        plans.newest.split_approvable = false
        await route.fulfill({ json: plans })
    })
    await page.reload()
    await settled(page)
    await expect(page.getByRole('button', { name: 'Approve its split' })).toHaveCount(0)
    await page.setViewportSize({ width: 820, height: 800 })
    const bar = page.getByTestId('plan-bar')
    const approve = bar.getByRole('button', { name: 'Approve with notes' })
    const ask = bar.getByRole('button', { name: 'Ask for changes' })
    // Its actions on one line, the note on the whole plan among them, and what they do on the line under it.
    const tops = await Promise.all(
        [
            approve,
            bar.getByRole('button', { name: 'Save' }),
            bar.getByRole('button', { name: 'Skip the plan' }),
            ask,
        ].map(async (button) => (await button.boundingBox())?.y ?? 0),
    )
    expect(Math.max(...tops) - Math.min(...tops)).toBeLessThanOrEqual(1)
    const note = await bar.getByRole('textbox', { name: 'On the whole plan' }).boundingBox()
    expect(note?.y ?? 0).toBeLessThan((tops[0] ?? 0) + 8)
    expect((await bar.boundingBox())?.height ?? 0).toBeLessThan(120)
    // The foot of the panel the plan is in, not a box of its own under it.
    const panel = page.locator('section:has(> [data-testid="plan-bar"])')
    await expect(panel.getByRole('textbox', { name: 'Plan', exact: true })).toHaveCount(1)
    // A note being written takes a line of its own, the foot's whole width.
    await bar.getByRole('textbox', { name: 'On the whole plan' }).click()
    const written = await bar.getByRole('textbox', { name: 'On the whole plan' }).boundingBox()
    const actions = await approve.boundingBox()
    expect(written?.y ?? 0).toBeGreaterThan((actions?.y ?? 0) + (actions?.height ?? 0))
    expect(written?.width ?? 0).toBeGreaterThan((await ask.boundingBox())?.width ?? Infinity)
})

test('a plan whose `## Split` lists two pieces offers its split beside Approve, outlined', async ({ page }) => {
    // ABC-105's plan splits into two pieces, so canopy would take its split as well as the plan whole.
    const actions = page.getByTestId('plan-actions')
    const split = actions.getByRole('button', { name: 'Approve its split' })
    await expect(split).toBeVisible()
    await expect(split).toHaveAttribute(
        'title',
        /does the first of its 2 pieces alone and files the other as a follow-up/u,
    )
    await expect(split).toHaveAttribute('data-variant', 'outline')
    // Approve stays the foot's one primary, and comes first.
    await expect(actions.getByRole('button', { name: 'Approve with notes' })).toHaveAttribute('data-variant', 'default')
    const names = await actions.getByRole('button').allTextContents()
    expect(names.slice(0, 2)).toEqual(['Approve with notes', 'Approve its split'])
})

test('what Tab moves to stops above the stuck foot, never under it', async ({ page }) => {
    await page.setViewportSize({ width: 820, height: 800 })
    const bar = page.getByTestId('plan-bar')
    await page.getByRole('toolbar', { name: 'Format' }).getByRole('button', { name: 'Undo' }).focus()
    for (let step = 0; step < 30; step += 1) {
        await page.keyboard.press('Tab')
        const focused = page.locator(':focus')
        // The foot's own controls are in it, and the plan is the page's length: neither is covered.
        const inBar = await focused.evaluate(
            (element) => element.closest('[data-testid=plan-bar]') !== null || element.matches('.plan-doc'),
        )
        const box = await focused.boundingBox()
        const foot = await bar.boundingBox()
        if (!inBar && box !== null && foot !== null) {
            // Above the foot, or below it once the panel has ended and the foot rests at its end.
            const under = box.y + box.height > foot.y + 1 && box.y < foot.y + foot.height - 1
            expect(under).toBe(false)
        }
    }
})

test("the plan's page names its ticket and links back to it", async ({ page }) => {
    const title = page.getByRole('heading', { level: 1, name: 'plan:2 Schedule report exports' })
    await expect(title).toBeVisible()
    await page.getByRole('navigation', { name: 'Breadcrumb' }).getByRole('link', { name: 'ABC-105' }).click()
    await expect(page).toHaveURL(/tickets\/ABC-105$/u)
})

test("a plan that waits on the operator leads its ticket's page as a card, which opens the plan", async ({ page }) => {
    await page.goto('tickets/ABC-105')
    const card = page.getByTestId('plan-card')
    await expect(card).toContainText('waiting on you')
    // Its plan leaves a decision open, so Approve's own words say whose choice it takes.
    await expect(card.getByRole('button', { name: 'Approve as planned' })).toBeVisible()
    await expect(card).toContainText('plan:2')
    await expect(card).toContainText(/open comments\s*2/u)
    const box = await card.boundingBox()
    const work = await page.getByTestId('ticket-actions').boundingBox()
    expect(box?.y).toBeLessThan(work?.y ?? 0)
    // The card approves, and nothing else: the editor and its other actions are the plan's page's.
    await expect(page.getByTestId('ticket-plan')).toHaveCount(0)
    await card.getByRole('link', { name: 'Open plan' }).click()
    await expect(page).toHaveURL(/tickets\/ABC-105\/plan$/u)
    await expect(plan(page).getByRole('heading', { level: 3 })).toHaveText('Schedule report exports')
})

test("the ticket's page waits for its plans to paint, so a card that leads it never pushes it down", async ({
    page,
}) => {
    let release: (() => void) | undefined
    const held = new Promise<void>((resolve) => {
        release = resolve
    })
    await page.route('**/api/tickets/ABC-105/plans', async (route) => {
        await held
        await route.continue()
    })
    await page.goto('tickets/ABC-105')
    await expect(page.getByRole('heading', { name: /ABC-105/u })).toBeVisible()
    await expect(page.getByTestId('ticket-actions')).toHaveCount(0)
    release?.()
    const card = await page.getByTestId('plan-card').boundingBox()
    const work = await page.getByTestId('ticket-actions').boundingBox()
    expect(card?.y).toBeLessThan(work?.y ?? 0)
})

test("a ticket's page loads no plan editor", async ({ page }) => {
    const scripts: string[] = []
    page.on('request', (request) => {
        if (request.resourceType() === 'script') {
            scripts.push(request.url())
        }
    })
    await page.goto('tickets/ABC-102')
    await settled(page)
    await page.goto('tickets/ABC-105')
    await expect(page.getByTestId('plan-card')).toBeVisible()
    expect(scripts.filter((url) => /plan-editor-/u.test(url))).toEqual([])
})

test("a plan review on the attention list shows the plan's card, which approves it and opens its page", async ({
    page,
}) => {
    await listPlanReview(page)
    // The root server's journal never changes: the approval is answered here, as canopy plan --approve would.
    const approvals: unknown[] = []
    await page.route('**/api/tickets/ABC-105/plan', async (route) => {
        approvals.push(route.request().postDataJSON())
        await route.fulfill({ json: { action: 'approve', already: false, plan: 2, superseded: null } })
    })
    await page.goto('attention')
    const card = page.getByTestId('attention-detail').getByTestId('plan-card')
    await expect(card).toContainText('waiting on you')
    await expect(card).toContainText('plan:2')
    await card.getByRole('button', { name: 'Approve as planned' }).click()
    await expect(card.getByRole('status')).toHaveText(
        'Plan 2 of ABC-105 is approved as its file stands now. The next tick can implement it.',
    )
    expect(approvals).toEqual([{ action: 'approve' }])
    await card.getByRole('link', { name: 'Open plan' }).click()
    await expect(page).toHaveURL(/tickets\/ABC-105\/plan$/u)
})

test('a plan review says how many decisions its plan leaves open, and its card asks each over Approve', async ({
    page,
}) => {
    await listPlanReview(page)
    const approvals: unknown[] = []
    await page.route('**/api/tickets/ABC-105/plan', async (route) => {
        approvals.push(route.request().postDataJSON())
        await route.fulfill({ json: { action: 'approve', already: false, plan: 2, superseded: null } })
    })
    await page.goto('attention')
    // Said in the list, before the item is opened: a plan that asks something is told from one that only waits.
    await expect(page.getByTestId('attention-item-ABC-105:plan_review').getByTestId('decisions-count')).toHaveText(
        '1 decision',
    )
    const card = page.getByTestId('attention-detail').getByTestId('plan-card')
    const group = card.getByRole('radiogroup', { name: 'Decision 1: Where a schedule keeps its hour' })
    await expect(group.getByRole('radio', { name: /^A: As the owner's local hour/u })).toBeChecked()
    // Over the foot, so the choices Approve takes are read before it is pressed.
    const approve = card.getByRole('button', { name: 'Approve as planned' })
    const [asked, button] = await Promise.all([group.boundingBox(), approve.boundingBox()])
    expect((asked?.y ?? 0) + (asked?.height ?? 0)).toBeLessThanOrEqual(button?.y ?? 0)
    await expect(card).toContainText("Approving takes the planner's choice on its open decision.")
    await group.getByText('As an hour in UTC').click()
    await expect(card).toContainText('Approving sends your answer to the implement.')
    await card.getByRole('button', { name: 'Approve with notes' }).click()
    await expect(card.getByRole('status')).toHaveText(
        'Plan 2 of ABC-105 is approved as its file stands now. The next tick can implement it. ' +
            'Your notes went with it, to its implement.',
    )
    expect(approvals).toEqual([
        { action: 'approve', message: 'Decision 1 (Where a schedule keeps its hour): take B, not A.' },
    ])
})

test("an answer picked on the plan's card is still picked on its page", async ({ page }) => {
    await page.goto('tickets/ABC-105')
    const card = page.getByTestId('plan-card')
    await card
        .getByRole('radiogroup', { name: /^Decision 1/u })
        .getByText('As an hour in UTC')
        .click()
    await expect(card.getByRole('button', { name: 'Approve with notes' })).toBeVisible()
    await card.getByRole('link', { name: 'Open plan' }).click()
    await expect(page).toHaveURL(/tickets\/ABC-105\/plan$/u)
    const decisions = page.getByRole('region', { name: 'Open decisions' })
    await expect(decisions.getByRole('radio', { name: /^B: As an hour in UTC/u })).toBeChecked()
    await expect(page.getByTestId('plan-bar').getByRole('button', { name: '1 of 1 answered' })).toBeVisible()
})

test("a ticket changed since its plan was approved shows the plan's card, which approves it again", async ({
    page,
}) => {
    await listTicketChanged(page)
    // The root server's journal never changes: ABC-105's plan reads here as approved, its ticket edited since.
    await page.route('**/api/tickets/ABC-105/plans', async (route) => {
        const plans = (await (await route.fetch()).json()) as {
            newest: { plan: { status: string; approved_at: string | null }; ticket_changed: string[] }
        }
        plans.newest.plan.status = 'approved'
        plans.newest.plan.approved_at = '2026-10-08T11:55:00Z'
        plans.newest.ticket_changed = ['description']
        await route.fulfill({ json: plans })
    })
    const approvals: unknown[] = []
    await page.route('**/api/tickets/ABC-105/plan', async (route) => {
        approvals.push(route.request().postDataJSON())
        await route.fulfill({ json: { action: 'approve', already: false, plan: 2, superseded: null } })
    })
    await page.goto('attention')
    const card = page.getByTestId('attention-detail').getByTestId('plan-card')
    await expect(card).toContainText(
        'Its ticket’s description changed since you approved it: approve it again if it still fits.',
    )
    await card.getByRole('button', { name: 'Approve' }).click()
    await expect(card.getByRole('status')).toHaveText(
        'Plan 2 of ABC-105 is approved as its file stands now. The next tick can implement it.',
    )
    expect(approvals).toEqual([{ action: 'approve' }])
    await card.getByRole('link', { name: 'Open plan' }).click()
    await expect(page).toHaveURL(/tickets\/ABC-105\/plan$/u)
    // The plan's page refetches its plans through the route above, which can still be in it as the page closes.
    await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test('a plan review you answered since its tick says so until the next one', async ({ page }) => {
    await listPlanReview(page)
    // The root server's journal never changes: the plan is answered here, as asking for changes would answer it.
    await page.route('**/api/tickets', async (route) => {
        const tickets = (await (await route.fetch()).json()) as { key: string; plan_waits: boolean }[]
        for (const ticket of tickets) {
            ticket.plan_waits &&= ticket.key !== 'ABC-105'
        }
        await route.fulfill({ json: tickets })
    })
    await page.goto('attention')
    await expect(page.getByTestId('attention-item-ABC-105:plan_review')).toContainText('answered')
    await expect(page.getByTestId('answered-note')).toHaveText(
        'You answered the plan. The item leaves at the next tick, when the loop reads your answer.',
    )
    // A refetch of the tickets can still be in the route above as the page closes.
    await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test('an earlier plan opens read only', async ({ page }) => {
    const earlier = page.getByTestId('earlier-plans')
    await expect(earlier).toContainText('superseded')
    await earlier.getByRole('button', { name: 'Show plan 1' }).click()
    await expect(earlier.getByRole('textbox', { name: 'Plan', exact: true })).toContainText('emails the CSV')
    await expect(earlier.getByRole('textbox', { name: 'Plan', exact: true })).toHaveAttribute(
        'contenteditable',
        'false',
    )
})

test('a plan shows the persona its planner wrote in, and opens to the instructions it read', async ({ page }) => {
    const persona = page.getByTestId('persona').first()
    await expect(persona).toContainText('canopy')
    await persona.getByRole('button', { name: 'Show instructions' }).click()
    await expect(persona.getByRole('region', { name: "the persona's instructions" })).toContainText(
        'When you plan, be as long as the work needs and no longer.',
    )
    // An earlier plan's planner read its own text, kept under its own digest.
    const earlier = page.getByTestId('earlier-plans')
    await earlier.getByRole('button', { name: 'Show plan 1' }).click()
    await expect(earlier.getByTestId('persona')).toContainText('canopy c4a0f1e2d3b4')
    await earlier.getByTestId('persona').getByRole('button', { name: 'Show instructions' }).click()
    await expect(earlier.getByRole('region', { name: "the persona's instructions" })).toContainText('When you plan')
})

test('leaving the page with an edit not yet saved asks first; Stay keeps the edit, Leave goes', async ({ page }) => {
    await plan(page).getByText('Exports to anything but CSV.').click()
    await page.keyboard.press('End')
    await page.keyboard.type(' Or PDF.')
    const tickets = page.getByRole('navigation', { name: 'Breadcrumb' }).getByRole('link', { name: 'Tickets' })
    await tickets.click()
    const ask = page.getByRole('alertdialog', { name: 'Leave this page?' })
    await expect(ask).toContainText('Your edits to the plan are not saved.')
    await expect(ask.getByRole('button', { name: 'Stay' })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(ask).toBeHidden()
    await expect(page).toHaveURL(/tickets\/ABC-105\/plan$/u)
    await expect(plan(page)).toContainText('Or PDF.')
    await tickets.click()
    await ask.getByRole('button', { name: 'Leave' }).click()
    await expect(page).toHaveURL(/tickets$/u)
})

test('a comment half written asks before the page is left, by a link or by closing the tab', async ({ page }) => {
    await select(page, 'owner_timezone()')
    await page.keyboard.press('ControlOrMeta+Alt+m')
    await page.keyboard.type('Which timezone?')
    await page.getByRole('navigation', { name: 'Breadcrumb' }).getByRole('link', { name: 'Tickets' }).click()
    const ask = page.getByRole('alertdialog', { name: 'Leave this page?' })
    await expect(ask).toContainText('What you wrote in a comment is not sent.')
    await ask.getByRole('button', { name: 'Stay' }).click()
    await expect(page.getByRole('form', { name: 'Comment' }).getByRole('textbox')).toHaveValue('Which timezone?')
    // Resolved once the dialog is dismissed, not when it opens: a test that ends while it is still up closes its
    // context under it, which fails the teardown.
    const asked = new Promise<string>((resolve) => {
        page.once('dialog', async (dialog) => {
            await dialog.dismiss()
            resolve(dialog.type())
        })
    })
    await page.close({ runBeforeUnload: true })
    expect(await asked).toBe('beforeunload')
    // Dismissed, the tab stays open. Closed here without asking again, the page leaves nothing half closed for the
    // context's teardown, which otherwise failed now and then closing a page whose close was refused under it.
    expect(page.isClosed()).toBe(false)
    await page.close()
})

test('writing a note on the whole plan never scrolls the page under it', async ({ page }) => {
    // Short enough that the plan runs past the window, so the foot is stuck to its bottom.
    await page.setViewportSize({ width: 1280, height: 600 })
    const scroller = page.locator('.page-scroll')
    const note = page.getByTestId('plan-bar').getByRole('textbox', { name: 'On the whole plan' })
    const top = await scroller.evaluate((element) => element.scrollTop)
    // By the pointer, where the field is: a locator's click scrolls it into view first, which a person's never does.
    const box = await note.boundingBox()
    await page.mouse.click((box?.x ?? 0) + 8, (box?.y ?? 0) + 8)
    await expect(note).toBeFocused()
    await countTransactions(page)
    // Long enough to wrap: the field grows a line as the caret moves to the next.
    const words = 'Split the export into a module of its own, and keep the time zone handling as it is in the plan.'
    await note.pressSequentially(words)
    await expect(note).toHaveValue(words)
    expect(await transactions(page)).toStrictEqual({ transactions: 0, setOptions: 0 })
    expect(await scroller.evaluate((element) => element.scrollTop)).toBe(top)
})

test('a comment typed on the plan keeps every key', async ({ page }) => {
    await select(page, 'owner_timezone()')
    await page.keyboard.press('ControlOrMeta+Alt+m')
    const field = page.getByRole('form', { name: 'Comment' }).getByRole('textbox')
    await expect(field).toBeFocused()
    await countTransactions(page)
    const words = 'Keep the time zone handling as it is, and say which hour a schedule keeps when the clocks change.'
    await field.pressSequentially(words)
    await expect(field).toHaveValue(words)
    expect(await transactions(page)).toStrictEqual({ transactions: 0, setOptions: 0 })
})

// Counts the transactions the plan's editor dispatches from here on, for `transactions`. Typing in the note or a
// comment changes nothing in the plan, so it dispatches none: one for each key, from the selection's bubble, queued a
// render behind every key until React took the run for a loop and dropped a key (issue 2740), now and then, so a
// test that only reads the field back catches it rarely. This catches it every time.
async function countTransactions(page: Page) {
    await plan(page).evaluate((root) => {
        const counted = root as typeof root & {
            editor: {
                on: (event: 'transaction', listener: () => void) => void
                setOptions: (...options: unknown[]) => void
            }
            transactions?: number
            setOptions?: number
        }
        counted.transactions = 0
        counted.setOptions = 0
        counted.editor.on('transaction', () => {
            counted.transactions = (counted.transactions ?? 0) + 1
        })
        // The editor's options read again, which `useEditor` does on a render that passes it new ones: a render as a
        // key is typed passes the same, so the plan's view is not set up again for every key.
        const { setOptions } = counted.editor
        counted.editor.setOptions = (...options: unknown[]) => {
            counted.setOptions = (counted.setOptions ?? 0) + 1
            setOptions.apply(counted.editor, options)
        }
    })
}

// How many transactions the plan's editor dispatched, and how often it read its options again, since
// `countTransactions`.
function transactions(page: Page): Promise<{ transactions: number; setOptions: number }> {
    return plan(page).evaluate((root) => {
        const counted = root as typeof root & { transactions?: number; setOptions?: number }
        return { transactions: counted.transactions ?? 0, setOptions: counted.setOptions ?? 0 }
    })
}

// The stream would send the list as the journal has it, which has no review of a ticket's plan: the list here is the
// test's, ABC-105's.
async function listPlanReview(page: Page) {
    await listItem(page, 'plan_review', 'plan 2 waits on your approval')
}

// The same, with ABC-105's ticket edited since its plan was approved, which the journal has not either.
async function listTicketChanged(page: Page) {
    await listItem(page, 'ticket_changed', "ABC-105's description changed since you approved plan 2: read the ticket")
}

// The attention list as one item of ABC-105's, of `reason`, saying `detail`.
async function listItem(page: Page, reason: string, detail: string) {
    await page.route('**/api/events', (route) => route.abort())
    await page.route('**/api/attention', (route) =>
        route.fulfill({
            json: [
                {
                    id: `ABC-105:${reason}`,
                    ticket_key: 'ABC-105',
                    ticket_title: 'Schedule report exports',
                    reason,
                    detail,
                    since: '2026-10-08T11:52:00Z',
                    chore: null,
                    pr: null,
                    task: null,
                    epic: null,
                    exploration: null,
                    run: null,
                    review: null,
                    repo: null,
                    finding: false,
                    subject: 'ABC-105',
                },
            ],
        }),
    )
}
