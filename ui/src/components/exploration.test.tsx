import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import type { Middleware } from 'openapi-fetch'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { api } from '@/api/client'
import { mockExploration } from '@/api/mocks'
import type { ExplorationDetail } from '@/api/types'

import {
    ExplorationActions,
    ExplorationAdvicePanel,
    ExplorationAnswerPanel,
    ExplorationNews,
    ExplorationOpening,
    ExplorationQuestionPanel,
    ExplorationReason,
    ExplorationRounds,
    ExplorationSources,
} from './exploration'

// Every request the page sends, each write's body, and what the server stand-in answers each path's last segment with.
let sent: string[] = []
let bodies: unknown[] = []
let answers: Record<string, Response> = {}

const server: Middleware = {
    async onRequest({ request }) {
        const path = new URL(request.url).pathname
        sent.push(`${request.method} ${path}`)
        const text = await request.clone().text()
        if (text !== '') {
            bodies.push(JSON.parse(text))
        }
        return answers[path.split('/').at(-1) ?? ''] ?? Response.json({}, { status: 404 })
    },
}

beforeEach(() => {
    sessionStorage.clear()
    sent = []
    bodies = []
    answers = {}
    api.use(server)
})

afterEach(() => {
    api.eject(server)
    cleanup()
})

function detail(fields: Partial<ExplorationDetail> = {}): ExplorationDetail {
    return { ...mockExploration, ...fields }
}

function field() {
    return screen.getByRole<HTMLTextAreaElement>('textbox')
}

function stopped(): ExplorationDetail {
    return detail({ exploration: { ...mockExploration.exploration, standing: 'stopped' } })
}

function show(node: React.ReactNode) {
    return render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>)
}

describe('ExplorationNews', () => {
    it('lists what changed since the version last read, and marks it read in the CLI’s words', async () => {
        answers = { read: Response.json({ version: 2 }) }
        show(<ExplorationNews detail={detail()} />)
        expect(screen.getByRole('heading', { name: 'New since you last read' })).toBeTruthy()
        expect(screen.getByText('version 1 to 2')).toBeTruthy()
        expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual(mockExploration.digest.lines)
        fireEvent.click(screen.getByRole('button', { name: 'Mark as read' }))
        expect((await screen.findByRole('status')).textContent).toBe(
            "Version 2 of exploration:1's brief is marked read.",
        )
        expect(sent).toEqual(['POST /api/explorations/1/read'])
        // The version the page showed, so the server refuses a mark of one it did not.
        expect(bodies).toEqual([{ version: 2 }])
    })

    it('says a newer version arrived when the mark is refused stale, and marks nothing', async () => {
        const reason = "exploration:1's brief is at version 3, not the version 2 this page showed"
        answers = { read: Response.json({ detail: { guard: 'stale', reason } }, { status: 409 }) }
        show(<ExplorationNews detail={detail()} />)
        fireEvent.click(screen.getByRole('button', { name: 'Mark as read' }))
        expect((await screen.findByRole('alert')).textContent).toContain('at version 3')
        expect(screen.queryByRole('status')).toBeNull()
        // What was new stays listed, with the mark, for the version the next read brings.
        expect(screen.getAllByRole('listitem')).toHaveLength(mockExploration.digest.lines.length)
        expect(screen.getByRole('button', { name: 'Mark as read' })).toBeTruthy()
    })

    it('lists two lines that say the same', () => {
        const lines = ['Candidates added: Cold cache', 'Candidates added: Cold cache']
        show(<ExplorationNews detail={detail({ digest: { since: 1, version: 2, lines } })} />)
        expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual(lines)
    })

    it('shows nothing while nothing is new', () => {
        show(<ExplorationNews detail={detail({ digest: { since: 2, version: 2, lines: [] } })} />)
        expect(screen.queryByRole('heading')).toBeNull()
        expect(screen.queryByRole('button')).toBeNull()
    })

    it.each([
        ['spent', 2, 'It spent its budget, and its brief is as you last read it.', 'is marked read.'],
        ['done', 0, 'It concluded and made no brief.', 'exploration:1 has no brief.'],
    ] as const)(
        'says that one %s ended since it was read, and marks that read',
        async (standing, version, told, said) => {
            answers = { read: Response.json({ version }) }
            const ended = detail({
                exploration: { ...mockExploration.exploration, standing, version },
                digest: { since: version, version, lines: [] },
                ended_unread: true,
            })
            show(<ExplorationNews detail={ended} />)
            expect(screen.getByText(told)).toBeTruthy()
            fireEvent.click(screen.getByRole('button', { name: 'Mark as read' }))
            expect((await screen.findByRole('status')).textContent).toContain(said)
            expect(bodies).toEqual([{ version }])
        },
    )

    it('names the guard that refused the mark', async () => {
        answers = {
            read: Response.json(
                { detail: { guard: 'inside_run', reason: 'only the operator marks one' } },
                { status: 409 },
            ),
        }
        show(<ExplorationNews detail={detail()} />)
        fireEvent.click(screen.getByRole('button', { name: 'Mark as read' }))
        expect((await screen.findByRole('alert')).textContent).toContain('inside_run')
    })
})

