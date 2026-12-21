import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'

import {
    clearAttentionList,
    expectWhole,
    holdAttentionList,
    padMessages,
    sendAttentionList,
    settled,
    signIn,
} from './helpers.ts'

test.beforeEach(async ({ page }) => {
    await signIn(page)
})

test('the list is by ticket, most severe first, and the most severe ticket opens beside it', async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const rows = page.getByTestId('attention-list').getByRole('link')
    // Broken work, what waits on the operator, the rest by how long it has been open, then a chore's finding; a
    // ticket's items stay together, ABC-099's PR that waits on a reviewer with the plan and drafts it waits behind.
    await expect(rows).toHaveCount(13)
    const reasons = [
        'worker failed',
        'plan review',
        'epic changed',
        'review waiting',
        'plan review',
        'drafts waiting',
        'needs reviewer',
        'awaiting reply',
        'awaiting reply',
        'run question',
        'repo missing',
        'task ticket unrecorded',
        'lodash-advisory',
    ]
    for (const [index, reason] of reasons.entries()) {
        await expect(rows.nth(index)).toContainText(reason)
    }
    // A reason reads as words, and keeps the CLI's spelling on hover.
    await expect(rows.first().getByTitle('worker_failed')).toHaveText('worker failed')
    // A finding's id is the agent's text: its chip says `finding`, and the id sits beside its chore.
    await expect(rows.nth(12).getByText('finding', { exact: true })).toBeVisible()
    // A ticket's title is said once, over its first item; the others still name its key.
    await expect(rows.nth(4)).toContainText('Debounce search input')
    await expect(rows.nth(5)).toContainText('ABC-099 (web)')
    await expect(rows.nth(5)).not.toContainText('Debounce search input')
    // An item about a ticket names it by its title too; a repository's has none to name.
    await expect(rows.first()).toContainText('Fix the flaky checkout test')
    await expect(rows.nth(10).getByText('untitled')).toHaveCount(0)

    await expect(rows.first()).toHaveAttribute('aria-current', 'page')
    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByRole('link', { name: 'ABC-100', exact: true })).toBeVisible()
    await expect(detail.getByText('Fix the flaky checkout test')).toBeVisible()
})

test("a broken run's item leads with the run, and grants another try without leaving the page", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const detail = page.getByTestId('attention-detail')
    // The run that failed, as the ticket's Runs list shows it: what it said, and its page a click away.
    const run = detail.getByTestId('attention-run')
    await expect(run).toContainText('failed')
    await expect(run.getByRole('link', { name: 'run:40' })).toHaveAttribute('href', /\/workspace\/runs\/40$/u)
    // The detail's own `run:40` links there too.
    await expect(detail.getByRole('link', { name: 'run:40' })).toHaveCount(2)
    await expect(detail.getByRole('button', { name: 'Allow one more' })).toBeVisible()
    // The run and the grant come before the ticket's own verbs, which sit quietly under the thread.
    const grant = await detail.getByTestId('grant-limits').boundingBox()
    const actions = await detail.getByTestId('attention-actions').boundingBox()
    const first = await run.boundingBox()
    expect(first !== null && grant !== null && actions !== null && first.y < grant.y && grant.y < actions.y).toBe(true)
    // A public ticket with nothing waiting keeps its box open, saying what a note there is for.
    await expect(detail.getByRole('button', { name: 'Show a note for its next worker' })).toHaveCount(0)
    const field = detail.getByRole('form', { name: 'Reply' }).getByRole('textbox')
    await expect(field).toHaveAttribute('placeholder', /^For its next worker, as an instruction\./u)
    await expect(field).not.toHaveAttribute('placeholder', /untrusted/u)
})

