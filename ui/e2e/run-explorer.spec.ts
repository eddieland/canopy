import { expect, test } from '@playwright/test'

import { settled, signIn } from './helpers.ts'

test.beforeEach(async ({ page }) => {
    await signIn(page)
})

test("a count on Health opens the very runs it counted, over the report's own days", async ({ page }) => {
    await page.goto('reports/health')
    await settled(page)
    const implement = page
        .getByTestId('health-kind-workers')
        .getByTestId('health-outcome')
        .filter({ hasText: 'implement' })
    await expect(implement).toContainText('done3blocked1')
    await implement.getByRole('link', { name: 'done 3' }).click()
    await expect(page).toHaveURL(/\/reports\/runs\?.*kind=implement&status=done/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Run explorer')
    await expect(page.locator('main header p')).toHaveText(
        'How runs ended, on Health: 3 implement runs, done, started from Oct 2, 2026 to Oct 8, 2026',
    )
    await expect(page.getByTestId('evidence-total')).toHaveText('3')
    await expect(page.getByTestId(/^evidence-run-/u)).toHaveCount(3)
    await page.getByTestId('evidence-run-39').getByRole('link', { name: 'run:39' }).click()
    await expect(page).toHaveURL(/\/workspace\/runs\/39$/u)
})

test("a kind's failure rate opens its failed runs alone", async ({ page }) => {
    await page.goto('reports/health')
    await settled(page)
    await page.getByTestId('health-kind-workers').getByRole('link', { name: '13%' }).click()
    await expect(page.getByTestId('evidence-total')).toHaveText('1')
    await expect(page.getByTestId('evidence-run-40')).toContainText('ABC-100')
})

test('a filter comes off by its chip, and a status narrows the runs to it', async ({ page }) => {
    await page.goto('reports/runs?from=2026-10-02&to=2026-10-08&kind=implement&label=A+figure')
    await settled(page)
    await expect(page.getByTestId('evidence-total')).toHaveText('5')
    await page.getByRole('link', { name: 'Remove the kind filter' }).click()
    await expect(page.getByTestId('evidence-total')).toHaveText('14')
    // Another set than the figure counted, so the sentence stops naming it.
    await expect(page.locator('main header p')).toHaveText('14 runs, started from Oct 2, 2026 to Oct 8, 2026')
    await page.getByTitle('Only status blocked').click()
    await expect(page.getByTestId(/^evidence-run-/u)).toHaveCount(1)
    await expect(page.getByTestId('evidence-run-42')).toBeVisible()
})

test('an address with one run by its id reads it, however old, and one with no days reads the last 30', async ({
    page,
}) => {
    await page.goto('reports/runs?ids=1')
    await settled(page)
    await expect(page.getByTestId('evidence-run-1')).toBeVisible()
    await expect(page.locator('main header p')).toHaveText('1 run, of the 1 named')
    await page.goto('reports/runs')
    await settled(page)
    await expect(page.locator('main header p')).toHaveText('68 runs, started from Sep 9, 2026 to Oct 8, 2026')
})
