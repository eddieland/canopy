import { describe, expect, it } from 'vitest'

import { mockAttention, mockEpics, mockTasks, mockTickets } from '@/api/mocks'
import type { AttentionItem, EpicSummary, TaskSummary, TicketSummary } from '@/api/types'

import { openedKey, parseOpened, workFilterOf, workRows, workShown } from './work'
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

// Each row's reference by its group, in the list's order.
function grouped(lists: Partial<WorkLists>, opened: string[] = []): string[] {
    const all = { tickets: [], tasks: [], epics: [], attention: [], ...lists }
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
            item({ id: 'a', reason: 'awaiting_reply', task: 4, since: '2026-10-08T09:00:00Z' }),
            item({ id: 'b', reason: 'worker_failed', ticket_key: 'ABC-1' }),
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
            'open ABC-5',
            'open ABC-2',
            'open ABC-3',
            'ended ABC-4',
        ])
    })

    it('leads a waiting row with what to do, says how many more it asks, and counts its age from the ask', () => {
        const attention = [
            item({ id: 'a', reason: 'drafts_waiting', ticket_key: 'ABC-1', detail: '3 drafted replies\nmore' }),
            item({ id: 'b', reason: 'plan_review', ticket_key: 'ABC-1', since: '2026-10-08T12:00:00Z' }),
        ]
        const [row] = workRows({ tickets: [ticket('ABC-1')], tasks: [], epics: [], attention }, new Set(), NOW)
        expect(row).toMatchObject({ lead: 'send drafts +1', said: '3 drafted replies', at: HOUR_AGO, state: 'blocked' })
    })

    it('says what an open row may do, and not before its plan is approved or once it ended', () => {
        const lists = {
            tickets: [ticket('ABC-1'), ticket('ABC-2', { plan_waits: true }), ticket('ABC-3', { done: true })],
            tasks: [],
            epics: [epic(1, { standing: 'approved' })],
            attention: [],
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
        const lists = { tickets: [], tasks: [task(2, { standing: 'crashed' })], epics: [], attention: [] }
        const [row] = workRows(lists, new Set(), NOW)
        expect(row && workShown(row, { q: 'CRASHED task:2' })).toBe(true)
        expect(row && workShown(row, { q: 'crashed ticket' })).toBe(false)
        expect(row && workShown(row, { kind: 'epic' })).toBe(false)
    })
})

describe('the failures opened', () => {
    it('reads an empty list from anything that is not one', () => {
        expect([...parseOpened('["task:2#5", 3]')]).toEqual(['task:2#5'])
        expect(parseOpened('{').size).toBe(0)
        expect(parseOpened(null).size).toBe(0)
    })
})