test("replies a run drafted lead to the PR's page, where each waits on its thread", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    await page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'drafts waiting' }).click()
    const detail = page.getByTestId('attention-detail')
    await detail.getByTestId('attention-drafts').getByRole('link', { name: 'Read the drafts on acme/web#88' }).click()
    await expect(page).toHaveURL(/\/pull-requests\/pr\?url=/u)
    // Each thread at its line, answered or not, and the review's body above the diff.
    await expect(page.getByTestId('review-thread')).toHaveCount(3)
    await expect(page.getByTestId('pr-drafts').getByTestId('draft')).toHaveCount(1)
    await expect(page.getByTestId('draft').and(page.locator('[data-status=waiting]'))).toHaveCount(4)
    await expect(page.getByRole('button', { name: 'Send 4 waiting' })).toBeVisible()
    // The head lists every draft, and each one's link lands on its card; a reaction sent alone is named by it.
    const list = page.getByTestId('draft-list')
    await expect(list.getByRole('listitem')).toHaveCount(4)
    await expect(list.getByRole('link', { name: 'Thumbs up, alone' })).toBeVisible()
    await list.getByRole('link', { name: /^ABC-099 asks for 250 ms/u }).click()
    await expect(page).toHaveURL(/#draft-\d+-2$/u)
    const card = page.getByTestId('review-thread').filter({ hasText: 'Why 250?' }).getByTestId('draft')
    await expect(card).toBeInViewport()
})

test("a requested review's draft leads to the review's page, where it is read and published", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const row = page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'review waiting' })
    // About a PR no ticket owns, named as the PR, waiting on the operator.
    await expect(row).toContainText('acme/api#14')
    await row.click()
    const detail = page.getByTestId('attention-detail')
    // Asked in two personas, both reviews are done, and it leads to the first's draft.
    await expect(detail).toContainText('review:5 and review:6, which you asked for, are done')
    // Its draft is what it asks for, not the PR's review limit.
    await expect(detail).not.toContainText('Nothing to answer here')
    await detail.getByTestId('attention-review').getByRole('link', { name: 'Read the draft of review:5' }).click()
    await expect(page).toHaveURL(/\/pull-requests\/reviews\/5$/u)
    // Its page names the request's other review, the skeptic's, so the operator picks the one to publish.
    const siblings = page.getByTestId('draft-siblings')
    await expect(siblings).toContainText('Also reviewed as skeptic, from the same request at this commit.')
    await siblings.getByRole('link', { name: 'skeptic' }).click()
    await expect(page).toHaveURL(/\/pull-requests\/reviews\/6$/u)
    await expect(page.getByTestId('draft-siblings').getByRole('link', { name: 'canopy' })).toBeVisible()
})

test("a task's question is named by its text, and leads to the task's page, where it is answered", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const row = page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'task:4' })
    // Named as the tasks list names it, by its text's first line.
    await expect(row).toContainText('Rename the `billing_v1` feature flag')
    await row.click()
    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByTestId('awaiting-line')).toContainText(/^Waits on your answer to message \d+, asked/u)
    // Its page is the answer, not the CLI's commands in its detail, and it has no ticket's reply form.
    await expect(detail.getByTestId('attention-command')).toHaveCount(0)
    await expect(detail.getByRole('form', { name: 'Reply' })).toHaveCount(0)
    await detail.getByTestId('attention-task').getByRole('link', { name: 'Answer on task:4' }).click()
    await expect(page).toHaveURL(/\/tasks\/4$/u)
})

test("a task's other item opens the task, by the link in its head too", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    await page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'task ticket unrecorded' }).click()
    const detail = page.getByTestId('attention-detail')
    await expect(detail).toContainText('Find out why the Android build takes twelve minutes.')
    await expect(detail.getByTestId('attention-task').getByRole('link', { name: 'Open task:5' })).toBeVisible()
    await detail.getByRole('link', { name: 'task:5', exact: true }).click()
    await expect(page).toHaveURL(/\/tasks\/5$/u)
})

