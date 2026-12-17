import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import type { AnyRouter } from '@tanstack/react-router'
import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { keys } from '@/api/queries'
import type { SessionsFind } from '@/api/queries'
import type { RuntimeSession, SessionList, SessionRun } from '@/api/types'
import { startedSpan } from '@/lib/sessions'

import { Route } from './workspace.sessions'

beforeEach(() => {
    // The clipboard needs a secure context, which happy-dom is not: without one, no copy button renders.
    vi.stubGlobal('isSecureContext', true)
})

afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
})

const READ: SessionList['progress'] = {
    status: 'found',
    read_at: '2026-10-08T12:08:00Z',
    error: null,
    through: '2026-10-08T12:06:00Z',
    current: true,
}

/** A session outside canopy, or with `made_by` one of canopy's, started at `at`. */
function session(id: string, title: string | null, at: string, more: Partial<RuntimeSession> = {}): RuntimeSession {
    return {
        session_id: id,
        parent_id: null,
        title,
        directory: '/home/op/acme/infra',
        started_at: at,
        updated_at: at,
        cost_usd: 0.84,
        archived: false,
        asked: null,
        models: [],
        made_by: null,
        reopen: `cd /home/op/acme/infra && opencode --session ${id}`,
        subagents: [],
        snippet: null,
        more_messages: 0,
        cut: false,
        ...more,
    }
}

/** The run of canopy's that made a session, of `kind`, with what its page needs. */
function ran(kind: SessionRun['kind'], id: number, more: Partial<SessionRun> = {}): Partial<RuntimeSession> {
    return {
        made_by: { kind, id, ticket_key: null, chore: null, task_id: null, epic_id: null, ...more },
        reopen: null,
        directory: '/work/acme',
    }
}

const OUTSIDE: SessionList = {
    search: 'titles',
    whose: 'outside',
    words: [],
    more: false,
    progress: READ,
    index: null,
    why_titles: null,
    sessions: [
        session('ses_deploy', 'Why does the deploy script hang on staging?', '2026-10-08T11:12:00Z', {
            subagents: [
                session('ses_find', 'Find where deploy.sh waits', '2026-10-08T11:20:00Z', { parent_id: 'ses_deploy' }),
            ],
        }),
        session('ses_untitled', null, '2026-10-08T08:50:00Z', { directory: '/home/op/notes' }),
    ],
}

const CANOPYS: SessionList = {
    ...OUTSIDE,
    whose: 'canopy',
    sessions: [
        session('ses_tick2', 'tick 2 · timer', '2026-10-08T11:00:00Z', ran('tick', 2)),
        session('ses_mock41', 'ABC-101 implement: Sign in with SSO', '2026-10-08T12:00:00Z', {
            ...ran('run', 41, { ticket_key: 'ABC-101' }),
        }),
        session('ses_review4', 'review https://github.com/acme/web/pull/88', '2026-10-08T10:20:00Z', ran('review', 4)),
        session('ses_chore2', 'chore deps', '2026-10-08T10:00:00Z', ran('chore_run', 2, { chore: 'deps' })),
        session('ses_task5', 'task 6', '2026-10-08T09:00:00Z', ran('task_run', 5, { task_id: 6 })),
        session('ses_epic4', 'epic 3 plan', '2026-10-08T08:00:00Z', ran('epic_run', 4, { epic_id: 3 })),
    ],
}

/**
 * The sessions page at `at`, each list it asks for already read as `lists` gives it, by whose, narrowed to `directory`
 * when one is given, found by `q`, and held to the cost and the start `held` asks the server for.
 */
