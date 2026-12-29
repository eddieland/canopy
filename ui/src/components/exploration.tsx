import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Square } from 'lucide-react'
import type { ReactNode } from 'react'
import { useState } from 'react'

import {
    acceptExplorationDraft,
    checkPage,
    decideSource,
    previewSource,
    readExploration,
    refreshExploration,
    stopExploration,
} from '@/api/mutations'
import { explorationBriefQuery, explorationFilesQuery } from '@/api/queries'
import type {
    ExplorationAdvice,
    ExplorationBrief,
    ExplorationDecision,
    ExplorationDetail,
    ExplorationQuestion,
    ExplorationRound,
    ExplorationSource,
    ExplorationVersion,
} from '@/api/types'
import { Age } from '@/components/age'
import { Code } from '@/components/code'
import { Disclosure } from '@/components/disclosure'
import { Textarea } from '@/components/input'
import { LinkedText } from '@/components/linked-text'
import { Notice } from '@/components/notice'
import { Empty, Panel, PanelHeader, PanelLoading, PanelScroll } from '@/components/panel'
import { PlanDocument } from '@/components/plan-editor'
import { ReplyForm } from '@/components/reply-form'
import { Chip } from '@/components/status'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { OPEN_COMMAND, briefOnPage } from '@/lib/explorations'
import { explorationReadText, explorationStoppedText } from '@/lib/outcomes'
import { explorationRef } from '@/lib/refs'
import { cn } from '@/lib/utils'

/**
 * What an exploration's brief changed since the version the operator last read (DESIGN §47): a line for each kind of
 * change, canopy's words around the brief's titles, which are a model's, shown as text; and Mark as read, which is
 * `canopy exploration brief`'s mark. One that ended since they read it says so with the same mark, whatever its brief
 * holds, since the attention list tells of the end until then. Nothing shows while nothing is new, but what the mark
 * just did.
 */
export function ExplorationNews({ detail }: { detail: ExplorationDetail }) {
    const client = useQueryClient()
    const { id, standing } = detail.exploration
    const [said, setSaid] = useState<string | null>(null)
    const { digest } = detail
    const mark = useMutation({
        // The version this page showed, never whichever is newest by now: a newer one is refused, not marked unseen.
        mutationFn: () => readExploration(id, digest.version),
        onSuccess: (marked) => {
            setSaid(explorationReadText(id, marked, standing === 'open'))
            void refreshExploration(client, id)
        },
        // A refusal says a newer version arrived: read it, so what it changed shows under the refusal.
        onError: () => {
            setSaid(null)
            void refreshExploration(client, id)
        },
    })
    const fresh = digest.lines.length > 0
    // Its end is what is new, when no version of its brief is.
    const ended = detail.ended_unread && !fresh
    if (!fresh && !ended && said === null && mark.error === null) {
        return null
    }
    return (
        <Panel data-testid="exploration-news">
            <PanelHeader label="New since you last read">
                {fresh && (
                    <span className="readout text-xs text-muted-foreground">
                        {digest.since === 0
                            ? `version ${String(digest.version)}, none read yet`
                            : `version ${String(digest.since)} to ${String(digest.version)}`}
                    </span>
                )}
            </PanelHeader>
            {fresh && (
                <ul className="flex list-disc flex-col gap-1 py-3 pr-3 pl-8 text-sm">
                    {digest.lines.map((line, place) => (
                        // Two lines can say the same, and the list is whole on every read: its place tells them apart.
                        <li key={`${String(place)}:${line}`}>{line}</li>
                    ))}
                </ul>
            )}
            {ended && (
                <p className="p-3 text-sm">
                    {standing === 'spent' ? 'It spent its budget' : 'It concluded'}
                    {digest.version === 0 ? ' and made no brief.' : ', and its brief is as you last read it.'}
                </p>
            )}
            <div className="flex flex-col gap-2 border-t p-3">
                {(fresh || ended) && (
                    <div>
                        <Button variant="outline" onClick={() => mark.mutate()} disabled={mark.isPending}>
                            <Check />
                            Mark as read
                        </Button>
                    </div>
                )}
                <Notice error={mark.error}>{said}</Notice>
            </div>
        </Panel>
    )
}

