import type { ReactNode } from 'react'

import { CellBar, CellBarHead } from '@/components/cell-bar'
import { PanelScroll } from '@/components/panel'
import { Hinted, Tipped } from '@/components/tip'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { cn } from '@/lib/utils'

/**
 * What a column of a `ReportTable` holds, which sets how its head and its cells sit (ui/DESIGN.md, "A table of
 * figures"): `name`, what the row names, as its row head; `free`, text that wants the room, which grows to its text and
 * is cut only where the panel runs out; `figure`, a readout, right-aligned, never wrapped; `bar`, a figure with a bar
 * of its share after it (`CellBar`); `word`, a short word, a link, or a chip, left-aligned, never wrapped; `age`, when,
 * right-aligned, never wrapped, in the interface's face.
 */
export type ReportColumnKind = 'name' | 'free' | 'figure' | 'bar' | 'word' | 'age'

/** One of a `ReportTable`'s columns. */
export interface ReportColumn<T> {
    /** What it holds, its cells' key. */
    key: string
    /** What it holds, which sets how it sits. */
    kind: ReportColumnKind
    /** Its head; null for a column the one before it explains, such as a chip after a figure. */
    label: ReactNode
    /** What it counts, in its head's tip. */
    hint?: string
    /** A row's cell. */
    cell: (row: T) => ReactNode
    /** A row's cell in its tip, where the cell sums or cuts something. */
    tip?: (row: T) => string | undefined
    /** Whether its cells are muted, as a secondary figure is. */
    muted?: boolean
    /** A row's own classes for its cell, such as a failure's color. */
    tone?: (row: T) => string | false | undefined
    /**
     * For a `bar`: a row's figure as a share of the column's largest, 0 to 100 (`barPercent`), or null for a row whose
     * figure is a share of nothing, which draws no bar.
     */
    bar?: (row: T) => number | null
    /** For a `bar`: the bar's fill, `muted-foreground` unless the series has its own, or a row's own series'. */
    fill?: string | ((row: T) => string | undefined)
    /** What sits over its head, in a head row of its own, such as a sparkline of its figures across the rows. */
    over?: ReactNode
    /**
     * For a `bar`: whether a row's cell holds no figure but words or chips, laid from the left across the figure's
     * cell and the bar's, as a group's rows say how they ended under their head's share.
     */
    across?: (row: T) => boolean
}

/**
 * A group of a `ReportTable`'s rows, a `tbody` of its own under a head (ui/DESIGN.md, "A table of figures"): `head`,
 * a line across the table naming it, or `headRow`, one of the table's rows whose first cell names the group, for a
 * group with figures of its own in the columns. Its rows sit indented under it; `testId` is its `tbody`'s.
 */
export type ReportGroup<T> = {
    key: string
    rows: readonly T[]
    testId?: string
} & ({ head: ReactNode } | { headRow: T })

// The column names stick inside the padded scrolling region. A sticky head sticks inside the region's padding, so the
// rows scrolling under it would show in a strip above it: the region's top padding is the head's first row's instead.
const PADDED_HEAD = 'sticky top-0 bg-surface [&>tr:first-child>*]:pt-3'

// The head of a table in a region of someone else's, such as a chart's folded table (`ChartTable`), unpadded.
const BARE_HEAD = 'sticky top-0 bg-surface'

// How a head sits, by its column's kind: over the text it names, so a figure's head is right-aligned.
const HEAD_ALIGN: Record<Exclude<ReportColumnKind, 'bar'>, string> = {
    name: 'text-left',
    free: 'text-left',
    figure: 'text-right',
    word: 'text-left',
    age: 'text-right',
}

// How a cell sits, by its column's kind.
const CELL: Record<Exclude<ReportColumnKind, 'bar'>, string> = {
    name: 'text-left whitespace-nowrap',
    free: 'text-left',
    figure: 'readout text-right whitespace-nowrap',
    word: 'text-left whitespace-nowrap',
    age: 'text-right whitespace-nowrap',
}

