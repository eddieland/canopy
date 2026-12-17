import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { Middleware } from 'openapi-fetch'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { api } from '@/api/client'
import { keys } from '@/api/queries'
import type { HiddenTicket } from '@/api/types'
import { ToastContext } from '@/hooks/use-toast'
import type { NewToast } from '@/lib/toasts'
import { renderRouted } from '@/test-utils'

import { HiddenTicketsCount } from './hidden-tickets'
import { useHideTicket } from './hide-ticket'

const HIDDEN: HiddenTicket = {
    ticket_key: 'ABC-103',
    ticket_title: 'Move billing to the v2 API',
    hidden_at: '2026-10-08T11:00:00Z',
    until: null,
}

// Every hide sent, and what the server stand-in answers it.
let sent: { path: string; body: unknown }[] = []
let answer: Response | undefined

const server: Middleware = {
    async onRequest({ request }) {
        const body = (await request.json()) as { undo: boolean }
        sent.push({ path: new URL(request.url).pathname, body })
        return answer ?? Response.json({ hidden: body.undo ? [] : [HIDDEN] })
    },
}

beforeEach(() => {
    sent = []
    answer = undefined
    api.use(server)
})

afterEach(() => {
    api.eject(server)
    cleanup()
})

// The button and the notice, where an item's head puts them.
function Hide({ ticketKey }: { ticketKey: string | null }) {
    const { button, notice } = useHideTicket(ticketKey)
    return (
        <>
            {button}
            {notice}
        </>
    )
}

function renderHide(ticketKey: string | null, client = new QueryClient()): NewToast[] {
    const toasts: NewToast[] = []
    render(
        <QueryClientProvider client={client}>
            <ToastContext
                value={(toast) => {
                    toasts.push(toast)
                }}
            >
                <Hide ticketKey={ticketKey} />
            </ToastContext>
        </QueryClientProvider>,
    )
    return toasts
}

describe('useHideTicket', () => {
    it('hides a ticket for as long as the menu says, as canopy hide does, and reads the list again', async () => {
        const client = new QueryClient()
        client.setQueryData(keys.attention, [])
        const toasts = renderHide('ABC-103', client)
        // A click alone sends nothing: the hide waits on how long.
        fireEvent.pointerDown(screen.getByRole('button', { name: 'hide' }), { button: 0, ctrlKey: false })
        const choices = within(screen.getByRole('menu')).getAllByRole('menuitem')
        expect(choices.map((c) => c.textContent)).toEqual([
            'for an hour',
            'for a day',
            'for a week',
            'until I list it again',
        ])
        expect(sent).toEqual([])

        fireEvent.click(choices[3] as HTMLElement)
        await waitFor(() => {
            expect(client.getQueryData(keys.hiddenTickets)).toEqual([HIDDEN])
        })
        expect(sent).toEqual([{ path: '/api/tickets/ABC-103/hide', body: { minutes: null, undo: false } }])
        expect(toasts.map((t) => t.title)).toEqual([
            'ABC-103 is hidden from the attention list until you list it again. The loop works it as before.',
        ])
        expect(client.getQueryState(keys.attention)?.isInvalidated).toBe(true)
    })

    it('sends the minutes of a hide that lapses, and names the guard that refused one', async () => {
        answer = Response.json({ detail: { guard: 'inside_run', reason: 'only the operator hides' } }, { status: 409 })
        renderHide('ABC-103')
        fireEvent.pointerDown(screen.getByRole('button', { name: 'hide' }), { button: 0, ctrlKey: false })
        fireEvent.click(screen.getByRole('menuitem', { name: 'for a day' }))
        expect((await screen.findByRole('alert')).textContent).toBe('refused (inside_run): only the operator hides')
        expect(sent).toEqual([{ path: '/api/tickets/ABC-103/hide', body: { minutes: 1440, undo: false } }])
    })

    it('offers nothing for an item about no ticket', () => {
        renderHide(null)
        expect(screen.queryByRole('button')).toBeNull()
    })
})

describe('HiddenTicketsCount', () => {
    it('counts the hidden tickets, names each and until when, and lists one again as --undo does', async () => {
        const client = new QueryClient()
        client.setQueryData(keys.hiddenTickets, [HIDDEN])
        await renderRouted(<HiddenTicketsCount />, { client })
        fireEvent.click(screen.getByRole('button', { name: '1 hidden' }))
        const hidden = screen.getByRole('dialog', { name: 'Hidden tickets' })
        expect(hidden.textContent).toContain('1 ticket hidden from this list.')
        expect(hidden.textContent).toContain('ABC-103')
        expect(hidden.textContent).toContain('until you list it again')

        fireEvent.click(within(hidden).getByRole('button', { name: 'List ABC-103 again' }))
        await waitFor(() => {
            expect(screen.queryByRole('button', { name: '1 hidden' })).toBeNull()
        })
        expect(sent).toEqual([{ path: '/api/tickets/ABC-103/hide', body: { undo: true } }])
    })

    it('shows nothing while no ticket is hidden', async () => {
        const client = new QueryClient()
        client.setQueryData(keys.hiddenTickets, [])
        const { container } = await renderRouted(<HiddenTicketsCount />, { client })
        expect(container.textContent).toBe('')
    })
})