// When the form goes away the receipt can land above the visible part of the page, especially on a phone.
// Focus it on mount only, so a later refresh cannot pull the operator away from the brief.
function focusReceipt(element: HTMLDivElement | null) {
    element?.focus()
}

/** Answer in the existing advice channel. Keep the receipt in place while the answer awaits its round. */
export function ExplorationAnswerPanel({ detail, enabled }: { detail: ExplorationDetail; enabled: boolean }) {
    const [receipt, setReceipt] = useState<{ id: number; line: string } | null>(null)
    const { exploration, waiting } = detail
    if (waiting === null) {
        const last = detail.advice.at(-1)
        return receipt !== null && last?.message_id === receipt.id && last.answer === null ? (
            <div ref={focusReceipt} tabIndex={-1} className="wrap-anywhere">
                <Notice>{receipt.line}</Notice>
            </div>
        ) : null
    }
    return (
        <ExplorationQuestionPanel waiting={waiting}>
            <ReplyForm
                key={waiting.question_id}
                target={{ kind: 'exploration', id: exploration.id, enabled, questionId: waiting.question_id }}
                onReplied={(reply, line) => setReceipt({ id: reply.message_id, line })}
            />
        </ExplorationQuestionPanel>
    )
}

/** What needs an answer now, in full. Name who asks so the model's words stay distinct from canopy's. */
export function ExplorationQuestionPanel({
    waiting,
    children,
}: {
    waiting: ExplorationQuestion
    children?: ReactNode
}) {
    return (
        <Panel aria-label="Waiting for your answer" className="border-status-blocked/40">
            <PanelHeader label="Waiting for your answer">
                <span className="readout text-xs text-status-blocked">
                    {waiting.round === null ? 'canopy asks' : `Round ${String(waiting.round)} asks`}
                </span>
            </PanelHeader>
            <div className="bg-status-blocked/8 p-3 text-sm">
                <p className="max-w-3xl font-medium wrap-anywhere whitespace-pre-wrap">
                    <LinkedText text={waiting.question} />
                </p>
                {waiting.decision !== null && <Decision decision={waiting.decision} />}
            </div>
            {children}
        </Panel>
    )
}

// Each possible answer stays beside its consequence, or above it on a narrow screen. Neither is a command.
function Decision({ decision }: { decision: ExplorationDecision }) {
    return (
        <div className="mt-3 flex max-w-3xl flex-col gap-1 wrap-anywhere whitespace-pre-wrap">
            <h3 className="panel-label">Why it matters</h3>
            <p>
                <LinkedText text={decision.why} />
            </p>
            <h3 className="mt-2 panel-label">What each answer would change</h3>
            <dl className="divide-y">
                {decision.options.map((option, index) => (
                    <div key={index} className="grid gap-x-3 gap-y-1 py-2 first:pt-0 last:pb-0 @md:grid-cols-3">
                        <dt className="font-medium">
                            <LinkedText text={option.answer} />
                        </dt>
                        <dd className="@md:col-span-2">
                            <LinkedText text={option.effect} />
                        </dd>
                    </div>
                ))}
            </dl>
        </div>
    )
}

/** Why an exploration stands as it does, unless the question at the top of the page already explains it. */
export function ExplorationReason({ detail }: { detail: ExplorationDetail }) {
    const { standing } = detail.exploration
    if (detail.status_reason === null || detail.waiting !== null) {
        return null
    }
    // One that waits on the operator wears the color of what is blocked: its reason is what they answer.
    const waits = standing === 'stuck' || standing === 'spent'
    return (
        <p
            className={cn('text-xs', waits ? 'text-status-blocked' : 'text-muted-foreground')}
            data-testid="exploration-reason"
        >
            {`Why it is ${standing}: `}
            <span className="whitespace-pre-wrap">{detail.status_reason}</span>
        </p>
    )
}

/**
 * An exploration's brief (DESIGN §47): the version in force laid out as a document, read only, through the plan's
 * schema, which keeps a model's text as text; then its earlier versions, newest first, each folded until opened, when
 * its text is read. The brief is canopy's rendering of a structure it checked, so its headings are canopy's.
 */
