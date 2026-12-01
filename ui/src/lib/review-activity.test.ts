import { describe, expect, it } from 'vitest'

import type { ReviewsActivity, ReviewsDay } from '@/api/types'
import type { Clock } from '@/lib/clock'

import {
    ACTIVITY_SERIES,
    activityCaption,
    activityChart,
    activityFileName,
    activityRows,
    activitySvg,
    MAX_LANES,
} from './review-activity'

const CLOCK: Clock = { hours: '24', zone: true }

const DAYS: ReviewsDay[] = ['2026-10-06', '2026-10-07', '2026-10-08'].map((day) => ({
    day,
    start: `${day}T00:00:00Z`,
    first_reviews: [0, 0, 0, 0],
    median_wait_hours: null,
}))

function left(day: string, author: string, counts: Partial<ReviewsActivity> = {}): ReviewsActivity {
    return { day, author, approved: 0, changes_requested: 0, commented: 0, comments: 0, ...counts }
}

const ACTIVITY = [
    left('2026-10-06', 'dana', { changes_requested: 1, comments: 3 }),
    left('2026-10-08', 'carol', { commented: 1 }),
    left('2026-10-08', 'dana', { approved: 1 }),
]

const COLORS = {
    surface: 'white',
    text: 'black',
    muted: 'gray',
    line: 'silver',
    fills: ['green', 'red', 'blue', 'gray'],
}

describe('activityChart', () => {
    it('lays a lane per reviewer over every day, the busiest first, on one scale', () => {
        const chart = activityChart(ACTIVITY, DAYS, CLOCK)
        expect(chart.lanes.map((lane) => [lane.key, lane.name, lane.total])).toEqual([
            ['who:dana', 'dana', 5],
            ['who:carol', 'carol', 1],
        ])
        expect(chart.lanes[0]?.cells.map((cell) => [cell.day, cell.counts, cell.total])).toEqual([
            ['2026-10-06', [0, 1, 0, 3], 4],
            ['2026-10-07', [0, 0, 0, 0], 0],
            ['2026-10-08', [1, 0, 0, 0], 1],
        ])
        expect(chart.lanes[0]?.cells[0]?.hint).toBe('dana, Oct 6: 1 request for changes, 3 comments')
        expect(chart.peak).toBe(4)
        expect(chart.axis.map((day) => day.label)).toEqual(['Oct 6', 'Oct 7', 'Oct 8'])
    })

    it('folds the reviewers past the lanes it has room for into one, and names every fifth day of a month', () => {
        const many = Array.from({ length: MAX_LANES + 2 }, (_, i) =>
            left('2026-10-08', `r${i}`, { comments: MAX_LANES + 2 - i }),
        )
        const chart = activityChart(many, DAYS, CLOCK)
        expect(chart.lanes).toHaveLength(MAX_LANES + 1)
        expect(chart.lanes.at(-1)).toMatchObject({ key: 'others', name: '2 others', total: 3 })
        const month = Array.from({ length: 30 }, (_, i) => ({
            ...DAYS[0],
            day: `2026-09-${String(i + 1).padStart(2, '0')}`,
        })) as ReviewsDay[]
        expect(activityChart([], month, CLOCK).axis.filter((day) => day.label !== '')).toHaveLength(6)
        expect(activityChart([], month, CLOCK)).toMatchObject({ lanes: [], peak: 0 })
    })
})

describe('activityRows', () => {
    it("is a row for each reviewer's day under the series' names, with its sum", () => {
        expect(activityRows(ACTIVITY)).toEqual([
            ['day', 'reviewer', ...ACTIVITY_SERIES.map((series) => series.label), 'total'],
            ['2026-10-06', 'dana', '0', '1', '0', '3', '4'],
            ['2026-10-08', 'carol', '0', '0', '1', '0', '1'],
            ['2026-10-08', 'dana', '1', '0', '0', '0', '1'],
        ])
    })
})

describe('a saved picture', () => {
    it("is named for the window's first and last days, and captioned with what it holds", () => {
        expect(activityFileName({ per_day: DAYS })).toBe('canopy-review-activity-2026-10-06-to-2026-10-08')
        expect(activityFileName({ per_day: [] })).toBe('canopy-review-activity')
        expect(activityCaption({ days: 3, per_day: DAYS, activity: ACTIVITY }, CLOCK)).toBe(
            '3 days to Oct 8 · 6 reviews and comments from 2 reviewers',
        )
    })

    it('draws a bar for each kind left, a name and a total for each lane, and the axis', () => {
        const svg = activitySvg(activityChart(ACTIVITY, DAYS, CLOCK), { title: 'Who', caption: 'when', colors: COLORS })
        const drawn = new DOMParser().parseFromString(svg, 'image/svg+xml')
        expect(drawn.querySelector('parsererror')).toBeNull()
        const texts = [...drawn.querySelectorAll('text')].map((t) => t.textContent)
        expect(texts).toEqual(expect.arrayContaining(['Who', 'when', 'dana', '5', 'carol', '1', 'Oct 6', 'Oct 8']))
        // The surface, a swatch a series, and a bar for each of the four counts left.
        expect(drawn.querySelectorAll('rect')).toHaveLength(1 + ACTIVITY_SERIES.length + 4)
    })

    it("escapes a reviewer's name, GitHub's text, and cuts a long one", () => {
        const odd = [left('2026-10-08', '<script>alert("x")</script>&', { comments: 1 })]
        const svg = activitySvg(activityChart(odd, DAYS, CLOCK), { title: 'Who', caption: '', colors: COLORS })
        expect(svg).not.toContain('<script>')
        const drawn = new DOMParser().parseFromString(svg, 'image/svg+xml')
        expect(drawn.querySelector('script')).toBeNull()
        expect([...drawn.querySelectorAll('text')].some((t) => t.textContent === '<script>alert("x")</s…')).toBe(true)
    })
})
