import { useEffect } from 'react'

import type { AttentionItem, EpicSummary, RunState, TaskSummary, TicketSummary } from '@/api/types'
import { ask, bySeverity, severity, shownDetail } from '@/lib/attention'
import type { Ask } from '@/lib/attention'
import { EPIC_LOOK, epicTitle } from '@/lib/epics'
import { phaseLabel } from '@/lib/phase'
import { epicRef, taskRef } from '@/lib/refs'
import { storedSetting, useStoredSetting } from '@/lib/stored-setting'
import { TASK_LOOK, taskTitle } from '@/lib/tasks'
import { ticketQueryOf } from '@/lib/ticket-filter'

/**
 * The Work page's list (ui/DESIGN.md, "Work"): the tickets, the tasks, and the epics as one list, in groups by whose
 * move each is. It is made here from the lists the server already sends, so a row says what its own page does.
 */

/** The kinds of work the list holds, in the order its filter offers them. */
export const WORK_KINDS = ['ticket', 'task', 'epic'] as const

/** One of `WORK_KINDS`. */
export type WorkKind = (typeof WORK_KINDS)[number]

/**
 * The list's groups, in its order: a task that failed and the operator has not opened, what waits on them, a ticket
 * nothing has moved for a week, the rest of what is open, and what ended.
 */
export const WORK_GROUPS = ['failed', 'waiting', 'still', 'open', 'ended'] as const

/** One of `WORK_GROUPS`. */
export type WorkGroup = (typeof WORK_GROUPS)[number]

/** Each group's heading. */
export const WORK_GROUP_LABEL: Record<WorkGroup, string> = {
    failed: 'Failed, not opened yet',
    waiting: 'Waiting on you',
    still: 'Standing still',
    open: 'Also open',
    ended: 'Ended',
}

/** A piece of work, as the list shows it. */
export interface WorkRow {
    /** What it is: a ticket, a task, or an epic. */
    kind: WorkKind
    /** Its reference, unique in the list: `ABC-102`, `task:4`, `epic:2`. */
    ref: string
    /** Its id as its page's path takes it. */
    id: string
    /** Its name in one line; null for a ticket the overseer has not named. */
    title: string | null
    /** The group it is in. */
    group: WorkGroup
    /** The run state whose dot and color its lead wears. */
    state: RunState
    /** What the row leads with: what to do, where it waits on the operator, else where it stands. */
    lead: string
    /** What its agent may do, in a word, while it is open: `pushes`, `plans`; null once it ended or nothing may yet. */
    may: string | null
    /** The last thing said of it, one line; null when the lists hold none. */
    said: string | null
    /** The time its age counts from: since it began to wait, for one that waits, else since it last moved. */
    at: string
}

/** What the page and the nav's count are made from: the lists as the server sends them. */
export interface WorkLists {
    /** The tickets, the most recently active ones the server lists. */
    tickets: readonly TicketSummary[]
    /** Every task. */
    tasks: readonly TaskSummary[]
    /** Every epic. */
    epics: readonly EpicSummary[]
    /** The attention list, whole. */
    attention: readonly AttentionItem[]
}

const WEEK_MS = 7 * 24 * 60 * 60 * 1000

// What a row that waits on the operator asks of them, by what its attention item does (`ask`).
const LEAD: Record<Ask, string> = {
    run: 'fix',
    'pull-request': 'look',
    reply: 'answer',
    plan: 'approve plan',
    'feedback-plan': 'approve plan',
    memory: 'look',
    drafts: 'send drafts',
    review: 'read review',
    question: 'answer',
    task: 'answer',
    epic: 'approve plan',
    model: 'pick a model',
    command: 'look',
    ticket: 'look',
    none: 'look',
}

/**
 * Every piece of work, group by group in `WORK_GROUPS`' order. What waits is in the attention list's order, then what
 * only its own summary says waits, the longest first; what stands still, the longest first; the rest, the newest
 * activity first. `opened` holds the failed runs the operator has opened (`openedKey`), and `now` is the time in ms.
 */
export function workRows(lists: WorkLists, opened: ReadonlySet<string>, now: number): WorkRow[] {
    const asks = asksByRef(lists.attention)
    const rows = [
        ...lists.tickets.map((ticket) => ticketRow(ticket, asks.get(ticket.key) ?? [], now)),
        ...lists.tasks.map((task) => taskRow(task, asks.get(taskRef(task.id)) ?? [], opened, now)),
        ...lists.epics.map((epic) => epicRow(epic, asks.get(epicRef(epic.id)) ?? [])),
    ]
    const place = new Map([...asks.keys()].map((ref, i) => [ref, i]))
    const inAttentionOrder = (a: WorkRow, b: WorkRow) => {
        const last = place.size
        const by = (place.get(a.ref) ?? last) - (place.get(b.ref) ?? last)
        return by === 0 ? oldestFirst(a, b) : by
    }
    return WORK_GROUPS.flatMap((group) => {
        const held = rows.filter((row) => row.group === group)
        if (group === 'waiting') {
            return held.toSorted(inAttentionOrder)
        }
        return held.toSorted((a, b) => (group === 'still' ? oldestFirst(a, b) : oldestFirst(b, a)))
    })
}

