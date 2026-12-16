import { QueryClient } from '@tanstack/react-query'
import { cleanup, fireEvent, screen, within } from '@testing-library/react'
import type { Middleware } from 'openapi-fetch'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '@/api/client'
import { draft } from '@/api/mocks'
import { keys } from '@/api/queries'
import type { Draft } from '@/api/types'
import { renderRouted, tipOf } from '@/test-utils'

import { TicketDrafts, TicketDraftsSheet } from './ticket-drafts'

const ISSUE = 'https://github.com/acme/api/issues/1'

// The server stand-in: every write answers with the draft, dropped.
const server: Middleware = {
    onRequest() {
        return Response.json(ticketDraft())
    },
}

afterEach(() => {
    api.eject(server)
    cleanup()
})

function ticketDraft(fields: Partial<Draft> = {}) {
    return draft({ kind: 'ticket', stance: null, comment_id: null, thread_id: null, issue_url: ISSUE, ...fields })
}

// The drafts a page holds, which the test changes as a read of the ticket would.
function Changing({ first, then }: { first: Draft[]; then: Draft[] }) {
    const [drafts, setDrafts] = useState(first)
    return (
        <>
            <button type="button" onClick={() => setDrafts(then)}>
                Read again
            </button>
            <TicketDrafts ticketKey="ABC-1" drafts={drafts} />
        </>
    )
}

describe('TicketDrafts', () => {
    it('shows nothing for a ticket with no drafts', async () => {
        await renderRouted(<TicketDrafts ticketKey="ABC-1" drafts={[]} />)
        expect(screen.queryByTestId('ticket-drafts')).toBeNull()
    })

    it("names the issue each draft goes to and offers the draft's verbs", async () => {
        await renderRouted(<TicketDrafts ticketKey="ABC-1" drafts={[ticketDraft()]} />)
        const card = within(screen.getByTestId('ticket-drafts')).getByTestId('draft')
        expect(within(card).getByTestId('draft-issue').textContent).toBe(`To ${ISSUE}`)
        // The issue is shown to be checked, not followed: without `tracker.ticket_url`, a worker named it.
        expect(within(card).queryByRole('link', { name: ISSUE })).toBeNull()
        expect(within(card).getByRole('button', { name: 'Send' })).toBeTruthy()
    })

    it('folds the drafts sent, dropped, or replaced under the rest', async () => {
        const drafts = [
            ticketDraft({ number: 1, status: 'dropped', text: 'Dropped one.' }),
            ticketDraft({ number: 2, text: 'Waiting one.' }),
            ticketDraft({ number: 3, status: 'sent', text: 'Sent one.' }),
        ]
        await renderRouted(<TicketDrafts ticketKey="ABC-1" drafts={drafts} />)
        expect(screen.getAllByTestId('draft').map((card) => card.dataset.status)).toEqual(['waiting'])
        fireEvent.click(screen.getByRole('button', { name: 'Show 1 sent and 1 dropped' }))
        expect(screen.getAllByTestId('draft').map((card) => card.dataset.status)).toEqual([
            'waiting',
            'dropped',
            'sent',
        ])
    })

    it('says none waits when every draft is folded', async () => {
        await renderRouted(<TicketDrafts ticketKey="ABC-1" drafts={[ticketDraft({ status: 'sent' })]} />)
        expect(screen.getByText('None waits on you.')).toBeTruthy()
        expect(screen.queryByTestId('draft')).toBeNull()
    })

    it('leaves a draft dropped while the list shows where it was, with its Undo', async () => {
        await renderRouted(<Changing first={[ticketDraft()]} then={[ticketDraft({ status: 'dropped' })]} />)
        fireEvent.click(screen.getByRole('button', { name: 'Read again' }))
        expect(screen.getByTestId('draft').dataset.status).toBe('dropped')
        expect(screen.getByRole('button', { name: 'Undo' })).toBeTruthy()
        expect(screen.queryByRole('button', { name: /^Show /u })).toBeNull()
    })

    it("reads the ticket and the attention list again after a verb, as a PR's drafts do", async () => {
        api.use(server)
        const client = new QueryClient()
        const invalidated = vi.spyOn(client, 'invalidateQueries')
        await renderRouted(<TicketDrafts ticketKey="ABC-1" drafts={[ticketDraft()]} />, { client })
        fireEvent.click(screen.getByRole('button', { name: 'Drop' }))
        await screen.findByRole('status')
        const refreshed = invalidated.mock.calls.map(([filters]) => filters?.queryKey)
        expect(refreshed).toEqual(expect.arrayContaining([keys.ticket('ABC-1'), keys.attention]))
    })
})

describe('TicketDraftsSheet', () => {
    it('shows nothing for a ticket with no drafts', async () => {
        await renderRouted(<TicketDraftsSheet ticketKey="ABC-1" drafts={[]} />)
        expect(screen.queryByTestId('ticket-drafts-chip')).toBeNull()
    })

    it('counts the drafts that wait on the operator, and opens every draft in a sheet', async () => {
        const drafts = [
            ticketDraft(),
            ticketDraft({ number: 2, status: 'unchecked' }),
            ticketDraft({ number: 3, status: 'dropped' }),
        ]
        await renderRouted(<TicketDraftsSheet ticketKey="ABC-1" drafts={drafts} />)
        const chip = screen.getByRole('button', { name: '2 drafts' })
        expect(tipOf(chip)).toBe('2 drafts for the ticket wait on you to send')
        expect(screen.queryByRole('dialog')).toBeNull()
        fireEvent.click(chip)
        const sheet = screen.getByRole('dialog', { name: 'Drafts' })
        expect(within(sheet).getAllByTestId('draft')).toHaveLength(2)
        expect(within(sheet).getByRole('button', { name: 'Show 1 dropped' })).toBeTruthy()
        fireEvent.click(within(sheet).getByRole('button', { name: 'Close' }))
        expect(screen.queryByRole('dialog')).toBeNull()
    })

    it('counts every draft, plainly, while none waits', async () => {
        await renderRouted(<TicketDraftsSheet ticketKey="ABC-1" drafts={[ticketDraft({ status: 'sent' })]} />)
        expect(tipOf(screen.getByRole('button', { name: '1 draft' }))).toBe(
            '1 draft for the ticket, none waiting on you',
        )
    })
})