export function ExplorationBriefPanel({ detail }: { detail: ExplorationDetail }) {
    const { brief, versions } = detail
    const { id } = detail.exploration
    const earlier = versions.filter((version) => version.version !== brief?.version)
    return (
        <section aria-label="Brief" className="flex flex-col gap-3" data-testid="exploration-brief">
            <Panel>
                <PanelHeader label="Brief">
                    {brief !== null && (
                        <span className="readout text-xs text-muted-foreground">
                            {`version ${String(brief.version)} · ${String(brief.size)} of ${String(brief.max_size)} `}
                            {'characters · '}
                            <Age at={brief.created_at} variant="ago" />
                        </span>
                    )}
                </PanelHeader>
                {brief === null ? (
                    <Empty size="panel">
                        {detail.exploration.standing === 'open' ? 'no brief yet' : 'no brief: no round made one'}
                    </Empty>
                ) : (
                    <div className="p-3">
                        {/* Its own version's: other text is a new document. */}
                        <BriefDocument key={brief.version} exploration={id} brief={brief} />
                    </div>
                )}
            </Panel>
            {earlier.length > 0 && (
                <Panel data-testid="exploration-versions">
                    <PanelHeader label="Earlier versions">
                        <span className="readout text-xs text-muted-foreground">{earlier.length}</span>
                    </PanelHeader>
                    <ul className="flex flex-col divide-y">
                        {earlier.map((version) => (
                            <EarlierVersion key={version.version} exploration={id} version={version} />
                        ))}
                    </ul>
                </Panel>
            )}
        </section>
    )
}

function BriefDocument({ exploration, brief }: { exploration: number; brief: ExplorationBrief }) {
    return (
        <PlanDocument
            markdown={briefOnPage(brief.markdown)}
            label={`Brief, version ${String(brief.version)}`}
            name={`exploration-${String(exploration)}-brief-${String(brief.version)}`}
        />
    )
}

function EarlierVersion({ exploration, version }: { exploration: number; version: ExplorationVersion }) {
    const [open, setOpen] = useState(false)
    const query = useQuery({ ...explorationBriefQuery(exploration, version.version), enabled: open })
    return (
        <Collapsible asChild open={open} onOpenChange={setOpen}>
            <li className="flex flex-col">
                <div className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                    <Disclosure open={open} what={`version ${String(version.version)}`} />
                    <span className="readout text-xs">{`version ${String(version.version)}`}</span>
                    <Chip>{`${version.confidence} confidence`}</Chip>
                    <span className="min-w-0 text-muted-foreground">
                        {version.leading === null ? 'no leading idea' : `leading: ${version.leading}`}
                        {version.round !== null && ` · round ${String(version.round)}`}{' '}
                        <Age at={version.at} variant="ago" />
                    </span>
                </div>
                <CollapsibleContent>
                    {query.data === undefined ? (
                        <PanelLoading query={query} rows={2} />
                    ) : (
                        <div className="p-3">
                            <BriefDocument exploration={exploration} brief={query.data} />
                        </div>
                    )}
                </CollapsibleContent>
            </li>
        </Collapsible>
    )
}

/**
 * The operator's advice to an exploration, oldest first, each with the answer a round gave it beneath, a model's
 * words, as text, or that none has yet; then the form that adds advice, as `canopy reply exploration:N` does, unless
 * the exploration is stopped, which takes none; then Stop. `enabled` is whether the workspace lets any round start.
 */
export function ExplorationAdvicePanel({ detail, enabled }: { detail: ExplorationDetail; enabled: boolean }) {
    const { exploration, advice } = detail
    const stopped = exploration.standing === 'stopped'
    return (
        <Panel data-testid="exploration-advice">
            <PanelHeader label="Advice">
                <span className="readout text-xs text-muted-foreground">{advice.length}</span>
            </PanelHeader>
            {advice.length === 0 ? (
                <Empty>
                    {stopped || detail.waiting !== null
                        ? 'none was given'
                        : 'none yet: what you write below, its next round reads and answers'}
                </Empty>
            ) : (
                <ol className="flex flex-col divide-y">
                    {advice.map((entry) => (
                        <Advice key={entry.message_id} advice={entry} />
                    ))}
                </ol>
            )}
            {stopped ? (
                <Empty className="border-t">it is stopped, and takes no advice; open a new exploration instead</Empty>
            ) : (
                detail.waiting === null && (
                    <ReplyForm
                        key={exploration.id}
                        target={{ kind: 'exploration', id: exploration.id, enabled }}
                        className="border-t"
                    />
                )
            )}
            <ExplorationActions detail={detail} />
        </Panel>
    )
}