test("an epic's plan waiting is named by its goal, and leads to the plan's page, where it is approved", async ({
    page,
}) => {
    await page.goto('attention')
    await settled(page)
    const row = page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'epic:2' })
    // Named as the epics list names it, by its goal's first line.
    await expect(row).toContainText('plan review')
    await expect(row).toContainText("Show a customer's order history in the mobile app when it is offline")
    await row.click()
    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByTestId('epic-plan-line')).toContainText(/^Its plan 3 waits on your approval, written/u)
    // Its goal is long: cut beside the item's age, which keeps its line rather than drop onto one of its own.
    const goal = await detail.getByTestId('attention-subject').boundingBox()
    const age = await detail.getByTestId('attention-subject').locator('xpath=following-sibling::time').boundingBox()
    expect(goal).not.toBeNull()
    expect(age).not.toBeNull()
    const middle = (box: typeof goal) => (box?.y ?? 0) + (box?.height ?? 0) / 2
    expect(Math.abs(middle(age) - middle(goal))).toBeLessThan(1)
    // Its plan's page is the answer, not the CLI's commands in its detail, nor a ticket's plan card or reply form.
    await expect(detail.getByTestId('attention-command')).toHaveCount(0)
    await expect(detail.getByTestId('plan-card')).toHaveCount(0)
    await expect(detail.getByRole('form', { name: 'Reply' })).toHaveCount(0)
    await expect(detail.getByRole('link', { name: 'epic:2', exact: true })).toHaveAttribute('href', /\/epics\/2$/u)
    await detail.getByTestId('attention-epic').getByRole('link', { name: "Open epic:2's plan" }).click()
    await expect(page).toHaveURL(/\/epics\/2\/plan$/u)
})

test("a reason says what it means on hover, in the list's row and in the item's head", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const row = page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'needs reviewer' })
    // In the row, a link, the tip is the chip's own title, as a tip inside a control is.
    await expect(row.getByTitle(/^needs_reviewer\nThe PR is green and unreviewed: review it\.$/u)).toBeVisible()
    await row.click()
    await page.getByTestId('attention-detail').getByText('needs reviewer', { exact: true }).hover()
    await expect(page.getByRole('tooltip')).toHaveText(
        /^needs_reviewer\s*The PR is green and unreviewed: review it\.$/u,
    )
})

test("a PR waiting on a reviewer leads with its link out, the detail's one stop for the PR", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    await page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'needs reviewer' }).click()
    const detail = page.getByTestId('attention-detail')
    const action = detail.getByTestId('attention-pull-request').getByRole('link')
    await expect(action).toHaveText('acme/web#88 on GitHub')
    await expect(action).toHaveAttribute('href', 'https://github.com/acme/web/pull/88')
    // The head names the PR as text, so above the conversation the PR is one tab stop.
    const said = detail.getByText('acme/web#88 waits on a reviewer')
    await expect(said).toBeVisible()
    await expect(said.getByRole('link')).toHaveCount(0)
    const head = await said.boundingBox()
    const link = await action.boundingBox()
    const actions = await detail.getByTestId('attention-actions').boundingBox()
    expect(head !== null && link !== null && actions !== null && head.y < link.y && link.y < actions.y).toBe(true)
})

test('choosing an item shows its thread and keeps the choice in the URL', async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const list = page.getByTestId('attention-list')
    await list.getByRole('link').filter({ hasText: 'awaiting reply' }).filter({ hasText: 'ABC-102' }).click()

    await expect(page).toHaveURL(/\/attention\?item=/u)
    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByRole('link', { name: 'ABC-102', exact: true })).toBeVisible()
    await expect(detail.getByTestId('message-5')).toContainText('Should the export button be red or blue?')
    await expect(detail.getByText('Reply to message 5')).toBeVisible()
    // The head names the question; the conversation holds it, once, and the form is how to answer it.
    await expect(detail.getByTestId('awaiting-line')).toContainText('Waits on your answer to message 5, asked')
    await expect(detail.getByText('Should the export button be red or blue?')).toHaveCount(1)
    await expect(detail).not.toContainText('canopy reply')

    await page.reload()
    await expect(
        list.getByRole('link').filter({ hasText: 'awaiting reply' }).filter({ hasText: 'ABC-102' }),
    ).toHaveAttribute('aria-current', 'page')
})

