import { QueryClient } from '@tanstack/react-query'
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
// Whether the server stand-in fails the queue's read.
let failing = false

const server: Middleware = {
    onRequest({ request }) {
        const url = new URL(request.url)
        if (url.pathname === '/api/review-queue') {
            return failing ? Response.json({ detail: 'the journal is locked' }, { status: 500 }) : Response.json(answer)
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
    failing = false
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

    it('offers Review again beside a review that ended without a result', async () => {
        answer = { ...QUEUE, entries: [queued(DANA, { review_id: 7, review_status: 'failed' })] }
        await renderRouted(<ReviewQueuePanel />)
        const dana = await screen.findByTestId(`queued-${DANA}`)
        expect(within(dana).getByRole('link', { name: 'review:7' })).toBeTruthy()
        expect(within(dana).getByText('failed')).toBeTruthy()
        expect(within(dana).getByRole('button', { name: /Review/u })).toBeTruthy()
    })

    it('shows what an author wrote as text, never as markup', async () => {
        const login = '<img src=x onerror=alert(1)>'
        const team = 'requested of acme/<b>maps</b><script>alert(2)</script>'
        answer = { ...QUEUE, entries: [queued(DANA, { author: login, reasons: [team] })] }
        await renderRouted(<ReviewQueuePanel />)
        const dana = await screen.findByTestId(`queued-${DANA}`)
        expect(within(dana).getByText(login)).toBeTruthy()
        expect(within(dana).getByTestId('queued-reasons').textContent).toBe(team)
        expect(dana.querySelector('img, b, script')).toBeNull()
    })

    it('says a request waits beside a review that ended without a result', async () => {
        answer = { ...QUEUE, entries: [queued(DANA, { review_id: 7, review_status: 'failed', requested: true })] }
        await renderRouted(<ReviewQueuePanel />)
        const dana = await screen.findByTestId(`queued-${DANA}`)
        expect(within(dana).getByText('review asked')).toBeTruthy()
        expect(within(dana).queryByRole('button', { name: /Review/u })).toBeNull()
    })

    it('links a PR canopy only watches to the PR itself, and one it reviewed to its page', async () => {
        await renderRouted(<ReviewQueuePanel />)
        const dana = await screen.findByTestId(`queued-${DANA}`)
        expect(within(dana).getByRole('link', { name: 'acme/api#31' }).getAttribute('href')).toBe(DANA)
        const carol = screen.getByTestId(`queued-${CAROL}`)
        expect(within(carol).getByRole('link', { name: 'acme/api#14' }).getAttribute('href')).toContain(
            '/pull-requests/pr',
        )
    })

    it('says why a failed read failed, and reads again', async () => {
        failing = true
        await renderRouted(<ReviewQueuePanel />, {
            client: new QueryClient({ defaultOptions: { queries: { retry: false } } }),
        })
        expect(await screen.findByTestId('panel-failed')).toBeTruthy()
        expect(screen.getByRole('button', { name: 'Read again' })).toBeTruthy()
    })

    it('is not shown without a watch', async () => {
        answer = { watching: false, entries: [], left_out: [], observed_at: null }
        const { container } = await renderRouted(<ReviewQueuePanel />)
        await waitFor(() => {
            expect(container.textContent).toBe('')
        })
    })
})
