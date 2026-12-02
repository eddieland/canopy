import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { Middleware } from 'openapi-fetch'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api, ApiError } from '@/api/client'
import { mockNoAttachments } from '@/api/mocks'
import type { AttachmentSubject } from '@/api/mutations'
import type { Attachments as AttachmentsData } from '@/api/types'
import { attachmentName, sizeText } from '@/lib/attachments'

import { Attachments } from './attachments'

const DOC = '# Importer\n\nShard the queue by tenant.\n'
const HELD: AttachmentsData = {
    ...mockNoAttachments,
    items: [{ name: 'design.md', size: 39, channel: 'cli', added_at: '2026-10-08T11:00:00Z' }],
}

// Every write the section sends, and what the server stand-in answers each.
let sent: { method: string; path: string; type: string | null; body: string }[] = []
let answer: Response | undefined

const server: Middleware = {
    async onRequest({ request }) {
        const path = new URL(request.url).pathname
        sent.push({
            method: request.method,
            path,
            type: request.headers.get('content-type'),
            body: await request.text(),
        })
        if (answer !== undefined) {
            return answer
        }
        const name = decodeURIComponent(path.split('/').at(-1) ?? '')
        if (request.method === 'DELETE') {
            return Response.json({ name })
        }
        return Response.json({ attachment: { name, size: 39, channel: 'web', added_at: '2026-10-08T12:00:00Z' } })
    },
}

beforeEach(() => {
    sent = []
    answer = undefined
    api.use(server)
})

afterEach(() => {
    api.eject(server)
    cleanup()
})

function renderSection(attachments: AttachmentsData = HELD, closed = false, subject?: AttachmentSubject) {
    return render(
        <QueryClientProvider client={new QueryClient()}>
            <Attachments subject={subject ?? { kind: 'task', id: 7 }} attachments={attachments} closed={closed} />
        </QueryClientProvider>,
    )
}

function choose(...files: File[]) {
    fireEvent.change(screen.getByLabelText('Files to attach'), { target: { files } })
}

// What a drag of `files` over the section carries, as a browser sends it.
function dragged(...files: File[]) {
    return { dataTransfer: { files, types: ['Files'], dropEffect: 'none' } }
}

