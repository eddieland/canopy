import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { keys } from '@/api/queries'
import type { ReviewsReport } from '@/api/types'

import { Route } from './reports.reviews'

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
})

const PR = 'https://github.com/acme/web/pull/7'

// A week: a PR timed on GitHub's clock, reviewed in three hours and approved after one round, one without its times, a
// trusted reviewer, two feedback plans, the older answered in 5.5 hours, and canopy's reviewer's runs, a dismissal, and
// a draft.
const REPORT: ReviewsReport = {
    days: 7,
    since: '2026-10-02T00:00:00Z',
    until: '2026-10-09T00:00:00Z',
    previous: {
        since: '2026-09-25T00:00:00Z',
        until: '2026-10-02T00:00:00Z',
        reviews: 6,
        pull_requests: 1,
        first_reviews: 1,
        median_first_review_hours: 1.5,
        rounds: 3,
    },
    reviews: 4,
    first_reviews: 1,
    median_first_review_hours: 3,
    untimed: 1,
    waiting: 0,
    turnarounds: 1,
    median_turnaround_hours: 5.5,
    median_turnaround: { to_plan_hours: 3, to_approval_hours: 0, to_resume_hours: 1, to_push_hours: 1.5 },
    per_day: [
        { day: '2026-10-07', start: '2026-10-07T00:00:00Z', first_reviews: [0, 1, 0, 0], median_wait_hours: 3 },
        { day: '2026-10-08', start: '2026-10-08T00:00:00Z', first_reviews: [0, 0, 0, 0], median_wait_hours: null },
    ],
    activity: [
        { day: '2026-10-07', author: 'carol', approved: 0, changes_requested: 0, commented: 1, comments: 2 },
        { day: '2026-10-07', author: 'dana', approved: 0, changes_requested: 1, commented: 0, comments: 0 },
        { day: '2026-10-08', author: 'dana', approved: 1, changes_requested: 0, commented: 0, comments: 0 },
    ],
    reviewers: [
        {
            author: 'dana',
            trusted: true,
            reviews: 2,
            changes_requested: 1,
            approved: 1,
            comments: 0,
            pull_requests: 1,
            median_wait_hours: 3,
        },
        {
            author: 'carol',
            trusted: false,
            reviews: 1,
            changes_requested: 0,
            approved: 0,
            comments: 2,
            pull_requests: 1,
            median_wait_hours: null,
        },
    ],
    pull_requests: [
        {
            url: PR,
            ticket_key: 'PROJ-1',
            phase: 'review_pending',
            waiting_since: '2026-10-07T09:00:00Z',
            first_review_at: '2026-10-07T12:00:00Z',
            first_review_hours: 3,
            reviews: 3,
            changes_requested: 1,
            comments: 1,
            rounds: 2,
            cost_usd: 2.5,
            ready_at: '2026-10-07T08:00:00Z',
            merged_at: null,
            hours_to_merge: null,
            approved: 1,
            approved_at: '2026-10-08T15:00:00Z',
            rounds_to_approval: 1,
        },
    ],
    rounds: [
        {
            // A resume that answered a review without a plan, under `policy.feedback_plan = "off"`.
            plan_id: null,
            ticket_key: 'PROJ-1',
            run_id: 22,
            created_at: '2026-10-08T12:00:00Z',
            status: null,
            approved_channel: null,
            effort: null,
            pull_requests: [PR],
            plan_cost_usd: null,
            resumes: 1,
            resume_cost_usd: 1,
            review_at: '2026-10-08T11:00:00Z',
            approved_at: null,
            resume_started_at: '2026-10-08T12:00:00Z',
            resume_ended_at: '2026-10-08T12:30:00Z',
            answered_at: '2026-10-08T13:00:00Z',
            turnaround_hours: 2,
            turnaround: { to_plan_hours: null, to_approval_hours: null, to_resume_hours: 1, to_push_hours: 1 },
        },
        {
            plan_id: 2,
            ticket_key: 'PROJ-1',
            run_id: 21,
            created_at: '2026-10-08T09:00:00Z',
            status: 'approved',
            approved_channel: 'web',
            effort: 'medium',
            pull_requests: [PR],
            plan_cost_usd: null,
            resumes: 0,
            resume_cost_usd: null,
            review_at: '2026-10-08T07:00:00Z',
            approved_at: '2026-10-08T10:00:00Z',
            resume_started_at: null,
            resume_ended_at: null,
            answered_at: null,
            turnaround_hours: null,
            turnaround: null,
        },
        {
            plan_id: 1,
            ticket_key: 'PROJ-1',
            run_id: 20,
            created_at: '2026-10-07T13:00:00Z',
            status: 'superseded',
            approved_channel: 'planner',
            effort: 'small',
            pull_requests: [PR],
            plan_cost_usd: 0.5,
            resumes: 2,
            resume_cost_usd: 2,
            review_at: '2026-10-07T10:00:00Z',
            approved_at: '2026-10-07T13:00:00Z',
            resume_started_at: '2026-10-07T14:00:00Z',
            resume_ended_at: '2026-10-07T15:00:00Z',
            answered_at: '2026-10-07T15:30:00Z',
            turnaround_hours: 5.5,
            turnaround: { to_plan_hours: 3, to_approval_hours: 0, to_resume_hours: 1, to_push_hours: 1.5 },
        },
    ],
    efforts: [
        { effort: 'small', plans: 1, resumes: 2, resume_cost_usd: 2 },
        { effort: 'medium', plans: 1, resumes: 0, resume_cost_usd: null },
    ],
    review_runs: [
        { purpose: 'own', status: 'done', runs: 2, cost_usd: 0.5 },
        { purpose: 'request', status: 'failed', runs: 1, cost_usd: null },
    ],
    dismissals: [{ reason: 'wrong', findings: 1 }],
    drafts: [{ status: 'published', drafts: 1 }],
    canopy_trusted: true,
}

