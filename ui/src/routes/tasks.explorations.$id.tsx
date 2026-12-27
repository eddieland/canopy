import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'

import { ApiError } from '@/api/client'
import { explorationQuery, explorationsQuery } from '@/api/queries'
import type { ExplorationDetail } from '@/api/types'
import { Age } from '@/components/age'
import {
    ExplorationAdvicePanel,
    ExplorationBriefPanel,
    ExplorationNews,
    ExplorationReason,
    DraftPanel,
    ExplorationRounds,
    ExplorationSources,
} from '@/components/exploration'
import { Empty, PageHeader, Panel, PanelHeader, PanelLoading } from '@/components/panel'
import { EXPLORATION_LOOK, budgetText } from '@/lib/explorations'
import { explorationRef } from '@/lib/refs'
import { RUN_TEXT } from '@/lib/run-state'

// What every exploration's page shows, on its title's hover.
const HELP =
    'An exploration you opened: your question, what its brief changed since you last read it, the brief, your ' +
    'advice with each answer, its rounds, and its sources.'

/**
 * One exploration (DESIGN §47), top to bottom: where it stands and what it used of its budget; the question, and why
 * it stands so, on a line of its own, since a round may have written it; what is new since the operator last read its
 * brief, with Mark as read; the brief, and its earlier versions folded beneath; the operator's advice, each with its
 * answer, the form that adds advice, and Stop; its rounds; and its sources.
 */
export const Route = createFileRoute('/tasks/explorations/$id')({
    component: ExplorationPage,
})

function ExplorationPage() {
    const { id } = Route.useParams()
    // An exploration's id is a whole number; anything else names none, and is never sent to the server as one.
    const number = /^[1-9]\d*$/u.test(id) ? Number(id) : undefined
    const query = useQuery({ ...explorationQuery(number ?? 0), enabled: number !== undefined })
    const { data, error } = query
    if (number === undefined || (error instanceof ApiError && error.status === 404)) {
        return (
            <>
                <PageHeader title={explorationRef(id)} />
                <Panel>
                    <Empty size="panel">{`canopy has no ${explorationRef(id)}`}</Empty>
                </Panel>
            </>
        )
    }
    if (data === undefined) {
        return (
            <>
                <PageHeader title={explorationRef(number)} />
                <Panel>
                    <PanelLoading query={query} rows={1} className="min-h-72" />
                </Panel>
            </>
        )
    }
    // Each exploration its own page, so what one held (a draft's form, a fold) is never another's.
    return <Exploration key={data.exploration.id} detail={data} />
}

function Exploration({ detail }: { detail: ExplorationDetail }) {
    const { exploration } = detail
    const look = EXPLORATION_LOOK[exploration.standing]
    const sources = (
        <ExplorationSources
            exploration={exploration.id}
            stopped={exploration.standing === 'stopped'}
            sources={detail.sources}
        />
    )
    // Whether the workspace lets a round start, which the list carries; assumed so until it is read.
    const enabled = useQuery(explorationsQuery).data?.enabled ?? true
    return (
        <>
            <PageHeader title={explorationRef(exploration.id)} subject={exploration.question} help={HELP}>
                <span className={RUN_TEXT[look.state]}>{look.word}</span>
                {exploration.running && ' · a round is running'}
                {` · ${budgetText(exploration)} · a round every ${detail.cadence} · opened `}
                <Age at={exploration.opened_at} variant="ago" />
            </PageHeader>
            <div className="flex stagger flex-col gap-6">
                <Panel data-testid="exploration-question">
                    <PanelHeader label="Question" />
                    <div className="flex flex-col gap-2 p-3 text-sm">
                        <p className="whitespace-pre-wrap">{detail.question}</p>
                        {detail.until !== null && (
                            <p className="whitespace-pre-wrap text-muted-foreground">{detail.until}</p>
                        )}
                        <ExplorationReason detail={detail} />
                        {!enabled && exploration.standing === 'open' && (
                            <p className="text-xs text-status-blocked">
                                capacity.max_explorations is 0, so no round of it starts until you raise it.
                            </p>
                        )}
                    </div>
                </Panel>
                {detail.draft !== null && exploration.standing !== 'stopped' && (
                    <DraftPanel id={exploration.id} key={detail.draft.round_id} draft={detail.draft} />
                )}
                {exploration.waiting !== null && (
                    <>
                        <output className="text-sm text-status-blocked">{exploration.waiting}</output>
                        {sources}
                    </>
                )}
                <ExplorationNews detail={detail} />
                <ExplorationBriefPanel detail={detail} />
                <ExplorationAdvicePanel detail={detail} enabled={enabled} />
                <ExplorationRounds exploration={exploration.id} rounds={detail.rounds} />
                {exploration.waiting === null && sources}
            </div>
        </>
    )
}
