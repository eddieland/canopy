import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'

import { select, settled, signIn } from './helpers.ts'

// A probe for issue 2740, not to be merged: logs who sets a textarea's value, every view transition, and each key's
// input and keyup, and prints the log when a key goes missing.

/* oxlint-disable */
function probe(): void {
    const w = window as unknown as { __log: string[] }
    w.__log = []
    let vt = 0
    const stack = (): string =>
        (new Error().stack ?? '')
            .split('\n')
            .slice(3, 12)
            .map((line) => line.trim().replace(/^at /u, '').replace(/https?:\/\/[^/]+\//gu, ''))
            .join(' < ')
    const log = (message: string): void => {
        w.__log.push(`${performance.now().toFixed(1)} vt=${vt} ${message}`)
    }
    const reactProps = (): string => {
        const at = document.activeElement as (Element & Record<string, unknown>) | null
        if (at === null) return 'none'
        const key = Object.keys(at).find((name) => name.startsWith('__reactProps$'))
        const props = key === undefined ? undefined : (at[key] as { value?: unknown })
        return `${at.tagName} props=${typeof props?.value === 'string' ? props.value.length : String(props?.value)} dom=${(at as unknown as HTMLTextAreaElement).value?.length}`
    }
    ;(window as unknown as Record<string, unknown>).__REACT_DEVTOOLS_GLOBAL_HOOK__ = {
        supportsFiber: true,
        isDisabled: false,
        renderers: new Map(),
        inject: () => 1,
        checkDCE: () => {},
        onScheduleFiberRoot: () => {},
        onCommitFiberRoot: (_id: number, root: Record<string, unknown>, priority: unknown) => {
            const pending = Number(root.pendingLanes)
            const fibers: string[] = []
            if ((pending & 42) !== 0) {
                type Fiber = { lanes: number; childLanes: number; child: Fiber | null; sibling: Fiber | null; tag: number; type: unknown; elementType: unknown; return: Fiber | null }
                const name = (fiber: Fiber): string => {
                    const type = (fiber.type ?? fiber.elementType) as { displayName?: string; name?: string; render?: { name?: string } } | string | null
                    if (typeof type === 'string') return type
                    return type?.displayName ?? type?.name ?? type?.render?.name ?? `tag${fiber.tag}`
                }
                const walk = (fiber: Fiber | null, depth: number): void => {
                    for (let at = fiber; at !== null && fibers.length < 12; at = at.sibling) {
                        if ((at.lanes & 42) !== 0) {
                            const path: string[] = []
                            for (let up: Fiber | null = at; up !== null && path.length < 8; up = up.return) path.push(name(up))
                            fibers.push(`${name(at)}[${at.lanes}] < ${path.slice(1).join(' < ')}`)
                        }
                        if ((at.childLanes & 42) !== 0 && depth < 400) walk(at.child, depth + 1)
                    }
                }
                walk((root.current as Fiber).child, 0)
            }
            queueMicrotask(() => {
                const after = Number(root.pendingLanes)
                if ((after & 42) === 0) return
                const found: string[] = []
                type Fiber = { lanes: number; childLanes: number; child: Fiber | null; sibling: Fiber | null; tag: number; type: unknown; elementType: unknown; return: Fiber | null }
                const label = (fiber: Fiber): string => {
                    const type = (fiber.type ?? fiber.elementType) as { displayName?: string; name?: string; render?: { name?: string } } | string | null
                    if (typeof type === 'string') return type
                    return type?.displayName ?? type?.name ?? type?.render?.name ?? `tag${fiber.tag}`
                }
                const visit = (fiber: Fiber | null, depth: number): void => {
                    for (let at = fiber; at !== null && found.length < 12; at = at.sibling) {
                        if ((at.lanes & 42) !== 0) {
                            const path: string[] = []
                            for (let up: Fiber | null = at.return; up !== null && path.length < 6; up = up.return) path.push(label(up))
                            found.push(`${label(at)}[${at.lanes}] < ${path.join(' < ')}`)
                        }
                        if ((at.childLanes & 42) !== 0 && depth < 400) visit(at.child, depth + 1)
                    }
                }
                visit((root.current as Fiber).child, 0)
                log(`AFTER pending=${after} ${found.join(' || ')}`)
            })
            log(
                `COMMIT pending=${pending} suspended=${String(root.suspendedLanes)} pinged=${String(root.pingedLanes)} ${reactProps()}` +
                    (fibers.length > 0 ? ` FIBERS ${fibers.join(' || ')}` : ''),
            )
        },
        onPostCommitFiberRoot: () => {},
        onCommitFiberUnmount: () => {},
    }
    new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) log(`resource ${entry.name.replace(/https?:\/\/[^/]+\//u, '')}`)
    }).observe({ type: 'resource' })
    const listen = EventSource.prototype.addEventListener
    EventSource.prototype.addEventListener = function (this: EventSource, type: string, fn: unknown, options?: unknown) {
        const wrapped = (event: Event) => {
            log(`SSE ${type}`)
            ;(fn as (event: Event) => void).call(this, event)
        }
        return listen.call(this, type, wrapped as never, options as never)
    } as typeof EventSource.prototype.addEventListener
    window.addEventListener('error', (event) => log(`ERROR ${event.message}`))
    window.addEventListener('unhandledrejection', (event) => log(`REJECTION ${String(event.reason)}`))
    const error = console.error.bind(console)
    console.error = (...args: unknown[]) => {
        log(`console.error ${args.map(String).join(' ').slice(0, 300)}`)
        error(...args)
    }
    const start = document.startViewTransition?.bind(document)
    if (start) {
        document.startViewTransition = ((arg: unknown) => {
            const transition = start(arg as never)
            vt += 1
            log(`VT start ${stack()}`)
            transition.updateCallbackDone.finally(() => log('VT update done'))
            transition.finished.finally(() => {
                vt -= 1
                log('VT finished')
            })
            return transition
        }) as typeof document.startViewTransition
    }
    const value = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!
    Object.defineProperty(HTMLTextAreaElement.prototype, 'value', {
        configurable: true,
        get(this: HTMLTextAreaElement) {
            return value.get!.call(this)
        },
        set(this: HTMLTextAreaElement, next: string) {
            const was = value.get!.call(this) as string
            if (was !== String(next)) {
                log(`SET ${was.length}->${String(next).length} ${JSON.stringify(String(next).slice(-6))} ${stack()}`)
            }
            value.set!.call(this, next)
        },
    })
    const area = (event: Event): HTMLTextAreaElement | undefined =>
        event.target instanceof HTMLTextAreaElement ? event.target : undefined
    document.addEventListener(
        'input',
        (event) => {
            const at = area(event)
            if (at) log(`input ${(event as InputEvent).inputType} len=${at.value.length} h=${at.offsetHeight}`)
        },
        true,
    )
    for (const type of ['keydown', 'keyup']) {
        document.addEventListener(
            type,
            (event) => {
                const at = area(event)
                if (at) log(`${type} ${JSON.stringify((event as KeyboardEvent).key)} len=${at.value.length}`)
            },
            true,
        )
    }
    for (const type of ['focusin', 'focusout']) {
        document.addEventListener(type, (event) => log(`${type} ${(event.target as Element)?.tagName}`), true)
    }
    new ResizeObserver(() => log('body resized')).observe(document.body)
}

