import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { Middleware } from 'openapi-fetch'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { api } from '@/api/client'
import type { ConfigModelSaved, ConfigModels as Models, ModelList } from '@/api/types'

import { ConfigModels } from './config-models'

const USER = '/home/me/.config/canopy/config.toml'
const PRIVATE = '/work/.canopy/config.toml'

const MODELS: Models = {
    agents: [
        { agent: 'worker', model: 'acme/deep-2', variant: null, source: 'config' },
        { agent: 'planner', model: null, variant: null, source: 'default' },
        { agent: 'reviewer', model: 'other/review-3', variant: 'high', source: 'config' },
        { agent: 'overseer', model: null, variant: null, source: 'default' },
        { agent: 'chore', model: 'acme/fast-1', variant: null, source: 'config' },
    ],
    chores: [
        { chore: 'deps', model: 'acme/deep-2', variant: 'low', source: 'chore', agent: null },
        { chore: 'lint', model: 'acme/fast-1', variant: null, source: 'config', agent: null },
        { chore: 'sentry', model: null, variant: null, source: 'agent', agent: 'triage' },
    ],
    models_file: USER,
    chores_file: USER,
    user_file: USER,
    private_file: PRIVATE,
}

// Every path the panel reads, each write's method before it, and what the server stand-in answers each.
let sent: string[] = []
let bodies: unknown[] = []
let models: Models = MODELS
let listed: ModelList | Response = { models: ['acme/deep-2', 'acme/fast-1'], variants: {}, hidden: [], error: null }
// What a choice is answered, and the config's models from then on; a refusal when it is a Response.
let answer: { saved: ConfigModelSaved; after: Models } | Response | null = null

const server: Middleware = {
    async onRequest({ request }) {
        const path = new URL(request.url).pathname
        if (request.method === 'PUT') {
            sent.push(`PUT ${path}`)
            bodies.push(await request.json())
            if (answer === null || answer instanceof Response) {
                return answer ?? Response.json({}, { status: 500 })
            }
            models = answer.after
            return Response.json(answer.saved)
        }
        sent.push(path)
        if (path === '/api/config/models') {
            return Response.json(models)
        }
        if (path === '/api/models') {
            return listed instanceof Response ? listed : Response.json(listed)
        }
        return Response.json({})
    },
}

/** The config's models with `agent`'s row replaced, as a read after a choice gives them. */
function withAgent(row: Models['agents'][number]): Models {
    return { ...MODELS, agents: MODELS.agents.map((a) => (a.agent === row.agent ? row : a)) }
}

beforeEach(() => {
    sent = []
    bodies = []
    answer = null
    models = MODELS
    listed = { models: ['acme/deep-2', 'acme/fast-1'], variants: {}, hidden: [], error: null }
    api.use(server)
})

afterEach(() => {
    api.eject(server)
    cleanup()
})

function renderPanel() {
    return render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
            <ConfigModels />
        </QueryClientProvider>,
    )
}

/** Each row's label and what it says, as a reader meets them. */
async function rows() {
    const values = await screen.findAllByTestId('config-model')
    return values.map((value) => [value.previousElementSibling?.textContent, value.textContent])
}