describe('ExplorationQuestionPanel', () => {
    const question = `Did the test include ${'x'.repeat(200)} <b>at checkout</b>?`
    const decision = {
        why: 'Only that case can explain the drop in <b>both</b> regions.',
        options: [
            { answer: 'Both regions.', effect: 'Compare the two sets of declines.' },
            { answer: 'Only <i>one</i>.', effect: 'Check whether the other region used <old>.' },
        ],
    }

    it('shows the entire question once with its reason and consequences, all as text', () => {
        const [newest] = mockExploration.rounds
        if (newest === undefined) {
            throw new Error('no mock rounds')
        }
        const waiting = { question_id: 28, round: newest.n, question, decision }
        show(
            <>
                <ExplorationQuestionPanel waiting={waiting} />
                <ExplorationReason detail={detail({ waiting, status_reason: 'round 3 asks you a question' })} />
                <ExplorationRounds
                    exploration={1}
                    rounds={[{ ...newest, outcome: 'stuck', version: null, said: question, decision }]}
                    waitingRound={waiting.round}
                />
            </>,
        )
        const panel = within(screen.getByRole('region', { name: 'Waiting for your answer' }))
        expect(panel.getByText('Round 3 asks')).toBeTruthy()
        expect(panel.getByText(question)).toBeTruthy()
        expect(panel.getByText(decision.why)).toBeTruthy()
        for (const option of decision.options) {
            expect(panel.getByText(option.answer)).toBeTruthy()
            expect(panel.getByText(option.effect)).toBeTruthy()
        }
        expect(screen.queryByTestId('exploration-reason')).toBeNull()
        expect(screen.getByTestId('round-3').textContent).not.toContain(question)
        expect(screen.getByTestId('round-3').textContent).not.toContain(decision.why)
    })

    it('offers one empty answer field and cannot submit a suggested answer for you', () => {
        const asked = detail({ waiting: { question_id: 28, round: 3, question, decision }, advice: [] })
        show(
            <>
                <ExplorationAnswerPanel detail={asked} enabled />
                <ExplorationAdvicePanel detail={asked} enabled />
            </>,
        )
        const panel = within(screen.getByRole('region', { name: 'Waiting for your answer' }))
        fireEvent.click(panel.getByText('Both regions.'))
        expect(screen.getAllByRole('textbox')).toHaveLength(1)
        expect(panel.getByRole('button', { name: 'Send answer' }).hasAttribute('disabled')).toBe(true)
        expect(bodies).toEqual([])
    })

    it('binds a draft and its submission to one question even if a refresh repeats its wording', async () => {
        const client = new QueryClient()
        function page(id: number | null) {
            const waiting = id === null ? null : { question_id: id, round: null, question, decision }
            const current = detail({ waiting })
            return (
                <QueryClientProvider client={client}>
                    <ExplorationAnswerPanel detail={current} enabled />
                    <ExplorationAdvicePanel detail={current} enabled />
                </QueryClientProvider>
            )
        }
        const { rerender } = render(page(null))
        fireEvent.change(field(), { target: { value: 'Check the other two.' } })
        rerender(page(42))
        expect(field().value).toBe('')
        fireEvent.change(field(), { target: { value: 'The first one.' } })
        const reason = 'The question has changed.'
        answers = { replies: Response.json({ detail: { guard: 'stale', reason } }, { status: 409 }) }
        fireEvent.click(screen.getByRole('button', { name: 'Send answer' }))
        expect((await screen.findByRole('alert')).textContent).toContain(reason)
        expect(bodies[0]).toMatchObject({ question_id: 42, body: 'The first one.' })
        expect(field().value).toBe('The first one.')
        rerender(page(57))
        expect(screen.queryByRole('alert')).toBeNull()
        expect(field().value).toBe('')
        fireEvent.change(field(), { target: { value: 'The second one.' } })
        rerender(page(null))
        expect(field().value).toBe('Check the other two.')
        rerender(page(57))
        expect(field().value).toBe('The second one.')
        answers = {
            replies: Response.json({ message_id: 47, answers: null, new: true, running_round: null, spent: false }),
        }
        fireEvent.click(screen.getByRole('button', { name: 'Send answer' }))
        await screen.findByRole('status')
        expect(bodies[1]).toMatchObject({ question_id: 57, body: 'The second one.' })
        const [first, second] = bodies as { submission: string }[]
        expect(first?.submission).not.toBe(second?.submission)
    })

    it('keeps the question canopy asked alongside the answer', () => {
        const [first] = mockExploration.advice
        if (first === undefined) {
            throw new Error('no mock advice')
        }
        const asked = { question_id: 38, round: null, question, decision }
        const past = detail({ advice: [{ ...first, canopy_question: asked }] })
        show(<ExplorationAdvicePanel detail={past} enabled />)
        const entry = within(screen.getByTestId(`advice-${String(first.message_id)}`))
        expect(entry.getByText('canopy asked')).toBeTruthy()
        expect(entry.getByText(question)).toBeTruthy()
        expect(entry.getByText(decision.why)).toBeTruthy()
        expect(entry.getByText('Compare the two sets of declines.')).toBeTruthy()
        expect(entry.getByText(first.text)).toBeTruthy()
    })

    it('keeps a past question with the decision in the round that asked it', () => {
        const [newest] = mockExploration.rounds
        if (newest === undefined) {
            throw new Error('no mock rounds')
        }
        show(
            <ExplorationRounds
                exploration={1}
                rounds={[{ ...newest, outcome: 'stuck', version: null, said: question, decision }]}
            />,
        )
        const round = within(screen.getByTestId('round-3'))
        expect(round.getByText(question)).toBeTruthy()
        expect(round.getByText(decision.why)).toBeTruthy()
        expect(round.getByText('Compare the two sets of declines.')).toBeTruthy()
    })

    it('credits canopy with a question asked before another round could start', () => {
        const ask = 'What new fact or change of scope would help?'
        show(<ExplorationQuestionPanel waiting={{ question_id: 28, round: null, question: ask, decision }} />)
        expect(screen.getByText('canopy asks')).toBeTruthy()
        expect(screen.getByText(ask)).toBeTruthy()
    })

    it('still shows questions written before rounds explained their decision', () => {
        show(<ExplorationQuestionPanel waiting={{ question_id: 28, round: 2, question, decision: null }} />)
        expect(screen.getByText('Round 2 asks')).toBeTruthy()
        expect(screen.getByText(question)).toBeTruthy()
        expect(screen.queryByRole('heading', { name: 'Why it matters' })).toBeNull()
    })
})

