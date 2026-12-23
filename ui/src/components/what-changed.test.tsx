import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { keys } from '@/api/queries'
import type { Insight, InsightsReport } from '@/api/types'

import { WhatChanged } from './what-changed'

afterEach(() => {
    cleanup()
})

const KINDS = ['implement', 'resume', 'plan', 'feedback-plan', 'split', 'fix-ci', 'needs-plan'] as const

// A kind's failed share, up from 1 of 100 runs to 8 of 20, each count with the runs behind it.
function failed(kind: Insight['kind'], over: Partial<Insight> = {}): Insight {
    const runs = { ids: null, kinds: kind === null ? [] : [kind], statuses: [], reason: null }
    return {
        metric: 'failed',
        verdict: 'moved',
        kind,
        reason: null,
        status: null,
        note: null,
        good: false,
        score: 3,
        before: {
            n: 100,
            value: 0.01,
            hits: 1,
            counted: { ...runs, total: 1, statuses: ['failed'] },
            of: { ...runs, total: 100 },
        },
        after: {
            n: 20,
            value: 0.4,
            hits: 8,
            counted: { ...runs, total: 8, statuses: ['failed'] },
            of: { ...runs, total: 20 },
        },
        ...over,
    }
}

function report(figures: Insight[]): InsightsReport {
    return {
        days: 14,
        picked: false,
        before: { first: '2026-07-30', last: '2026-09-23' },
        after: { first: '2026-09-24', last: '2026-10-07' },
        figures,
    }
}

async function renderPanel(data: InsightsReport, onPick = vi.fn<(days: number) => void>()) {
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } })
    client.setQueryData(keys.reportInsights(undefined), data)
    const router = createRouter({
        routeTree: createRootRoute({
            component: () => (
                <WhatChanged
                    days={undefined}
                    onPick={(days) => {
                        onPick(days)
                    }}
                />
            ),
        }),
        history: createMemoryHistory({ initialEntries: ['/'] }),
    })
    await router.load()
    render(
        <QueryClientProvider client={client}>
            <RouterProvider router={router as AnyRouter} />
        </QueryClientProvider>,
    )
    return onPick
}

describe('What changed', () => {
    it('says each move in a sentence, with the runs of both sides, and the report with more', async () => {
        await renderPanel(report([failed(null), failed('plan', { verdict: 'steady', good: null })]))
        const said = within(await screen.findByTestId('reports-changed-finding'))
        expect(said.getByText('Worker runs that failed rose to 40% in 14 days, from 1% in the 56 before')).toBeTruthy()
        expect(said.getByText('worse')).toBeTruthy()
        const href = (name: string) =>
            new URL(said.getByRole('link', { name }).getAttribute('href') ?? '', 'http://c.test')
        expect(Object.fromEntries(href('8').searchParams)).toEqual({
            from: '2026-09-24',
            to: '2026-10-07',
            status: 'failed',
            label: 'worker runs that failed, on Reports',
        })
        expect(href('100').searchParams.get('to')).toBe('2026-09-23')
        expect(href('Health').pathname).toBe('/reports/health')
        expect(screen.getByTestId('reports-changed-line').textContent).toBe(
            '1 of 2 figures moved over 14 days against the 56 before',
        )
    })

    it('lists six, and the rest when asked', async () => {
        await renderPanel(report(KINDS.map((kind) => failed(kind))))
        expect(await screen.findAllByTestId('reports-changed-finding')).toHaveLength(6)
        fireEvent.click(screen.getByRole('button', { name: 'show all 7' }))
        expect(screen.getAllByTestId('reports-changed-finding')).toHaveLength(7)
        fireEvent.click(screen.getByRole('button', { name: 'show fewer' }))
        expect(screen.getAllByTestId('reports-changed-finding')).toHaveLength(6)
    })

    it('says when nothing moved, and folds every figure it read under that', async () => {
        await renderPanel(report([failed(null, { verdict: 'steady', good: null })]))
        expect(await screen.findByText('Nothing moved by more than chance would move it.')).toBeTruthy()
        expect(screen.queryByTestId('reports-changed-figure')).toBeNull()
        fireEvent.click(screen.getByRole('button', { name: 'Show 1 figure checked' }))
        const row = screen.getByTestId('reports-changed-figure')
        expect(row.textContent).toContain('worker runs that failed1%1 of 100 runs40%8 of 20 runs')
    })

    it('links the latest of more runs than a link holds beside a plain count, never as if they were all', async () => {
        const some = { total: 900, ids: [7, 8], kinds: [], statuses: [], reason: null }
        const side = { n: 60, value: 2, hits: null, counted: null, of: some }
        await renderPanel(
            report([failed(null, { metric: 'cost_to_land', before: side, after: { ...side, value: 4 } })]),
        )
        const row = await screen.findByTestId('reports-changed-finding')
        expect(row.textContent).toContain('60 (latest 2) tickets')
        expect(within(row).queryByRole('link', { name: '60' })).toBeNull()
        for (const latest of within(row).getAllByRole('link', { name: 'latest 2' })) {
            expect(latest.getAttribute('href')).toContain('ids=7%2C8')
        }
    })

    it('shows the days read as picked, and picks others', async () => {
        const onPick = await renderPanel(report([failed(null)]))
        expect((await screen.findByTestId('reports-changed-window-14')).dataset['state']).toBe('on')
        fireEvent.click(screen.getByTestId('reports-changed-window-30'))
        expect(onPick).toHaveBeenCalledWith(30)
    })
})
