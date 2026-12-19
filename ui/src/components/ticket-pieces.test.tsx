import { cleanup, fireEvent, screen, within } from '@testing-library/react'
import type { Middleware } from 'openapi-fetch'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { api } from '@/api/client'
import type { Piece } from '@/api/types'
import { renderRouted } from '@/test-utils'

import { TicketPieces } from './ticket-pieces'

// Every path the button posts to, and what the server stand-in answers it. What the page reads, such as the tracker's
// address its links take from `/api/meta`, it answers empty.
let sent: string[] = []
let answer: Response | undefined

const server: Middleware = {
    onRequest({ request }) {
        if (request.method !== 'POST') {
            return Response.json({})
        }
        sent.push(new URL(request.url).pathname)
        return answer ?? Response.json({})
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

const PIECES: Piece[] = [
    { key: 'ABC-151', repo: 'api', state: 'started', closed_as: null },
    { key: 'ABC-152', repo: 'api', state: 'not_started', closed_as: null },
    { key: 'ABC-153', repo: null, state: 'not_started', closed_as: null },
]

/** Each listed piece's text, in order. */
function rows(): string[] {
    return within(screen.getByTestId('ticket-pieces'))
        .getAllByRole('listitem')
        .map((row) => row.textContent)
}

describe('TicketPieces', () => {
    it('lists each piece in the order filed, opening its page, and counts those left to start', async () => {
        await renderRouted(<TicketPieces ticketKey="ABC-150" pieces={PIECES} />)
        expect(screen.getByRole('region', { name: 'Pieces' })).toBeTruthy()
        expect(screen.getByTestId('ticket-pieces-left').textContent).toBe('2 of 3 not started')
        expect(rows()).toEqual(['ABC-151apistarted', 'ABC-152apinot started', 'ABC-153not started'])
        expect(screen.getByRole('link', { name: 'ABC-152' }).getAttribute('href')).toBe('/tickets/ABC-152')
    })

    it('says how a closed piece closed, where the tracker says, whether or not it started', async () => {
        await renderRouted(
            <TicketPieces
                ticketKey="ABC-150"
                pieces={[
                    { key: 'ABC-151', repo: 'api', state: 'closed', closed_as: 'done' },
                    { key: 'ABC-152', repo: 'api', state: 'closed', closed_as: 'declined' },
                    { key: 'ABC-153', repo: 'api', state: 'closed', closed_as: null },
                ]}
            />,
        )
        expect(rows()).toEqual(['ABC-151apiclosed, done', 'ABC-152apiclosed, declined', 'ABC-153apiclosed'])
        expect(screen.getByTestId('ticket-pieces-left').textContent).toBe('all 3 started or closed')
    })

    it('shows nothing for a ticket never split', async () => {
        await renderRouted(<TicketPieces ticketKey="ABC-150" pieces={[]} />)
        expect(screen.queryByTestId('ticket-pieces')).toBeNull()
    })

    it('offers to start the pieces left only while some are left', async () => {
        const { unmount } = await renderRouted(<TicketPieces ticketKey="ABC-150" pieces={PIECES} />)
        expect(screen.getByRole('button', { name: 'Start the 2 left' })).toBeTruthy()
        unmount()

        await renderRouted(
            <TicketPieces ticketKey="ABC-150" pieces={PIECES.map((piece) => ({ ...piece, state: 'started' }))} />,
        )
        expect(screen.queryByRole('button')).toBeNull()
    })

    it('says what starting them does before it starts any, and starts none when told not now', async () => {
        await renderRouted(<TicketPieces ticketKey="ABC-150" pieces={PIECES} />)
        fireEvent.click(screen.getByRole('button', { name: 'Start the 2 left' }))
        expect(screen.getByTestId('ticket-pieces-confirm').textContent).toMatch(
            /^Each piece not started is started privately, in the order filed/u,
        )
        fireEvent.click(screen.getByRole('button', { name: 'Not now' }))
        expect(screen.getByRole('button', { name: 'Start the 2 left' })).toBeTruthy()
        expect(sent).toEqual([])
    })

    it('starts them once confirmed and says which, in order, or names the guard that refused', async () => {
        answer = Response.json({ started: ['ABC-152', 'ABC-153'] })
        const { unmount } = await renderRouted(<TicketPieces ticketKey="ABC-150" pieces={PIECES} />)
        fireEvent.click(screen.getByRole('button', { name: 'Start the 2 left' }))
        fireEvent.click(screen.getByRole('button', { name: 'Start all 2' }))
        expect((await screen.findByRole('status')).textContent).toBe(
            "Started 2 pieces of ABC-150's split, in the order filed: ABC-152 then ABC-153. " +
                'The next tick picks them up.',
        )
        expect(sent).toEqual(['/api/tickets/ABC-150/pieces/start'])
        unmount()

        const reason = "every piece of ABC-150's split is started or closed: ABC-151, ABC-152, ABC-153"
        answer = Response.json({ detail: { guard: 'none_left', reason } }, { status: 409 })
        await renderRouted(<TicketPieces ticketKey="ABC-150" pieces={PIECES} />)
        fireEvent.click(screen.getByRole('button', { name: 'Start the 2 left' }))
        fireEvent.click(screen.getByRole('button', { name: 'Start all 2' }))
        expect((await screen.findByRole('alert')).textContent).toBe(`refused (none_left): ${reason}`)
    })
})
