import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import { useState } from 'react'

import { chooseConfigModel, refreshReloaded } from '@/api/mutations'
import { configModelsQuery, modelsQuery } from '@/api/queries'
import type { ChoreModel, ConfigModelSaved, ConfigModels as Models, ConfiguredModel } from '@/api/types'
import { Code } from '@/components/code'
import { Disclosure } from '@/components/disclosure'
import { Field, Fields } from '@/components/fields'
import { ModelPicker } from '@/components/model-picker'
import { Notice } from '@/components/notice'
import { PanelLoading } from '@/components/panel'
import { Chip } from '@/components/status'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { RUNTIME_DEFAULT, shownModels, withVariant } from '@/lib/models'
import { configModelText, MODEL_SOURCES } from '@/lib/outcomes'
import { readFailure } from '@/lib/read-failure'

/** What each key of `[runtime.models]` covers, after its menu: the runs that take the model chosen there. */
const COVERS: Record<ConfiguredModel['agent'], string> = {
    worker: "a ticket's implement and resume runs, and a task's",
    planner: "a ticket's plans, and an epic's",
    reviewer: 'every review',
    overseer: 'each tick',
    chore: 'every chore without a model of its own',
}

/** What a choice whose reload was refused says before why: the file holds it, and the loop runs on what it had. */
const RELOAD_REFUSED = 'Written to the file, but the loop could not read its config again'

/** A choice the server saved, confirmed in its agent's row until the config's models change after it. */
interface Said {
    /** What the server answered: the agent's model as the files say now, and what the reload found. */
    saved: ConfigModelSaved
    /** The agent's row when the panel last looked, as `seenOf` writes it. */
    seen: string
    /** Whether the loop's config has caught up with the choice: any change after that ends the confirmation. */
    settled: boolean
}

/**
 * The model config chooses for each of canopy's agents and each chore (DESIGN §13, §19). An agent's row is a menu that
 * sets its key of `[runtime.models]` in the workspace's private file, as the loop settings are saved, then what the key
 * covers; a line under them names the file a pick is written to, and the one the models come from when it is another.
 * A chore's row is read only, its model at its variant, `provider/model@variant`, or `runtime default`, with the file
 * its own `model` is edited in under them. Last, the runtime's own list of models, read only when opened, since each
 * read starts the runtime. The models are the ones the loop runs on; a ticket's override is its own page's.
 */
export function ConfigModels() {
    const query = useQuery(configModelsQuery)
    if (query.data === undefined) {
        return <PanelLoading query={query} rows={4} className="min-h-40" />
    }
    const { agents, chores } = query.data
    return (
        <div data-testid="config-models">
            {/* Wider than a detail page's labels: a chore's, `chore:memory-tickets`, holds on one line. */}
            <Fields className="grid-cols-[12rem_minmax(0,1fr)]">
                {agents.map((row) => (
                    <Field key={row.agent} label={row.agent} data-testid="config-model">
                        <AgentChoice current={row} />
                    </Field>
                ))}
            </Fields>
            <p className="max-w-3xl px-3 pb-3 text-xs text-muted-foreground" data-testid="config-models-where">
                <WhereSaved models={query.data} />
            </p>
            {chores.length > 0 && (
                <div className="border-t">
                    <Fields className="grid-cols-[12rem_minmax(0,1fr)]">
                        {chores.map((row) => (
                            <Field key={row.chore} label={`chore:${row.chore}`} data-testid="config-model">
                                <ChoreValue row={row} />
                            </Field>
                        ))}
                    </Fields>
                    <p className="max-w-3xl px-3 pb-3 text-xs text-muted-foreground" data-testid="config-chores-where">
                        <WhereChores models={query.data} />
                    </p>
                </div>
            )}
            <RuntimeModels />
        </div>
    )
}

