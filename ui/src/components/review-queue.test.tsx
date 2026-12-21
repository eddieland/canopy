import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import type { Middleware } from 'openapi-fetch'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { api } from '@/api/client'
import type { QueuedPr, ReviewQueue } from '@/api/types'
import { setReviewPersonas } from '@/lib/review-personas'
import { renderRouted } from '@/test-utils'

import { ReviewQueuePanel } from './review-queue'

const DANA = 'https://github.com/acme/api/pull/31'
const CAROL = 'https://github.com/acme/api/pull/14'
const KIM = 'https://github.com/acme/web/pull/104'

function queued(url: string, more: Partial<QueuedPr> = {}): QueuedPr {
    return {
        url,
        repo: 'api',
        number: Number(url.split('/').at(-1)),
        author: 'dana',
        draft: false,
        waiting_since: '2026-10-07T12:00:00Z',
        ownership: 2,
        risk: 0,
        value: 2,
        reasons: ['requested of you', 'no review at its head'],
        review_id: null,
        review_status: null,
        verdict: null,
        impact: null,
        requested: false,
        observed_at: '2026-10-08T11:57:00Z',
        ...more,
    }
}

const QUEUE: ReviewQueue = {
    watching: true,
    entries: [
        queued(DANA, { reasons: ['requested of you', 'touches billing/', 'no review at its head'] }),
        queued(CAROL, { author: 'carol', review_id: 6, review_status: 'done', verdict: 'findings', impact: 'normal' }),
        queued(KIM, { author: 'kim', draft: true, waiting_since: null, requested: true, reasons: ['a draft'] }),
    ],
    left_out: [
        { why: 'reviewed by you at its head', count: 1 },
        { why: 'approved', count: 2 },
    ],
    observed_at: '2026-10-08T11:57:00Z',
}

// The queue the server stand-in answers with, and the PRs a review was asked for.
let answer: ReviewQueue = QUEUE
let asked: string[] = []

const server: Middleware = {
    onRequest({ request }) {
        const url = new URL(request.url)
        if (url.pathname === '/api/review-queue') {
            return Response.json(answer)
        }
        if (url.pathname === '/api/personas') {
            return Response.json({ reviewer: 'canopy', personas: [] })
        }
        if (url.pathname === '/api/pull-request/start') {
            asked.push(url.searchParams.get('url') ?? '')
            return Response.json({ already: false, request: null, running_review: null })
        }
        return Response.json([])
    },
}

beforeEach(() => {
    answer = QUEUE
    asked = []
    setReviewPersonas([])
    api.use(server)
})

afterEach(() => {
    api.eject(server)
    cleanup()
})

describe('ReviewQueuePanel', () => {
    it('lists the queue in rank order, each PR with the facts behind its place', async () => {
        await renderRouted(<ReviewQueuePanel />)
        const list = await screen.findByRole('list', { name: 'Review queue' })
        const rows = within(list).getAllByRole('listitem')
        expect(rows.map((row) => within(row).getByText(/^\d+$/u).textContent)).toEqual(['1', '2', '3'])
        expect(within(screen.getByTestId(`queued-${DANA}`)).getByTestId('queued-reasons').textContent).toBe(
            'requested of you; touches billing/; no review at its head',
        )
        expect(screen.getByTestId('review-queue-left-out').textContent).toBe(
            'left out: 1 reviewed by you at its head, 2 approved',
        )
    })

    it("links canopy's review of a head, says a request waits, and names a draft", async () => {
        await renderRouted(<ReviewQueuePanel />)
        const carol = await screen.findByTestId(`queued-${CAROL}`)
        expect(within(carol).getByRole('link', { name: 'review:6' })).toBeTruthy()
        expect(within(carol).getByText('findings, normal impact')).toBeTruthy()
        expect(within(carol).queryByRole('button', { name: /Review/u })).toBeNull()
        const kim = screen.getByTestId(`queued-${KIM}`)
        expect(within(kim).getByText('review asked')).toBeTruthy()
        expect(within(kim).getByText('draft')).toBeTruthy()
        expect(within(kim).queryByText(/^waiting/u)).toBeNull()
    })

    it('asks for a review of a PR with none, as the Review a PR form does', async () => {
        await renderRouted(<ReviewQueuePanel />)
        const dana = await screen.findByTestId(`queued-${DANA}`)
        fireEvent.click(within(dana).getByRole('button', { name: /Review/u }))
        await waitFor(() => {
            expect(asked).toEqual([DANA])
        })
    })

    it('is not shown without a watch', async () => {
        answer = { watching: false, entries: [], left_out: [], observed_at: null }
        const { container } = await renderRouted(<ReviewQueuePanel />)
        await waitFor(() => {
            expect(container.textContent).toBe('')
        })
    })
})
