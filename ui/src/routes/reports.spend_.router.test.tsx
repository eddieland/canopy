import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { keys } from '@/api/queries'
import type { SpendBreakdownRange } from '@/api/queries'
import type { SpendKind, SpendModel, SpendRouter } from '@/api/types'

import { Route } from './reports.spend_.router'

afterEach(() => {
    cleanup()
})

// What a kind's runs that asked for `asked` spent on `model`, as the server lists it.
function served(kind: SpendKind, model: string, asked: string, runs: number, cost: number, failed: number): SpendModel {
    return {
        kind,
        model,
        asked,
        runs,
        replies: runs,
        cost_usd: cost,
        ended: runs,
        failed,
        unread: false,
        workspace_runs: null,
        workspace_cost_usd: null,
    }
}

// A router at two variants over 30 days: at high a run sent on to two models, at none a run and a review's.
const FOUND: SpendRouter = {
    router: 'acme/auto',
    since: '2026-09-09T00:00:00Z',
    days: 30,
    hours: null,
    asked: [
        { kind: 'workers', asked: 'acme/auto@high', runs: 1, replies: 9, cost_usd: 6, ended: 1, failed: 1 },
        { kind: 'workers', asked: 'acme/auto', runs: 1, replies: 2, cost_usd: 1, ended: 1, failed: 0 },
        { kind: 'reviews', asked: 'acme/auto', runs: 1, replies: 1, cost_usd: 0.5, ended: 1, failed: 0 },
    ],
    models: [
        served('workers', 'acme/big', 'acme/auto@high', 1, 4.5, 1),
        served('workers', 'acme/small', 'acme/auto@high', 1, 1.5, 1),
        served('workers', 'acme/small', 'acme/auto', 1, 1, 0),
        served('reviews', 'acme/small', 'acme/auto', 1, 0.5, 0),
    ],
    per_day: [
        {
            day: '2026-10-07',
            start: '2026-10-07T00:00:00Z',
            sent: [
                { kind: 'workers', model: 'acme/big', runs: 1, cost_usd: 4.5 },
                { kind: 'workers', model: 'acme/small', runs: 1, cost_usd: 1.5 },
            ],
        },
        {
            day: '2026-10-08',
            start: '2026-10-08T00:00:00Z',
            sent: [
                { kind: 'workers', model: 'acme/small', runs: 1, cost_usd: 1 },
                { kind: 'reviews', model: 'acme/small', runs: 1, cost_usd: 0.5 },
            ],
        },
    ],
}

const MONTH: SpendBreakdownRange = { days: 30 }

/** The router's page at `path`, with `found` already read for `range`; the router, to see where it goes. */
async function renderPage(path: string, found?: SpendRouter, range: SpendBreakdownRange = MONTH) {
    // Nothing reads the server: the read is the one set here, and every other query stays off.
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } })
    if (found !== undefined) {
        client.setQueryData(keys.spendRouter(found.router, range), found)
    }
    const root = createRootRoute()
    const page = Route.update({
        id: '/reports/spend_/router',
        path: '/reports/spend/router',
        getParentRoute: () => root,
    } as never)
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

function cellsOf(row: HTMLElement): (string | null)[] {
    return within(row)
        .getAllByRole('cell')
        .map((cell) => cell.textContent)
        .filter((text) => text !== '')
}

describe('a router’s page', () => {
    it('says what its runs spent, then each variant over the models that served it', async () => {
        await renderPage('/reports/spend/router?router=acme%2Fauto%40high&days=30', FOUND)
        // A variant in the address reads as the router alone.
        expect(screen.getByRole('heading', { level: 1 }).textContent).toContain('acme/auto')
        expect(screen.getByText('$7.50 over 30 days · 3 runs sent on to 2 models')).toBeTruthy()
        const table = screen.getByTestId('router-sent-table')
        const heads = within(table).getAllByRole('rowheader')
        expect(heads.map((head) => head.textContent)).toEqual([
            'acme/autoevery variant',
            'acme/big',
            'acme/small',
            'acme/auto@high',
            'acme/big',
            'acme/small',
            'acme/auto',
            'acme/small',
        ])
        // The high variant's one run, sent on to two models: a run under each, each with its share and its failure.
        const rows = within(table).getAllByRole('row')
        expect(rows.slice(4, 7).map((row) => cellsOf(row))).toEqual([
            ['1', '$6.00', '$6.00', '1'],
            ['1', '$4.50', '75%', '$4.50', '1'],
            ['1', '$1.50', '25%', '$1.50', '1'],
        ])
    })

    it('lists the mix by day under its chart, and keeps one kind from the filter', async () => {
        const router = await renderPage('/reports/spend/router?router=acme%2Fauto&days=30', FOUND)
        const [mix] = screen.getAllByRole('table', { name: 'What it sent its runs on to by day', hidden: true })
        const days = within(mix as HTMLElement).getAllByRole('row', { hidden: true })
        expect(days.map((row) => row.textContent).slice(1)).toEqual(['Oct 8$1.50–$1.50', 'Oct 7$6.00$4.50$1.50'])
        fireEvent.click(screen.getByRole('link', { name: 'reviews' }))
        await waitFor(() => {
            expect(router.state.location.search).toEqual({ router: 'acme/auto', days: 30, kind: 'reviews' })
        })
        expect(screen.getByText('$0.50 over 30 days · 1 run sent on to 1 model')).toBeTruthy()
        // The trail leads back to the Spend page over the same window.
        expect(screen.getByRole('link', { name: 'Spend' }).getAttribute('href')).toBe('/reports/spend?days=30')
    })

    it('says so when no run asked for the router in the window, and when no router is named', async () => {
        const none: SpendRouter = { ...FOUND, days: 7, asked: [], models: [], per_day: [] }
        await renderPage('/reports/spend/router?router=acme%2Fauto', none, { days: 7 })
        expect(screen.getByText('no run asked for it over 7 days')).toBeTruthy()
        expect(screen.getByText(/No run asked for acme\/auto and was sent on in these 7 days/u)).toBeTruthy()
        expect(screen.queryByText('Mix by day')).toBeNull()
        cleanup()
        await renderPage('/reports/spend/router')
        expect(screen.getByText(/No router named/u)).toBeTruthy()
    })
})