/** The Reviews page at `/reports/reviews`, its week's report already read as `report`. */
async function renderPage(report: ReviewsReport) {
    // Nothing reads the server: the report is the one set here, and every other query stays off.
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } })
    client.setQueryData(keys.reviewsReport(report.days), report)
    const root = createRootRoute()
    const page = Route.update({ id: '/reports/reviews', path: '/reports/reviews', getParentRoute: () => root } as never)
    const router = createRouter({
        routeTree: root.addChildren([page]),
        history: createMemoryHistory({ initialEntries: ['/reports/reviews'] }),
    })
    await router.load()
    render(
        <QueryClientProvider client={client}>
            <RouterProvider router={router as AnyRouter} />
        </QueryClientProvider>,
    )
}

/** The widths of a row's in-cell bars, in its columns' order. */
function bars(row: HTMLElement | undefined): string[] {
    return within(row ?? document.body)
        .getAllByTestId('cell-bar')
        .map((bar) => (bar.firstElementChild as HTMLElement).style.width)
}

/** A feedback plan's turnaround cell, in its row of the Feedback rounds table. */
function turnaround(id: number | string): HTMLElement {
    return within(screen.getByTestId(`reviews-round-${id}`)).getByTestId('reviews-round-turnaround')
}

describe('the Reviews page', () => {
    it("heads the page with the window's figures, each against the week before's", async () => {
        await renderPage(REPORT)
        const tiles = await screen.findByTestId('reviews-tiles')
        const tileKeys = ['reviews', 'prs', 'first-reviews', 'median-wait', 'rounds']
        expect(
            [...tileKeys, 'turnaround'].map((key) => within(tiles).getByTestId(`reviews-${key}`).textContent),
        ).toEqual(['4', '1', '1', '3.0h', '3', '5.5h'])
        expect(tileKeys.map((key) => within(tiles).getByTestId(`reviews-${key}-delta`).textContent)).toEqual([
            '−2 on the 7 days before',
            'same as the 7 days before',
            'same as the 7 days before',
            '+1.5h on the 7 days before',
            'same as the 7 days before',
        ])
        // The window before has no turnaround of its own, so canopy's has nothing to move against.
        expect(within(tiles).queryByTestId('reviews-turnaround-delta')).toBeNull()
    })

    it("says where canopy's turnaround went in its tile's tip, part by part", async () => {
        await renderPage(REPORT)
        fireEvent.focus(within(await screen.findByTestId('reviews-tiles')).getByText('median turnaround'))
        const parts = 'review to plan 3.0h, plan to approval 0m, approval to resume 1.0h, resume to push 1.5h'
        expect(
            (await screen.findAllByText(new RegExp(`over 1 answered round\\. .*${parts}`, 'u'))).length,
        ).toBeGreaterThan(0)
    })

    it("says the window's state under its title, and what the median leaves out in its tile's tip", async () => {
        await renderPage(REPORT)
        expect(await screen.findByText('4 reviews on 1 PR · median first review 3.0h over 7 days')).toBeTruthy()
        // The first panel holds the chart alone: no sentence over it, and no footnote under it.
        const waits = screen.getByTestId('reviews-waits')
        expect(waits.textContent).not.toContain('median wait')
        expect(waits.textContent).not.toContain('time spent red in CI')
        fireEvent.focus(within(screen.getByTestId('reviews-tiles')).getByText('median first review'))
        expect(
            (await screen.findAllByText(/1 reviewed PR had no ready time from GitHub and is left out\./u)).length,
        ).toBeGreaterThan(0)
    })

    it('tables each day of first reviews by wait, the newest first', async () => {
        await renderPage(REPORT)
        const row = await screen.findByTestId('reviews-day-2026-10-07')
        expect([...row.children].map((cell) => cell.textContent)).toEqual(['Oct 7', '0', '1', '0', '0', '1', '3.0h'])
    })

    it('draws a lane per reviewer, the busiest first, a bar on each day they left feedback', async () => {
        await renderPage(REPORT)
        const panel = await screen.findByTestId('reviews-activity')
        expect(within(panel).getByRole('heading', { level: 2 }).textContent).toBe('Who did what by day')
        const lanes = within(panel).getAllByTestId('reviews-activity-lane')
        // carol's three and dana's two, each lane's name over its days with its total.
        expect(within(lanes[0] ?? panel).getByText('carol')).toBeTruthy()
        expect(within(lanes[0] ?? panel).getByText('3 total')).toBeTruthy()
        expect(within(lanes[1] ?? panel).getByText('dana')).toBeTruthy()
        expect(within(lanes[1] ?? panel).getByText('2 total')).toBeTruthy()
        // The chart is the eye's: nothing in it is a stop for the keyboard.
        expect(within(panel).getByTestId('reviews-activity-chart').querySelector('[tabindex]')).toBeNull()
        const [carol, dana] = lanes.map((lane) => within(lane))
        expect(carol?.getByTestId('reviews-activity-cell-2026-10-07').title).toBe(
            'carol, Oct 7: 1 commenting review, 2 comments',
        )
        expect(carol?.getByTestId('reviews-activity-cell-2026-10-08').title).toBe('carol, Oct 8: nothing')
        expect(dana?.getByTestId('reviews-activity-cell-2026-10-08').title).toBe('dana, Oct 8: 1 approval')
        // The busiest day says its sum over its bar, so the scale reads without a hover.
        expect(
            within(carol?.getByTestId('reviews-activity-cell-2026-10-07') ?? panel).getByTestId(
                'reviews-activity-readout',
            ).textContent,
        ).toBe('3')
        expect(within(panel).getAllByTestId('reviews-activity-readout')).toHaveLength(1)
        // Folded, the table is still there for a screen reader, by its name.
        expect(within(panel).getByRole('table', { name: 'Who did what by day' })).toBeTruthy()
        // The table of the same numbers, the newest day first.
        const rows = within(panel).getAllByTestId('reviews-activity-row')
        expect(rows.map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([
            ['Oct 8', 'dana', '1', '0', '0', '0', '1'],
            ['Oct 7', 'dana', '0', '1', '0', '0', '1'],
            ['Oct 7', 'carol', '0', '0', '1', '2', '3'],
        ])
    })

    it("saves the activity chart's numbers as CSV and its picture as an SVG, named for the window", async () => {
        const saved: { name: string; blob: Blob }[] = []
        const made = vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
            saved.push({ name: '', blob: blob as Blob })
            return 'blob:made'
        })
        vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
            const last = saved.at(-1)
            if (last !== undefined) {
                last.name = this.download
            }
        })
        await renderPage(REPORT)
        fireEvent.pointerDown(await screen.findByRole('button', { name: 'Export' }), { button: 0, ctrlKey: false })
        fireEvent.click(await screen.findByRole('menuitem', { name: 'Save numbers as CSV' }))
        fireEvent.pointerDown(screen.getByRole('button', { name: 'Export' }), { button: 0, ctrlKey: false })
        fireEvent.click(await screen.findByRole('menuitem', { name: 'Save as SVG' }))
        expect(made).toHaveBeenCalledTimes(2)
        expect(saved.map((file) => file.name)).toEqual([
            'canopy-review-activity-2026-10-07-to-2026-10-08.csv',
            'canopy-review-activity-2026-10-07-to-2026-10-08.svg',
        ])
        expect(await saved[0]?.blob.text()).toContain('2026-10-07,carol,0,0,1,2,3\r\n')
        const picture = (await saved[1]?.blob.text()) ?? ''
        expect(picture.startsWith('<svg xmlns="http://www.w3.org/2000/svg"')).toBe(true)
        expect(picture).toContain('>carol</text>')
    })

    it('lists who reviews, a trusted reviewer marked, reviews and wait each with a bar against the most', async () => {
        await renderPage(REPORT)
        const rows = within(await screen.findByTestId('reviews-reviewer-table')).getAllByTestId('reviews-reviewer')
        expect(rows.map((row) => [...row.children].slice(1).map((cell) => cell.textContent))).toEqual([
            ['2', '', '1', '1', '0', '1', '3.0h', ''],
            ['1', '', '0', '0', '2', '1', '–', ''],
        ])
        expect(rows.map((row) => within(row).queryByText('dana') !== null)).toEqual([true, false])
        expect(rows.map((row) => within(row).queryByText('trusted') !== null)).toEqual([true, false])
        // dana is the busiest and the slowest; carol left half as many and has no wait timed.
        expect(bars(rows[0])).toEqual(['100%', '100%'])
        expect(bars(rows[1])).toEqual(['50%', '0%'])
    })

    it("sets the planner's estimates in a panel apart from the plans, each plan's approval said", async () => {
        await renderPage(REPORT)
        const estimates = await screen.findByTestId('reviews-efforts')
        expect(within(estimates).getByRole('heading', { level: 2 }).textContent).toBe('Estimates')
        const efforts = within(estimates).getAllByTestId('reviews-effort')
        expect(efforts.map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([
            ['small', '1', '2', '2.0', '', '$2.00'],
            ['medium', '1', '0', '0.0', '', '–'],
        ])
        const rounds = screen.getByTestId('reviews-round-panel')
        expect(within(rounds).getByRole('heading', { level: 2 }).textContent).toBe('Feedback rounds')
        expect(within(rounds).queryByTestId('reviews-effort-table')).toBeNull()
        const planned = screen.getByTestId('reviews-round-1')
        expect(planned.textContent).toContain('the planner')
        expect(within(planned).getByRole('link', { name: 'run:20' })).toBeTruthy()
        expect(screen.getByTestId('reviews-round-2').textContent).toContain('you, on the web')
        const unplanned = screen.getByTestId('reviews-round-run-22')
        expect(unplanned.textContent).toContain('no plan')
        expect(within(unplanned).getByRole('link', { name: 'run:22' })).toBeTruthy()
    })

    it("times canopy's turnaround on each round, and says why one has none", async () => {
        await renderPage(REPORT)
        expect(within(await screen.findByTestId('reviews-round-table')).getByText('turnaround')).toBeTruthy()
        expect([turnaround(1).textContent, turnaround(2).textContent, turnaround('run-22').textContent]).toEqual([
            '5.5h',
            '–',
            '2.0h',
        ])
        fireEvent.focus(within(turnaround(2)).getByText('–'))
        expect((await screen.findAllByText('No resume went ahead on it yet')).length).toBeGreaterThan(0)
    })

    it("heads canopy's reviewer with tiles, then its runs, dismissals by reason, and the trust line", async () => {
        await renderPage(REPORT)
        const tiles = await screen.findByTestId('reviews-canopy-tiles')
        expect(
            within(tiles)
                .getAllByRole('term')
                .map((t) => t.textContent),
        ).toEqual(['runs', 'cost', 'findings dismissed', 'drafts published'])
        expect(
            ['runs', 'cost', 'dismissed', 'published'].map(
                (key) => within(tiles).getByTestId(`reviews-canopy-${key}`).textContent,
            ),
        ).toEqual(['3', '$0.50', '1', '1'])
        expect(screen.getAllByTestId('reviews-run')).toHaveLength(2)
        const dismissals = screen.getAllByTestId('reviews-dismissal')
        expect(dismissals.map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([['wrong', '1', '']])
        expect(screen.getByTestId('reviews-canopy-trust').textContent).toContain('without asking you')
    })

    it('lists each PR with its first review against the slowest, approvals, rounds, and what they cost', async () => {
        await renderPage(REPORT)
        const [row] = within(await screen.findByTestId('reviews-pull-request-table')).getAllByTestId(
            'reviews-pull-request',
        )
        expect([...(row?.children ?? [])].slice(1).map((cell) => cell.textContent)).toEqual([
            'PROJ-1',
            '3.0h',
            '',
            '3',
            '1',
            '1',
            '1',
            '2',
            '1',
            '$2.50',
            '–',
        ])
        expect(bars(row)).toEqual(['100%'])
    })

    it('says so when nothing happened', async () => {
        await renderPage({
            ...REPORT,
            reviews: 0,
            first_reviews: 0,
            median_first_review_hours: null,
            untimed: 0,
            turnarounds: 0,
            median_turnaround_hours: null,
            median_turnaround: null,
            activity: [],
            reviewers: [],
            pull_requests: [],
            rounds: [],
            efforts: [],
            review_runs: [],
            dismissals: [],
            drafts: [],
        })
        expect(await screen.findByText('no reviews on no PRs · no first review timed over 7 days')).toBeTruthy()
        expect(screen.getByText("no first review on GitHub's clock came in these 7 days")).toBeTruthy()
        expect(screen.getByText("nobody left feedback on canopy's PRs in these 7 days")).toBeTruthy()
        expect(screen.getByText("nobody reviewed or commented on canopy's PRs in these 7 days")).toBeTruthy()
        // With nothing to draw there is nothing to export.
        expect(screen.queryByRole('button', { name: 'Export' })).toBeNull()
        expect(screen.getByText('no feedback plan was written in these 7 days')).toBeTruthy()
        expect(screen.getByText('no feedback round in these 7 days')).toBeTruthy()
        expect(screen.getByText('canopy reviewed nothing in these 7 days')).toBeTruthy()
        expect(screen.queryByTestId('reviews-dismissal-table')).toBeNull()
        expect(screen.getByTestId('reviews-turnaround').textContent).toBe('–')
    })
})
