import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'

import { linkable, runsSearch } from '@/lib/evidence'
import type { EvidenceSearch } from '@/lib/evidence'
import { cn } from '@/lib/utils'

/**
 * A report's figure, opening the runs it counted (`/reports/runs`): `of` is the filters it was counted by, the same
 * window among them, so the page it opens counts as many. `label` is what the figure is, in words, which the link's
 * title and the page both say. With no `of`, as for a figure of runs the explorer does not hold, or one a link cannot
 * hold whole (`linkable`), it is the figure alone.
 */
export function Evidence({
    of,
    label,
    className,
    children,
}: {
    of: EvidenceSearch | undefined
    label: string
    className?: string
    children: ReactNode
}) {
    if (of === undefined || !linkable(of)) {
        return children
    }
    return (
        <Link
            to="/reports/runs"
            search={runsSearch({ ...of, label })}
            title={`The runs behind it: ${label}`}
            className={cn(
                'underline decoration-muted-foreground/60 underline-offset-4',
                'hover:text-accent hover:decoration-accent',
                className,
            )}
            data-testid="evidence"
        >
            {children}
        </Link>
    )
}