test("a long thread in the item's conversation stretches the page no further than its end", async ({ page }) => {
    // Each message's time is an sr-only span, positioned absolutely: unless the thread's scroll box holds it, it sits
    // where the unscrolled thread would end, and the page scrolls on that far, past its content, to blank.
    await padMessages(page, 'ABC-102', 30)
    await page.goto('attention')
    await settled(page)
    await page
        .getByTestId('attention-list')
        .getByRole('link')
        .filter({ hasText: 'awaiting reply' })
        .filter({ hasText: 'ABC-102' })
        .click()
    // The thread opens at its newest end: measured once it is there, as the operator would scroll the page.
    const thread = page.getByTestId('attention-detail').getByRole('region', { name: 'Conversation' })
    await expect
        .poll(() => thread.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop))
        .toBeLessThanOrEqual(1)
    // And once the page's arrival has played: until then the spans sit inside what is still rising into place.
    await page.evaluate(async () => {
        const finite = document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity)
        await Promise.all(finite.map((a) => a.finished))
    })
    const overrun = await page.evaluate(() => {
        const scroller = document.querySelector<HTMLElement>('.page-scroll')
        const main = document.querySelector('main')
        return scroller === null || main === null ? null : scroller.scrollHeight - main.offsetHeight
    })
    expect(overrun).toBe(0)
    // A refetch of the ticket can still be in the padding route when the page closes (padMessages).
    await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test("a chore's finding opens the chore's notes and an open form for another", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    await page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'lodash-advisory' }).click()

    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByRole('link', { name: 'chore:deps' })).toBeVisible()
    // The finding as its chore's page has it: its title, then what it says of itself, then its link on its own line.
    const text = detail.getByTestId('finding-text')
    await expect(text).toContainText('lodash 4.17.20 has a prototype pollution advisory')
    await expect(text).toContainText('through an old date picker; 4.17.21 fixes it.')
    await expect(text.getByRole('link')).toHaveAttribute('href', 'https://github.com/advisories/GHSA-35jh-r3h4-6jhm')
    await expect(detail.getByTestId('message-8')).toContainText("Leave out the docs site's lockfile")
    await expect(detail.getByTestId('message-8')).not.toContainText('waiting for the next run')
    await expect(detail.getByRole('form', { name: 'Note' })).toBeVisible()
    await expect(detail.getByRole('form', { name: 'Reply' })).toHaveCount(0)
})

test("Settings hides chores' findings from the list and its counts, and the list says how many", async ({ page }) => {
    await page.goto('settings')
    await settled(page)
    const hide = page.getByRole('checkbox', { name: 'Hide chore findings' })
    await hide.check()
    await expect(hide).toBeChecked()

    await page
        .getByRole('navigation', { name: 'Main' })
        .getByRole('link', { name: /^Attention/u })
        .click()
    await settled(page)
    const rows = page.getByTestId('attention-list').getByRole('link')
    await expect(rows).toHaveCount(12)
    await expect(rows.filter({ hasText: 'lodash-advisory' })).toHaveCount(0)
    await expect(page.getByTestId('attention-count')).toHaveText('12')
    const hidden = page.getByTestId('attention-findings-hidden')
    await expect(hidden).toContainText('1 chore finding hidden from this list')

    // The line leads back to the setting, which shows them again.
    await hidden.getByRole('link', { name: 'settings' }).click()
    await page.getByRole('checkbox', { name: 'Hide chore findings' }).uncheck()
    await page.goto('attention')
    await settled(page)
    await expect(rows).toHaveCount(13)
    await expect(page.getByTestId('attention-findings-hidden')).toHaveCount(0)
})

test('an item about no ticket offers the command that fixes it, with nothing to answer', async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    await page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'repo missing' }).click()

    const detail = page.getByTestId('attention-detail')
    await expect(detail).toContainText('api is in the workspace map but has no clone')
    const command = detail.getByTestId('attention-command')
    await expect(command).toContainText('canopy workspace sync')
    await expect(command.getByRole('button', { name: 'Copy command' })).toBeVisible()
    await expect(command).toContainText('Nothing to answer here')
    await expect(detail.getByRole('form', { name: 'Reply' })).toHaveCount(0)
})