describe('Attachments', () => {
    it('lists each file with its size and says how much of the limits it holds', () => {
        renderSection()
        expect(screen.getByRole('listitem').textContent).toBe('design.md39 bytes')
        expect(screen.getByText(/^1 of 5 files, 39 bytes of 1024 KiB/u)).toBeTruthy()
        expect(screen.getByRole('button', { name: 'Attach a file' })).toBeTruthy()
    })

    it("uploads a text file's bytes under a plain name, and says what it did in the CLI's words", async () => {
        renderSection(mockNoAttachments)
        choose(new File([DOC], 'Importer design (v2).md', { type: 'text/markdown' }))
        const said = 'Attached Importer-design-v2.md (39 bytes) to task:7; its next run reads it.'
        expect(await screen.findByText(said)).toBeTruthy()
        expect(sent).toEqual([
            { method: 'PUT', path: '/api/tasks/7/attachments/Importer-design-v2.md', type: 'text/plain', body: DOC },
        ])
    })

    it('uploads each of several files chosen at once, in turn, and says how many it attached', async () => {
        renderSection(mockNoAttachments)
        expect(screen.getByLabelText('Files to attach').hasAttribute('multiple')).toBe(true)
        choose(new File([DOC], 'design.md'), new File(['Notes.\n'], 'notes.txt'))
        expect(await screen.findByText('Attached 2 files (78 bytes) to task:7; its next run reads them.')).toBeTruthy()
        expect(sent.map((s) => [s.method, s.path, s.body])).toEqual([
            ['PUT', '/api/tasks/7/attachments/design.md', DOC],
            ['PUT', '/api/tasks/7/attachments/notes.txt', 'Notes.\n'],
        ])
    })

    it('takes files dropped on the section, and says where they would go while they are over it', async () => {
        renderSection(mockNoAttachments)
        const section = screen.getByRole('region', { name: 'Attachments' })
        const files = [new File([DOC], 'design.md'), new File(['Notes.\n'], 'notes.txt')]
        fireEvent.dragEnter(section, dragged(...files))
        expect(screen.getByText('Drop to attach to task:7.')).toBeTruthy()
        // Crossing onto a row inside it leaves nothing: it goes by where the pointer is.
        vi.spyOn(section, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 400, 100))
        fireEvent(section, new MouseEvent('dragleave', { bubbles: true, clientX: 20, clientY: 20 }))
        expect(screen.getByText('Drop to attach to task:7.')).toBeTruthy()
        fireEvent(section, new MouseEvent('dragleave', { bubbles: true, clientX: 20, clientY: 140 }))
        expect(screen.queryByText('Drop to attach to task:7.')).toBeNull()
        fireEvent.dragEnter(section, dragged(...files))
        fireEvent.drop(section, dragged(...files))
        expect(await screen.findByText('Attached 2 files (78 bytes) to task:7; its next run reads them.')).toBeTruthy()
        expect(screen.queryByText('Drop to attach to task:7.')).toBeNull()
        expect(sent.map((s) => [s.path, s.body])).toEqual([
            ['/api/tasks/7/attachments/design.md', DOC],
            ['/api/tasks/7/attachments/notes.txt', 'Notes.\n'],
        ])
    })

    it('leaves a drag that carries no files alone, and takes no drop on a stopped task', () => {
        renderSection(mockNoAttachments)
        const section = screen.getByRole('region', { name: 'Attachments' })
        fireEvent.dragEnter(section, { dataTransfer: { files: [], types: ['text/plain'] } })
        expect(screen.queryByText('Drop to attach to task:7.')).toBeNull()
        cleanup()
        renderSection(HELD, true)
        const closed = screen.getByRole('region', { name: 'Attachments' })
        fireEvent.dragEnter(closed, dragged(new File([DOC], 'notes.txt')))
        fireEvent.drop(closed, dragged(new File([DOC], 'notes.txt')))
        expect(screen.queryByText('Drop to attach to task:7.')).toBeNull()
        expect(sent).toEqual([])
    })

    it('attaches the files it can of several, and says the first refusal and how many more', async () => {
        renderSection({ ...HELD, max_files: 2 })
        choose(
            new File([DOC], 'design.md'),
            new File([DOC], 'notes.txt'),
            new File([DOC], 'more.txt'),
            new File([DOC], 'most.txt'),
        )
        expect(await screen.findByText('Attached notes.txt (39 bytes) to task:7; its next run reads it.')).toBeTruthy()
        expect(screen.getByRole('alert').textContent).toBe(
            'refused (taken): task:7 already has an attachment named design.md; remove it first, or rename the file',
        )
        expect(screen.getByText('2 more were refused too.')).toBeTruthy()
        expect(sent.map((s) => s.path)).toEqual(['/api/tasks/7/attachments/notes.txt'])
    })

    it("sends no file after one canopy fails without refusing, and leaves the failure the mutation's", async () => {
        answer = Response.json({ detail: 'Not signed in' }, { status: 401 })
        const client = new QueryClient()
        const failures: unknown[] = []
        const stop = client.getMutationCache().subscribe((event) => {
            if (event.type === 'updated' && event.action.type === 'error') {
                failures.push(event.action.error)
            }
        })
        render(
            <QueryClientProvider client={client}>
                <Attachments subject={{ kind: 'task', id: 7 }} attachments={mockNoAttachments} />
            </QueryClientProvider>,
        )
        choose(new File([DOC], 'design.md'), new File([DOC], 'notes.txt'))
        expect(await screen.findByRole('alert')).toBeTruthy()
        stop()
        expect(failures.map((f) => f instanceof ApiError && f.status)).toEqual([401])
        expect(sent.map((s) => s.path)).toEqual(['/api/tasks/7/attachments/design.md'])
    })

    it('takes no drop on a list that holds as many as it may, and does not say it would', () => {
        renderSection({ ...HELD, max_files: 1 })
        const section = screen.getByRole('region', { name: 'Attachments' })
        fireEvent.dragEnter(section, dragged(new File([DOC], 'notes.txt')))
        expect(screen.queryByText('Drop to attach to task:7.')).toBeNull()
        fireEvent.drop(section, dragged(new File([DOC], 'notes.txt')))
        expect(sent).toEqual([])
    })

    it('refuses a file that is not UTF-8 before sending it, naming the guard as the CLI does', async () => {
        renderSection(mockNoAttachments)
        choose(new File([new Uint8Array([37, 80, 68, 70, 255, 254])], 'spec.pdf'))
        expect((await screen.findByRole('alert')).textContent).toBe(
            'refused (not_text): spec.pdf is not UTF-8 text; export it as Markdown or plain text',
        )
        expect(sent).toEqual([])
    })

    it('refuses a file over the bound before reading it', async () => {
        renderSection({ ...mockNoAttachments, max_file_bytes: 4 })
        choose(new File(['12345'], 'notes.txt'))
        expect((await screen.findByRole('alert')).textContent).toBe(
            'refused (too_large): notes.txt is over the 4 bytes one attachment may hold',
        )
        expect(sent).toEqual([])
    })

    it("shows the server's refusal", async () => {
        answer = Response.json({ detail: { guard: 'taken', reason: 'task:7 already has design.md' } }, { status: 409 })
        renderSection(mockNoAttachments)
        choose(new File([DOC], 'design.md'))
        expect((await screen.findByRole('alert')).textContent).toBe('refused (taken): task:7 already has design.md')
    })

    it('removes one, as canopy detach does, on a ticket by its key', async () => {
        renderSection(HELD, false, { kind: 'ticket', key: 'ABC-1' })
        fireEvent.click(screen.getByRole('button', { name: 'Remove design.md' }))
        expect(await screen.findByText('Removed design.md from ABC-1.')).toBeTruthy()
        expect(sent.map((s) => [s.method, s.path])).toEqual([['DELETE', '/api/tickets/ABC-1/attachments/design.md']])
    })

    it('attaches to and removes from an epic by its id, for its plan runs and its members to read', async () => {
        renderSection(HELD, false, { kind: 'epic', id: 3 })
        choose(new File([DOC], 'spec.md'))
        expect(await screen.findByText('Attached spec.md (39 bytes) to epic:3; its next run reads it.')).toBeTruthy()
        fireEvent.click(screen.getByRole('button', { name: 'Remove design.md' }))
        expect(await screen.findByText('Removed design.md from epic:3.')).toBeTruthy()
        expect(sent).toEqual([
            { method: 'PUT', path: '/api/epics/3/attachments/spec.md', type: 'text/plain', body: DOC },
            { method: 'DELETE', path: '/api/epics/3/attachments/design.md', type: null, body: '' },
        ])
    })

    it('keeps no attach button on a stopped task, or when it holds as many as it may, or attaching is off', () => {
        renderSection(HELD, true)
        expect(screen.queryByRole('button', { name: 'Attach a file' })).toBeNull()
        cleanup()
        renderSection({ ...HELD, max_files: 1 })
        expect(screen.getByRole('button', { name: 'Attach a file' }).hasAttribute('disabled')).toBe(true)
        expect(screen.getByText(/It holds the most it may: remove one first\.$/u)).toBeTruthy()
        cleanup()
        renderSection({ ...mockNoAttachments, max_files: 0 })
        expect(screen.queryByRole('button', { name: 'Attach a file' })).toBeNull()
        expect(screen.getByText('Attaching is off: policy.max_attachments is 0.')).toBeTruthy()
    })
})

describe('attachmentName', () => {
    it('makes a plain name from a file name, as canopy attach does', () => {
        expect(attachmentName('Importer design (v2).md')).toBe('Importer-design-v2.md')
        expect(attachmentName('C:\\Users\\me\\spec v1.txt')).toBe('spec-v1.txt')
        expect(attachmentName('.hidden.md')).toBe('hidden.md')
        expect(attachmentName('résumé notes')).toBe('r-sum-notes')
        expect(attachmentName('()')).toBeNull()
    })
})

describe('sizeText', () => {
    it('says sizes as the CLI does', () => {
        expect([sizeText(300), sizeText(2048), sizeText(1536)]).toEqual(['300 bytes', '2 KiB', '1.5 KiB'])
    })
})