function Advice({ advice }: { advice: ExplorationAdvice }) {
    const asked = advice.canopy_question
    return (
        <li className="flex flex-col gap-2 px-3 py-2 text-sm" data-testid={`advice-${String(advice.message_id)}`}>
            {asked && (
                <div className="wrap-anywhere">
                    <p className="text-xs text-muted-foreground">canopy asked</p>
                    <p className="font-medium whitespace-pre-wrap">
                        <LinkedText text={asked.question} />
                    </p>
                    {asked.decision !== null && <Decision decision={asked.decision} />}
                </div>
            )}
            <div className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
                <span>{advice.channel === '' ? 'you' : `you, via ${advice.channel}`}</span>
                <Age at={advice.at} variant="ago" />
            </div>
            <p className="whitespace-pre-wrap">{advice.text}</p>
            {advice.answer === null ? (
                <p className="border-l-2 border-edge pl-3 text-xs text-muted-foreground">not answered yet</p>
            ) : (
                <div className="flex flex-col gap-1 border-l-2 border-edge pl-3">
                    <div className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
                        <span>
                            {advice.answer.round === null
                                ? 'a round answered'
                                : `round ${String(advice.answer.round)} answered`}
                        </span>
                        <Age at={advice.answer.at} variant="ago" />
                    </div>
                    <p className="whitespace-pre-wrap">{advice.answer.text}</p>
                </div>
            )}
        </li>
    )
}

/**
 * The CLI's stop on one exploration, under its advice as a task's is: Stop asks once more inline before it acts, since
 * nothing starts a stopped exploration again. A round that is running finishes. What the stop did stays under the
 * button, in the CLI's words.
 */
export function ExplorationActions({ detail }: { detail: ExplorationDetail }) {
    const client = useQueryClient()
    const { exploration } = detail
    const [said, setSaid] = useState<string | null>(null)
    const [confirming, setConfirming] = useState(false)
    const stop = useMutation({
        mutationFn: () => stopExploration(exploration.id),
        onSuccess: (stopped) => {
            setSaid(explorationStoppedText(exploration.id, stopped))
            setConfirming(false)
            void refreshExploration(client, exploration.id)
        },
    })
    const stopped = exploration.standing === 'stopped'
    if (stopped && said === null && stop.error === null) {
        return null
    }
    return (
        <div className="flex flex-col gap-2 border-t p-3" data-testid="exploration-actions">
            {!stopped && (
                <div className="flex flex-wrap items-center gap-2">
                    {confirming ? (
                        <>
                            <Button variant="destructive" onClick={() => stop.mutate()} disabled={stop.isPending}>
                                <Square />
                                Stop {explorationRef(exploration.id)}
                            </Button>
                            <Button variant="ghost" onClick={() => setConfirming(false)} disabled={stop.isPending}>
                                Keep it
                            </Button>
                            <span className="text-xs text-muted-foreground">
                                {exploration.running
                                    ? 'No round starts again; the one running finishes. Its brief stays to read.'
                                    : 'No round starts again, and it takes no more advice. Its brief stays to read.'}
                            </span>
                        </>
                    ) : (
                        <Button variant="outline" onClick={() => setConfirming(true)} disabled={stop.isPending}>
                            <Square />
                            Stop
                        </Button>
                    )}
                </div>
            )}
            <Notice error={stop.error}>{said}</Notice>
        </div>
    )
}

/**
 * An exploration's rounds, newest first: each one's number, how it ended, the step it chose and why, and what it says
 * it did, a model's words, as text; a refused one shows canopy's reason, and one that made a version of the brief
 * says which. A round's question stays here except while the page leads with it.
 */