describe('ExplorationReason', () => {
    it('says why a stuck one waits on a line of its own, as text', () => {
        const asked = 'nothing · stopped by you · 500 of 500 rounds'
        show(
            <ExplorationReason
                detail={detail({
                    exploration: { ...mockExploration.exploration, standing: 'stuck' },
                    status_reason: asked,
                })}
            />,
        )
        const line = screen.getByTestId('exploration-reason')
        expect(line.textContent).toBe(`Why it is stuck: ${asked}`)
        expect(line.className).toContain('text-status-blocked')
    })

    it('shows nothing for one with no reason', () => {
        show(<ExplorationReason detail={detail()} />)
        expect(screen.queryByTestId('exploration-reason')).toBeNull()
    })
})

describe('ExplorationAdvicePanel', () => {
    it('shows each piece of advice with its answer beneath, or that none has come yet', () => {
        show(<ExplorationAdvicePanel detail={detail()} enabled />)
        const answered = within(screen.getByTestId('advice-22'))
        expect(answered.getByText('Could the shipping price change explain it?')).toBeTruthy()
        expect(answered.getByText('round 3 answered')).toBeTruthy()
        expect(answered.getByText('No: it went live two weeks after the drop began.')).toBeTruthy()
        const waiting = within(screen.getByTestId('advice-24'))
        expect(waiting.getByText('Check the regions still on the old gateway.')).toBeTruthy()
        expect(waiting.getByText('not answered yet')).toBeTruthy()
        // The form that adds advice, and Stop under it.
        expect(screen.getByRole('form', { name: 'Advice' })).toBeTruthy()
        expect(screen.getByRole('button', { name: /Send advice/u })).toBeTruthy()
        expect(screen.getByRole('button', { name: 'Stop' })).toBeTruthy()
    })

    it('names no channel for advice that recorded none', () => {
        const [first] = mockExploration.advice
        if (!first) {
            throw new Error('fixtures are empty')
        }
        show(<ExplorationAdvicePanel detail={detail({ advice: [{ ...first, channel: '' }] })} enabled />)
        const said = within(screen.getByTestId(`advice-${String(first.message_id)}`))
        expect(said.getByText('you')).toBeTruthy()
        expect(said.queryByText(/via/u)).toBeNull()
    })

    it('takes no advice once stopped, and says so', () => {
        show(<ExplorationAdvicePanel detail={stopped()} enabled />)
        expect(screen.queryByRole('form')).toBeNull()
        expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
        expect(screen.getByText('it is stopped, and takes no advice; open a new exploration instead')).toBeTruthy()
        // What was said before it stopped stays to read.
        expect(screen.getByText('not answered yet')).toBeTruthy()
    })
})

