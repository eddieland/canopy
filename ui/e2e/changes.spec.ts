import { expect, test } from '@playwright/test'

import { NOW, settled, signIn } from './helpers.ts'

test.beforeEach(async ({ page }) => {
    await page.clock.setFixedTime(NOW)
    await signIn(page)
})

test('a day compares the days on each side of it, and a count opens the very runs it counted', async ({ page }) => {
    await page.goto('reports/changes?at=2026-09-14&days=30')
    await settled(page)
    await expect(
        page.getByText(/figures moved in the 25 days so far from Sep 14, 2026, against the 30 before/u),
    ).toBeVisible()
    await expect(page.getByTestId('changes-compared')).toContainText('This is a comparison, not proof of cause')
    const failed = page.getByTestId('changes-figure').filter({ hasText: 'worker runs that failed' })
    await expect(failed).toContainText('+7 pts')
    await failed.getByRole('link', { name: '37', exact: true }).click()
    await expect(page).toHaveURL(/\/reports\/runs\?from=2026-09-14&to=2026-10-08/u)
    await expect(page.getByTestId('evidence-total')).toHaveText('37')
})

test('the log has what changed, and a day in it opens its own comparison', async ({ page }) => {
    await page.goto('reports/changes')
    await settled(page)
    const day = page.getByLabel('The day to compare around')
    await expect(day).toHaveValue('2026-09-25')
    const newest = page.getByTestId('changes-log-change').first()
    await expect(newest).toContainText('capacity.max_workers went from 2 to 3')
    await newest.getByRole('link', { name: 'Oct 8, 2026' }).click()
    await expect(page).toHaveURL(/\/reports\/changes\?at=2026-10-08$/u)
    await expect(day).toHaveValue('2026-10-08')
    await expect(page.getByText(/in the 1 day so far from Oct 8, 2026/u)).toBeVisible()
    await expect(page.getByTestId('changes-within-change').first()).toContainText('that day')
})