test("the list's header says the longest wait and its count, and the nav counts the list by severity", async ({
    page,
}) => {
    await page.goto('attention')
    await settled(page)
    await expect(page.getByTestId('attention-oldest')).toHaveText(/^oldest waiting \S+ · $/u)
    await expect(page.getByTestId('attention-count')).toHaveText('13')
    // What every visit would repeat is the title's hover, so the list starts high on the page.
    await expect(page.getByRole('heading', { level: 1 })).toHaveAttribute('title', /^What needs you/u)

    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Workspace' }).click()
    await expect(page.getByTestId('nav-attention-failed')).toHaveText('1')
    await expect(page.getByTestId('nav-attention-waiting')).toHaveText('8')
    await expect(page.getByTestId('nav-attention-other')).toHaveText('4')
    // Told apart by color, so said in words too: on hover, and in the link's name.
    await expect(page.getByTestId('nav-attention-count')).toHaveAttribute(
        'title',
        '1 broken, 8 waiting on you, 4 other',
    )
    await expect(
        page
            .getByRole('navigation', { name: 'Main' })
            .getByRole('link', { name: /1 broken, 8 waiting on you, 4 other/u }),
    ).toHaveCount(1)
})

test("a question's item is answered in its reply, with the ticket's own actions a quiet row under it", async ({
    page,
}) => {
    await page.goto('attention')
    await settled(page)
    await page
        .getByTestId('attention-list')
        .getByRole('link')
        .filter({ hasText: 'awaiting reply' })
        .filter({ hasText: 'ABC-102' })
        .click()
    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByRole('button', { name: 'Stop', exact: true })).toBeVisible()
    // Whether the ticket is private is said once, as its page's chip says it, over the conversation it decides.
    await expect(detail.getByText('private', { exact: true })).toBeVisible()
    // The reply is what the item asks for, so the ticket's verbs come after it.
    const actions = await detail.getByTestId('attention-actions').boundingBox()
    const reply = await detail.getByRole('textbox', { name: /^Reply/u }).boundingBox()
    expect(actions !== null && reply !== null && reply.y < actions.y).toBe(true)
    // What is working now is the rail's, on every page; the attention page keeps no list of its own.
    await expect(page.getByTestId('workers')).toHaveCount(0)
})

test("a feedback plan's review waits on you, and links to the plan on its PR's page", async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    const row = page
        .getByTestId('attention-list')
        .getByRole('link')
        .filter({ hasText: 'plan review' })
        .filter({ hasNotText: 'epic:2' })
    await row.click()
    // Not a ticket plan's: nothing is answered while it waits, and no plan card stands in for it.
    await expect(row).not.toContainText('answered')
    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByTestId('answered-note')).toHaveCount(0)
    await expect(detail.getByTestId('plan-card')).toHaveCount(0)
    const plan = detail.getByTestId('attention-feedback-plan')
    await expect(plan).toHaveText(
        /^Feedback plan 1 for acme\/web#88 waits on you: 3 items, and its PR has moved on since it was written\./u,
    )
    await plan.getByRole('link', { name: 'Approve it on acme/web#88' }).click()
    await expect(page).toHaveURL(/pull-requests\/pr\?url=.+#feedback-plan$/u)
    await expect(page.locator('#feedback-plan')).toBeVisible()
})

test('from a fresh load, the skip link is the first Tab, and the page is the next', async ({ page }) => {
    await page.goto('attention')
    await settled(page)
    await page.keyboard.press('Tab')
    const skip = page.getByRole('link', { name: 'Skip to content' })
    await expect(skip).toBeFocused()
    await expect(skip).toBeInViewport()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('main')).toBeFocused()
    await page.keyboard.press('Tab')
    // The second stop is the page's own, past the header and the rail.
    await expect
        .poll(() => page.evaluate(() => document.querySelector('main')?.contains(document.activeElement)))
        .toBe(true)
})