/**
 * A report's table (ui/DESIGN.md, "A table of figures"), one row of `rows` each, in `columns`: the first column is the
 * row's head, so it names the row (a `name`, `free`, or `word` column), never a figure or a bar. It is as wide as its
 * content and never wider than its panel, so a row's figures sit by what it names; its `free` column grows to its text
 * and takes the panel's room, cut only past it. It scrolls in its panel under a sticky head, named `label` for a screen
 * reader, in a region of `className` (`max-h-96 px-3 pb-3` unless given); with `scroll` false it is bare, for a region
 * of someone else's (`ChartTable`). `rowKey` keys a row; the table's test id is `testId`, each row's `rowTestId`'s, or
 * what it makes of the row. `top` sets each row's cells at its top, for a row whose free cell stacks rows of its own. A
 * row `ruled` says is set apart from those above it by a rule, as a total or the rest is. A column's `over` sits over
 * its head, in a head row of its own. In place of `rows` it takes `groups`, each a `tbody` under its head, so the
 * groups' columns line up. A page shows its own `Empty` in its place when it has no rows.
 */
export function ReportTable<T>({
    rows,
    groups,
    columns,
    rowKey,
    label,
    className = 'max-h-96 px-3 pb-3',
    scroll = true,
    top = false,
    ruled,
    testId,
    rowTestId,
}: ({ rows: readonly T[]; groups?: never } | { rows?: never; groups: readonly ReportGroup<T>[] }) & {
    columns: readonly ReportColumn<T>[]
    rowKey: (row: T) => string
    label: string
    className?: string
    scroll?: boolean
    top?: boolean
    ruled?: (row: T) => boolean
    testId?: string
    rowTestId?: string | ((row: T) => string)
}) {
    const table = (
        // Bare, no region of its own names it, and a folded chart's table has none around it: it carries its name.
        <Table className="max-w-full" aria-label={scroll ? undefined : label} data-testid={testId}>
            <TableHeader className={scroll ? PADDED_HEAD : BARE_HEAD}>
                {columns.some((column) => column.over !== undefined) && (
                    <TableRow>
                        {columns.map((column, i) => (
                            <ColumnOver key={column.key} column={column} first={i === 0} />
                        ))}
                    </TableRow>
                )}
                <TableRow>
                    {columns.map((column, i) => (
                        <ColumnHead key={column.key} column={column} first={i === 0} />
                    ))}
                </TableRow>
            </TableHeader>
            {groups === undefined ? (
                <TableBody>
                    {rows.map((row) => (
                        <ReportRow
                            key={rowKey(row)}
                            row={row}
                            columns={columns}
                            top={top}
                            className={cn(ruled?.(row) === true && 'border-t border-border')}
                            testId={typeof rowTestId === 'function' ? rowTestId(row) : rowTestId}
                        />
                    ))}
                </TableBody>
            ) : (
                groups.map((group, i) => (
                    <TableBody key={group.key} data-testid={group.testId}>
                        <GroupHead group={group} columns={columns} later={i > 0} />
                        {group.rows.map((row) => (
                            <ReportRow
                                key={rowKey(row)}
                                row={row}
                                columns={columns}
                                top={top}
                                place="member"
                                className={cn(ruled?.(row) === true && 'border-t border-border')}
                                testId={typeof rowTestId === 'function' ? rowTestId(row) : rowTestId}
                            />
                        ))}
                    </TableBody>
                ))
            )}
        </Table>
    )
    return scroll ? (
        <PanelScroll label={label} className={className}>
            {table}
        </PanelScroll>
    ) : (
        table
    )
}

// What sits over a column's head, the eye's: a bar's over its figure's cell and its bar's both.
function ColumnOver<T>({ column, first }: { column: ReportColumn<T>; first: boolean }) {
    return (
        <td aria-hidden colSpan={column.kind === 'bar' ? 2 : 1} className={cn('pb-1', !first && 'pl-3')}>
            {column.over}
        </td>
    )
}