describe('ConfigModels', () => {
    it("names each agent's model in a menu, and each chore's read only, reading no list", async () => {
        renderPanel()
        expect(await rows()).toEqual([
            ['worker', "acme/deep-2a ticket's implement and resume runs, and a task's"],
            ['planner', "runtime defaulta ticket's plans, and an epic's"],
            ['reviewer', 'other/review-3@highevery review'],
            ['overseer', 'runtime defaulteach tick'],
            ['chore', 'acme/fast-1every chore without a model of its own'],
            ['chore:deps', 'acme/deep-2@lowown model'],
            ['chore:lint', 'acme/fast-1'],
            // config never gives an agent of the operator's own a model: its definition does.
            ['chore:sentry', 'triage, which chooses its own model in its definition'],
        ])
        // A menu for each key of [runtime.models], and none for a chore: its own model stays the file's.
        expect(screen.getAllByRole('button', { name: / model: /u }).map((b) => b.getAttribute('aria-label'))).toEqual([
            'worker model: acme/deep-2',
            'planner model: runtime default',
            'reviewer model: other/review-3@high',
            'overseer model: runtime default',
            'chore model: acme/fast-1',
        ])
        expect(sent).toEqual(['/api/config/models'])
    })

    it('says a pick goes to the private file, and that the user file it shadows is never written', async () => {
        renderPanel()
        const where = await screen.findByTestId('config-models-where')
        expect(where.textContent).toBe(
            `A pick is written to [runtime.models] in ${PRIVATE}, this workspace's own file, and the loop reads its ` +
                "config again. It applies from each agent's next run; a ticket's override still wins. They come from " +
                `${USER} now, which is never written: the first pick copies them here, where they win for this ` +
                'workspace alone.',
        )
        expect(screen.getByTestId('config-chores-where').textContent).toBe(
            `Read only. A chore's own model is in its [chores.NAME] table, in ${USER}; Reload, below, reads it again.`,
        )
    })

    it('says only where a pick goes once the models are in the private file, or nothing sets one', async () => {
        models = { ...MODELS, models_file: null, chores_file: null }
        const first = renderPanel()
        const where = await screen.findByTestId('config-models-where')
        const plain =
            `A pick is written to [runtime.models] in ${PRIVATE}, this workspace's own file, and the loop reads its ` +
            "config again. It applies from each agent's next run; a ticket's override still wins."
        expect(where.textContent).toBe(plain)
        expect(screen.getByTestId('config-chores-where').textContent).toBe(
            "Read only. A chore's own model goes in its [chores.NAME] table; Reload, below, reads it again.",
        )
        first.unmount()
        models = { ...MODELS, models_file: PRIVATE }
        renderPanel()
        expect((await screen.findByTestId('config-models-where')).textContent).toBe(plain)
    })

    it('leaves the chores out when the config defines none', async () => {
        models = { ...MODELS, chores: [] }
        renderPanel()
        expect((await rows()).map(([label]) => label)).toEqual(['worker', 'planner', 'reviewer', 'overseer', 'chore'])
        expect(screen.queryByTestId('config-chores-where')).toBeNull()
    })

    it('sets a key of [runtime.models] from its menu, and confirms it in its row', async () => {
        const now = { agent: 'planner', model: 'acme/fast-1', variant: null, source: 'config' } as const
        answer = {
            saved: {
                agent: now,
                changed: true,
                reload: { changed: ['runtime.models'], restart: [], after_tick: false },
                reload_refused: null,
            },
            after: withAgent(now),
        }
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: 'planner model: runtime default' }))
        const list = screen.getByRole('listbox', { name: 'Models' })
        fireEvent.click(await within(list).findByRole('option', { name: 'acme/fast-1' }))

        expect((await screen.findByRole('status')).textContent).toBe(
            'saved: planner runs use acme/fast-1 from their next run: [runtime.models].',
        )
        expect(sent).toContain('PUT /api/config/models/planner')
        expect(bodies).toEqual([{ model: 'acme/fast-1' }])
        // The loop read its config again, so the panel does, and the confirmation stands on what it brings.
        await waitFor(() => expect(sent.filter((path) => path === '/api/config/models')).toHaveLength(2))
        expect(screen.getByRole('button', { name: 'planner model: acme/fast-1' })).toBeDefined()
        expect(screen.getByRole('status')).toBeDefined()
    })

    it("drops a key for the runtime's default, and says when the loop takes it up after its tick", async () => {
        const now = { agent: 'worker', model: null, variant: null, source: 'default' } as const
        answer = {
            saved: {
                agent: now,
                changed: true,
                reload: { changed: ['runtime.models'], restart: [], after_tick: true },
                reload_refused: null,
            },
            // The loop still runs on the config it had: the row shows what the file says all the same.
            after: MODELS,
        }
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: 'worker model: acme/deep-2' }))
        fireEvent.click(screen.getByRole('button', { name: "Use the runtime's default" }))

        expect((await screen.findByRole('status')).textContent).toBe(
            "cleared: worker runs use the runtime's default from their next run: nothing sets one." +
                'the loop takes it up when its tick ends',
        )
        expect(bodies).toEqual([{ model: null }])
        await waitFor(() => expect(sent.filter((path) => path === '/api/config/models')).toHaveLength(2))
        expect(screen.getByRole('button', { name: 'worker model: runtime default' })).toBeDefined()
    })

    it('says why a choice was refused, naming its guard, and keeps the row as it was', async () => {
        answer = Response.json(
            { detail: { guard: 'unknown_model', reason: 'the runtime does not list the model acme/fast-1' } },
            { status: 409 },
        )
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: 'planner model: runtime default' }))
        const list = screen.getByRole('listbox', { name: 'Models' })
        fireEvent.click(await within(list).findByRole('option', { name: 'acme/fast-1' }))

        expect((await screen.findByRole('alert')).textContent).toBe(
            'refused (unknown_model): the runtime does not list the model acme/fast-1',
        )
        expect(screen.getByRole('button', { name: 'planner model: runtime default' })).toBeDefined()
        expect(screen.queryByRole('status')).toBeNull()
    })

    it('says a choice stands in the file when the loop could not read its config again', async () => {
        const now = { agent: 'planner', model: 'acme/fast-1', variant: null, source: 'config' } as const
        answer = {
            saved: { agent: now, changed: true, reload: null, reload_refused: 'config.toml: [capacity] is not closed' },
            after: MODELS,
        }
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: 'planner model: runtime default' }))
        const list = screen.getByRole('listbox', { name: 'Models' })
        fireEvent.click(await within(list).findByRole('option', { name: 'acme/fast-1' }))

        expect((await screen.findByRole('alert')).textContent).toBe(
            'Written to the file, but the loop could not read its config again: config.toml: [capacity] is not closed',
        )
    })

    it("reads the runtime's list only when it is opened, as canopy models prints it", async () => {
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: "Show the runtime's models" }))
        const list = await screen.findByRole('list', { name: "The runtime's models" })
        expect(
            within(list)
                .getAllByRole('listitem')
                .map((item) => item.textContent),
        ).toEqual(['acme/deep-2', 'acme/fast-1'])
        expect(sent).toEqual(['/api/config/models', '/api/models'])
    })

    it('leaves out what runtime.hide_models hides, as canopy models does', async () => {
        listed = { models: ['acme/deep-2', 'acme/fast-1'], variants: {}, hidden: ['acme/fast-1'], error: null }
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: "Show the runtime's models" }))
        const list = await screen.findByRole('list', { name: "The runtime's models" })
        expect(
            within(list)
                .getAllByRole('listitem')
                .map((item) => item.textContent),
        ).toEqual(['acme/deep-2'])
    })

    it('says why the list could not be read', async () => {
        listed = { models: [], variants: {}, hidden: [], error: '`opencode models` exited 1' }
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: "Show the runtime's models" }))
        expect((await screen.findByRole('alert')).textContent).toBe('opencode models exited 1')
    })

    it("says a read of the list that failed in a read's words, not a write's", async () => {
        listed = Response.json({}, { status: 500 })
        renderPanel()
        await rows()
        fireEvent.click(screen.getByRole('button', { name: "Show the runtime's models" }))
        expect((await screen.findByRole('alert')).textContent).toBe('could not read it: the server answered 500')
    })
})