async function renderPage(
    at: string,
    lists: Partial<Record<SessionList['whose'], SessionList>>,
    directory?: string,
    q?: string,
    held?: Pick<SessionsFind, 'cost_gt' | 'cost_gte' | 'cost_lt' | 'cost_lte' | 'started_from' | 'started_before'>,
) {
    // Nothing reads the server: the lists are the ones set here, and every other query stays off.
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false } } })
    for (const [whose, list] of Object.entries(lists)) {
        for (const archived of [false, true]) {
            for (const limit of [50, 500]) {
                const find: SessionsFind = {
                    whose: whose === 'canopy' ? 'canopy' : 'outside',
                    archived,
                    limit,
                    directory,
                    q,
                    ...held,
                }
                client.setQueryData(keys.sessions(find), list)
            }
        }
    }
    const root = createRootRoute()
    const page = Route.update({
        id: '/workspace/sessions',
        path: '/workspace/sessions',
        getParentRoute: () => root,
    } as never)
    const router = createRouter({
        routeTree: root.addChildren([page]),
        history: createMemoryHistory({ initialEntries: [at] }),
    })
    await router.load()
    render(
        <QueryClientProvider client={client}>
            <RouterProvider router={router as AnyRouter} />
        </QueryClientProvider>,
    )
}

function rows() {
    return within(screen.getByTestId('sessions')).getAllByTestId('session')
}