describe('ExplorationActions', () => {
    it('asks once more before a stop, and says what it did in the CLI’s words', async () => {
        answers = { stop: Response.json({ already: false, running_round: 4 }) }
        show(<ExplorationActions detail={detail()} />)
        fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
        expect(sent).toEqual([])
        expect(
            screen.getByText('No round starts again, and it takes no more advice. Its brief stays to read.'),
        ).toBeTruthy()
        fireEvent.click(screen.getByRole('button', { name: 'Keep it' }))
        expect(screen.getAllByRole('button').map((button) => button.textContent)).toEqual(['Stop'])
        fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
        fireEvent.click(screen.getByRole('button', { name: 'Stop exploration:1' }))
        expect((await screen.findByRole('status')).textContent).toBe(
            'exploration:1 is stopped; no round of it starts again. Its brief stays to read. ' +
                'Its round 4 is still running and will finish.',
        )
        expect(sent).toEqual(['POST /api/explorations/1/stop'])
    })
})

describe('ExplorationRounds', () => {
    it('loads only the round opened, keeps names as text and refreshes a running round when it ends', async () => {
        const [round] = mockExploration.rounds
        if (round === undefined) {
            throw new Error('no mock rounds')
        }
        const path = '<b>notes</b>.md'
        const files = {
            name: 'notes',
            summary: '2 left out',
            given: [path],
            waiting: ['later.md'],
            too_large: ['big.md'],
        }
        answers = { files: Response.json([{ ...files, used: null }]) }
        const client = new QueryClient()
        const rounds = (running: boolean) => (
            <QueryClientProvider client={client}>
                <ExplorationRounds exploration={1} rounds={[running ? { ...round, outcome: null } : round]} />
            </QueryClientProvider>
        )
        const view = render(rounds(true))
        expect(sent).toEqual([])
        fireEvent.click(screen.getByRole('button', { name: 'Show files of round 3' }))
        expect(await screen.findByText('Reported as used — not recorded')).toBeTruthy()
        expect(screen.getByText(path)).toBeTruthy()
        expect(screen.getByText('Given (1)')).toBeTruthy()
        expect(screen.getByText('Waiting for a later round (1)')).toBeTruthy()
        expect(screen.getByText('Too large for a round (1)')).toBeTruthy()
        const request = 'GET /api/explorations/1/rounds/3/files'
        expect(sent).toEqual([request])
        answers = { files: Response.json([{ ...files, used: [path] }]) }
        view.rerender(rounds(false))
        expect(await screen.findByText('Reported as used (1)')).toBeTruthy()
        expect(screen.getAllByText(path)).toHaveLength(2)
        expect(sent).toEqual([request, request])
    })

    it('lists each round with how it ended, its step, and canopy’s reason for a refused one', () => {
        show(<ExplorationRounds exploration={1} rounds={mockExploration.rounds} />)
        const refused = within(screen.getByTestId('round-2'))
        expect(refused.getByText('refused')).toBeTruthy()
        expect(refused.getByText('step prune: The brief repeats itself.')).toBeTruthy()
        expect(
            refused.getByText('canopy refused its revision: the brief drops the candidate `slow-bundle`'),
        ).toBeTruthy()
        const revised = within(screen.getByTestId('round-3'))
        expect(revised.getByText('made version 2')).toBeTruthy()
        expect(
            revised.getByText('The leading idea is now the retries the new gateway client does not make.'),
        ).toBeTruthy()
    })

    it('shows what a stuck round asks under its summary, labelled as the round’s words', () => {
        const [newest, ...earlier] = mockExploration.rounds
        if (newest === undefined) {
            throw new Error('no mock rounds')
        }
        const asked = 'Which gateway do you mean: <b>the old one</b>?'
        show(
            <ExplorationRounds
                exploration={1}
                rounds={[{ ...newest, outcome: 'stuck', version: null, said: asked }, ...earlier]}
            />,
        )
        const line = screen.getByTestId('round-3-said')
        // As text: markup in a model's words is shown, never rendered.
        expect(line.textContent).toBe(`The round asks: ${asked}`)
        expect(line.querySelector('b')).toBeNull()
        const round = screen.getByTestId('round-3')
        const summary = within(round).getByText(newest.summary ?? '')
        expect(summary.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
        // A round that neither asked nor concluded says nothing of its own.
        expect(screen.queryByTestId('round-2-said')).toBeNull()
    })

    it('shows what a done round concludes', () => {
        const [newest] = mockExploration.rounds
        if (newest === undefined) {
            throw new Error('no mock rounds')
        }
        show(
            <ExplorationRounds
                exploration={1}
                rounds={[{ ...newest, outcome: 'done', said: 'The gateway client is the cause.' }]}
            />,
        )
        expect(screen.getByTestId('round-3-said').textContent).toBe(
            'The round concludes: The gateway client is the cause.',
        )
    })

    it('says none has run yet', () => {
        show(<ExplorationRounds exploration={1} rounds={[]} />)
        expect(screen.getByText('none yet: a tick starts its first when one is due')).toBeTruthy()
    })
})

describe('ExplorationSources', () => {
    it('says what the newest round copied of each source, and why one could not be read', () => {
        const [notes, tickets] = mockExploration.sources
        if (notes === undefined || tickets === undefined) {
            throw new Error('no mock sources')
        }
        show(
            <ExplorationSources
                exploration={1}
                stopped={false}
                sources={[
                    notes,
                    tickets,
                    {
                        ...notes,
                        id: 3,
                        name: 'dumps',
                        age: null,
                        files: 0,
                        left_out: 0,
                        problem: 'nothing is at the path',
                    },
                ]}
            />,
        )
        expect(
            screen.getByText('38 files, 2 left out, 21 given to the last round, 1 too large for any round'),
        ).toBeTruthy()
        expect(screen.getByText(/oldest 42d, first seen .*file says fetched 2026-08-27/u)).toBeTruthy()
        expect(screen.getByText('not copied yet')).toBeTruthy()
        expect(screen.getByText('not read: nothing is at the path')).toBeTruthy()
    })
})

describe('ExplorationOpening', () => {
    it('shows the command that opens one, and says so when no round starts', () => {
        const { rerender } = show(<ExplorationOpening enabled />)
        expect(screen.getByText('canopy exploration open "PROMPT"')).toBeTruthy()
        expect(screen.queryByText('capacity.max_explorations')).toBeNull()
        rerender(
            <QueryClientProvider client={new QueryClient()}>
                <ExplorationOpening enabled={false} />
            </QueryClientProvider>,
        )
        expect(screen.getByText('capacity.max_explorations')).toBeTruthy()
        expect(screen.getByText('canopy exploration open "PROMPT"')).toBeTruthy()
    })
})
