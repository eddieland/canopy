// The runs behind a report's figure: the filters a figure was counted by, as the run explorer's address holds them
// (`/reports/runs`), and in words. A figure's link names exactly what it counted, so the explorer's total equals it.

import type { ReportRuns, ReportRunsQuery, RunEffort, RunReason, WorkerRunKind, WorkerRunStatus } from '@/api/types'
import { counted } from '@/lib/descriptions'
import { dayOf, startedRangeOf, startedWords } from '@/lib/sessions'

/** The most runs a link names by id, as the server takes them (`MAX_IDS` in `canopy.core.evidence`). */
export const EVIDENCE_IDS = 500
/** The most tickets a link names, as the server takes them (`MAX_TICKETS` in `canopy.core.evidence`). */
export const EVIDENCE_TICKETS = 100
/** How many runs a page of the explorer lists. */
export const EVIDENCE_PAGE = 200
// The most characters a link says of its figure, in the page's one sentence.
const LABEL_MAX = 120
// The most tickets the sentence names one by one.
const TICKETS_NAMED = 3

// Every value of each closed list, held to the server's by the type.
const KINDS: Record<WorkerRunKind, true> = {
    implement: true,
    'fix-ci': true,
    resume: true,
    split: true,
    plan: true,
    'needs-plan': true,
    'feedback-plan': true,
}
const STATUSES: Record<WorkerRunStatus, true> = {
    running: true,
    done: true,
    blocked: true,
    failed: true,
    unknown: true,
    unpushed: true,
    crashed: true,
    timeout: true,
    stopped: true,
}
const REASONS: Record<RunReason, true> = {
    ci: true,
    review: true,
    reply: true,
    conflict: true,
    no_pr: true,
    retarget: true,
}
const EFFORTS: Record<RunEffort, true> = { small: true, medium: true, large: true }

/**
 * The filters a figure was counted by: worker and plan runs that pass every one given, each by any of its values.
 * With no `ids`, `tickets`, or `from`, the server reads the 30 days ending with `to`, or with today.
 */
export interface EvidenceSearch {
    /** The runs themselves, by id: at most `EVIDENCE_IDS`. */
    ids?: readonly number[] | undefined
    /** The tickets they worked, by key: at most `EVIDENCE_TICKETS`. */
    tickets?: readonly string[] | undefined
    /** The first day they started on, `2026-10-02`, on canopy's machine's clock, as the reports name days. */
    from?: string | undefined
    /** The last day they started on, itself included. */
    to?: string | undefined
    /** What they did. */
    kind?: readonly WorkerRunKind[] | undefined
    /** How they ended, or `running`. */
    status?: readonly WorkerRunStatus[] | undefined
    /** A repository they leased a worktree in. */
    repo?: string | undefined
    /** The model that served them, or, until a session names one, the one they asked for. */
    model?: string | undefined
    /** Why a resume ran; `ci` holds the retired `fix-ci` runs too. */
    reason?: RunReason | undefined
    /** How much work the planner judged the plan they followed, or wrote. */
    effort?: RunEffort | undefined
    /** What the figure is, in words, for the page to say: text, never a filter. */
    label?: string | undefined
}

/** One of the filters that decide which runs are shown: every key but the words that go with them. */
export type EvidenceFilter = Exclude<keyof EvidenceSearch, 'label'>

/**
 * The explorer's address, each list comma-separated, as the server takes it. One id alone is a number, which the
 * router writes bare where it would quote a string that reads as one.
 */
export interface RunsSearch {
    /** The runs, by id. */
    ids?: string | number | undefined
    /** The tickets, by key. */
    tickets?: string | undefined
    /** The first day. */
    from?: string | undefined
    /** The last day. */
    to?: string | undefined
    /** The kinds. */
    kind?: string | undefined
    /** The statuses. */
    status?: string | undefined
    /** The repository. */
    repo?: string | undefined
    /** The model. */
    model?: string | undefined
    /** The reason. */
    reason?: RunReason | undefined
    /** The effort. */
    effort?: RunEffort | undefined
    /** What the figure is, in words. */
    label?: string | undefined
    /** Which page of the runs, from 2: the first needs none. */
    page?: number | undefined
}

/** Whether `word` is a kind of run the explorer holds: a worker's or a plan's. */
export function isRunKind(word: string): word is WorkerRunKind {
    return Object.hasOwn(KINDS, word)
}

/** Whether `word` is a status of a run the explorer holds. */
export function isRunStatus(word: string): word is WorkerRunStatus {
    return Object.hasOwn(STATUSES, word)
}

/**
 * Whether a link can hold `search` whole. One that names more runs or tickets than the server takes, or a list of
 * none, would open other runs than its figure counted, so it is not a link at all.
 */
export function linkable(search: EvidenceSearch): boolean {
    const lists = [search.ids, search.tickets, search.kind, search.status]
    return (
        lists.every((list) => list === undefined || list.length > 0) &&
        (search.ids?.length ?? 0) <= EVIDENCE_IDS &&
        (search.tickets?.length ?? 0) <= EVIDENCE_TICKETS
    )
}

/** `search` as the explorer's address holds it, every key given, on its first page. */
export function runsSearch(search: EvidenceSearch): RunsSearch {
    return {
        ids: search.ids?.length === 1 ? search.ids[0] : search.ids?.join(','),
        tickets: search.tickets?.join(','),
        from: search.from,
        to: search.to,
        kind: search.kind?.join(','),
        status: search.status?.join(','),
        repo: search.repo,
        model: search.model,
        reason: search.reason,
        effort: search.effort,
        label: search.label?.slice(0, LABEL_MAX),
        page: undefined,
    }
}