export function ExplorationRounds({
    exploration,
    rounds,
    waitingRound,
}: {
    exploration: number
    rounds: ExplorationRound[]
    waitingRound?: number | null
}) {
    return (
        <Panel data-testid="exploration-rounds">
            <PanelHeader label="Rounds">
                <span className="readout text-xs text-muted-foreground">{rounds.length}</span>
            </PanelHeader>
            {rounds.length === 0 ? (
                <Empty>none yet: a tick starts its first when one is due</Empty>
            ) : (
                <ol className="flex flex-col divide-y">
                    {rounds.map((round) => (
                        <Round
                            key={round.n}
                            exploration={exploration}
                            round={round}
                            asking={round.n === waitingRound}
                        />
                    ))}
                </ol>
            )}
        </Panel>
    )
}

// How a round ended, in the color a run's ending wears.
const OUTCOME_TEXT: Record<NonNullable<ExplorationRound['outcome']>, string> = {
    revised: 'text-status-done',
    unchanged: 'text-status-stopped',
    refused: 'text-status-failed',
    stuck: 'text-status-blocked',
    done: 'text-status-done',
    failed: 'text-status-failed',
}

function Round({ exploration, round, asking }: { exploration: number; round: ExplorationRound; asking: boolean }) {
    const [open, setOpen] = useState(false)
    return (
        <Collapsible asChild open={open} onOpenChange={setOpen}>
            <li className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid={`round-${String(round.n)}`}>
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                    <span className="readout text-xs whitespace-nowrap">{`round ${String(round.n)}`}</span>
                    <span
                        className={cn(
                            'font-mono text-xs whitespace-nowrap',
                            round.outcome === null ? 'text-status-running' : OUTCOME_TEXT[round.outcome],
                        )}
                    >
                        {round.outcome ?? 'running'}
                    </span>
                    {round.version !== null && (
                        <span className="text-xs text-muted-foreground">{`made version ${String(round.version)}`}</span>
                    )}
                    <span className="flex-1" />
                    <Disclosure open={open} what="files" of={`round ${String(round.n)}`} />
                    <Age variant="span" started={round.started_at} ended={round.ended_at} />
                </div>
                {round.step_kind !== null && (
                    <p className="text-xs text-muted-foreground">
                        {`step ${round.step_kind}`}
                        {round.step_why !== null && `: ${round.step_why}`}
                    </p>
                )}
                {round.summary !== null && <p className="whitespace-pre-wrap">{round.summary}</p>}
                {!asking && round.said !== null && (
                    <div className="max-w-3xl">
                        <p className="wrap-anywhere whitespace-pre-wrap" data-testid={`round-${String(round.n)}-said`}>
                            <span className="text-xs text-muted-foreground">
                                {round.outcome === 'stuck' ? 'The round asks: ' : 'The round concludes: '}
                            </span>
                            <LinkedText text={round.said} />
                        </p>
                        {round.decision !== null && <Decision decision={round.decision} />}
                    </div>
                )}
                {round.refused_reason !== null && (
                    <p className="text-xs text-status-failed">canopy refused its revision: {round.refused_reason}</p>
                )}
                <CollapsibleContent>
                    <RoundFiles exploration={exploration} round={round} />
                </CollapsibleContent>
            </li>
        </Collapsible>
    )
}

function RoundFiles({ exploration, round }: { exploration: number; round: ExplorationRound }) {
    const query = useQuery(explorationFilesQuery(exploration, round.n, round.outcome === null))
    if (query.data === undefined) {
        return <PanelLoading query={query} rows={2} />
    }
    if (query.data.length === 0) {
        return <Empty>No source snapshot recorded.</Empty>
    }
    return (
        <PanelScroll label={`Files of round ${String(round.n)}`} className="divide-y text-xs">
            {query.data.map((source) => (
                <div key={source.name} className="flex flex-col gap-2 py-2">
                    <p>
                        <span className="readout">{source.name}</span> · {source.summary}
                    </p>
                    <FileList label="Reported as used" paths={source.used} />
                    <FileList label="Given" paths={source.given} />
                    <FileList label="Waiting for a later round" paths={source.waiting} />
                    <FileList label="Too large for a round" paths={source.too_large} />
                </div>
            ))}
        </PanelScroll>
    )
}

function FileList({ label, paths }: { label: string; paths: string[] | null }) {
    return (
        <div>
            <p className="text-muted-foreground">
                {paths === null ? `${label} — not recorded` : `${label} (${String(paths.length)})`}
            </p>
            {paths !== null && paths.length > 0 && (
                <p className="font-mono break-all whitespace-pre-wrap">{paths.join('\n')}</p>
            )}
        </div>
    )
}