/** How many rows of each kind there are. */
export function countKinds(rows: readonly WorkRow[]): Record<WorkKind, number> {
    const counts: Record<WorkKind, number> = { ticket: 0, task: 0, epic: 0 }
    for (const row of rows) {
        counts[row.kind] += 1
    }
    return counts
}

/** Whether the list shows a row: its kind and group are the ones chosen, and what it shows holds every word of `q`. */
export function workShown(row: WorkRow, filter: WorkFilter): boolean {
    const text = [row.ref, row.kind, row.lead, row.title, row.said].join(' ').toLowerCase()
    const words = filter.q?.toLowerCase().trim().split(/\s+/u) ?? []
    return (
        (filter.kind === undefined || row.kind === filter.kind) &&
        (filter.show === undefined || row.group === filter.show) &&
        words.every((word) => text.includes(word))
    )
}

/** The page's filters, as its address holds them, each undefined when it is not set. */
export interface WorkFilter {
    /** The kind chosen, `?kind=`. */
    kind?: WorkKind | undefined
    /** The group chosen, `?show=`. */
    show?: WorkGroup | undefined
    /** Words each row holds, `?q=`. */
    q?: string | undefined
}

/** The filters a raw search holds: every key returned, undefined for a value the page does not offer. */
export function workFilterOf(search: Record<string, unknown>): WorkFilter {
    return {
        kind: WORK_KINDS.find((kind) => kind === search['kind']),
        show: WORK_GROUPS.find((group) => group === search['show']),
        q: ticketQueryOf(search['q']),
    }
}

/** A failed run of a task, as this browser keeps that its page was opened: a rerun that fails is new again. */
export function openedKey(task: Pick<TaskSummary, 'id' | 'latest'>): string {
    return `${taskRef(task.id)}#${String(task.latest?.id ?? 0)}`
}

/** Whether a task failed, or ended in a way a person must look at: what the tasks list colors so (`TASK_LOOK`). */
export function taskFailed(task: Pick<TaskSummary, 'standing'>): boolean {
    return TASK_LOOK[task.standing].state === 'failed'
}

// The most failed runs kept as opened: far more than fail in the week one stays new.
const OPENED_MAX = 200

/** The stored list of opened runs, or empty for anything that is not one. */
export function parseOpened(raw: string | null): ReadonlySet<string> {
    try {
        const value: unknown = JSON.parse(raw ?? '[]')
        return new Set(Array.isArray(value) ? value.filter((key) => typeof key === 'string') : [])
    } catch {
        return new Set()
    }
}

const openedSetting = storedSetting({
    key: 'canopy-opened-failures',
    parse: parseOpened,
    serialize: (value: ReadonlySet<string>) => JSON.stringify([...value]),
})

/** The failed runs of tasks whose page was opened in this browser. Re-renders on a change from this tab or another. */
export function useOpenedFailures(): ReadonlySet<string> {
    return useStoredSetting(openedSetting)
}

/** Keeps that the operator is on a task's page, if its latest run failed, so the failure is new to them no longer. */
export function useOpensFailure(task: Pick<TaskSummary, 'id' | 'latest' | 'standing'>): void {
    const key = taskFailed(task) ? openedKey(task) : null
    useEffect(() => {
        const opened = openedSetting.get()
        if (key !== null && !opened.has(key)) {
            openedSetting.set(new Set([...opened, key].slice(-OPENED_MAX)))
        }
    }, [key])
}

function oldestFirst(a: WorkRow, b: WorkRow): number {
    return Date.parse(a.at) - Date.parse(b.at)
}

/** The attention items about each piece of work, by its reference, the most severe first, as the list orders them. */
function asksByRef(attention: readonly AttentionItem[]): Map<string, AttentionItem[]> {
    const asks = new Map<string, AttentionItem[]>()
    for (const item of bySeverity([...attention])) {
        const ref =
            item.task === null ? (item.epic === null ? item.ticket_key : epicRef(item.epic)) : taskRef(item.task)
        if (ref !== null && !item.finding) {
            asks.set(ref, [...(asks.get(ref) ?? []), item])
        }
    }
    return asks
}