// Where a row sits: alone, as a group's head, or among a group's rows, under its head.
type Place = 'alone' | 'head' | 'member'

/**
 * A group's head: its row of the columns, its first cell the group's head, or its `head` in one cell across the
 * table. A group after the first stands apart from the one before it.
 */
function GroupHead<T>({
    group,
    columns,
    later,
}: {
    group: ReportGroup<T>
    columns: readonly ReportColumn<T>[]
    later: boolean
}) {
    if ('headRow' in group) {
        return <ReportRow row={group.headRow} columns={columns} place="head" className={cn(later && '[&>*]:pt-3')} />
    }
    // A bar's column is two cells, its figure's and its bar's.
    const span = columns.reduce((n, column) => n + (column.kind === 'bar' ? 2 : 1), 0)
    return (
        <TableRow>
            <th
                scope="rowgroup"
                colSpan={span}
                className={cn('pb-0.5 text-left font-medium text-foreground', later && 'pt-3')}
            >
                {group.head}
            </th>
        </TableRow>
    )
}

/** A row of the table, its cells in its columns, its first its head. */
function ReportRow<T>({
    row,
    columns,
    top = false,
    place = 'alone',
    className,
    testId,
}: {
    row: T
    columns: readonly ReportColumn<T>[]
    top?: boolean
    place?: Place
    className?: string
    testId?: string | undefined
}) {
    return (
        <TableRow className={cn(top && 'align-top', className)} data-testid={testId}>
            {columns.map((column, i) => (
                <ColumnCell key={column.key} column={column} row={row} first={i === 0} place={place} />
            ))}
        </TableRow>
    )
}

function ColumnHead<T>({ column, first }: { column: ReportColumn<T>; first: boolean }) {
    if (column.label === null) {
        return <td aria-hidden />
    }
    const name = <Hinted hint={column.hint}>{column.label}</Hinted>
    if (column.kind === 'bar') {
        return <CellBarHead>{name}</CellBarHead>
    }
    return <TableHead className={cn(HEAD_ALIGN[column.kind], !first && 'pl-3')}>{name}</TableHead>
}

function ColumnCell<T>({
    column,
    row,
    first,
    place,
}: {
    column: ReportColumn<T>
    row: T
    first: boolean
    place: Place
}) {
    const tone = cn(column.muted === true && 'text-muted-foreground', column.tone?.(row))
    const content = <Tipped fact={column.tip?.(row)}>{column.cell(row)}</Tipped>
    if (column.kind === 'bar' && column.across?.(row) === true) {
        return (
            <TableCell colSpan={2} className={cn('pl-3 text-left', tone)}>
                {content}
            </TableCell>
        )
    }
    if (column.kind === 'bar') {
        return (
            <CellBar
                percent={column.bar === undefined ? 0 : column.bar(row)}
                fill={typeof column.fill === 'function' ? column.fill(row) : column.fill}
                className={cn('readout', tone)}
            >
                {content}
            </CellBar>
        )
    }
    const className = cn(CELL[column.kind], !first && 'pl-3', tone)
    const held = column.kind === 'free' ? <Free>{content}</Free> : content
    return first ? (
        <th
            scope={place === 'head' ? 'rowgroup' : 'row'}
            className={cn(
                'py-0.5',
                place === 'head' ? 'font-medium text-foreground' : 'font-normal',
                className,
                place === 'member' && 'pl-4',
            )}
        >
            {held}
        </th>
    ) : (
        <TableCell className={className}>{held}</TableCell>
    )
}

/**
 * A free cell's content, as wide as its text, and cut only past the panel's width: a grid whose one item may shrink
 * under its text, which a table's cell alone never lets it. Text is cut to a line; other content cuts its own, as
 * `Clipped` does.
 */
function Free({ children }: { children: ReactNode }) {
    return (
        <div className="grid">
            <div className="min-w-0 truncate">{children}</div>
        </div>
    )
}
