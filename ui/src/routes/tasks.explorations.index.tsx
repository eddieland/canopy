import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'

import { explorationsQuery } from '@/api/queries'
import { ExplorationOpening } from '@/components/exploration'
import { ExplorationRow } from '@/components/exploration-row'
import { Empty, PageHeader, Panel, PanelHeader, PanelLoading } from '@/components/panel'

/**
 * Every exploration the operator opened (DESIGN §47), the newest first: where each stands, what it used of its
 * budget, the leading idea of its brief, and a mark on one whose brief changed since they last read it. Above them,
 * how one is opened, from the shell alone, and whether the workspace lets a round start.
 */
export const Route = createFileRoute('/tasks/explorations/')({
    component: ExplorationsPage,
})

function ExplorationsPage() {
    const query = useQuery(explorationsQuery)
    const { data } = query
    return (
        <>
            <PageHeader title="Explorations">
                Questions you handed canopy to work on for weeks, from files you name: a round at a time, each one
                revising a brief you can read cold. You steer one with advice, and canopy says what changed since you
                last read it.
            </PageHeader>
            <Panel>
                <PanelHeader label="Open an exploration" />
                <ExplorationOpening enabled={data?.enabled ?? true} />
            </Panel>
            <Panel>
                <PanelHeader label="Explorations">
                    <span className="readout text-xs text-muted-foreground" data-testid="explorations-count">
                        {data?.explorations.length ?? ''}
                    </span>
                </PanelHeader>
                {data === undefined ? (
                    <PanelLoading query={query} className="min-h-72" />
                ) : data.explorations.length === 0 ? (
                    <Empty size="panel">no explorations yet: the command above opens one</Empty>
                ) : (
                    <ul className="flex flex-col divide-y" data-testid="explorations">
                        {data.explorations.map((exploration) => (
                            <ExplorationRow key={exploration.id} exploration={exploration} />
                        ))}
                    </ul>
                )}
            </Panel>
        </>
    )
}
