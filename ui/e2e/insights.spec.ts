import { expect, test } from '@playwright/test'

import { NOW, settled, signIn } from './helpers.ts'

test.beforeEach(async ({ page }) => {
    await page.clock.setFixedTime(NOW)
    await signIn(page)
})

test('Reports opens on what changed, and a count opens the very runs it counted', async ({ page }) => {
    await page.goto('reports')
    await settled(page)
    const findings = page.getByTestId('reports-changed-finding')
    await expect(findings).toHaveCount(5)
    await expect(page.getByTestId('reports-changed-line')).toHaveText(
        '5 of 15 figures moved over 30 days against the 120 before · 2 have too few samples',
    )
    const ci = findings.filter({ hasText: 'Tickets resumed for CI' })
    await expect(ci).toContainText('worse')
    await expect(ci).toContainText('Tickets resumed for CI rose to 67% in 30 days, from 17% in the 120 before')
    await ci.getByRole('link', { name: '10', exact: true }).click()
    await expect(page).toHaveURL(/\/reports\/runs\?.*ids=/u)
    await expect(page.getByTestId('evidence-total')).toHaveText('10')
})

test('a new failure opens the runs that ended in it', async ({ page }) => {
    await page.goto('reports')
    await settled(page)
    const found = page.getByTestId('reports-changed-finding').filter({ hasText: 'A new failure' })
    await expect(found).toContainText('pre-receive hook declined')
    await found.getByRole('link', { name: '3', exact: true }).click()
    await expect(page.getByTestId('evidence-total')).toHaveText('3')
    await expect(page.getByTestId(/^evidence-run-/u)).toHaveCount(3)
})

test('shorter windows with too little to say it, and every figure read is a press away', async ({ page }) => {
    await page.goto('reports')
    await settled(page)
    const panel = page.getByTestId('reports-changed')
    await panel.getByTestId('reports-changed-window-14').click()
    await expect(page).toHaveURL(/\/reports\?days=14$/u)
    await expect(panel).toContainText('Too few to say: 11 of 14 figures')
    await panel.getByTestId('reports-changed-window-7').click()
    await expect(panel).toContainText('Too few to say: 12 of 13 figures')
    await expect(page.getByTestId('reports-changed-finding')).toHaveCount(0)
    await panel.getByTestId('reports-changed-checked').click()
    await expect(page.getByTestId('reports-changed-figure')).toHaveCount(13)
})