/**
 * One of canopy's agents' model: a menu that sets its key of `[runtime.models]` to one of the models the runtime
 * lists, at its default or one of its variants, or drops the key for the runtime's default, then what the key covers.
 * A choice saved is confirmed in place of that, so nothing moves, until the config's models change again: `saved` or
 * `cleared`, saying so when the loop takes it up only once its running tick ends. One refused says why under the row,
 * and so does a reload refused, whose choice stands in the file all the same. The list is read when the menu opens.
 */
function AgentChoice({ current }: { current: ConfiguredModel }) {
    const client = useQueryClient()
    const seen = seenOf(current)
    const [said, setSaid] = useState<Said | null>(null)
    if (said !== null && seen !== said.seen) {
        // The read the choice set off brings it in, and the confirmation stays; a change after that is news it no
        // longer speaks for, and so is one that is not the choice.
        const caughtUp = !said.settled && seen === seenOf(said.saved.agent)
        setSaid(caughtUp ? { ...said, seen, settled: true } : null)
    }
    const choose = useMutation({
        mutationFn: (model: string | null) => chooseConfigModel(current.agent, model),
        onMutate: () => setSaid(null),
        onSuccess: (saved) => {
            setSaid({ saved, seen, settled: seen === seenOf(saved.agent) })
            // The loop read its config again: the panel's models, the menus' list, and the routers may differ.
            void refreshReloaded(client)
        },
    })
    // Until the loop's config is read again, the row shows what the server answered rather than what it had.
    const row = said !== null && !said.settled ? said.saved.agent : current
    const model = row.model === null ? null : withVariant(row.model, row.variant)
    return (
        <>
            <span className="flex flex-wrap items-baseline gap-x-2">
                <ModelPicker
                    current={{ model, variant: row.variant }}
                    chosen={row.source === 'config'}
                    source={row.source === 'config' ? MODEL_SOURCES.config : 'nothing sets one'}
                    label={`${row.agent} model`}
                    agent={row.agent}
                    clear="Use the runtime's default"
                    clearing="clearing"
                    title={`runtime.models.${row.agent}`}
                    // The choice being saved, while the server checks it against the runtime's list and writes it.
                    saving={choose.isPending ? { model: choose.variables ?? null } : undefined}
                    onChoose={(picked) => choose.mutate(picked)}
                    testId={`config-model-${row.agent}`}
                />
                {said === null ? (
                    <span className="text-xs text-muted-foreground">{COVERS[row.agent]}</span>
                ) : (
                    // In place of what the key covers, which the sentence a screen reader is told says.
                    <output className="inline-flex items-baseline gap-1 text-xs text-status-done">
                        <Check aria-hidden className="size-3 self-center" />
                        {said.saved.agent.model === null ? 'cleared' : 'saved'}
                        <span className="sr-only">: {configModelText(said.saved.agent)}</span>
                        {said.saved.reload?.after_tick === true && (
                            <span className="text-muted-foreground">the loop takes it up when its tick ends</span>
                        )}
                    </output>
                )}
            </span>
            <Notice error={choose.error} className="pt-1" />
            {said !== null && said.saved.reload_refused !== null && (
                <Notice
                    error={`${RELOAD_REFUSED}: ${said.saved.reload_refused}`}
                    className="pt-1 whitespace-pre-line"
                />
            )}
        </>
    )
}

/** An agent's row as one string, so a read that changes nothing of it leaves its confirmation standing. */
function seenOf(row: ConfiguredModel): string {
    return JSON.stringify([row.model, row.variant, row.source])
}

/**
 * One chore's model: its own, `runtime.models.chore`, or the runtime's default; or, for a chore whose command runs an
 * agent of the operator's own, that agent's, which its own definition chooses and config never sets.
 */