test("on a question's item, the reply is the first stop after the conversation, and its verbs follow", async ({
    page,
}) => {
    await page.goto('attention')
    await settled(page)
    await page
        .getByTestId('attention-list')
        .getByRole('link')
        .filter({ hasText: 'awaiting reply' })
        .filter({ hasText: 'ABC-102' })
        .click()
    const detail = page.getByTestId('attention-detail')
    const conversation = detail.getByRole('region', { name: 'Conversation' })
    await conversation.focus()
    await tabOutOf(page, conversation)
    await expect(detail.getByRole('textbox', { name: 'Reply to message 5' })).toBeFocused()
    // Its formatting is one stop under it, and the send button waits for something to send, so the next stop after
    // that is the ticket's first verb.
    await page.keyboard.press('Tab')
    await expect(detail.getByRole('toolbar', { name: 'Formatting' }).getByRole('button').first()).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(detail.getByTestId('attention-actions').getByRole('button').first()).toBeFocused()
})

test('after a reply, the next item waiting on you is chosen, its row focused, and a toast says what was sent', async ({
    page,
}) => {
    // Recorded as the server records it, without writing to this server's journal.
    await page.route('**/api/tickets/ABC-102/replies', (route) =>
        route.fulfill({ json: { message_id: 12, answers: 5, new: true } }),
    )
    await page.goto('attention')
    await settled(page)
    const list = page.getByTestId('attention-list')
    await list.getByRole('link').filter({ hasText: 'awaiting reply' }).filter({ hasText: 'ABC-102' }).click()
    const box = page.getByTestId('attention-detail').getByRole('textbox', { name: 'Reply to message 5' })
    await box.fill('Blue, to match the toolbar.')
    await box.press('Enter')

    // On from it: run 41's question, which waits on the operator's answer by letter.
    const next = list.getByRole('link').filter({ hasText: 'run question' })
    await expect(next).toBeFocused()
    await expect(next).toHaveAttribute('aria-current', 'page')
    await expect(page.getByTestId('attention-detail').getByTestId('attention-question')).toBeVisible()
    await expect(page.getByTestId('toast')).toContainText('Recorded message 12 on ABC-102, answering message 5.')
})

