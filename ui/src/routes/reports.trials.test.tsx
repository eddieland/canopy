import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { keys } from '@/api/queries'
import type { TrialsReport } from '@/api/types'
import { tipOf } from '@/test-utils'

import { Route } from './reports.trials'

afterEach(() => {
    cleanup()
})

const UNTIL = '2026-12-31'
const EARLIER = '2026-10-31'
const STRONG = 'acme/strong@high'

// A trial still drawing: small plans in the control and its arm, the arm with a failed run and a run of no known
// cost, and a large plan in the control alone. An earlier trial drew one ticket.
const REPORT: TrialsReport = {
    until: UNTIL,
    trials: [
        {
            until: UNTIL,
            tickets: 16,
            in_arms: 4,
            arms: 1,
            first_drawn_at: '2026-12-01T09:00:00Z',
            last_drawn_at: '2026-12-16T09:00:00Z',
        },
        {
            until: EARLIER,
            tickets: 1,
            in_arms: 1,
            arms: 1,
            first_drawn_at: '2026-10-08T09:00:00Z',
            last_drawn_at: '2026-10-08T09:00:00Z',
        },
    ],
    configured: { until: UNTIL, arms: [STRONG], share: 0.25, ended: false },
    too_few_under: 10,
    lines: [
        {
            size: 'small',
            arm: null,
            tickets: 10,
            runs: 14,
            resumes: 4,
            failed: 0,
            cost_usd: 21,
            uncosted_tickets: 0,
            too_few: false,
        },
        {
            size: 'small',
            arm: STRONG,
            tickets: 4,
            runs: 5,
            resumes: 1,
            failed: 1,
            cost_usd: 13,
            uncosted_tickets: 1,
            too_few: true,
        },
        {
            size: 'large',
            arm: null,
            tickets: 2,
            runs: 0,
            resumes: 0,
            failed: 0,
            cost_usd: 0,
            uncosted_tickets: 0,
            too_few: true,
        },
    ],
    tickets: [
        {
            ticket_key: 'PROJ-9',
            size: 'large',
            arm: null,
            drawn_at: '2026-12-16T09:00:00Z',
            runs: 0,
            resumes: 0,
            failed: 0,
            cost_usd: 0,
            uncosted: false,
        },
        {
            ticket_key: 'PROJ-4',
            size: 'small',
            arm: STRONG,
            drawn_at: '2026-12-02T09:00:00Z',
            runs: 2,
            resumes: 1,
            failed: 1,
            cost_usd: 4.5,
            uncosted: true,
        },
    ],
}

/** The trials page at `path`, its report already read as `report` under the trial `until` names. */
async function renderPage(report: TrialsReport = REPORT, path = '/reports/trials', until?: string) {
    // Nothing reads the server: the report is the one set here.
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } })
    client.setQueryData(keys.trialsReport(until), report)
    const root = createRootRoute()
    const page = Route.update({ id: '/reports/trials', path: '/reports/trials', getParentRoute: () => root } as never)
    const router = createRouter({
        routeTree: root.addChildren([page]),
        history: createMemoryHistory({ initialEntries: [path] }),
    })
    await router.load()
    render(
        <QueryClientProvider client={client}>
            <RouterProvider router={router as AnyRouter} />
        </QueryClientProvider>,
    )
    return router
}

// A table's rows as their cells' text.
function cells(table: HTMLElement): string[][] {
    return within(table)
        .getAllByTestId('trials-line')
        .map((row) =>
            within(row)
                .getAllByRole('cell')
                .map((cell) => cell.textContent),
        )
}