/** What a waiting row leads with, and says: its first item's ask, and how many more it has. */
function waitingOn(first: AttentionItem, more: number, lead: string): Pick<WorkRow, 'state' | 'lead' | 'said' | 'at'> {
    return {
        state: severity(first) === 'failed' ? 'failed' : 'blocked',
        lead: more === 0 ? lead : `${lead} +${String(more)}`,
        said: firstLine(shownDetail(first)),
        at: first.since,
    }
}

// The items that need an answer: broken, or waiting on the operator's own; a PR parked on a reviewer is neither.
function needsYou(items: readonly AttentionItem[]): AttentionItem[] {
    return items.filter((item) => severity(item) === 'failed' || severity(item) === 'waiting')
}

function ticketRow(ticket: TicketSummary, items: readonly AttentionItem[], now: number): WorkRow {
    const base = {
        kind: 'ticket',
        ref: ticket.key,
        id: ticket.key,
        title: ticket.title,
        // A plan that waits on approval is what stands between the ticket and its branch.
        may: ticket.done || ticket.plan_waits ? null : 'pushes',
        said: null,
        at: ticket.active_at,
    } as const
    const asks = needsYou(items)
    const [first] = asks
    if (first !== undefined) {
        return { ...base, group: 'waiting', ...waitingOn(first, asks.length - 1, LEAD[ask(first, ticket)]) }
    }
    if (ticket.done) {
        return { ...base, group: 'ended', state: 'done', lead: 'done' }
    }
    // The overseer raises these on its next tick; until it does, the ticket's own summary says so.
    if (ticket.plan_waits || ticket.feedback_plan !== null) {
        const said = ticket.plan_waits ? 'A plan waits on your approval.' : 'A feedback plan waits on your approval.'
        return { ...base, group: 'waiting', state: 'blocked', lead: 'approve plan', said }
    }
    if (ticket.awaiting !== null) {
        return { ...base, group: 'waiting', state: 'blocked', lead: 'answer', said: 'A question waits on your reply.' }
    }
    if (ticket.running_run !== null) {
        return { ...base, group: 'open', state: 'running', lead: 'running', said: phaseLabel(ticket) }
    }
    const still = items.length === 0 && now - Date.parse(ticket.active_at) > WEEK_MS
    return { ...base, group: still ? 'still' : 'open', state: 'stopped', lead: phaseLabel(ticket) }
}

function taskRow(
    task: TaskSummary,
    items: readonly AttentionItem[],
    opened: ReadonlySet<string>,
    now: number,
): WorkRow {
    const look = TASK_LOOK[task.standing]
    const at = task.latest?.ended_at ?? task.latest?.started_at ?? task.submitted_at
    const ended = look.state === 'failed' || task.standing === 'done' || task.standing === 'stopped'
    const base = {
        kind: 'task',
        ref: taskRef(task.id),
        id: String(task.id),
        title: taskTitle(task.text),
        may: ended ? null : 'pushes',
        said: firstLine(task.latest?.summary ?? ''),
        at: task.standing === 'stopped' ? (task.stopped_at ?? at) : at,
        state: look.state,
        lead: look.word,
    } as const
    const asks = needsYou(items)
    const [first] = asks
    if (first !== undefined) {
        const lead = severity(first) === 'failed' ? 'fix' : LEAD.task
        return { ...base, group: 'waiting', ...waitingOn(first, asks.length - 1, lead) }
    }
    if (look.state === 'blocked') {
        return { ...base, group: 'waiting' }
    }
    // Past a week a failure is history: without that, a browser that has opened nothing would raise every old one.
    if (look.state === 'failed' && !opened.has(openedKey(task)) && now - Date.parse(at) < WEEK_MS) {
        return { ...base, group: 'failed' }
    }
    return { ...base, group: ended ? 'ended' : 'open' }
}

function epicRow(epic: EpicSummary, items: readonly AttentionItem[]): WorkRow {
    const look = EPIC_LOOK[epic.standing]
    const stopped = epic.standing === 'stopped'
    const base = {
        kind: 'epic',
        ref: epicRef(epic.id),
        id: String(epic.id),
        title: epicTitle(epic.text),
        may: stopped ? null : 'plans',
        said: null,
        at: epic.stopped_at ?? epic.submitted_at,
        state: look.state,
        lead: look.word,
    } as const
    const asks = needsYou(items)
    const [first] = asks
    if (first !== undefined) {
        const lead = severity(first) === 'failed' ? 'fix' : LEAD.epic
        return { ...base, group: 'waiting', ...waitingOn(first, asks.length - 1, lead) }
    }
    // Proposed waits on an approval, unplanned on a reply.
    const waits = look.state === 'blocked' || look.state === 'failed'
    return { ...base, group: stopped ? 'ended' : waits ? 'waiting' : 'open' }
}

function firstLine(text: string): string | null {
    const [line = ''] = text.trim().split('\n', 1)
    return line === '' ? null : line
}