test.describe('on a wide window', () => {
    test.use({ viewport: { width: 1720, height: 1000 } })

    test('choosing the last row keeps it in view, with its item open at the top of the page', async ({ page }) => {
        await page.goto('attention')
        await settled(page)
        const list = page.getByTestId('attention-list')
        const last = list.getByRole('link').last()
        // The list fits the window and scrolls in itself, so the page has nothing of its own to scroll.
        await last.scrollIntoViewIfNeeded()
        await expectWhole(last)
        const scrolled = await list
            .getByRole('region', { name: 'Attention items' })
            .evaluate((region) => region.scrollTop)
        expect(scrolled).toBeGreaterThan(0)

        await last.click()
        await expect(last).toHaveAttribute('aria-current', 'page')
        const detail = page.getByTestId('attention-detail')
        await expect(detail).toContainText('lodash-advisory')
        await expectWhole(last)
        await expect(detail).toBeInViewport()
        await expect.poll(() => scrollTop(page)).toBe(0)
        await expectWhole(last)
    })

    test("a link to a low item opens with its row in the list's view, and the page at its top", async ({ page }) => {
        await page.setViewportSize({ width: 1720, height: 560 })
        await page.goto('attention')
        await settled(page)
        const last = page.getByTestId('attention-list').getByRole('link').last()
        await page.goto((await last.getAttribute('href')) ?? 'attention')
        await settled(page)
        await expect(last).toHaveAttribute('aria-current', 'page')
        await expect(last).toBeInViewport()
        await expect(page.getByTestId('attention-detail')).toContainText('lodash-advisory')
        expect(await scrollTop(page)).toBe(0)
    })

    test('an item that leaves hands the selection to the row that took its place', async ({ page }) => {
        await page.setViewportSize({ width: 1720, height: 560 })
        await holdAttentionList(page)
        await page.goto('attention')
        await settled(page)
        const list = page.getByTestId('attention-list')
        const rows = list.getByRole('link')
        await rows.filter({ hasText: 'task ticket unrecorded' }).click()
        await expect(rows.filter({ hasText: 'task ticket unrecorded' })).toHaveAttribute('aria-current', 'page')

        const items = await page.request.get('api/attention')
        const listed = (await items.json()) as { reason: string }[]
        await sendAttentionList(
            page,
            listed.filter((item) => item.reason !== 'task_ticket_unrecorded'),
        )
        const next = rows.filter({ hasText: 'lodash-advisory' })
        await expect(next).toHaveAttribute('aria-current', 'page')
        await expect(next).toBeInViewport()
        await expect(page.getByTestId('attention-detail')).toContainText('lodash-advisory')
    })

    test('an item taller than the window is reached whole, its list beside it', async ({ page }) => {
        await padMessages(page, 'ABC-102', 30)
        await page.setViewportSize({ width: 1720, height: 560 })
        await page.goto('attention')
        await settled(page)
        const list = page.getByTestId('attention-list')
        const row = list.getByRole('link').filter({ hasText: 'awaiting reply' }).filter({ hasText: 'ABC-102' })
        await row.click()
        const detail = page.getByTestId('attention-detail')
        const actions = detail.getByTestId('attention-actions')
        await expect(actions).toBeVisible()
        await expect.poll(() => detail.evaluate((el) => el.getBoundingClientRect().height)).toBeGreaterThan(560)

        // The page's own scroll carries the item, to its last control, while the list stays beside it.
        await page.getByRole('heading', { level: 1 }).hover()
        await expect(async () => {
            await page.mouse.wheel(0, 2000)
            await expectWhole(actions)
        }).toPass()
        await expect(row).toBeInViewport()
        // A refetch of the ticket can still be in the padding route when the page closes (padMessages).
        await page.unrouteAll({ behavior: 'ignoreErrors' })
    })
})

test.describe('on half a monitor', () => {
    test.use({ viewport: { width: 820, height: 900 } })

    test('the list fills the width, and an item opens in its place, its reply in reach', async ({ page }) => {
        // Panels rise into place as a page opens; with motion reduced they rest where they end, so the list's top,
        // measured once, is where it stays.
        await page.emulateMedia({ reducedMotion: 'reduce' })
        await page.goto('attention')
        await settled(page)
        const list = page.getByTestId('attention-list')
        const detail = page.getByTestId('attention-detail')
        await expect(detail).toBeHidden()
        const listBox = await list.boundingBox()
        const header = await page.getByRole('main').locator('header').boundingBox()
        if (listBox === null || header === null) {
            throw new Error('the list is not drawn')
        }
        // As wide as the page's header above it, within a pixel.
        expect(Math.abs(listBox.width - header.width)).toBeLessThanOrEqual(1)

        await list.getByRole('link').filter({ hasText: 'awaiting reply' }).filter({ hasText: 'ABC-102' }).click()
        await expect(list).toBeHidden()
        const back = page.getByRole('button', { name: 'Back to the list' })
        // The row went with the list, so the focus goes to the item's first stop, where the list began.
        await expect(back).toBeFocused()
        const backBox = await back.boundingBox()
        expect(Math.abs((backBox?.y ?? Infinity) - listBox.y)).toBeLessThanOrEqual(1)
        // Its reply follows its conversation, with no list to scroll past.
        const reply = detail.getByRole('textbox', { name: 'Reply to message 5' })
        await expect(reply).toBeVisible()
        await detail.getByRole('region', { name: 'Conversation' }).focus()
        await tabOutOf(page, detail.getByRole('region', { name: 'Conversation' }))
        await expect(reply).toBeFocused()

        await back.click()
        await expect(detail).toBeHidden()
        const row = list.getByRole('link').filter({ hasText: 'awaiting reply' }).filter({ hasText: 'ABC-102' })
        await expect(row).toBeFocused()
        await expect(row).toHaveAttribute('aria-current', 'page')
    })

    test('an item linked to opens in place of the list', async ({ page }) => {
        await page.goto('attention')
        await settled(page)
        const row = page
            .getByTestId('attention-list')
            .getByRole('link')
            .filter({ hasText: 'awaiting reply' })
            .filter({ hasText: 'ABC-102' })
        const href = await row.getAttribute('href')
        await page.goto(href ?? 'attention')
        await settled(page)
        await expect(page.getByTestId('attention-list')).toBeHidden()
        await expect(
            page.getByTestId('attention-detail').getByRole('textbox', { name: 'Reply to message 5' }),
        ).toBeInViewport()
    })
})

