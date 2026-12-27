import { Link } from '@tanstack/react-router'

import type { ExplorationSummary } from '@/api/types'
import { Age } from '@/components/age'
import { RunDot } from '@/components/status'
import { EXPLORATION_LOOK, budgetText } from '@/lib/explorations'
import { explorationRef } from '@/lib/refs'
import { RUN_TEXT } from '@/lib/run-state'
import { cn } from '@/lib/utils'

/**
 * An exploration in the explorations list: where it stands, in its standing's dot and color (`EXPLORATION_LOOK`), its
 * reference, opening its page, the operator's question, what it used of its budget, and when it was opened; under
 * them the leading idea of its brief, a model's words, as text, and a mark while the brief has a version the operator
 * has not read.
 */
export function ExplorationRow({ exploration }: { exploration: ExplorationSummary }) {
    const look = EXPLORATION_LOOK[exploration.standing]
    return (
        <li className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid={`exploration-${String(exploration.id)}`}>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <span
                    className={cn(
                        'flex items-center gap-1.5 font-mono text-xs whitespace-nowrap',
                        RUN_TEXT[look.state],
                    )}
                >
                    <RunDot state={exploration.running ? 'running' : look.state} />
                    {exploration.running ? `${look.word}, round running` : look.word}
                </span>
                <Link
                    to="/tasks/explorations/$id"
                    params={{ id: String(exploration.id) }}
                    className="font-mono text-xs whitespace-nowrap underline-offset-2 hover:underline"
                >
                    {explorationRef(exploration.id)}
                </Link>
                <span className="min-w-0 flex-1 basis-64">{exploration.question}</span>
                <span className="readout text-xs whitespace-nowrap text-muted-foreground">
                    {budgetText(exploration)}
                </span>
                <Age at={exploration.opened_at} variant="ago" />
            </div>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-xs text-muted-foreground">
                {exploration.waiting ? (
                    <span className="text-status-blocked">{exploration.waiting}</span>
                ) : exploration.version === 0 ? (
                    <span>no brief yet: its first round writes one</span>
                ) : (
                    <span>
                        {`brief v${String(exploration.version)} · `}
                        {exploration.leading === null
                            ? 'no leading idea'
                            : `leading: ${exploration.leading} (${exploration.confidence ?? 'low'} confidence)`}
                    </span>
                )}
                {exploration.unread && <span className="font-medium text-status-blocked">new since you last read</span>}
            </div>
        </li>
    )
}