/** What the explorer asks the server for `search`'s `page`, from 1. */
export function runsQuery(search: EvidenceSearch, page: number): ReportRunsQuery {
    return {
        ids: search.ids?.join(','),
        tickets: search.tickets?.join(','),
        from: search.from,
        to: search.to,
        kind: search.kind?.join(','),
        status: search.status?.join(','),
        repo: search.repo,
        model: search.model,
        reason: search.reason,
        effort: search.effort,
        limit: EVIDENCE_PAGE,
        offset: (page - 1) * EVIDENCE_PAGE,
    }
}

/** The filters an address names, read from whatever it holds: a value that is none of its filter's is left out. */
export function evidenceOf(raw: Record<string, unknown>): EvidenceSearch {
    const ids = listed(raw['ids'])
        .filter((id) => /^\d{1,15}$/u.test(id))
        .map(Number)
    return {
        ids: some(ids, EVIDENCE_IDS),
        tickets: some(listed(raw['tickets']), EVIDENCE_TICKETS),
        from: dayOf(raw['from']),
        to: dayOf(raw['to']),
        kind: some(listed(raw['kind']).filter((word) => isRunKind(word))),
        status: some(listed(raw['status']).filter((word) => isRunStatus(word))),
        repo: words(raw['repo']),
        model: words(raw['model']),
        reason: listed(raw['reason']).find((word): word is RunReason => Object.hasOwn(REASONS, word)),
        effort: listed(raw['effort']).find((word): word is RunEffort => Object.hasOwn(EFFORTS, word)),
        label: words(raw['label'])?.slice(0, LABEL_MAX),
    }
}

/** The page an address names, from 1. */
export function pageOf(raw: Record<string, unknown>): number {
    const page = raw['page']
    return typeof page === 'number' && Number.isSafeInteger(page) && page > 1 && page <= 50_000 ? page : 1
}

/**
 * `search` with `over` in place of its own filters, a key left undefined removed: another set of runs than the figure
 * the link came from counted, so the figure's words go with it.
 */
export function refined(search: EvidenceSearch, over: Partial<Record<EvidenceFilter, unknown>>): EvidenceSearch {
    return { ...search, ...over, label: undefined } as EvidenceSearch
}

/** One filter as its chip shows it: which, and its values in words. */
export interface FilterWords {
    /** The filters it stands for, which removing it removes: the two days go together. */
    keys: readonly EvidenceFilter[]
    /** What it filters by, such as `kind`. */
    name: string
    /** Its values, such as `implement or resume`. */
    value: string
}

/** Each filter `search` holds, in the order the page lists them. */
export function filterWords(search: EvidenceSearch): FilterWords[] {
    const { ids, tickets, kind, status, repo, model, reason, effort } = search
    const range = startedRangeOf(search.from, search.to)
    const found: (FilterWords | false)[] = [
        ids !== undefined && {
            keys: ['ids'],
            name: 'runs',
            value: ids.length > 3 ? `${ids.length} named` : either(ids),
        },
        tickets !== undefined && { keys: ['tickets'], name: 'tickets', value: ticketWords(tickets) },
        range !== undefined && {
            keys: ['from', 'to'],
            name: 'started',
            value: startedWords(range).replace('started ', ''),
        },
        kind !== undefined && { keys: ['kind'], name: 'kind', value: either(kind) },
        status !== undefined && { keys: ['status'], name: 'status', value: either(status) },
        repo !== undefined && { keys: ['repo'], name: 'repository', value: repo },
        model !== undefined && { keys: ['model'], name: 'model', value: model },
        reason !== undefined && { keys: ['reason'], name: 'reason', value: reason },
        effort !== undefined && { keys: ['effort'], name: 'plan size', value: effort },
    ]
    return found.filter((filter) => filter !== false)
}

/**
 * What the page shows, in one sentence: what the figure is, if its link said, then how many runs, and which. The days
 * are the ones the server read, so one that bounded an address with none says so:
 * `How runs ended, on Health: 3 implement runs, done, started from Oct 2, 2026 to Oct 8, 2026`.
 */
export function evidenceLine(search: EvidenceSearch, found: Pick<ReportRuns, 'total' | 'first' | 'last'>): string {
    const { ids, tickets, kind, status, repo, model, reason, effort, label } = search
    const range = startedRangeOf(found.first ?? undefined, found.last ?? undefined)
    const which = [
        counted(found.total, kind === undefined ? 'run' : `${either(kind)} run`),
        ids !== undefined && `of the ${ids.length} named`,
        status !== undefined && either(status),
        range !== undefined && startedWords(range),
        tickets !== undefined && `on ${ticketWords(tickets)}`,
        repo !== undefined && `in ${repo}`,
        model !== undefined && `on ${model}`,
        reason !== undefined && `resumed for ${reason}`,
        effort !== undefined && `of a ${effort} plan`,
    ].filter((part) => part !== false)
    return `${label === undefined ? '' : `${label}: `}${which.join(', ')}`
}

function ticketWords(tickets: readonly string[]): string {
    return tickets.length > TICKETS_NAMED ? `${tickets.length} tickets` : either(tickets)
}

const orList = new Intl.ListFormat('en-US', { type: 'disjunction' })

function either(values: readonly (string | number)[]): string {
    return orList.format(values.map(String))
}

// The values of a comma-separated list, each once: the router reads one id alone as a number.
function listed(raw: unknown): string[] {
    const text = words(raw)
    return text === undefined ? [] : [...new Set(text.split(',').filter((value) => value !== ''))]
}

function words(raw: unknown): string | undefined {
    if (typeof raw === 'number') {
        return String(raw)
    }
    return typeof raw === 'string' && raw.trim() !== '' ? raw : undefined
}

function some<T>(values: T[], most = Infinity): T[] | undefined {
    return values.length === 0 ? undefined : values.slice(0, most)
}
