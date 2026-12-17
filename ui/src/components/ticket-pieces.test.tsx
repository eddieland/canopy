import { cleanup, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import type { Piece } from '@/api/types'
import { renderRouted } from '@/test-utils'

import { TicketPieces } from './ticket-pieces'

afterEach(() => {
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
        await renderRouted(<TicketPieces pieces={PIECES} />)
        expect(screen.getByRole('region', { name: 'Pieces' })).toBeTruthy()
        expect(screen.getByTestId('ticket-pieces-left').textContent).toBe('2 of 3 not started')
        expect(rows()).toEqual(['ABC-151apistarted', 'ABC-152apinot started', 'ABC-153not started'])
        expect(screen.getByRole('link', { name: 'ABC-152' }).getAttribute('href')).toBe('/tickets/ABC-152')
    })

    it('says how a closed piece closed, where the tracker says, whether or not it started', async () => {
        await renderRouted(
            <TicketPieces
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
        await renderRouted(<TicketPieces pieces={[]} />)
        expect(screen.queryByTestId('ticket-pieces')).toBeNull()
    })
})
