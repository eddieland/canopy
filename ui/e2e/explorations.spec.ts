import { expect, test } from '@playwright/test'

import { settled, signIn, windowWidth } from './helpers.ts'

// The explorations pages (DESIGN §47), over the mock journal's: exploration 1 open, its brief at version 6 with a
// change of view the operator has not read, two pieces of advice answered and one waiting; exploration 2 stuck,
// asking about query plans; exploration 5 new.

// What the page reads of an exploration, as far as these tests change it.
interface Detail {
    exploration: { unread: boolean }
    digest: { since: number; version: number; lines: string[] }
    advice: { message_id: number; at: string; channel: string; text: string; answer: null }[]
}

test.beforeEach(async ({ page }) => {
    await signIn(page)
})

test('the list opens an exploration, whose advice waits for an answer and whose news Mark as read clears', async ({
    page,
}) => {
    // The root server's journal never changes: each write is answered here, and the page's next read carries it.
    let advised: string | null = null
    let read = false
    let marked: unknown = null
    await page.route('**/api/explorations/1', async (route) => {
        const detail = (await (await route.fetch()).json()) as Detail
        if (advised !== null) {
            detail.advice.push({
                message_id: 25,
                at: '2026-10-08T12:29:00Z',
                channel: 'web',
                text: advised,
                answer: null,
            })
        }
        if (read) {
            detail.exploration.unread = false
            detail.digest = { since: 6, version: 6, lines: [] }
        }
        await route.fulfill({ json: detail })
    })
    await page.route('**/api/explorations/1/replies', async (route) => {
        advised = (route.request().postDataJSON() as { body: string }).body
        await route.fulfill({ json: { message_id: 25, answers: null, new: true, running_round: null, spent: false } })
    })
    await page.route('**/api/explorations/1/read', async (route) => {
        read = true
        marked = route.request().postDataJSON()
        await route.fulfill({ json: { version: 6 } })
    })

    await page.goto('tasks/explorations')
    await settled(page)
    await expect(page.getByTestId('explorations').getByRole('listitem')).toHaveCount(5)
    await expect(page.getByTestId('exploration-opening')).toContainText('canopy exploration open')
    const row = page.getByTestId('exploration-1')
    await expect(row).toContainText('new since you last read')
    await row.getByRole('link', { name: 'exploration:1', exact: true }).click()
    await expect(page).toHaveURL(/\/tasks\/explorations\/1$/u)
    await settled(page)

    // What is new since version 5, the brief, and each piece of advice with its answer.
    const news = page.getByTestId('exploration-news')
    await expect(news).toContainText('Leading idea: Declined cards are no longer retried')
    await expect(
        page.getByTestId('exploration-brief').getByRole('heading', { name: 'What we think now' }),
    ).toBeVisible()
    const advice = page.getByTestId('exploration-advice')
    await expect(advice.getByText('not answered yet')).toHaveCount(1)

    await news.getByRole('button', { name: 'Mark as read' }).click()
    await expect(news.getByRole('status')).toHaveText("Version 6 of exploration:1's brief is marked read.")
    // The mark names the version the page showed, so the server refuses one of a version it did not.
    expect(marked).toEqual({ version: 6 })
    await expect(news.getByRole('button', { name: 'Mark as read' })).toHaveCount(0)
    await expect(news.getByRole('listitem')).toHaveCount(0)

    const form = advice.getByRole('form', { name: 'Advice' })
    await form.getByRole('textbox').fill('Compare the week before the release too.')
    await form.getByRole('button', { name: 'Send advice' }).click()
    await expect(form.getByRole('status')).toContainText('Recorded message 25 on exploration:1.')
    const added = advice.getByTestId('advice-25')
    await expect(added).toContainText('Compare the week before the release too.')
    await expect(added).toContainText('not answered yet')
})

test('one that ended since it was read says so, with the mark that takes it off the attention list', async ({
    page,
}) => {
    await page.goto('tasks/explorations/4')
    await settled(page)
    const news = page.getByTestId('exploration-news')
    await expect(news).toContainText('It spent its budget, and its brief is as you last read it.')
    await expect(news.getByRole('button', { name: 'Mark as read' })).toBeVisible()
})