/**
 * The sources the operator named for an exploration: each one's name, as a round cites it, where it is on their
 * machine, and what the newest round's copy of it held, or why that round could not read it.
 */
export function ExplorationSources({
    sources,
    exploration,
    stopped,
}: {
    sources: ExplorationSource[]
    exploration: number
    stopped: boolean
}) {
    return (
        <Panel data-testid="exploration-sources">
            <PanelHeader label="Sources">
                <span className="readout text-xs text-muted-foreground">{sources.length}</span>
            </PanelHeader>
            <ul className="flex flex-col divide-y">
                {sources.map((source) => (
                    <li key={source.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 p-3 text-sm">
                        <span className={source.state === 'proposed' ? 'text-status-blocked' : 'text-muted-foreground'}>
                            {source.state}
                        </span>
                        <span className="text-xs">{source.kind}</span>
                        <span className="font-mono text-xs wrap-anywhere">{source.name}</span>
                        <bdi
                            dir="ltr"
                            className="min-w-0 font-mono text-xs break-all whitespace-pre-wrap text-muted-foreground"
                        >
                            {source.path}
                        </bdi>
                        {source.host !== null && <strong className="break-all">{source.host}</strong>}
                        {source.state === 'accepted' && (
                            <span className="text-xs text-muted-foreground">{copiedText(source)}</span>
                        )}
                        <span className="basis-full text-xs wrap-anywhere text-muted-foreground">
                            {source.proposer} · {source.origin} · {source.reason}
                        </span>
                        {source.state === 'proposed' && !stopped && <DecideSource id={exploration} source={source} />}
                        {source.state === 'accepted' && source.kind === 'page' && (
                            <PageCheck id={exploration} source={source} stopped={stopped} />
                        )}
                        {source.age !== null && (
                            <span className="basis-full readout text-xs text-muted-foreground">{source.age}</span>
                        )}
                        {source.problem !== null && (
                            <span className="basis-full text-xs text-status-failed">
                                {`not read: ${source.problem}`}
                            </span>
                        )}
                    </li>
                ))}
            </ul>
        </Panel>
    )
}

/** The operator reviews a single round's draft. Polling must leave edits in place. */
export function DraftPanel({ id, draft }: { id: number; draft: NonNullable<ExplorationDetail['draft']> }) {
    const client = useQueryClient()
    const [question, setQuestion] = useState(draft.question)
    const [until, setUntil] = useState(draft.until)
    const accept = useMutation({
        mutationFn: () => acceptExplorationDraft(id, draft.round_id, question, until),
        onSettled: () => refreshExploration(client, id),
    })
    return (
        <Panel>
            <PanelHeader label="Scoping draft" />
            <div className="flex flex-col gap-3 p-3 text-sm">
                <p className="wrap-anywhere">
                    <strong>Gaps</strong> {draft.missing}
                </p>
                <label htmlFor="scope-question" className="flex flex-col gap-1">
                    Draft question
                    <Textarea
                        id="scope-question"
                        value={question}
                        maxLength={4000}
                        disabled={accept.isPending}
                        onChange={(event) => setQuestion(event.target.value)}
                    />
                </label>
                <label htmlFor="scope-until" className="flex flex-col gap-1">
                    Stopping rule
                    <Textarea
                        id="scope-until"
                        value={until}
                        maxLength={600}
                        disabled={accept.isPending}
                        onChange={(event) => setUntil(event.target.value)}
                    />
                </label>
                <p className="text-muted-foreground">
                    Check or edit both fields. Each source still needs its own decision.
                </p>
                <Button
                    className="min-h-11 self-start"
                    onClick={() => accept.mutate()}
                    disabled={accept.isPending || !question.trim() || !until.trim()}
                >
                    Accept draft
                </Button>
                <Notice error={accept.error} />
            </div>
        </Panel>
    )
}

function PageCheck({ id, source, stopped }: { id: number; source: ExplorationSource; stopped: boolean }) {
    const client = useQueryClient()
    const check = useMutation({
        mutationFn: (action: 'refresh' | 'daily' | 'manual') => checkPage(id, source.id, action),
        onSettled: () => refreshExploration(client, id),
    })
    const daily = source.refresh_at !== null
    return (
        <div className="flex min-w-0 basis-full flex-col gap-2 text-xs">
            <p>
                {source.fetch_note ?? 'Waiting for first check'}
                {source.fetched_at !== null && (
                    <>
                        {' '}
                        · fetched <Age at={source.fetched_at} variant="ago" />
                    </>
                )}
            </p>
            {source.sha256 !== null && <code className="break-all">SHA-256 {source.sha256}</code>}
            {!stopped && (
                <div className="flex flex-wrap gap-2">
                    <Button
                        variant="outline"
                        className="min-h-11"
                        disabled={check.isPending}
                        onClick={() => check.mutate('refresh')}
                    >
                        Refresh page
                    </Button>
                    <Button
                        variant="outline"
                        className="min-h-11"
                        disabled={check.isPending}
                        onClick={() => check.mutate(daily ? 'manual' : 'daily')}
                    >
                        {daily ? 'Stop daily checks' : 'Check daily'}
                    </Button>
                </div>
            )}
            <Notice error={check.error} />
        </div>
    )
}

function DecideSource({ id, source }: { id: number; source: ExplorationSource }) {
    const client = useQueryClient()
    const preview = useMutation({
        mutationFn: () => previewSource(id, source.id),
        gcTime: 0,
    })
    const decide = useMutation({
        mutationFn: (answer: 'yes' | 'no') => decideSource(id, source.id, answer),
        onSettled: () => refreshExploration(client, id),
    })
    return (
        <div className="flex min-w-0 basis-full flex-col gap-2 pt-1">
            {preview.data !== undefined && (
                <div className="rounded-md border bg-surface-raised p-2 text-xs">
                    <span className="readout">{String(preview.data.size)} bytes · first lines</span>
                    <pre className="mt-1 break-all whitespace-pre-wrap">{preview.data.lines}</pre>
                </div>
            )}
            <div className="flex flex-wrap gap-2">
                {source.kind === 'file' && (
                    <Button
                        variant="outline"
                        className="min-h-11 max-sm:basis-full"
                        disabled={preview.isPending || decide.isPending}
                        onClick={() => preview.mutate()}
                    >
                        Preview file
                    </Button>
                )}
                <Button
                    className="min-h-11 min-w-20"
                    aria-label={`Yes, use ${source.name}`}
                    disabled={decide.isPending}
                    onClick={() => decide.mutate('yes')}
                >
                    Yes
                </Button>
                <Button
                    className="min-h-11 min-w-20"
                    variant="outline"
                    aria-label={`No, reject ${source.name}`}
                    disabled={decide.isPending}
                    onClick={() => decide.mutate('no')}
                >
                    No
                </Button>
            </div>
            <Notice error={decide.error ?? preview.error} />
        </div>
    )
}

// What the newest round's copy of a source held, and what of it the round was given, in a few words. A copy whose every
// file was given says no more: the counts are for the operator whose source is more than one round holds.
function copiedText(source: ExplorationSource): string {
    if (source.files === null) {
        return 'not copied yet'
    }
    const files = source.files === 1 ? '1 file' : `${String(source.files)} files`
    const counts = [files]
    if (source.left_out !== null && source.left_out > 0) {
        counts.push(`${String(source.left_out)} left out`)
    }
    if (source.given !== null && source.given < source.files) {
        counts.push(`${String(source.given)} given to the last round`)
    }
    if (source.too_large !== null && source.too_large > 0) {
        counts.push(`${String(source.too_large)} too large for any round`)
    }
    return counts.join(', ')
}

/**
 * How an exploration is opened (TRUST_MODEL T1). While `enabled` is false it also says that no round starts until
 * `capacity.max_explorations` is raised.
 */
export function ExplorationOpening({ enabled }: { enabled: boolean }) {
    return (
        <div className="flex flex-col gap-2 p-3 text-sm" data-testid="exploration-opening">
            <p>
                Start with a prompt over MCP or in your shell. <Code>{OPEN_COMMAND}</Code> Review the draft and decide
                on each source here.
            </p>
            {!enabled && (
                <p className="text-status-blocked">
                    <Code>capacity.max_explorations</Code> is 0, so an exploration is recorded and no round of it starts
                    until you raise it in your private config.
                </p>
            )}
        </div>
    )
}
