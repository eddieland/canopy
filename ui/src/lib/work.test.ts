import { act, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { mockAttention, mockEpics, mockTasks, mockTickets } from '@/api/mocks'
import type { AttentionItem, EpicSummary, TaskSummary, TicketSummary } from '@/api/types'

import { openedKey, parseOpened, useOpenedFailures, useOpensFailure, workFilterOf, workRows, workShown } from './work'
import type { WorkLists } from './work'

const NOW = Date.parse('2026-10-08T12:30:00Z')
const HOUR_AGO = '2026-10-08T11:30:00Z'
const LONG_AGO = '2026-09-20T12:00:00Z'

function ticket(key: string, fields: Partial<TicketSummary> = {}): TicketSummary {
    const quiet = { done: false, awaiting: null, running_run: null, plan_waits: false, feedback_plan: null } as const
    return { ...(mockTickets[0] as TicketSummary), ...quiet, key, active_at: HOUR_AGO, phase: 'ci_red', ...fields }
}

function task(id: number, fields: Partial<TaskSummary> = {}): TaskSummary {
    return { ...(mockTasks[0] as TaskSummary), id, latest: null, submitted_at: HOUR_AGO, stopped_at: null, ...fields }
}

function epic(id: number, fields: Partial<EpicSummary> = {}): EpicSummary {
    return { ...(mockEpics[0] as EpicSummary), id, submitted_at: LONG_AGO, stopped_at: null, ...fields }
}

function item(fields: Partial<AttentionItem>): AttentionItem {
    const bare = { ticket_key: null, task: null, epic: null, run: null, review: null, finding: false } as const
    return { ...(mockAttention[0] as AttentionItem), ...bare, since: HOUR_AGO, ...fields }
}

const NONE: WorkLists = { tickets: [], tasks: [], epics: [], attention: [], hidden: new Set() }

// Each row's reference by its group, in the list's order.
function grouped(lists: Partial<WorkLists>, opened: string[] = []): string[] {
    const all = { ...NONE, ...lists }
    return workRows(all, new Set(opened), NOW).map(({ group, ref }) => `${group} ${ref}`)
}

describe('workRows', () => {
    it('puts a failed task first until its page is opened, and a week on lets it go', () => {
        const failed = task(2, { standing: 'crashed' })
        expect(grouped({ tasks: [failed] })).toEqual(['failed task:2'])
        expect(grouped({ tasks: [failed] }, [openedKey(failed)])).toEqual(['ended task:2'])
        expect(grouped({ tasks: [task(2, { standing: 'failed', submitted_at: LONG_AGO })] })).toEqual(['ended task:2'])
    })

    it('lists what waits on the operator in the attention list order, whatever its kind', () => {
        const attention = [
            item({ id: 'b', reason: 'worker_failed', ticket_key: 'ABC-1' }),
            item({ id: 'a', reason: 'awaiting_reply', task: 4, since: '2026-10-08T09:00:00Z' }),
        ]
        const lists = {
            tickets: [ticket('ABC-2', { plan_waits: true }), ticket('ABC-1')],
            tasks: [task(4, { standing: 'awaiting_reply' })],
            epics: [epic(1, { standing: 'proposed' })],
            attention,
        }
        // The two on no attention item come last, the longest wait first.
        expect(grouped(lists)).toEqual(['waiting ABC-1', 'waiting task:4', 'waiting epic:1', 'waiting ABC-2'])
    })

    it('says a ticket stands still a week after it last moved, unless something else has it', () => {
        const tickets = [
            ticket('ABC-1', { active_at: LONG_AGO }),
            ticket('ABC-2', { active_at: LONG_AGO, running_run: 7 }),
            ticket('ABC-3', { active_at: LONG_AGO }),
            ticket('ABC-4', { active_at: LONG_AGO, done: true }),
            ticket('ABC-5'),
        ]
        // A PR parked on its reviewer is on Attention, so it is nobody's oversight.
        const attention = [item({ reason: 'needs_reviewer', ticket_key: 'ABC-3' })]
        expect(grouped({ tickets, attention })).toEqual([
            'still ABC-1',
            'open ABC-2',
            'open ABC-5',
            'open ABC-3',
            'ended ABC-4',
        ])
    })

    it('leads a waiting row with what to do, says how many more it asks, and counts its age from the ask', () => {
        const attention = [
            item({ id: 'a', reason: 'drafts_waiting', ticket_key: 'ABC-1', detail: '3 drafted replies\nmore' }),
            item({ id: 'b', reason: 'worker_failed', ticket_key: 'ABC-1', since: '2026-10-08T12:00:00Z' }),
        ]
        const [row] = workRows({ ...NONE, tickets: [ticket('ABC-1')], attention }, new Set(), NOW)
        expect(row).toMatchObject({ lead: 'send drafts +1', said: '3 drafted replies', at: HOUR_AGO, state: 'blocked' })
    })

    it('drops what the operator answered since the tick that listed it', () => {
        const attention = [item({ reason: 'awaiting_reply', ticket_key: 'ABC-1' })]
        expect(grouped({ tickets: [ticket('ABC-1', { start: 'started', awaiting: null })], attention })).toEqual([
            'open ABC-1',
        ])
    })

    it('ends a ticket the operator stopped, and never says one they hid stands still', () => {
        const old = { active_at: LONG_AGO }
        const tickets = [ticket('ABC-1', { ...old, start: 'stopped' }), ticket('ABC-2', old)]
        expect(grouped({ tickets, hidden: new Set(['ABC-2']) })).toEqual(['open ABC-2', 'ended ABC-1'])
    })

    it('waits on the operator for anything that holds the work up, and not for a note on finished work', () => {
        const attention = [
            item({ id: 'a', reason: 'needs_author', ticket_key: 'ABC-1' }),
            item({ id: 'b', reason: 'epic_plan_failed', epic: 1 }),
            item({ id: 'c', reason: 'task_ticket_unrecorded', task: 5 }),
        ]
        const lists = {
            ...NONE,
            tickets: [ticket('ABC-1')],
            tasks: [task(5, { standing: 'done' })],
            epics: [epic(1, { standing: 'unplanned' })],
            attention,
        }
        const rows = workRows(lists, new Set(), NOW).map(({ group, ref, lead }) => [group, ref, lead])
        expect(rows).toEqual([
            ['waiting', 'ABC-1', 'look'],
            ['waiting', 'epic:1', 'answer'],
            ['ended', 'task:5', 'done'],
        ])
    })

    it('says what an open row may do, and not before its plan is approved or once it ended', () => {
        const lists = {
            ...NONE,
            tickets: [ticket('ABC-1'), ticket('ABC-2', { plan_waits: true }), ticket('ABC-3', { done: true })],
            epics: [epic(1, { standing: 'approved' })],
        }
        const may = Object.fromEntries(workRows(lists, new Set(), NOW).map((row) => [row.ref, row.may]))
        expect(may).toEqual({ 'ABC-1': 'pushes', 'ABC-2': null, 'ABC-3': null, 'epic:1': 'plans' })
    })
})

describe('the filters', () => {
    it('keeps what the page offers from an address, and drops the rest', () => {
        expect(workFilterOf({ kind: 'task', show: 'ended', q: 'retry' })).toEqual({
            kind: 'task',
            show: 'ended',
            q: 'retry',
        })
        expect(workFilterOf({ kind: 'chore', show: 1, q: '  ' })).toEqual({
            kind: undefined,
            show: undefined,
            q: undefined,
        })
    })

    it('finds a row by every word it shows, its state among them', () => {
        const lists = { ...NONE, tasks: [task(2, { standing: 'crashed' })] }
        const [row] = workRows(lists, new Set(), NOW)
        expect(row && workShown(row, { q: 'CRASHED task:2' })).toBe(true)
        expect(row && workShown(row, { q: 'crashed ticket' })).toBe(false)
        expect(row && workShown(row, { kind: 'epic' })).toBe(false)
        expect(row && workShown(row, { kind: 'task', show: 'failed' })).toBe(true)
        const [open] = workRows({ ...NONE, tickets: [ticket('ABC-1')] }, new Set(), NOW)
        expect(open && workShown(open, { q: 'pushes' })).toBe(true)
    })
})

describe('the failures opened', () => {
    it('keeps a failure only once its page is in a tab the operator is looking at', () => {
        localStorage.clear()
        const failed = task(2, { standing: 'failed' })
        const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
        const { result } = renderHook(() => {
            useOpensFailure(failed)
            return useOpenedFailures()
        })
        expect(result.current.size).toBe(0)
        visibility.mockReturnValue('visible')
        act(() => void document.dispatchEvent(new Event('visibilitychange')))
        expect([...result.current]).toEqual([openedKey(failed)])
        visibility.mockRestore()
    })

    it('reads an empty list from anything that is not one', () => {
        expect([...parseOpened('["task:2#5", 3]')]).toEqual(['task:2#5'])
        expect(parseOpened('{').size).toBe(0)
        expect(parseOpened(null).size).toBe(0)
    })
})
