import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { StartedRange } from '@/lib/sessions'

import { StartedFilter } from './started-filter'

afterEach(cleanup)

// A filter nothing listens to, for a test of what the fields show.
function noFilter(): void {
    // Nothing hears it.
}

function first() {
    return screen.getByLabelText<HTMLInputElement>('Started on or after')
}

function last() {
    return screen.getByLabelText<HTMLInputElement>('Started on or before')
}

describe('StartedFilter', () => {
    it('opens empty, and filters by each day a field comes to hold', () => {
        const onFilter = vi.fn<(range: StartedRange | undefined) => void>()
        render(<StartedFilter range={undefined} onFilter={onFilter} />)
        expect([first().value, last().value]).toEqual(['', ''])
        expect(screen.queryByRole('button')).toBeNull()

        fireEvent.change(first(), { target: { value: '2026-10-01' } })
        expect(onFilter).toHaveBeenLastCalledWith({ from: '2026-10-01', to: undefined })
        fireEvent.change(last(), { target: { value: '2026-10-08' } })
        expect(onFilter).toHaveBeenLastCalledWith({ from: '2026-10-01', to: '2026-10-08' })
    })

    it("stops each field's calendar at the other's day", () => {
        render(<StartedFilter range={{ from: '2026-10-01', to: '2026-10-08' }} onFilter={noFilter} />)
        expect(first().max).toBe('2026-10-08')
        expect(last().min).toBe('2026-10-01')
    })

    it('filters by nothing of a year half typed, and keeps it in the field', () => {
        const onFilter = vi.fn<(range: StartedRange | undefined) => void>()
        render(<StartedFilter range={{ to: '2026-10-08' }} onFilter={onFilter} />)
        // Typing 2026 over a year passes through 0002, a day long before any session.
        fireEvent.change(first(), { target: { value: '0002-10-01' } })
        expect(onFilter).toHaveBeenLastCalledWith({ from: undefined, to: '2026-10-08' })
        expect(first().value).toBe('0002-10-01')
        expect(first().getAttribute('aria-invalid')).toBeNull()
    })

    it('marks both fields while the last day is before the first', () => {
        const onFilter = vi.fn<(range: StartedRange | undefined) => void>()
        render(<StartedFilter range={{ from: '2026-10-08' }} onFilter={onFilter} />)
        fireEvent.change(last(), { target: { value: '2026-10-01' } })
        expect(onFilter).toHaveBeenLastCalledWith({ from: '2026-10-08', to: '2026-10-01' })
        expect(first().getAttribute('aria-invalid')).toBe('true')
        expect(last().getAttribute('aria-invalid')).toBe('true')
    })

    it('clears each day by its own button, and the range with the last of them', () => {
        const onFilter = vi.fn<(range: StartedRange | undefined) => void>()
        render(<StartedFilter range={{ from: '2026-10-01', to: '2026-10-08' }} onFilter={onFilter} />)
        fireEvent.click(screen.getByRole('button', { name: 'Clear the first day' }))
        expect(onFilter).toHaveBeenLastCalledWith({ from: undefined, to: '2026-10-08' })
        expect(first().value).toBe('')
        fireEvent.click(screen.getByRole('button', { name: 'Clear the last day' }))
        expect(onFilter).toHaveBeenLastCalledWith(undefined)
    })

    it('shows a range changed from outside it, as Back changes it', () => {
        const { rerender } = render(<StartedFilter range={{ from: '2026-10-01' }} onFilter={noFilter} />)
        rerender(<StartedFilter range={{ to: '2026-10-08' }} onFilter={noFilter} />)
        expect([first().value, last().value]).toEqual(['', '2026-10-08'])
        rerender(<StartedFilter range={undefined} onFilter={noFilter} />)
        expect([first().value, last().value]).toEqual(['', ''])
    })
})
