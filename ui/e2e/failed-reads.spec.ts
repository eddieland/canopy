import { expect, test } from '@playwright/test'

import { signIn } from './helpers.ts'

// A page whose read fails says so, with a way to read again, in place of the skeleton, rather than shimmer as if the
// read were still coming (ui/DESIGN.md, Primitives, PanelLoading). Each case: the page, the read that fails, and a
// glob for it that matches nothing else the page reads.
const PAGES = [
    { page: 'plan-editor', read: '**/api/meta' },
    { page: 'workspace/runs/39', read: '**/api/runs/39' },
    { page: 'tickets/ABC-102', read: '**/api/tickets/ABC-102' },
    { page: 'tickets/ABC-105/plan', read: '**/api/tickets/ABC-105/plans' },
    { page: 'workspace/ticks/2', read: '**/api/ticks/2' },
    { page: 'chores/deps', read: '**/api/chores/deps' },
    { page: 'pull-requests/reviews/4', read: '**/api/reviews/4' },
    { page: 'reports', read: '**/api/reports/monthly*' },
    { page: 'reports/spend', read: '**/api/spend/breakdown*' },
    { page: 'reports/checklist', read: '**/api/reports/checklist*' },
    { page: 'reports/skills', read: '**/api/reports/skills*' },
    { page: 'reports/tools', read: '**/api/reports/tools*' },
    { page: 'reports/runs', read: '**/api/reports/runs*' },
    { page: 'reports/changes', read: '**/api/reports/compare*' },
    { page: 'search?q=web', read: '**/api/search*' },
    { page: 'workspace/worktrees', read: '**/api/worktrees' },
    { page: 'workspace/checklists', read: '**/api/checklists' },
    { page: 'workspace/sessions', read: '**/api/sessions*' },
] as const

test.beforeEach(async ({ page }) => {
    await signIn(page)
})

for (const { page: path, read } of PAGES) {
    test(`${path} says its read failed, and reads again`, async ({ page }) => {
        let failing = true
        await page.route(read, async (route) => {
            await (failing ? route.fulfill({ status: 500, json: { detail: 'database is locked' } }) : route.fallback())
        })
        await page.goto(path)
        const failed = page.getByTestId('panel-failed')
        await expect(failed.getByRole('alert')).toHaveText(
            'could not read it: the server answered 500: database is locked',
        )
        await expect(page.getByTestId('panel-skeleton')).toHaveCount(0)
        failing = false
        await failed.getByRole('button', { name: 'Read again' }).click()
        await expect(failed).toHaveCount(0)
    })
}

test('a read that gets no answer says canopy did not answer, and what serves the page', async ({ page }) => {
    await page.route('**/api/runs/39', (route) => route.abort())
    await page.goto('workspace/runs/39')
    await expect(page.getByTestId('panel-failed').getByRole('alert')).toContainText('canopy did not answer')
    await expect(page.getByTestId('panel-failed').getByRole('alert')).toContainText('canopy loop')
})

test('the attention list says its read failed while the stream sends it nothing, and reads again', async ({ page }) => {
    // The stream sends the list too, so only with it down does a failed read leave the list unread.
    await page.route('**/api/events', (route) => route.abort())
    let failing = true
    await page.route('**/api/attention', async (route) => {
        await (failing ? route.fulfill({ status: 500, json: { detail: 'database is locked' } }) : route.fallback())
    })
    await page.goto('attention')
    const failed = page.getByTestId('attention-list').getByTestId('panel-failed')
    await expect(failed.getByRole('alert')).toHaveText('could not read it: the server answered 500: database is locked')
    await expect(page.getByTestId('panel-skeleton')).toHaveCount(0)
    failing = false
    await failed.getByRole('button', { name: 'Read again' }).click()
    await expect(page.getByTestId('attention-list').getByRole('link').first()).toBeVisible()
})

test("an attention item's pane says its read got no answer, rather than shimmer on", async ({ page }) => {
    await page.route('**/api/chores/deps', (route) => route.abort())
    await page.goto('attention')
    await page.getByTestId('attention-list').getByRole('link').filter({ hasText: 'lodash-advisory' }).click()
    const detail = page.getByTestId('attention-detail')
    await expect(detail.getByTestId('panel-failed').getByRole('alert')).toContainText('canopy did not answer')
    await expect(detail.getByTestId('panel-skeleton')).toHaveCount(0)
})

test("a failed read's notice keeps the skeleton's height, so nothing moves", async ({ page }) => {
    await page.goto('workspace/runs/39')
    let release: (() => void) | undefined
    const held = new Promise<void>((resolve) => {
        release = resolve
    })
    await page.route('**/api/runs/41', async (route) => {
        await held
        await route.fulfill({ status: 500, json: { detail: 'database is locked' } })
    })
    await page.goto('workspace/runs/41')
    const pending = await page.getByTestId('panel-skeleton').boundingBox()
    release?.()
    const failed = await page.getByTestId('panel-failed').boundingBox()
    // Within a pixel: layout rounds the same height to a hair either side of it.
    expect(failed?.height).toBeCloseTo(pending?.height ?? 0, 0)
})

test('the worktrees with no pool at all say how to make them', async ({ page }) => {
    await page.route('**/api/worktrees', (route) => route.fulfill({ json: [] }))
    await page.goto('workspace/worktrees')
    await expect(page.getByTestId('pools')).toContainText('no pools yet: canopy workspace sync makes one for each')
})
