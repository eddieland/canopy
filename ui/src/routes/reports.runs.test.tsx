import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { keys } from '@/api/queries'
import type { ReportRun, ReportRuns } from '@/api/types'
import { evidenceOf, pageOf, runsQuery } from '@/lib/evidence'

import { Route } from './reports.runs'

afterEach(() => {
    cleanup()
})

function run(over: Partial<ReportRun> & { id: number }): ReportRun {
    return {
        ticket_key: 'PROJ-1',
        ticket_title: 'Fix the login page',
        kind: 'implement',
        reasons: [],
        status: 'done',
        state: 'done',
        repos: ['web'],
        model: null,
        models: { status: 'found', models: [{ model: 'a/one', replies: 3, cost_usd: 1 }], error: null },
        started_at: '2026-10-08T10:00:00Z',
        minutes: 24.6,
        cost_usd: 1.5,
        ...over,
    }
}

// Twelve runs, eleven of them ended, two of those failed, and the newest three listed.
const FOUND: ReportRuns = {
    first: '2026-10-02',
    last: '2026-10-08',
    total: 12,
    priced: 11,
    cost_usd: 14.25,
    by_status: [
        { status: 'running', state: 'running', failed: false, runs: 1, cost_usd: null },
        { status: 'done', state: 'done', failed: false, runs: 9, cost_usd: 12 },
        { status: 'timeout', state: 'failed', failed: true, runs: 2, cost_usd: 2.25 },
    ],
    by_kind: [
        { kind: 'implement', runs: 8, failed: 1, cost_usd: 10 },
        { kind: 'resume', runs: 4, failed: 1, cost_usd: 4.25 },
    ],
    limit: 200,
    offset: 0,
    runs: [
        run({
            id: 9,
            kind: 'resume',
            reasons: ['ci'],
            status: 'running',
            state: 'running',
            minutes: null,
            cost_usd: null,
        }),
        run({ id: 8, status: 'timeout', state: 'failed', repos: [], ticket_title: null }),
        run({ id: 7 }),
    ],
}

/** The run explorer at `/reports/runs` with `search`, its runs already read as `found`. */
async function renderPage(search: string, found: ReportRuns) {
    // Nothing reads the server: the runs are the ones set here, and every other query stays off.
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } })
    const root = createRootRoute()
    const page = Route.update({ id: '/reports/runs', path: '/reports/runs', getParentRoute: () => root } as never)
    const router = createRouter({
        routeTree: root.addChildren([page]),
        history: createMemoryHistory({ initialEntries: [`/reports/runs${search}`] }),
    })
    await router.load()
    const raw = { ...router.state.location.search } as Record<string, unknown>
    client.setQueryData(keys.reportRuns(runsQuery(evidenceOf(raw), pageOf(raw))), found)
    render(
        <QueryClientProvider client={client}>
            <RouterProvider router={router as AnyRouter} />
        </QueryClientProvider>,
    )
}

// What a link's address asks for.
function asks(link: HTMLElement): Record<string, string> {
    return Object.fromEntries(new URL(link.getAttribute('href') ?? '', 'http://canopy.test').searchParams)
}

const WEEK = 'from=2026-10-02&to=2026-10-08'

describe('the run explorer', () => {
    it('says which runs these are, in one sentence, and totals the whole match', async () => {
        await renderPage(`?${WEEK}&label=How+runs+ended`, FOUND)
        expect(await screen.findByText('How runs ended: 12 runs, started from Oct 2, 2026 to Oct 8, 2026')).toBeTruthy()
        expect(screen.getByTestId('evidence-total').textContent).toBe('12')
        expect(screen.getByTestId('evidence-failed').textContent).toBe('2')
        // Of the eleven that ended.
        expect(screen.getByTestId('evidence-rate').textContent).toBe('18%')
        expect(screen.getByTestId('evidence-cost').textContent).toBe('$14.25')
    })

    it('says a rate of few runs is too few to say', async () => {
        await renderPage(`?${WEEK}`, { ...FOUND, total: 10 })
        expect((await screen.findByTestId('evidence-rate')).textContent).toBe('too few to say (9)')
    })

    it('gives no failure rate to runs filtered by how they ended, whose rate would only echo the filter', async () => {
        await renderPage(`?${WEEK}&status=timeout`, FOUND)
        expect((await screen.findByTestId('evidence-failed')).textContent).toBe('2')
        expect(screen.queryByTestId('evidence-rate')).toBeNull()
    })

    it("lists each run with its ticket, and a dash for what the journal doesn't say", async () => {
        await renderPage(`?${WEEK}`, FOUND)
        const failed = await screen.findByTestId('evidence-run-8')
        expect(within(failed).getByRole('link', { name: 'run:8' })).toBeTruthy()
        expect(within(failed).getByRole('link', { name: 'PROJ-1' })).toBeTruthy()
        expect([...failed.children].map((cell) => cell.textContent).slice(4, 9)).toEqual([
            'untitled',
            '–',
            'one',
            '25m',
            '$1.50',
        ])
        expect(screen.getByTestId('evidence-run-9').textContent).toContain('resumeci')
    })

    it('takes a filter off by its chip, and narrows by a status or a kind', async () => {
        await renderPage(`?${WEEK}&kind=implement,resume&repo=web&label=x`, FOUND)
        const week = { from: '2026-10-02', to: '2026-10-08' }
        expect(asks(await screen.findByRole('link', { name: 'Remove the kind filter' }))).toEqual({
            ...week,
            repo: 'web',
        })
        expect(asks(screen.getByRole('link', { name: 'Remove the started filter' }))).toEqual({
            kind: 'implement,resume',
            repo: 'web',
        })
        expect(asks(screen.getByTitle('Only status timeout'))).toEqual({
            ...week,
            kind: 'implement,resume',
            repo: 'web',
            status: 'timeout',
        })
        expect(asks(screen.getByTitle('Only kind resume'))).toEqual({ ...week, kind: 'resume', repo: 'web' })
    })

    it('steps through the pages, the figure still named', async () => {
        await renderPage(`?${WEEK}&label=x&page=2`, { ...FOUND, total: 450, offset: 200 })
        expect((await screen.findByTestId('evidence-range')).textContent).toBe('201–203 of 450')
        expect(asks(screen.getByRole('link', { name: 'Newer runs' }))).toEqual({
            from: '2026-10-02',
            to: '2026-10-08',
            label: 'x',
        })
        expect(asks(screen.getByRole('link', { name: 'Older runs' }))['page']).toBe('3')
    })

    it('says so when nothing matches, and when the days end before they start', async () => {
        const none = { ...FOUND, total: 0, priced: 0, cost_usd: null, by_status: [], by_kind: [], runs: [] }
        await renderPage(`?${WEEK}&status=crashed`, none)
        expect(await screen.findByText('no worker or plan run passes these filters')).toBeTruthy()
        cleanup()
        await renderPage('?from=2026-10-08&to=2026-10-02', none)
        expect(await screen.findByText('no run: the days end before they start')).toBeTruthy()
    })
})
