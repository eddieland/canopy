import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { keys } from '@/api/queries'
import type { ChangesReport, ComparisonReport, Insight, InsightDays, SetupChange } from '@/api/types'

import { Route } from './reports.changes'

afterEach(() => {
    cleanup()
})

const RUNS = { kinds: [], statuses: [], reason: null }

// The workers' failed share, up from 1 of 100 runs to 8 of 20, each count with the runs behind it.
const FAILED: Insight = {
    metric: 'failed',
    verdict: 'moved',
    kind: null,
    reason: null,
    status: null,
    note: null,
    good: false,
    score: 3,
    before: {
        n: 100,
        value: 0.01,
        hits: 1,
        counted: { ...RUNS, total: 1, ids: [7] },
        of: { ...RUNS, total: 100, ids: null },
    },
    after: {
        n: 20,
        value: 0.4,
        hits: 8,
        counted: { ...RUNS, total: 8, ids: null, statuses: ['failed'] },
        of: { ...RUNS, total: 20, ids: null },
    },
}
// A median with 3 questions after: too few to say.
const THIN: Insight = {
    ...FAILED,
    metric: 'answer_wait',
    verdict: 'thin',
    good: null,
    before: { n: 12, value: 2, hits: null, counted: null, of: { ...RUNS, total: 12, ids: null } },
    after: { n: 3, value: null, hits: null, counted: null, of: null },
}

function change(over: Partial<SetupChange> & Pick<SetupChange, 'day'>): SetupChange {
    return {
        kind: 'settings',
        at: `${over.day}T11:00:00Z`,
        tick_id: 2,
        settings: [{ key: 'capacity.max_workers', before: '2', after: '3' }],
        before: null,
        after: null,
        ...over,
    }
}

const LOG: ChangesReport = {
    window: { first: '2025-10-09', last: '2026-10-08' },
    total: 2,
    changes: [change({ day: '2026-10-06' }), change({ day: '2026-09-24' })],
}

function comparison(over: Partial<ComparisonReport> = {}): ComparisonReport {
    return {
        at: '2026-09-24',
        picked: false,
        days: 14,
        days_after: 14,
        before: { first: '2026-09-10', last: '2026-09-23' },
        after: { first: '2026-09-24', last: '2026-10-07' },
        figures: [FAILED, THIN],
        total: 2,
        changes: LOG.changes,
        ...over,
    }
}

/** The page at `search`, with the log and the comparisons `read` holds already read. */
async function renderPage(
    search: string,
    read: readonly [at: string | undefined, days: InsightDays, report: ComparisonReport][],
    log: ChangesReport = LOG,
) {
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } })
    client.setQueryData(keys.reportChanges, log)
    for (const [at, days, report] of read) {
        client.setQueryData(keys.reportComparison(at, days), report)
    }
    const root = createRootRoute()
    const page = Route.update({ id: '/reports/changes', path: '/reports/changes', getParentRoute: () => root } as never)
    const router = createRouter({
        routeTree: root.addChildren([page as never]),
        history: createMemoryHistory({ initialEntries: [`/reports/changes${search}`] }),
    })
    await router.load()
    render(
        <QueryClientProvider client={client}>
            <RouterProvider router={router as AnyRouter} />
        </QueryClientProvider>,
    )
    return router
}

const field = () => screen.getByLabelText<HTMLInputElement>('The day to compare around')

describe('the changes page', () => {
    it('opens on the day the server picks, says what moved, and that it is no proof', async () => {
        await renderPage('', [[undefined, 14, comparison()]])
        expect(await screen.findByText(/^1 of 2 figures moved in the 14 days from Sep 24, 2026/u)).toBeTruthy()
        expect(field().value).toBe('2026-09-24')
        expect(screen.getByTestId('changes-moved').textContent).toBe(
            'Worker runs that failed rose to 40% in 14 days, from 1% in the 14 before',
        )
        expect(screen.getByText(/comparison, not proof of cause/u)).toBeTruthy()
        const [failed, waited] = screen.getAllByTestId('changes-figure')
        expect(failed?.textContent).toContain('+39 pts')
        expect(waited?.textContent).toContain('too few to say')
        // Every count opens its runs, those of the side it is on.
        const counts = within(failed as HTMLElement).getAllByRole('link')
        expect(counts.map((link) => link.textContent)).toEqual(['1', '100', '8', '20'])
        const hrefs = counts.map((link) => decodeURIComponent(link.getAttribute('href') ?? ''))
        expect(hrefs[0]).toContain('ids=7')
        expect(hrefs[2]).toContain('from=2026-09-24&to=2026-10-07&status=failed')
        expect(hrefs[2]).toContain('on+Changes')
    })

    it('says which side of the day each change is on, and links each in the log to its own comparison', async () => {
        const router = await renderPage('?days=30', [
            [undefined, 30, comparison({ days: 30 })],
            ['2026-10-06', 30, comparison({ at: '2026-10-06', days: 30, days_after: 3 })],
        ])
        const sides = await screen.findAllByTestId('changes-within-change')
        expect(sides.map((row) => row.lastElementChild?.textContent)).toEqual(['after', 'that day'])
        const [newest] = screen.getAllByTestId('changes-log-change')
        expect(newest?.textContent).toContain('capacity.max_workers went from 2 to 3')
        fireEvent.click(within(newest as HTMLElement).getByRole('link', { name: 'Oct 6, 2026' }))
        await waitFor(() => {
            expect(router.state.location.search).toEqual({ at: '2026-10-06', days: 30 })
        })
        expect(field().value).toBe('2026-10-06')
        expect(await screen.findByText(/in the 3 days so far from Oct 6, 2026, against the 30 before/u)).toBeTruthy()
    })

    it('takes a whole day typed, keeps it with another window, and lets it go', async () => {
        const router = await renderPage('', [[undefined, 14, comparison()]])
        await screen.findByTestId('changes-moved')
        fireEvent.change(field(), { target: { value: '0002-09-01' } })
        expect(router.state.location.search).toEqual({})
        fireEvent.change(field(), { target: { value: '2026-09-01' } })
        await waitFor(() => {
            expect(router.state.location.search).toEqual({ at: '2026-09-01' })
        })
        fireEvent.click(screen.getByTestId('changes-window-30'))
        await waitFor(() => {
            expect(router.state.location.search).toEqual({ at: '2026-09-01', days: 30 })
        })
        fireEvent.click(screen.getByRole('button', { name: 'Compare around the newest change' }))
        await waitFor(() => {
            expect(router.state.location.search).toEqual({ days: 30 })
        })
    })

    it('says nothing moved, and that nothing changed, rather than an empty table', async () => {
        const quiet = comparison({ figures: [{ ...FAILED, verdict: 'steady', good: null }], total: 0, changes: [] })
        await renderPage('', [[undefined, 14, quiet]], { ...LOG, total: 0, changes: [] })
        expect(
            await screen.findByText(
                '1 of 1 figure could be compared, and it did not move by more than chance would move it.',
            ),
        ).toBeTruthy()
        expect(screen.getByText('no change on record from Sep 10, 2026 to Oct 7, 2026')).toBeTruthy()
        expect(screen.queryByTestId('changes-log-table')).toBeNull()
    })
})