describe('the sessions page', () => {
    it('opens on the sessions outside canopy, a subagent under the one it ran for, each with its command', async () => {
        await renderPage('/workspace/sessions', { outside: OUTSIDE })
        expect(await screen.findByRole('heading', { name: 'Sessions outside canopy' })).toBeTruthy()
        expect(rows().map((r) => r.textContent)).toEqual([
            expect.stringContaining('Why does the deploy script hang on staging?'),
            expect.stringContaining('Find where deploy.sh waits'),
            expect.stringContaining('no title'),
        ])
        const sub = within(rows()[1] ?? document.body)
        // The indent shows its parent to the eye; its chip names it to a screen reader.
        expect(sub.getByText('subagent').textContent).toBe('subagent of Why does the deploy script hang on staging?')
        expect(sub.getByText('cd /home/op/acme/infra && opencode --session ses_find')).toBeTruthy()
        // Each copy button names the session it copies the command of; one with no title by its id.
        expect(sub.getByRole('button', { name: 'Copy reopen command of Find where deploy.sh waits' })).toBeTruthy()
        expect(
            within(rows()[2] ?? document.body).getByRole('button', {
                name: 'Copy reopen command of session ses_untitled',
            }),
        ).toBeTruthy()
        // A directory's end, its whole on hover, so the title keeps the width.
        expect(within(rows()[0] ?? document.body).getByText('…/acme/infra')).toBeTruthy()
        expect(screen.getByTestId('sessions-count').textContent).toBe('3')
        const archived = screen.getByRole('link', { name: 'archived' })
        expect(archived.getAttribute('aria-pressed')).toBe('false')
        expect(archived.getAttribute('aria-current')).toBeNull()
        expect(screen.getByTestId('sessions-progress').textContent).toMatch(
            /^Read every session updated up to .*last read/u,
        )
    })

    it('names the model a session was asked to run on, and what served it when a router sent it on', async () => {
        const routed = session('ses_routed', 'Routed', '2026-10-08T11:00:00Z', {
            asked: 'github-copilot/auto',
            models: ['github-copilot/gpt-5'],
        })
        const plain = session('ses_plain', 'Plain', '2026-10-08T10:00:00Z', { models: ['openai/gpt-5'] })
        const unknown = session('ses_unknown', 'Unknown', '2026-10-08T09:00:00Z')
        await renderPage('/workspace/sessions', { outside: { ...OUTSIDE, sessions: [routed, plain, unknown] } })
        const said = screen.getAllByTestId('session-models').map((line) => line.textContent)
        expect(said).toEqual(['github-copilot/auto → github-copilot/gpt-5', 'openai/gpt-5'])
    })

    it("lists canopy's behind a filter, each opening the page of the run that made it", async () => {
        await renderPage('/workspace/sessions?canopy=true', { canopy: CANOPYS })
        expect(await screen.findByRole('heading', { name: "canopy's sessions" })).toBeTruthy()
        const hrefs = rows().map((r) => within(r).getAllByRole('link')[0]?.getAttribute('href'))
        expect(hrefs).toEqual([
            '/workspace/ticks/2',
            '/workspace/runs/41',
            '/pull-requests/reviews/4',
            '/chores/deps/runs/2',
            '/tasks/6/runs/5',
            '/epics/3',
        ])
        // None of canopy's has a command to copy: its page is the way back.
        expect(screen.queryByText(/opencode --session/u)).toBeNull()
        const whose = screen.getByRole('navigation', { name: 'Whose sessions' })
        const outside = within(whose).getByRole('link', { name: 'outside canopy' })
        expect(outside.getAttribute('href')).toBe('/workspace/sessions')
        // Only the chosen chip is the current page, though the default's search is a part of this one's.
        expect(outside.getAttribute('aria-current')).toBeNull()
        expect(within(whose).getByRole('link', { name: "canopy's" }).getAttribute('aria-current')).toBe('page')
    })

    it('presses archived while the archived are listed, and never marks it the current page', async () => {
        await renderPage('/workspace/sessions?archived=true', { outside: OUTSIDE })
        const archived = await screen.findByRole('link', { name: 'archived' })
        expect(archived.getAttribute('aria-pressed')).toBe('true')
        expect(archived.getAttribute('aria-current')).toBeNull()
        expect(archived.getAttribute('href')).toBe('/workspace/sessions')
    })

    it('lists none while sessions.search is off, and says how to turn it on', async () => {
        const off: SessionList = {
            search: 'off',
            whose: 'outside',
            words: [],
            sessions: [],
            more: false,
            progress: null,
            index: null,
            why_titles: null,
        }
        await renderPage('/workspace/sessions', { outside: off })
        expect(await screen.findByText(/in your private config/u)).toBeTruthy()
        expect(screen.queryByTestId('sessions')).toBeNull()
        expect(screen.queryByTestId('sessions-count')).toBeNull()
    })

    it('says when more match than it lists, and links to the longest list', async () => {
        await renderPage('/workspace/sessions', { outside: { ...OUTSIDE, more: true } })
        expect((await screen.findByTestId('sessions-count')).textContent).toBe('newest 3')
        const more = screen.getByRole('link', { name: 'list up to 500' })
        expect(more.getAttribute('href')).toBe('/workspace/sessions?all=true')
    })

    it('links back to the newest 50 from the longest list, in the same place', async () => {
        await renderPage('/workspace/sessions?all=true', { outside: OUTSIDE })
        const back = await screen.findByRole('link', { name: 'list the newest 50' })
        expect(back.getAttribute('href')).toBe('/workspace/sessions')
    })

    it("links a row's directory to the list narrowed to it, keeping the page's other flags", async () => {
        await renderPage('/workspace/sessions?archived=true', { outside: OUTSIDE })
        const infra = await screen.findAllByRole('link', { name: '…/acme/infra' })
        // The session and its subagent both ran there.
        expect(infra.map((link) => link.getAttribute('href'))).toEqual([
            '/workspace/sessions?archived=true&directory=%2Fhome%2Fop%2Facme%2Finfra',
            '/workspace/sessions?archived=true&directory=%2Fhome%2Fop%2Facme%2Finfra',
        ])
        expect(screen.getByRole('link', { name: '…/op/notes' }).getAttribute('href')).toBe(
            '/workspace/sessions?archived=true&directory=%2Fhome%2Fop%2Fnotes',
        )
        expect(screen.queryByTestId('sessions-directory')).toBeNull()
    })

    it('says in its header which directory the list is narrowed to, with a way back to every one', async () => {
        const narrowed: SessionList = { ...OUTSIDE, more: true, sessions: OUTSIDE.sessions.slice(0, 1) }
        await renderPage(
            '/workspace/sessions?directory=%2Fhome%2Fop%2Facme%2Finfra',
            { outside: narrowed },
            '/home/op/acme/infra',
        )
        const header = await screen.findByTestId('sessions-directory')
        expect(header.textContent).toBe('in…/acme/infra')
        const clear = within(header).getByRole('link', { name: 'Clear the directory' })
        expect(clear.getAttribute('href')).toBe('/workspace/sessions')
        expect(clear.getAttribute('aria-current')).toBeNull()
        // The count and the line under the list are the narrowed list's, which the server read.
        expect(screen.getByTestId('sessions-count').textContent).toBe('newest 2')
        expect(screen.getByRole('link', { name: 'list up to 500' }).getAttribute('href')).toBe(
            '/workspace/sessions?directory=%2Fhome%2Fop%2Facme%2Finfra&all=true',
        )
        // Every row ran there, so none links the page it is on.
        expect(within(screen.getByTestId('sessions')).queryAllByRole('link', { name: '…/acme/infra' })).toEqual([])
        // The filters keep the directory.
        expect(screen.getByRole('link', { name: 'archived' }).getAttribute('href')).toBe(
            '/workspace/sessions?archived=true&directory=%2Fhome%2Fop%2Facme%2Finfra',
        )
        const whose = screen.getByRole('navigation', { name: 'Whose sessions' })
        expect(within(whose).getByRole('link', { name: "canopy's" }).getAttribute('href')).toBe(
            '/workspace/sessions?canopy=true&directory=%2Fhome%2Fop%2Facme%2Finfra',
        )
    })

    it('says no session ran in the directory it is narrowed to', async () => {
        await renderPage(
            '/workspace/sessions?directory=%2Fhome%2Fop%2Fgone',
            { outside: { ...OUTSIDE, sessions: [] } },
            '/home/op/gone',
        )
        expect(
            await screen.findByText('no session outside canopy in /home/op/gone the runtime has not archived'),
        ).toBeTruthy()
    })

    it('says the loop has read nothing yet, before its first read', async () => {
        const unread: SessionList = {
            ...OUTSIDE,
            sessions: [],
            progress: { status: null, read_at: null, error: null, through: null, current: false },
        }
        await renderPage('/workspace/sessions', { outside: unread })
        expect(await screen.findByText(/^no sessions yet: canopy loop reads/u)).toBeTruthy()
    })

    it('shows a hit its snippet with the words marked, and what else the hit says', async () => {
        const found: SessionList = {
            ...OUTSIDE,
            search: 'text',
            sessions: [
                session('ses_deploy', 'Why does the deploy script hang?', '2026-10-08T11:12:00Z', {
                    snippet: [
                        { text: '… the ', marked: false },
                        { text: 'lockfile', marked: true },
                        { text: ' is never released …', marked: false },
                    ],
                    more_messages: 2,
                    cut: true,
                }),
                session('ses_plain', 'Notes', '2026-10-08T10:00:00Z'),
            ],
        }
        await renderPage('/workspace/sessions', { outside: found })
        await screen.findByTestId('sessions')
        const [hit, plain] = rows()
        const snippet = within(hit as HTMLElement).getByTestId('session-snippet')
        expect(snippet.textContent).toBe('… the lockfile is never released …')
        expect([...snippet.querySelectorAll('mark')].map((m) => m.textContent)).toStrictEqual(['lockfile'])
        expect(within(hit as HTMLElement).getByTestId('session-hit-note').textContent).toBe(
            '2 more messages hold the words · indexed in part',
        )
        expect(within(plain as HTMLElement).queryByTestId('session-snippet')).toBeNull()
        expect(within(plain as HTMLElement).queryByTestId('session-hit-note')).toBeNull()
    })

    it('says at text how far the index has read, and that its first build still goes on', async () => {
        const building: SessionList = {
            ...OUTSIDE,
            search: 'text',
            index: {
                sessions: 1,
                through: '2026-10-08T12:06:00Z',
                back_to: '2026-10-01T09:00:00Z',
                built: false,
                read_at: '2026-10-08T12:08:00Z',
                error: null,
                current: true,
                size_bytes: 2048,
            },
        }
        await renderPage('/workspace/sessions', { outside: building })
        const line = (await screen.findByTestId('sessions-index')).textContent
        expect(line).toMatch(/^Still indexing what sessions said: 1 session so far, back to /u)
        expect(line).toMatch(/ \(2\.0 KiB\); last read .+\.$/u)
    })

    it('says the index is not built yet at text, why text finds by titles, and nothing of it at titles', async () => {
        await renderPage('/workspace/sessions', { outside: { ...OUTSIDE, search: 'text' } })
        expect((await screen.findByTestId('sessions-index')).textContent).toMatch(/is not built yet/u)
        cleanup()
        await renderPage('/workspace/sessions', { outside: { ...OUTSIDE, why_titles: 'SQLite 3.40 is too old.' } })
        expect((await screen.findByTestId('sessions-index')).textContent).toBe('SQLite 3.40 is too old.')
        cleanup()
        await renderPage('/workspace/sessions', { outside: OUTSIDE })
        await screen.findByTestId('sessions-progress')
        expect(screen.queryByTestId('sessions-index')).toBeNull()
    })

    it('leads with what a built index holds, and ends a failed read in one period', async () => {
        const failed: SessionList = {
            ...OUTSIDE,
            search: 'text',
            index: {
                sessions: 40,
                through: '2026-10-08T12:06:00Z',
                back_to: null,
                built: true,
                read_at: '2026-10-08T12:08:00Z',
                error: 'the record is locked.',
                current: true,
                size_bytes: 4096,
            },
        }
        await renderPage('/workspace/sessions', { outside: failed })
        const line = (await screen.findByTestId('sessions-index')).textContent
        expect(line).toMatch(/^The index holds what 40 sessions said, up to /u)
        expect(line).toMatch(/, which failed: the record is locked\.$/u)
    })

    it('finds sessions by the words in its field, marks them, and keeps them through its filters', async () => {
        const found: SessionList = {
            ...OUTSIDE,
            search: 'text',
            words: ['deploy'],
            more: true,
            sessions: [session('ses_deploy', 'Why does the deploy script hang?', '2026-10-08T11:12:00Z')],
        }
        await renderPage('/workspace/sessions?q=deploy', { outside: found }, undefined, 'deploy')
        const field = await screen.findByRole('searchbox', { name: 'Find sessions by title or what was said' })
        expect((field as HTMLInputElement).value).toBe('deploy')
        expect(within(rows()[0] as HTMLElement).getByText('deploy', { selector: 'mark' })).toBeTruthy()
        // Ranked at text, so the count and the way back say best, not newest.
        expect(screen.getByTestId('sessions-count').textContent).toBe('best 1')
        expect(screen.getByRole('link', { name: "canopy's" }).getAttribute('href')).toBe(
            '/workspace/sessions?canopy=true&q=deploy',
        )
        expect(screen.getByRole('link', { name: 'archived' }).getAttribute('href')).toBe(
            '/workspace/sessions?archived=true&q=deploy',
        )
    })

    it('says what no session holds when its words find none, by title alone at titles', async () => {
        const none: SessionList = { ...OUTSIDE, words: ['zzz'], sessions: [] }
        await renderPage('/workspace/sessions?q=zzz', { outside: none }, undefined, 'zzz')
        expect(await screen.findByText('no session outside canopy has a title that holds every word')).toBeTruthy()
        expect(screen.getByRole('searchbox', { name: 'Find sessions by title' })).toBeTruthy()
    })

    it('says a miss may be the index still catching up, while it is', async () => {
        const behind: SessionList = { ...OUTSIDE, search: 'text', words: ['zzz'], sessions: [], index: null }
        await renderPage('/workspace/sessions?q=zzz', { outside: behind }, undefined, 'zzz')
        expect(await screen.findByText(/^no session outside canopy found yet: the index/u)).toBeTruthy()
    })

    it('asks for the sessions within the cost in its address, and keeps the bound through its filters', async () => {
        const costly: SessionList = {
            ...OUTSIDE,
            sessions: [session('ses_bisect', 'Bisect the flaky checkout test', '2026-10-08T00:30:00Z')],
        }
        await renderPage('/workspace/sessions?cost=gte:1', { outside: costly }, undefined, undefined, { cost_gte: 1 })
        expect(await screen.findByText('Bisect the flaky checkout test')).toBeTruthy()
        expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Cost in dollars' }).value).toBe('1')
        expect(screen.getByRole('radio', { name: 'at least' }).getAttribute('aria-checked')).toBe('true')
        expect(screen.getByRole('link', { name: "canopy's" }).getAttribute('href')).toBe(
            '/workspace/sessions?canopy=true&cost=gte%3A1',
        )
        expect(screen.getByRole('link', { name: 'archived' }).getAttribute('href')).toBe(
            '/workspace/sessions?archived=true&cost=gte%3A1',
        )
    })

    it('says no session cost what the list is held to, and drops a bound it does not offer', async () => {
        const none: SessionList = { ...OUTSIDE, sessions: [] }
        await renderPage('/workspace/sessions?cost=lt:0.5', { outside: none }, undefined, undefined, { cost_lt: 0.5 })
        expect(
            await screen.findByText(
                'no session outside canopy cost less than $0.50, of those the runtime has not archived',
            ),
        ).toBeTruthy()
        cleanup()

        await renderPage('/workspace/sessions?cost=eq:1', { outside: OUTSIDE })
        expect(await screen.findByText('Why does the deploy script hang on staging?')).toBeTruthy()
        expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Cost in dollars' }).value).toBe('')
    })

    it('asks for the sessions that started within the days in its address, and keeps them', async () => {
        const week: SessionList = {
            ...OUTSIDE,
            sessions: [session('ses_bisect', 'Bisect the flaky checkout test', '2026-10-08T00:30:00Z')],
        }
        const range = { from: '2026-10-01', to: '2026-10-08' }
        await renderPage(
            '/workspace/sessions?from=2026-10-01&to=2026-10-08',
            { outside: week },
            undefined,
            undefined,
            startedSpan(range),
        )
        expect(await screen.findByText('Bisect the flaky checkout test')).toBeTruthy()
        const filter = within(screen.getByRole('group', { name: 'Filter by when it started' }))
        expect(filter.getByLabelText<HTMLInputElement>('Started on or after').value).toBe('2026-10-01')
        expect(filter.getByLabelText<HTMLInputElement>('Started on or before').value).toBe('2026-10-08')
        expect(screen.getByRole('link', { name: "canopy's" }).getAttribute('href')).toBe(
            '/workspace/sessions?canopy=true&from=2026-10-01&to=2026-10-08',
        )
        expect(screen.getByRole('link', { name: 'archived' }).getAttribute('href')).toBe(
            '/workspace/sessions?archived=true&from=2026-10-01&to=2026-10-08',
        )
    })

    it('says no session started in the days the list is held to, with the cost it is held to as well', async () => {
        const none: SessionList = { ...OUTSIDE, sessions: [] }
        await renderPage(
            '/workspace/sessions?to=2026-10-07',
            { outside: none },
            undefined,
            undefined,
            startedSpan({ to: '2026-10-07' }),
        )
        expect(
            await screen.findByText(
                'no session outside canopy started on or before Oct 7, 2026, of those the runtime has not archived',
            ),
        ).toBeTruthy()
        cleanup()

        await renderPage(
            '/workspace/sessions?archived=true&cost=gte:5&from=2026-10-08',
            { outside: none },
            undefined,
            undefined,
            {
                cost_gte: 5,
                ...startedSpan({ from: '2026-10-08' }),
            },
        )
        expect(
            await screen.findByText(
                'no session outside canopy cost at least $5.00 and started on or after Oct 8, 2026',
            ),
        ).toBeTruthy()
    })

    it('says a range ends before it starts, and drops a day the calendar does not hold', async () => {
        const none: SessionList = { ...OUTSIDE, sessions: [] }
        const inverted = { from: '2026-10-08', to: '2026-10-01' }
        await renderPage(
            '/workspace/sessions?from=2026-10-08&to=2026-10-01',
            { outside: none },
            undefined,
            undefined,
            startedSpan(inverted),
        )
        expect(
            await screen.findByText(
                'no session started from Oct 8, 2026 to Oct 1, 2026: the last day is before the first',
            ),
        ).toBeTruthy()
        expect(screen.getByLabelText('Started on or before').getAttribute('aria-invalid')).toBe('true')
        cleanup()

        await renderPage('/workspace/sessions?from=2026-02-30&to=soon', { outside: OUTSIDE })
        expect(await screen.findByText('Why does the deploy script hang on staging?')).toBeTruthy()
        expect(screen.getByLabelText<HTMLInputElement>('Started on or after').value).toBe('')
    })

    it('has no field while sessions.search is off', async () => {
        const off: SessionList = { ...OUTSIDE, search: 'off', sessions: [], progress: null }
        await renderPage('/workspace/sessions', { outside: off })
        await screen.findByText(/in your private config/u)
        expect(screen.queryByRole('searchbox')).toBeNull()
        expect(screen.queryByRole('group', { name: 'Filter by cost' })).toBeNull()
        expect(screen.queryByRole('group', { name: 'Filter by when it started' })).toBeNull()
    })
})