function ChoreValue({ row }: { row: ChoreModel }) {
    if (row.source === 'agent') {
        return (
            <span className="text-xs text-muted-foreground">
                {row.agent === null ? 'an agent of yours' : <Code>{row.agent}</Code>}, which chooses its own model in
                its definition
            </span>
        )
    }
    return (
        <span className="flex flex-wrap items-baseline gap-x-2">
            <Model model={row.model} variant={row.variant} />
            {row.source === 'chore' && <Chip>own model</Chip>}
        </span>
    )
}

/** A model at its variant, `provider/model@variant`, in monospace, or `runtime default`, muted sans, when none. */
function Model({ model, variant }: { model: string | null; variant: string | null }) {
    if (model === null) {
        return <span className="text-xs text-muted-foreground">{RUNTIME_DEFAULT}</span>
    }
    return <span className="font-mono text-xs break-all">{withVariant(model, variant)}</span>
}

/**
 * Where a pick goes: `[runtime.models]` in the workspace's private file, never the user file, which serves every
 * workspace, nor the workspace file, which may not choose a model (TRUST_MODEL T7). While the models come from the user
 * file, it says the first pick copies them, so the roles not picked keep their models here.
 */
function WhereSaved({ models }: { models: Models }) {
    const { models_file: from, private_file: own } = models
    return (
        <>
            A pick is written to <Code>[runtime.models]</Code> in <FilePath path={own} />, this workspace&apos;s own
            file, and the loop reads its config again. It applies from each agent&apos;s next run; a ticket&apos;s
            override still wins.
            {from !== null && from !== own && (
                <>
                    {' '}
                    They come from <FilePath path={from} /> now, which is never written: the first pick copies them
                    here, where they win for this workspace alone.
                </>
            )}
        </>
    )
}

/** Where a chore's own model is changed: its table in the file the chores come from, or the files that may hold one. */
function WhereChores({ models }: { models: Models }) {
    const { chores_file: from } = models
    if (from === null) {
        return (
            <>
                Read only. A chore&apos;s own <Code>model</Code> goes in its <Code>[chores.NAME]</Code> table; Reload,
                below, reads it again.
            </>
        )
    }
    return (
        <>
            Read only. A chore&apos;s own <Code>model</Code> is in its <Code>[chores.NAME]</Code> table, in{' '}
            <FilePath path={from} />; Reload, below, reads it again.
        </>
    )
}

/** A config file's path. Its own test id, so a screenshot hides the mock's, which is in a temporary directory. */
function FilePath({ path }: { path: string }) {
    return (
        <code className="font-mono text-xs break-all" data-testid="config-models-file">
            {path}
        </code>
    )
}

/**
 * The models the runtime lists, as `canopy models` prints them, but those `runtime.hide_models` hides: read when
 * opened, since a read can start it, or found already read by a ticket's page, as its model menus share the list.
 */
function RuntimeModels() {
    const [open, setOpen] = useState(false)
    const listed = useQuery({ ...modelsQuery, enabled: open })
    // Those `runtime.hide_models` leaves in, as `canopy models` prints them.
    const models = listed.data === undefined ? [] : shownModels(listed.data).models
    return (
        <Collapsible asChild open={open} onOpenChange={setOpen}>
            <div className="border-t px-3 py-1.5">
                <Disclosure open={open} what="the runtime's models" className="-ml-2" data-testid="runtime-models" />
                <CollapsibleContent className="pb-1.5">
                    {listed.isPending && (
                        <p className="text-xs text-muted-foreground">Reading the runtime&apos;s models…</p>
                    )}
                    {/* A read that failed did nothing, so it says so in a read's words, as the model picker does. */}
                    <Notice error={listed.data?.error ?? (listed.isError ? readFailure(listed.error) : null)} />
                    {models.length > 0 && (
                        <ul className="flex flex-col gap-0.5 font-mono text-xs" aria-label="The runtime's models">
                            {models.map((model) => (
                                <li key={model}>{model}</li>
                            ))}
                        </ul>
                    )}
                </CollapsibleContent>
            </div>
        </Collapsible>
    )
}