test('the files of a round open without marking the brief read', async ({ page }) => {
    await page.goto('tasks/explorations/1')
    await settled(page)
    const round = page.getByTestId('round-1')
    await round.getByRole('button', { name: 'Show files of round 1' }).click()
    const files = round.getByRole('region', { name: 'Files of round 1' })
    await expect(files).toContainText('1 hidden, 1 not text')
    await expect(files).toContainText('Given (21)')
    await expect(files).toContainText('Reported as used (1)')
    await expect(files).toContainText('funnel/2026-09-weekly.md')
    await expect(files).toContainText('Waiting for a later round (16)')
    await expect(files).toContainText('Too large for a round (1)')
    await round.getByRole('button', { name: 'Hide files of round 1' }).click()
    await expect(files).toBeHidden()
    await expect(page.getByTestId('exploration-news').getByRole('button', { name: 'Mark as read' })).toBeVisible()
})

test('an earlier version of the brief loads when it is opened', async ({ page }) => {
    await page.goto('tasks/explorations/1')
    await settled(page)
    const versions = page.getByTestId('exploration-versions')
    await expect(versions.getByRole('listitem')).toHaveCount(5)
    await versions.getByRole('button', { name: /version 2/u }).click()
    await expect(versions.getByText('The new address form loses mobile shoppers').first()).toBeVisible()
})

test('a new exploration has no brief yet, and one canopy has no record of says so', async ({ page }) => {
    await page.goto('tasks/explorations/5')
    await settled(page)
    await expect(page.getByTestId('exploration-brief')).toContainText('no brief yet')
    await expect(page.getByTestId('exploration-news')).toHaveCount(0)
    await expect(page.getByTestId('exploration-rounds')).toContainText('Drafted a question')
    await page.goto('tasks/explorations/99')
    await expect(page.getByText('canopy has no exploration:99')).toBeVisible()
})

test('a stuck round asks once, with the reason and what each answer would change', async ({ page }) => {
    await page.goto('tasks/explorations/2')
    await settled(page)
    const panel = page.getByRole('region', { name: 'Waiting for your answer' })
    const question =
        'The query plans are not at the path you named for `dumps`. Where are they, or should I go on ' +
        'from the runbooks alone?'
    await expect(panel.getByText('Round 4 asks')).toBeVisible()
    await expect(panel.getByText(question, { exact: true })).toBeVisible()
    await expect(page.getByTestId('exploration-rounds')).not.toContainText(question)
    await expect(panel).toContainText(
        'The runbooks show when the export slows down. Only a plan can show whether the audit join scans ' +
            'the whole table.',
    )
    await expect(panel.getByRole('term')).toHaveText(['I can supply the plans.', 'Use the runbooks alone.'])
    await expect(panel.getByRole('definition')).toHaveText([
        'I can check the join before recommending an index.',
        'I can rank the likely causes and leave the join unconfirmed.',
    ])
    await windowWidth(page, 390)
    const fits = await panel.evaluate((element) => {
        const box = element.getBoundingClientRect()
        return box.left >= 0 && box.right <= window.innerWidth && element.scrollWidth <= element.clientWidth
    })
    expect(fits).toBe(true)
})

test('a finished exploration keeps the question with the reply and result', async ({ page }) => {
    await page.goto('tasks/explorations/3')
    await settled(page)
    await expect(page.getByRole('region', { name: 'Waiting for your answer' })).toHaveCount(0)
    const entry = page.getByTestId('exploration-advice').getByRole('listitem')
    await expect(entry).toContainText('Round 2 asked')
    await expect(entry).toContainText('Where can I check whether the suites also fail when run one at a time?')
    await expect(entry).toContainText('Look at the runs with a single worker in flaky/serial-runs.md.')
    await expect(entry).toContainText('All 40 runs with a single worker passed.')
})

test('a source shows its age and its reminder, and a citation the age of the file', async ({ page }) => {
    await page.goto('tasks/explorations/2')
    await settled(page)
    const sources = page.getByTestId('exploration-sources')
    await expect(sources).toContainText('oldest 42d')
    await expect(sources).toContainText('remind after 30d')
    await expect(page.getByTestId('exploration-brief')).toContainText('export/timings.md, 42d old')
})