async function typed(page: Page, field: Locator, words: string): Promise<void> {
    await page.getByRole('textbox', { name: 'Plan', exact: true }).evaluate((root) => {
        const w = window as unknown as { __log: string[]; __hooked?: boolean }
        if (w.__hooked) return
        w.__hooked = true
        const editor = (root as unknown as { editor: { on: (name: string, fn: (event: { transaction: { docChanged: boolean; steps: unknown[]; getMeta: (key: string) => unknown } }) => void) => void } }).editor
        editor.on('transaction', ({ transaction }) =>
            w.__log.push(`${performance.now().toFixed(1)} PM transaction docChanged=${transaction.docChanged} steps=${transaction.steps.length} ${new Error().stack?.split('\n').slice(2, 9).map((line) => line.trim().replace(/https?:\/\/[^/]+\//gu, '')).join(' < ')}`),
        )
    })
    await page.evaluate(() => {
        ;(window as unknown as { __log: string[] }).__log.length = 0
    })
    await field.pressSequentially(words)
    const got = await field.inputValue()
    {
        const lines = await page.evaluate(() => (window as unknown as { __log: string[] }).__log)
        const after = lines.filter((line) => /AFTER|PM transaction|PE effect|NP render/u.test(line))
        const kinds = new Map<string, number>()
        for (const line of after) {
            const key = line.replace(/^[0-9.]+ (vt=\d+ )?/u, '').replace(/pending=\d+/u, 'pending=N').replace(/held=\d+/u, 'held=N')
            kinds.set(key, (kinds.get(key) ?? 0) + 1)
        }
        const commits = lines.filter((line) => line.includes('COMMIT')).length
        console.log(`PROBE SUMMARY commits=${commits} keys=${words.length}\n${[...kinds].map(([key, count]) => `${count}x ${key}`).join('\n')}`)
    }
    if (got !== words) {
        const lines = await page.evaluate(() => (window as unknown as { __log: string[] }).__log)
        console.log(`PROBE LOST ${JSON.stringify(got)}\n${lines.join('\n')}`)
    }
    expect(got).toBe(words)
}

test.beforeEach(async ({ page }) => {
    await page.addInitScript(probe)
    await signIn(page)
    await page.goto('tickets/ABC-105/plan')
    await settled(page)
})

test('probe: the note on the whole plan', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 600 })
    const note = page.getByTestId('plan-bar').getByRole('textbox', { name: 'On the whole plan' })
    const box = await note.boundingBox()
    await page.mouse.click((box?.x ?? 0) + 8, (box?.y ?? 0) + 8)
    await expect(note).toBeFocused()
    await typed(page, note, 'Split the export into a module of its own, and keep the time zone handling as it is in the plan.')
})

test('probe: a comment on the plan', async ({ page }) => {
    await select(page, 'owner_timezone()')
    await page.keyboard.press('ControlOrMeta+Alt+m')
    const field = page.getByRole('form', { name: 'Comment' }).getByRole('textbox')
    await expect(field).toBeFocused()
    await typed(page, field, 'Keep the time zone handling as it is, and say which hour a schedule keeps when the clocks change.')
})
