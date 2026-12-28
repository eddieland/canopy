import { expect, test } from '@playwright/test'

import { NOW } from './helpers.ts'

test.use({ timezoneId: 'America/New_York' })

test.beforeEach(async ({ page }) => {
    await page.clock.setFixedTime(NOW)
})

test('a second return on Work, Tasks and its page can be postponed and started by keyboard', async ({ page }) => {
    const wait = page.getByRole('region', { name: 'Second return for task:8' })
    for (const path of ['work', 'tasks', 'tasks/8']) {
        await page.goto(path)
        await expect(wait).toContainText('Oct 8 09:30 EDT · in 1h')
        await expect(wait).toContainText('Waiting for Rollout 91 to finish')
        await expect(wait).toContainText('Next Compare the error rate')
        await expect(wait).toContainText('23m active and 28m40s setup left')
    }
    await expect(page.getByTestId('task-run-7')).toContainText('$0.38')
    const leg = page.getByTestId('task-run-8')
    await expect(leg).toContainText('$0.12')
    await expect(leg).toContainText(
        'First return. Continued the previous session. The checkout and conversation matched.',
    )
    const start = wait.getByRole('button', { name: 'Start now' })
    await start.focus()
    await page.keyboard.press('Tab')
    await expect(wait.getByRole('button', { name: 'Postpone' })).toBeFocused()
    await page.keyboard.press('Enter')
    await wait.getByLabel('Later time on your clock').fill('2026-10-08T11:30')
    await wait.getByRole('button', { name: 'Save time' }).press('Enter')
    await expect(wait).toContainText('11:30 EDT · in 3h')
    await start.press('Enter')
    // The mock server's clock is 12:00 UTC. Only a live tick can start the run.
    await expect(wait).toContainText('08:00 EDT · 30m late')
    await expect(page.getByTestId('task-actions').getByRole('button', { name: 'Stop now' })).toHaveCount(0)
})

test.describe('Check-ins on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true })

    test('the first return fits and can be postponed and cancelled by touch', async ({ page }) => {
        await page.goto('work')
        const wait = page.getByRole('region', { name: 'First return for task:9' })
        await expect(wait).toContainText('in 30m')
        for (const name of ['Start now', 'Postpone', 'Cancel check-in']) {
            const button = wait.getByRole('button', { name })
            await expect(button).toBeVisible()
            expect(await button.evaluate((element) => element.getBoundingClientRect().height)).toBeGreaterThanOrEqual(
                44,
            )
        }
        await wait.getByRole('button', { name: 'Postpone' }).tap()
        const fits = await wait.evaluate((element) => {
            const box = element.getBoundingClientRect()
            return box.left >= 0 && box.right <= window.innerWidth && element.scrollWidth <= element.clientWidth
        })
        expect(fits).toBe(true)
        await wait.getByRole('button', { name: 'Save time' }).tap()
        await expect(wait).toContainText('10:00 EDT · in 1h30m')
        await page.goto('tasks')
        await wait.getByRole('button', { name: 'Cancel check-in' }).tap()
        await wait.getByRole('button', { name: 'Confirm cancellation' }).tap()
        await expect(wait).toHaveCount(0)
        await page.goto('tasks/9')
        await expect(wait).toContainText('cancelled. You can still reply.')
        await expect(wait.getByRole('button')).toHaveCount(0)
        await expect(page.getByRole('form', { name: 'Reply' })).toBeVisible()
    })
})
