import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it } from 'vitest'

import { Evidence } from './evidence'

afterEach(() => {
    cleanup()
})

async function renderIn(children: ReactNode) {
    const router = createRouter({
        routeTree: createRootRoute({ component: () => <p>{children}</p> }),
        history: createMemoryHistory({ initialEntries: ['/'] }),
    })
    await router.load()
    render(<RouterProvider router={router as AnyRouter} />)
}

describe('Evidence', () => {
    it('opens the runs its figure counted, saying what the figure is', async () => {
        await renderIn(
            <Evidence of={{ from: '2026-10-02', to: '2026-10-08', kind: ['implement'], status: ['done'] }} label="Done">
                12
            </Evidence>,
        )
        const link = await screen.findByRole('link', { name: '12' })
        expect(link.title).toBe('The runs behind it: Done')
        const { pathname, searchParams } = new URL(link.getAttribute('href') ?? '', 'http://canopy.test')
        expect(pathname).toBe('/reports/runs')
        expect(Object.fromEntries(searchParams)).toEqual({
            from: '2026-10-02',
            to: '2026-10-08',
            kind: 'implement',
            status: 'done',
            label: 'Done',
        })
    })

    it('is the figure alone where no link holds what it counted', async () => {
        await renderIn(
            <>
                <Evidence of={undefined} label="Ticks">
                    7
                </Evidence>
                <Evidence of={{ ids: [] }} label="None">
                    0
                </Evidence>
            </>,
        )
        expect(await screen.findByText('70')).toBeTruthy()
        expect(screen.queryByRole('link')).toBeNull()
    })
})
