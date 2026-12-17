import { expect, test } from '@playwright/test'

import { settled, signIn } from './helpers.ts'

test.beforeEach(async ({ page }) => {
    await signIn(page)
})

test("the nav opens Trials under Reports, the mock's trial by size, and a ticket opens its page", async ({ page }) => {
    await page.goto('reports')
    await settled(page)
    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Trials', exact: true }).click()
    await expect(page).toHaveURL(/\/reports\/trials$/u)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Trials')
    // The mock's one trial: ABC-103 in its arm, ABC-085 and ABC-091 in its control, and no trial in its config
    // (canopy/serve/mock/trials.py).
    await expect(page.locator('main header p')).toHaveText(
        'trial until 2026-10-31 · 3 tickets drawn, 1 into an arm · no longer in your config',
    )
    await expect(page.getByTestId('trials-line-table').getByTestId('trials-line')).toHaveCount(3)
    await expect(page.getByTestId('trials-size-small')).toContainText('anthropic/claude-sonnet-4-5@high')
    await expect(page.getByTestId('trials-size-large')).toContainText('too few')
    await expect(page.getByTestId('trials-config')).toContainText('no longer names this trial')
    await page.getByTestId('trials-ticket-ABC-103').getByRole('link', { name: 'ABC-103', exact: true }).click()
    await expect(page).toHaveURL(/\/tickets\/ABC-103$/u)
})

test('the reports page has a card for the trial, which opens it', async ({ page }) => {
    await page.goto('reports')
    await settled(page)
    await expect(page.getByTestId('reports-card-trials-line')).toHaveText(
        'trial until 2026-10-31 · 3 tickets drawn, 1 into an arm · no longer in your config',
    )
    await page.getByTestId('reports-card-trials').click()
    await expect(page).toHaveURL(/\/reports\/trials$/u)
})
