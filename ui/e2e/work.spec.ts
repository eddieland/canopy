import { expect, test } from '@playwright/test'

import { NOW, settled, signIn } from './helpers.ts'

test.beforeEach(async ({ page }) => {
    // A failure is new for a week, and a ticket stands still after one, so the clock stays in the mock's week.
    await page.clock.setFixedTime(NOW)
    await signIn(page)
})

test('Work lists every kind by whose move it is, and a kind chip keeps one', async ({ page }) => {
    await page.goto('work')
    await settled(page)
    await expect(page.getByTestId('work').getByRole('heading')).toHaveText([
        'Failed, not opened yet1',
        /^Waiting on you\d+$/u,
        /^Standing still\d+nothing has moved for a week$/u,
        /^Also open\d+$/u,
        /^Ended\d+$/u,
    ])
    await expect(page.getByTestId('work-row-ABC-100')).toContainText('fix')
    await expect(page.getByTestId('work-row-task:4')).toContainText('answer')
    await expect(page.getByTestId('work-row-epic:2')).toContainText('approve plan')

    await page
        .getByRole('navigation', { name: 'Filter by kind' })
        .getByRole('link', { name: /^epics/u })
        .click()
    await expect(page).toHaveURL(/\/work\?kind=epic$/u)
    await expect(page.getByTestId('work-row-epic:2')).toBeVisible()
    await expect(page.getByTestId(/^work-row-(?!epic:)/u)).toHaveCount(0)
    // Only the chip chosen is the current page to a screen reader.
    await expect(page.getByRole('navigation', { name: 'Filter by kind' }).locator('[aria-current=page]')).toHaveText(
        /^epics/u,
    )
})

test('opening a failed task takes it off the top of Work and out of the nav count', async ({ page }) => {
    await page.goto('work')
    await settled(page)
    const work = page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /^Work(?!space|trees)/u })
    await expect(work).toHaveAccessibleName(/1 failed, not opened yet/u)
    await expect(page.getByTestId('work-row-task:2')).toHaveAttribute('data-group', 'failed')
    await page.getByTestId('work').getByRole('link', { name: 'task:2', exact: true }).click()
    await expect(page).toHaveURL(/\/tasks\/2$/u)
    await expect(work).not.toHaveAccessibleName(/failed/u)
    await page.goBack()
    await expect(page.getByTestId('work-group-failed')).toHaveCount(0)
    await expect(page.getByTestId('work-row-task:2')).toHaveAttribute('data-group', 'ended')
})

test('All ended opens the whole group, and Show every group comes back', async ({ page }) => {
    await page.goto('work')
    await settled(page)
    const list = page.getByTestId('work')
    await list.getByRole('link', { name: /^All \d+ ended$/u }).click()
    await expect(page).toHaveURL(/\/work\?show=ended$/u)
    await expect(list.getByRole('heading')).toHaveCount(1)
    await expect(list.getByRole('link', { name: /^All \d+ ended$/u })).toHaveCount(0)
    await list.getByRole('link', { name: 'Show every group' }).click()
    await expect(page).toHaveURL(/\/work$/u)
    await expect(page.getByTestId('work-group-waiting')).toBeVisible()
})