test("the last item's row plays its exit, with no detail, and then the all clear rises in", async ({ page }) => {
    // The page's clock stands still through the exit, so what it holds is read however slow the runner. One step lets
    // the query's change out, which it sends on a timer.
    await page.clock.install()
    await lastItemListed(page)
    await page.clock.pauseAt(Date.now() + 1000)
    await clearAttentionList(page)
    await page.clock.runFor(1)

    const list = page.getByTestId('attention-list')
    const clear = page.getByTestId('all-clear')
    await expect(list.locator('li[data-leaving]')).toHaveCount(1)
    await expect(page.getByTestId('attention-count')).toHaveText('0')
    await expect(list.getByRole('link')).toHaveCount(0)
    await expect(page.getByTestId('attention-detail')).toHaveCount(0)
    await expect(page.locator('main [data-slot=skeleton]')).toHaveCount(0)
    await expect(clear).toHaveCount(0)

    await page.clock.resume()
    await expect(clear).toBeVisible()
    await expect(list).toHaveCount(0)
    expect(await arrival(clear)).toBe('rise')
})

test('under reduced motion the all clear replaces the last item at once', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await lastItemListed(page)
    await clearAttentionList(page)
    await expect(page.getByTestId('all-clear')).toBeVisible()
    await expect(page.getByTestId('attention-list')).toHaveCount(0)
})

test('a list read empty shows the all clear with no exit and no arrival', async ({ page }) => {
    await holdAttentionList(page)
    await page.route('**/api/attention', (route) => route.fulfill({ json: [] }))
    await page.goto('attention')
    const clear = page.getByTestId('all-clear')
    await expect(clear).toBeVisible()
    await expect(page.locator('li[data-leaving]')).toHaveCount(0)
    expect(await arrival(clear)).toBe('none')
})

/** Opens the page on one item, which the stream leaves listed until the test empties the list. */
async function lastItemListed(page: Page): Promise<void> {
    await holdAttentionList(page)
    await page.route('**/api/attention', async (route) => {
        const items = (await (await route.fetch()).json()) as unknown[]
        await route.fulfill({ json: items.slice(0, 1) })
    })
    await page.goto('attention')
    await expect(page.getByTestId('attention-list').getByRole('link')).toHaveCount(1)
}

/** The animation the page's column gives the block that holds `all clear`, `none` when it plays nothing. */
function arrival(clear: Locator): Promise<string> {
    return clear.locator('..').evaluate((block) => getComputedStyle(block).animationName)
}

/** How far the page has scrolled under the header, in the scroller the shell gives it. */
function scrollTop(page: Page): Promise<number> {
    return page.locator('.page-scroll').evaluate((scroller) => scroller.scrollTop)
}

/** Presses Tab until the focus leaves `region`, which holds at most a few dozen stops. */
async function tabOutOf(page: Page, region: Locator): Promise<void> {
    for (let stop = 0; stop < 50; stop += 1) {
        await page.keyboard.press('Tab')
        if (!(await region.evaluate((el) => el.contains(document.activeElement)))) {
            return
        }
    }
    throw new Error('the focus never left the region')
}
