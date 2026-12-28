import { useQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'

import { choresQuery } from '@/api/queries'
import { Age } from '@/components/age'
import { CheckIn } from '@/components/check-in'
import { ChoreLink } from '@/components/chore-link'
import { EpicLink } from '@/components/epic-link'
import { FilterField } from '@/components/filter-field'
import { Empty, PageHeader, Panel, PanelHeader, PanelLoading } from '@/components/panel'
import { ListRow, RowLine, RowList } from '@/components/rows'
import { RunDot } from '@/components/status'
import { TaskLink } from '@/components/task-link'
import { TicketLink } from '@/components/ticket-link'
import { TicketTitle } from '@/components/ticket-title'
import { Clipped } from '@/components/tip'
import { useWork } from '@/hooks/use-work'
import { counted } from '@/lib/descriptions'
import { RUN_TEXT } from '@/lib/run-state'
import { TICKET_QUERY_MAX, ticketQueryOf } from '@/lib/ticket-filter'
import { cn } from '@/lib/utils'
import { countKinds, WORK_GROUP_LABEL, WORK_GROUPS, WORK_KINDS, workFilterOf, workShown } from '@/lib/work'
import type { WorkFilter, WorkGroup, WorkKind, WorkRow } from '@/lib/work'

// How many ended rows the page opens with, before a filter or `All ended` asks for the rest.
const ENDED_SHOWN = 5

// How many chores the line over the list names: those with something to say.
const CHORES_NAMED = 3

const KIND_LABEL: Record<WorkKind, string> = { ticket: 'tickets', task: 'tasks', epic: 'epics' }

/**
 * Every ticket, task, and epic in one list, by whose move each is (`src/lib/work.ts`). `?kind=` keeps one kind,
 * `?show=` one group, and `?q=` the rows that hold every word. Each kind keeps its own page, with its form, under Work.
 */
export const Route = createFileRoute('/work')({
    validateSearch: (search: Record<string, unknown>): WorkFilter => workFilterOf(search),
    component: WorkPage,
})

function WorkPage() {
    const filter = Route.useSearch()
    const { rows, waiting } = useWork()
    const shown = rows?.filter((row) => workShown(row, filter))
    const counts = rows && countKinds(rows)
    return (
        <>
            <PageHeader title="Work">
                Everything you handed canopy, whatever its kind: what failed first, then what waits on you. To hand over
                more, open <Under to="/tickets">Tickets</Under>, <Under to="/tasks">Tasks</Under>, or{' '}
                <Under to="/epics">Epics</Under>; <Under to="/chores">Chores</Under> run on a schedule of their own.
            </PageHeader>
            <ChoresLine />
            <Panel>
                <PanelHeader label="Work">
                    <nav aria-label="Filter by kind" className="flex flex-wrap items-center justify-end gap-1">
                        <KindLink kind={undefined} count={rows?.length}>
                            all
                        </KindLink>
                        {WORK_KINDS.map((kind) => (
                            <KindLink key={kind} kind={kind} count={counts?.[kind]}>
                                {KIND_LABEL[kind]}
                            </KindLink>
                        ))}
                    </nav>
                </PanelHeader>
                <TextFilter />
                {shown === undefined ? (
                    <PanelLoading query={waiting} className="min-h-72" />
                ) : rows?.length === 0 ? (
                    <Empty size="panel">nothing yet: start a ticket or submit a task, and it is listed here</Empty>
                ) : shown.length === 0 ? (
                    <Empty size="panel">nothing here matches the filters</Empty>
                ) : (
                    // One list, so the columns line up from group to group.
                    <RowList kind="work" className="divide-y" data-testid="work">
                        {WORK_GROUPS.map((group) => (
                            <Group key={group} group={group} rows={shown.filter((row) => row.group === group)} />
                        ))}
                    </RowList>
                )}
            </Panel>
        </>
    )
}

/** A link in the page's description to a page under Work. */
function Under({ to, children }: { to: '/tickets' | '/tasks' | '/epics' | '/chores'; children: string }) {
    return (
        <Link to={to} className="text-accent hover:underline">
            {children}
        </Link>
    )
}

/** The chores on one line: by name those whose last run failed or that found something, the rest as a count. */
function ChoresLine() {
    const { data } = useQuery(choresQuery)
    if (data === undefined || data.length === 0) {
        return null
    }
    const speaking = data
        .map((chore) => ({
            name: chore.name,
            failed: chore.latest?.state === 'failed',
            findings: chore.findings.filter((finding) => !finding.dismissed).length + chore.more_findings,
        }))
        .filter(({ failed, findings }) => failed || findings > 0)
    const named = speaking.slice(0, CHORES_NAMED)
    const rest = data.length - named.length
    return (
        <p
            className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground"
            data-testid="work-chores"
        >
            <span className="panel-label">Chores</span>
            {named.map(({ name, failed, findings }) => (
                <span key={name} className="flex items-center gap-1.5">
                    <ChoreLink name={name} />
                    <span className={cn(failed && RUN_TEXT.failed)}>
                        {failed ? 'failed' : counted(findings, 'finding')}
                    </span>
                </span>
            ))}
            {rest > 0 && (
                <span>{named.length === 0 ? `${String(rest)}, nothing to report` : `${String(rest)} quiet`}</span>
            )}
            <Under to="/chores">All chores</Under>
        </p>
    )
}

/** A kind's filter chip with how many the list holds. It keeps the words typed, and leaves a group's own view. */
function KindLink({
    kind,
    count,
    children,
}: {
    kind: WorkKind | undefined
    count: number | undefined
    children: ReactNode
}) {
    const { kind: chosen, q } = Route.useSearch()
    return (
        <Link
            to="/work"
            search={{ kind, q }}
            // Else `all`, whose search names no kind, would read as the current page beside the kind chosen.
            activeOptions={{ explicitUndefined: true }}
            data-selected={chosen === kind}
            className={cn(
                'flex h-6 items-center gap-1.5 rounded-sm px-2 font-mono text-xs text-muted-foreground',
                'hover:bg-surface-raised hover:text-foreground',
                'data-[selected=true]:bg-accent/16 data-[selected=true]:text-foreground',
            )}
        >
            {children}
            <span className="text-muted-foreground">{count ?? ''}</span>
        </Link>
    )
}

/** The text filter, kept in `?q=` (`FilterField`). */
function TextFilter() {
    const { q } = Route.useSearch()
    const navigate = Route.useNavigate()
    return (
        <search className="border-b px-3 py-2">
            <FilterField
                q={q}
                queryOf={ticketQueryOf}
                onFilter={(query) => void navigate({ search: (prev) => ({ ...prev, q: query }), replace: true })}
                label="Filter work by what a row shows"
                placeholder="Filter by name, key, or where it stands"
                maxLength={TICKET_QUERY_MAX}
            />
        </search>
    )
}

/** One group of the list: its heading, with how many it holds, over its rows; nothing when it holds none. */
function Group({ group, rows }: { group: WorkGroup; rows: WorkRow[] }) {
    const search = Route.useSearch()
    if (rows.length === 0) {
        return null
    }
    const filtered = search.kind !== undefined || search.q !== undefined || search.show !== undefined
    const listed = group === 'ended' && !filtered ? rows.slice(0, ENDED_SHOWN) : rows
    return (
        <>
            <li className="col-span-full px-3 pt-3 pb-1.5" data-testid={`work-group-${group}`}>
                <h2 className="flex items-center gap-2 text-xs font-medium text-foreground">
                    {WORK_GROUP_LABEL[group]}
                    <span className="readout text-muted-foreground">{rows.length}</span>
                    {group === 'still' && (
                        <span className="font-normal text-muted-foreground">nothing has moved for a week</span>
                    )}
                    {search.show !== undefined && (
                        <Link
                            to="/work"
                            search={{ kind: search.kind, show: undefined, q: search.q }}
                            activeOptions={{ explicitUndefined: true }}
                            className="ml-auto font-normal text-accent hover:underline"
                        >
                            Show every group
                        </Link>
                    )}
                </h2>
            </li>
            {listed.map((row) => (
                <Row key={row.ref} row={row} />
            ))}
            {listed.length < rows.length && (
                <li className="col-span-full px-3 py-2 text-xs">
                    <Link to="/work" search={{ show: group }} className="text-accent hover:underline">
                        All {rows.length} ended
                    </Link>
                </li>
            )}
        </>
    )
}

/**
 * A piece of work: what to do about it or where it stands, its reference, opening its own page, its kind with what its
 * agent may do while it is open, its name, and its age; under its name, the last thing said of it, as text.
 */
function Row({ row }: { row: WorkRow }) {
    return (
        <ListRow kind="work" data-testid={`work-row-${row.ref}`} data-group={row.group}>
            <span className={cn('flex min-w-0 items-center gap-1.5 font-mono text-xs', RUN_TEXT[row.state])}>
                <RunDot state={row.state} />
                <span className="truncate" title={row.lead}>
                    {row.lead}
                </span>
            </span>
            <WorkLink row={row} />
            <span className="truncate text-xs text-muted-foreground">
                {row.may === null ? row.kind : `${row.kind} · ${row.may}`}
            </span>
            <TicketTitle title={row.title} />
            <Age at={row.at} variant="ago" className="text-right" />
            {row.checkIn ? (
                <RowLine from="state">
                    <CheckIn task={Number(row.id)} entry={row.checkIn} />
                </RowLine>
            ) : (
                row.said !== null && (
                    <RowLine from="title">
                        <Clipped text={row.said} className="block text-xs text-muted-foreground" />
                    </RowLine>
                )
            )}
        </ListRow>
    )
}

function WorkLink({ row }: { row: WorkRow }) {
    switch (row.kind) {
        case 'ticket': {
            return <TicketLink ticketKey={row.id} className="truncate" />
        }
        case 'task': {
            return <TaskLink id={Number(row.id)} />
        }
        case 'epic': {
            return <EpicLink id={Number(row.id)} />
        }
    }
}