describe('the trials page', () => {
    it('reads each arm against the control of its size, in the rates the command prints', async () => {
        await renderPage()
        expect((await screen.findByRole('heading', { level: 1 })).textContent).toBe('Trials')
        expect(screen.getByText(`trial until ${UNTIL} · 2 tickets drawn, 1 into an arm · still drawing`)).toBeTruthy()
        const table = screen.getByTestId('trials-line-table')
        // Each size heads its lines: the control first, then its arm.
        expect(within(screen.getByTestId('trials-size-small')).getAllByTestId('trials-line')).toHaveLength(2)
        expect(within(screen.getByTestId('trials-size-large')).getAllByTestId('trials-line')).toHaveLength(1)
        expect(cells(table)).toEqual([
            ['10', '1.4', '0.4', '0%', '$2.10', ''],
            ['4', '1.3', '0.3', '20%', '$3.25', 'too few'],
            // No run yet: nothing to divide by but the tickets.
            ['2', '0.0', '0.0', '–', '$0.00', 'too few'],
        ])
        expect(
            within(table)
                .getAllByTestId('trials-line')
                .map((row) => within(row).getByRole('rowheader').textContent),
        ).toEqual(['control', STRONG, 'control'])
        expect(tipOf(within(table).getAllByText('control')[0] as HTMLElement)).toContain('without the trial')
        expect(screen.getByTestId('trials-config').textContent).toBe(
            `runtime.trials.worker draws 25% of tickets into 1 arm until ${UNTIL}.`,
        )
        expect(screen.getByTestId('trials-limits').textContent).toContain('Under 10 tickets')
    })

    it('lists each ticket drawn, the newest first, a link to its page, with no cost before a run', async () => {
        await renderPage()
        const rows = within(await screen.findByTestId('trials-ticket-table'))
            .getAllByRole('row')
            .slice(1)
        expect(rows.map((row) => row.dataset.testid)).toEqual(['trials-ticket-PROJ-9', 'trials-ticket-PROJ-4'])
        const [waiting, ran] = rows as [HTMLElement, HTMLElement]
        expect(within(waiting).getByRole('link', { name: /PROJ-9/u })).toBeTruthy()
        expect(
            within(waiting)
                .getAllByRole('cell')
                .slice(0, 6)
                .map((cell) => cell.textContent),
        ).toEqual(['large', 'control', '0', '0', '–', '–'])
        expect(
            within(ran)
                .getAllByRole('cell')
                .slice(0, 6)
                .map((cell) => cell.textContent),
        ).toEqual(['small', STRONG, '2', '1', '1', '$4.50'])
    })

    it('offers each trial by its last day once there are several, the newest with no search', async () => {
        const router = await renderPage()
        const toggle = await screen.findByRole('radiogroup', { name: 'Trial, by its last day' })
        expect(within(toggle).getByTestId(`trials-trial-${UNTIL}`).dataset.state).toBe('on')
        fireEvent.click(within(toggle).getByTestId(`trials-trial-${EARLIER}`))
        await waitFor(() => {
            expect(router.state.location.search).toEqual({ until: EARLIER })
        })
    })

    it('offers no toggle for one trial, and says a trial the config names no more keeps its draws', async () => {
        const [only] = REPORT.trials
        await renderPage({ ...REPORT, trials: only === undefined ? [] : [only], configured: null })
        expect((await screen.findByTestId('trials-config')).textContent).toContain('no longer names this trial')
        expect(screen.queryByRole('radiogroup', { name: 'Trial, by its last day' })).toBeNull()
    })

    it('says so when no trial has drawn a ticket, and when the trial named drew none', async () => {
        await renderPage({ ...REPORT, until: null, trials: [], configured: null, lines: [], tickets: [] })
        expect(await screen.findByText(/no model trial has drawn a ticket yet/u)).toBeTruthy()
        expect(screen.getByText('no ticket drawn')).toBeTruthy()
        cleanup()
        const none = '2026-01-01'
        await renderPage({ ...REPORT, until: none, lines: [], tickets: [] }, `/reports/trials?until=${none}`, none)
        expect(await screen.findByText(`no ticket was drawn into a trial ending ${none}`)).toBeTruthy()
    })
})
