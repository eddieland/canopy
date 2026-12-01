import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

import { PALETTES } from '@/theme/palette'
import type { ResolvedTheme } from '@/theme/store'

// Every color token that is text, read against what it sits on, in both themes, at WCAG AA for small text
// (ui/DESIGN.md, "Tokens"). The colors are the ones tokens.css writes, converted from oklch as a browser does; a tint
// is the token at that strength over its base, as Tailwind's `bg-status-failed/12` paints it.

const AA = 4.5
// WCAG's non-text contrast: a chart's marks against what they sit on.
const GRAPHICS = 3

type Rgb = [number, number, number]
type Oklch = [number, number, number]
type Theme = Record<string, Oklch>

// How a theme inks the nav's active label: in the token a palette that draws the highlight as a solid block names
// (`--nav-on-ink`), else in its section's color shaded toward black by `--nav-label-shade`, on the highlight's tint.
interface NavLabel {
    ink: string | undefined
    shade: number
}

const css = readFileSync(resolve(import.meta.dirname, 'tokens.css'), 'utf8')
// Each theme's default, then every other palette in PALETTES, which sets some tokens over its theme's default, so each
// is that default with those replaced. A palette with no rule here fails, as theme() throws.
const DEFAULTS: Record<ResolvedTheme, Theme> = { light: theme(':root'), dark: theme('.dark') }
const THEMES: Record<string, Theme> = Object.fromEntries(
    (['light', 'dark'] as const).flatMap((mode) =>
        PALETTES[mode].map((palette, index) => [
            `${palette} ${mode}`,
            index === 0 ? DEFAULTS[mode] : { ...DEFAULTS[mode], ...theme(paletteRule(mode, palette)) },
        ]),
    ),
)
// The same, for the nav's active label: a palette keeps its default's shade unless it sets its own.
const NAV_DEFAULTS: Record<ResolvedTheme, NavLabel> = { light: navLabel(':root', 0), dark: navLabel('.dark', 0) }
const NAV: Record<string, NavLabel> = Object.fromEntries(
    (['light', 'dark'] as const).flatMap((mode) =>
        PALETTES[mode].map((palette, index) => [
            `${palette} ${mode}`,
            index === 0 ? NAV_DEFAULTS[mode] : navLabel(paletteRule(mode, palette), NAV_DEFAULTS[mode].shade),
        ]),
    ),
)

// Text tokens, each read on the canvas, a surface, and a raised surface.
const TEXT = [
    'foreground',
    'muted-foreground',
    'accent',
    'status-running',
    'status-blocked',
    'status-stopped',
    'status-done',
    'status-failed',
    'section-attention',
    'section-workspace',
    'section-tickets',
    'section-tasks',
    'section-epics',
    'section-pull-requests',
    'section-chores',
    'section-reports',
    'section-memory',
    'section-settings',
    'diff-add',
    'diff-del',
    'syntax-key',
    'syntax-string',
    'syntax-number',
    'syntax-literal',
    'proposal-change',
    'proposal-decline',
    'proposal-ask',
]
const BASES = ['background', 'surface', 'surface-raised']
const SECTIONS = TEXT.filter((name) => name.startsWith('section-'))
// The nav's highlight on the section shown (`SECTION_TINT` in src/lib/sections.ts).
const NAV_TINT = 0.24
// The colors a nav count is in: a failed item's, one waiting on the operator's, and the rest's.
const NAV_COUNTS = ['status-failed', 'status-blocked', 'muted-foreground']
// The rail's own fill over the canvas (`bg-surface/60` in src/components/shell/app-shell.tsx).
const RAIL = 0.6

// The spend chart's series: fills on a panel's surface, never text (ui/DESIGN.md, "Tokens").
const SERIES = [
    'spend-overseer',
    'spend-idle',
    'spend-workers',
    'spend-plans',
    'spend-chores',
    'spend-reviews',
    'spend-tasks',
    'spend-dry-run',
    'spend-outside',
    // The CI page's red checks, the same kind of fill.
    'check-1',
    'check-2',
    'check-3',
    'check-4',
    'check-other',
    // The Reviews page's first reviews by wait, the same kind of fill.
    'wait-1',
    'wait-2',
    'wait-3',
    'wait-4',
    // The Reviews page's feedback by kind, the same kind of fill.
    'feedback-approved',
    'feedback-changes',
    'feedback-reviewed',
    // The checklist page's answers, the same kind of fill.
    'answer-pass',
    'answer-fixed',
    'answer-held',
    'answer-na',
    'answer-unanswered',
]
// A transcript's context chart: fills on a panel's surface, and on the raised one behind the call picked.
const CONTEXT = ['context-carried', 'context-added']

// Inline code's chip: its own ink at the strength tokens.css mixes it (`--code-chip`), over what the text sits on.
const CODE_CHIP = codeChip()
// The operator's bubble in a conversation (`TONE` in src/components/conversation.tsx).
const REPLY = 0.18

// The colors of text a page sets straight on the canvas, as the guide sets its prose and Loop settings its headings:
// what Komorebi and Koi Pond, which paint the canvas deeper under that text, each hold readable there.
const CANVAS_TEXT = ['foreground', 'muted-foreground', 'accent', 'section-settings']

// A status word also sits on its own tint: a chip (10%) in a selected inbox row (the accent at 14%), a destructive
// button (12%, 20% hovered), a question's bubble (12%) on a raised surface. So does a feedback plan's proposal, a chip.
const TINTED = TEXT.filter((name) => name.startsWith('status-') || name.startsWith('proposal-'))

describe.each(Object.entries(THEMES))('%s theme', (themeName, colors) => {
    const coords = (name: string): Oklch => {
        const value = colors[name]
        if (value === undefined) {
            throw new Error(`tokens.css sets no --${name} in this theme`)
        }
        return value
    }
    const token = (name: string): Rgb => srgb(...coords(name))

    it('reads every text token on the canvas and surfaces', () => {
        const low = TEXT.flatMap((name) =>
            BASES.map((base) => below(`${name} on ${base}`, token(name), token(base))),
        ).filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it('reads every status and proposal on its own tint', () => {
        const selected = over(token('accent'), 0.14, token('surface'))
        const low = TINTED.flatMap((name) => {
            const fg = token(name)
            return [
                below(`${name} on its 10% in a selected row`, fg, over(fg, 0.1, selected)),
                below(`${name} on its 12% on surface-raised`, fg, over(fg, 0.12, token('surface-raised'))),
                below(`${name} on its 20% on surface`, fg, over(fg, 0.2, token('surface'))),
            ]
        }).filter((line) => line !== null)
        expect(low).toEqual([])
    })

    // The rail is the surface at 60% over the canvas beside the page, and the surface itself in the sheet under `lg`.
    // A shade toward black, as `color-mix(in oklab, ..., black)` paints it, scales the color's lightness and chroma.
    it("reads the nav's active label on its highlight", () => {
        const rails = { rail: over(token('surface'), RAIL, token('background')), sheet: token('surface') }
        const nav = NAV[themeName]
        if (nav === undefined) {
            throw new Error(`no nav label for ${themeName}`)
        }
        const { ink, shade } = nav
        const low = SECTIONS.flatMap((section) => {
            if (ink !== undefined) {
                return [below(`${ink} on ${section}'s block`, token(ink), token(section))]
            }
            const [l, c, h] = coords(section)
            const label = srgb(l * (1 - shade), c * (1 - shade), h)
            return Object.entries(rails).map(([where, rail]) =>
                below(`${section}'s label on its 24% in the ${where}`, label, over(token(section), NAV_TINT, rail)),
            )
        }).filter((line) => line !== null)
        expect(low).toEqual([])
    })

    // A count beside an active item (Attention's, Pull requests', Memory's) keeps its status color, which would not
    // read on a section's solid block: a palette that draws one sets the count on a plate of the label's ink
    // (`ON_BLOCK` in src/components/shell/nav.tsx), and the count reads on that.
    it("reads the nav's counts on their plate in a block", () => {
        const ink = NAV[themeName]?.ink
        if (ink === undefined) {
            return
        }
        const low = NAV_COUNTS.map((name) => below(`${name} on its plate of ${ink}`, token(name), token(ink)))
        expect(low.filter((line) => line !== null)).toEqual([])
    })

    it("reads a diff's marks on their line's tint", () => {
        const low = ['diff-add', 'diff-del']
            .map((name) => below(`${name} on its 12%`, token(name), over(token(name), 0.12, token('surface'))))
            .filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it("reads a diff's code colors on an added or removed line's tint", () => {
        const code = ['foreground', 'muted-foreground', ...TEXT.filter((name) => name.startsWith('syntax-'))]
        const low = code
            .flatMap((name) =>
                ['diff-add', 'diff-del'].map((line) =>
                    below(`${name} on ${line} 12%`, token(name), over(token(line), 0.12, token('surface'))),
                ),
            )
            .filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it("reads the words that changed within a diff's line on their own tint", () => {
        // A second layer of the line's color, 25%, over its 12% (`WORD` in src/components/review-diff.tsx). No code
        // color reads on it, so those words are in `foreground` alone.
        const low = ['diff-add', 'diff-del']
            .map((line) => {
                const row = over(token(line), 0.12, token('surface'))
                return below(`foreground on ${line}'s changed words`, token('foreground'), over(token(line), 0.25, row))
            })
            .filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it("sets the spend chart's series apart from the surface they sit on", () => {
        const low = SERIES.map((name) => {
            const ratio = contrast(token(name), token('surface'))
            return ratio < GRAPHICS ? `${name} on surface: ${ratio.toFixed(2)}:1` : null
        }).filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it("sets the context chart's fills apart from the surfaces they sit on", () => {
        const low = CONTEXT.flatMap((name) =>
            ['surface', 'surface-raised'].map((base) => {
                const ratio = contrast(token(name), token(base))
                return ratio < GRAPHICS ? `${name} on ${base}: ${ratio.toFixed(2)}:1` : null
            }),
        ).filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it('reads the accent foreground on the accent', () => {
        expect(contrast(token('accent-foreground'), token('accent'))).toBeGreaterThanOrEqual(AA)
    })

    // Code in a line sits on a tint of its ink: on the canvas and the panels, in each bubble of a conversation, the
    // operator's on the accent's 18%, and in canopy's note, which is muted.
    it('reads inline code on its chip', () => {
        const ink = token('foreground')
        const muted = token('muted-foreground')
        const grounds = {
            ...Object.fromEntries(BASES.map((base) => [base, token(base)])),
            'a reply': over(token('accent'), REPLY, token('surface')),
        }
        const low = [
            ...Object.entries(grounds).map(([where, ground]) =>
                below(`code on its chip on ${where}`, ink, over(ink, CODE_CHIP, ground)),
            ),
            below('muted code on its chip in a note', muted, over(muted, CODE_CHIP, token('surface'))),
        ].filter((line) => line !== null)
        expect(low).toEqual([])
    })

    // A cleared item's starburst letters its word on its own plate, and inks the plate apart from what it bangs over.
    it("reads the starburst's word on its plate", () => {
        expect(contrast(token('flair-burst-letter'), token('flair-burst'))).toBeGreaterThanOrEqual(AA)
        expect(contrast(token('flair-burst-line'), token('flair-burst'))).toBeGreaterThanOrEqual(AA)
    })

    // The approved band, a live readout, and the newer-build notice set accent text on the accent's own 14%.
    it('reads the accent on its own tint', () => {
        const low = ['surface', 'surface-raised']
            .map((base) =>
                below(`accent on its 14% on ${base}`, token('accent'), over(token('accent'), 0.14, token(base))),
            )
            .filter((line) => line !== null)
        expect(low).toEqual([])
    })
})

// A palette that inks its drop in a color of its own (`--ink-drop`), as Pulp's dark does where black would vanish into
// its canvas: the drop is no text, but it must still read on the canvas and on a panel, under a bubble.
const DROP = 1.5
describe.each(Object.entries(THEMES).filter(([, colors]) => colors['ink-drop'] !== undefined))(
    "%s theme's drop",
    (_name, colors) => {
        it.each(['background', 'surface', 'surface-raised'])('reads on %s', (base) => {
            const [drop, ground] = [colors['ink-drop'], colors[base]]
            if (drop === undefined || ground === undefined) {
                throw new Error(`tokens.css sets no --ink-drop or --${base} in this theme`)
            }
            expect(contrast(srgb(...drop), srgb(...ground))).toBeGreaterThanOrEqual(DROP)
        })
    },
)

// A bubble's balloon tail (`bubble-tail` in src/index.css) draws nothing by default, and is drawn only by a palette
// that inks its bubbles, since the tail is inked in that palette's `--ink`. Its ink's reach, the tail and its line's
// offset along the slant, stays inside a conversation's padding (0.75rem) less a bordered bubble's border: past it,
// the thread's scroll would clip its tip, and scroll sideways.
const TAIL_ROOM = 12 - 1
describe("a bubble's balloon tail", () => {
    it('draws nothing by default', () => {
        expect(rule(':root')).toContain('--bubble-tail: 0px;')
        expect(rule(':root')).toContain('--bubble-tail-line: 0px;')
    })

    it.each(
        (['light', 'dark'] as const).flatMap((mode) =>
            PALETTES[mode].slice(1).map((palette) => [`${palette} ${mode}`, paletteRule(mode, palette)]),
        ),
    )('%s draws one only if it inks its bubbles, within the padding', (_name, selector) => {
        const body = rule(selector)
        const tail = /--bubble-tail: ([\d.]+)px;/u.exec(body)?.[1]
        const line = /--bubble-tail-line: ([\d.]+)px;/u.exec(body)?.[1]
        expect(tail !== undefined).toBe(/--depth-bubble: (?!none)/u.test(body))
        expect(line !== undefined).toBe(tail !== undefined)
        expect(Number(tail ?? 0) + 1.8685 * Number(line ?? 0)).toBeLessThanOrEqual(TAIL_ROOM)
    })
})

// A palette whose every line is mono sets code at its line's size: a smaller copy of the same face reads as a mistake.
describe('inline code size', () => {
    it.each(
        (['light', 'dark'] as const).flatMap((mode) =>
            PALETTES[mode].slice(1).map((palette) => [`${palette} ${mode}`, paletteRule(mode, palette)]),
        ),
    )('%s sets code at full size if and only if its face is mono', (_name, selector) => {
        const body = rule(selector)
        expect(body.includes('--code-size: 1em;')).toBe(body.includes('--face: var(--face-mono);'))
    })
})

// The ink Pulp carries inside a panel (ui/DESIGN.md, "Palettes"): its knobs' defaults draw nothing, so a palette that
// sets none of them looks as it did before they were added.
describe("the inside ink's knobs", () => {
    it.each([
        ['--depth-chip', 'none'],
        ['--chip-line', '40%'],
        ['--chip-plain', 'color-mix(in oklab, currentColor 10%, transparent)'],
        ['--depth-selected', 'none'],
        ['--lift-x', '0px'],
        ['--lift-y', '0px'],
        ['--control-line', 'var(--border)'],
        ['--control-line-quiet', 'transparent'],
    ])('defaults %s to %s', (knob, value) => {
        expect(rule(':root')).toContain(`\n    ${knob}: ${value};`)
    })
})

// A section's title is lettered in a display face, with a second plate off register, on Pulp alone: the defaults
// draw neither, so every other palette's titles stay as they were.
describe('title lettering', () => {
    it('sets no display face and draws no second plate by default', () => {
        const body = rule(':root')
        expect(body).toContain('--face-title: var(--face);')
        expect(body).toContain('--title-tracking: -0.025em;')
        expect(body).toContain('--title-drop-2: 0 0 transparent;')
    })

    it.each(
        (['light', 'dark'] as const).flatMap((mode) =>
            PALETTES[mode].slice(1).map((palette) => [`${palette} ${mode}`, palette, paletteRule(mode, palette)]),
        ),
    )('%s letters its titles if and only if it is Pulp', (_name, palette, selector) => {
        const body = rule(selector)
        expect(body.includes('--face-title:')).toBe(palette === 'pulp')
        expect(body.includes('--title-drop-2:')).toBe(palette === 'pulp')
        expect(body.includes('--title-tracking:')).toBe(palette === 'pulp')
    })
})

// What crosses a canvas is shaped by knobs whose defaults are Starry Skies's streak, the second of the two painting
// what the first does; a bough, and how a shadow blends with what is under it, by knobs whose defaults draw nothing
// and paint plainly. So a palette that sets none of them looks as it did before they were added.
describe("the canvas's knobs", () => {
    it.each([
        ['--meteor-mask', 'none'],
        ['--meteor-length', '9rem'],
        ['--meteor-girth', '0.1rem'],
        ['--meteor-turn', '162deg'],
        ['--meteor-origin', '100% 50%'],
        ['--meteor-2', 'var(--meteor)'],
        ['--meteor-mask-2', 'var(--meteor-mask)'],
        ['--bough', 'none'],
        ['--bough-mask', 'none'],
        ['--bough-motion', 'none'],
        ['--shade-blend', 'normal'],
    ])('defaults %s to %s', (knob, value) => {
        expect(rule(':root')).toContain(`\n    ${knob}: ${value};`)
    })
})

// Komorebi's leaves shade the canvas, where the guide sets its prose and Loop settings its headings. Each shadow is an
// opaque color, the canvas mixed toward the shade, and darkens what is under it, so where two overlap the canvas goes
// no deeper than the deeper of them: the deepest the page can paint is a leaf's shadow, and every color text on the
// canvas is set in still reads on it.
describe("Komorebi's shade", () => {
    const body = rule(paletteRule('light', 'komorebi'))
    const token = tokens('komorebi light')
    // How far toward `--shade` each shadow mixes the canvas, as a fraction, by the token that names it.
    const shadows = new Map(
        [...body.matchAll(/--([\w-]+): color-mix\(in srgb, var\(--shade\) ([\d.]+)%, var\(--background\)\);/gu)].map(
            ([, name, percent]) => [name, Number(percent) / 100],
        ),
    )
    const strength = (name: string): number => {
        const mixed = shadows.get(name)
        if (mixed === undefined) {
            throw new Error(`tokens.css sets --${name} in a form this test does not read`)
        }
        return mixed
    }

    // The canvas under a leaf's shadow, the deepest shade.
    const shaded = (): Rgb => over(token('shade'), strength('leaf-shadow'), token('background'))

    it("reads text set on the canvas under a leaf's shadow, the deepest", () => {
        const low = CANVAS_TEXT.map((name) => below(`${name} under a leaf's shadow`, token(name), shaded())).filter(
            (line) => line !== null,
        )
        expect(low).toEqual([])
    })

    // Code in a line of that text sits on a chip of its own ink, a ground deeper again: the guide's in the
    // foreground's, and the purge line's at the foot of Memory in muted, which the bough's shadow reaches at some
    // window sizes.
    it("reads code on its chip under a leaf's shadow", () => {
        const low = ['foreground', 'muted-foreground']
            .map((name) => {
                const ink = token(name)
                return below(`${name} code on its chip under a leaf's shadow`, ink, over(ink, CODE_CHIP, shaded()))
            })
            .filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it("paints every shadow in an opaque shade no deeper than a leaf's, and darkens with it", () => {
        expect(new Set(shadows.keys())).toEqual(new Set(['leaf-shadow', 'spray-shadow']))
        expect(Math.max(...shadows.values())).toBe(strength('leaf-shadow'))
        expect(body).toContain('--canvas-swell: var(--spray-shadow);')
        expect(body).toContain('--bough: var(--leaf-shadow);')
        expect(body).toContain('--meteor: var(--leaf-shadow);')
        expect(body).toContain('--shade-blend: darken;')
    })
})

// Koi Pond's water deepens toward the window's lower right corner, where its pads lie, and pages set text on the
// canvas: the guide its prose, Loop settings its headings, Memory its last line, which crosses that corner in some
// windows. So the colors that text is set in read over the deepest water the palette lays, the corner's tint over the
// foot's, and over every paint of the pads' drawing, which never moves; every status reads over that water too. The
// light is white. Its pads and its koi are drawings with colors of their own, the one place a color is written outside
// tokens.css, so those colors are held here: each is spelled as these tests read it, no green or gold among them comes
// near a status color's depth, and what is painted through a mask holds no color at all.
describe("Koi Pond's water", () => {
    const body = rule(paletteRule('light', 'koi-pond'))
    const colors = THEMES['koi-pond light'] ?? {}
    const token = tokens('koi-pond light')
    const strength = (name: string): number => {
        const alpha = new RegExp(`--${name}: oklch\\(from var\\(--pond-water\\) l c h / ([\\d.]+)\\);`, 'u').exec(
            body,
        )?.[1]
        if (alpha === undefined) {
            throw new Error(`tokens.css sets --${name} in a form this test does not read`)
        }
        return Number(alpha)
    }
    it('reads text set on the canvas and every status over the deepest water', () => {
        const foot = over(token('pond-water'), strength('pond-shallows'), token('background'))
        const corner = over(token('pond-water'), strength('pond-depth'), foot)
        const read = [...CANVAS_TEXT, ...TEXT.filter((name) => name.startsWith('status-'))]
        const low = read
            .map((name) => below(`${name} over the deepest water`, token(name), corner))
            .filter((line) => line !== null)
        expect(low).toEqual([])
    })

    // A paint thinned, blurred, or crossed by another lies between itself and what is under it, another paint or the
    // water. So a drawing whose every fill, line, and gradient stop holds the text at full strength holds it wherever
    // it is drawn.
    it("reads text set on the canvas over every paint of the pads' drawing", () => {
        const low = paints('pads.svg')
            .flatMap(({ attribute, ink }) =>
                CANVAS_TEXT.map((name) =>
                    below(`${name} on a ${attribute} of oklch ${ink.join(' ')}`, token(name), srgb(...ink)),
                ),
            )
            .filter((line) => line !== null)
        expect(low).toEqual([])
    })

    it('lays only the water and white light on the canvas', () => {
        expect(body).toMatch(
            /--canvas-texture:\s+radial-gradient\([^;]*var\(--pond-depth\)[^;]*var\(--pond-shallows\)/u,
        )
        expect(body).toContain('--canvas-swell: var(--pond-light);')
        expect(body).toMatch(/--pond-light: oklch\(1 0 0 \/ [\d.]+\);/u)
    })

    // A running run is an emerald and a blocked one an amber, each about half as light as the canvas. Whatever in
    // the drawings is green through gold is far lighter than either, so a slice of it between two panels is no status.
    it.each(['pads.svg', 'koi.svg'])('draws no green or gold in %s as deep as a status color', (name) => {
        const deepest = Math.max(...['status-running', 'status-blocked'].map((status) => colors[status]?.[0] ?? 1))
        const greens = paints(name)
            .map(({ ink: [lightness, chroma, hue] }) => ({ lightness, chroma, hue }))
            .filter(({ chroma, hue }) => chroma > 0.02 && hue >= 40 && hue <= 190)
        expect(greens.length).toBeGreaterThan(0)
        for (const { lightness, chroma } of greens) {
            expect(lightness).toBeGreaterThanOrEqual(deepest + 0.25)
            expect(chroma).toBeLessThanOrEqual(0.105)
        }
    })

    // The tests above hold a drawing's colors only if they read every one: a fill, a line, or a gradient stop is
    // `none`, a gradient of the drawing's own, or an opaque oklch color, which `paints` reads or throws on, and no
    // color comes in by a style or a filter's flood. A drawing stays a file, which paints nothing until it arrives.
    it.each(['pads.svg', 'koi.svg'])('spells every color in %s as these tests read it, in a file', (name) => {
        expect(paints(name).length).toBeGreaterThan(0)
        expect(drawing(name)).not.toMatch(/\bstyle=|<style|flood-color|lighting-color|currentColor/u)
        expect(body).toContain(`url('./koi-pond/${name}')`)
    })

    // A mask is written into the stylesheet (`?inline`), never fetched: a mask layer whose image has not arrived is
    // dropped, and the color under it would paint flat.
    it.each(['net.svg', 'ripple.svg', 'wave.svg'])(
        'paints %s in black and white alone, a mask in the stylesheet',
        (name) => {
            const inks = [...drawing(name).matchAll(/\b(?:fill|stroke|stop-color)=(["'])(.*?)\1/gu)].map(
                ([, , ink]) => ink,
            )
            expect(inks.filter((ink) => !/^(?:none|black|white|url\(#[\w-]+\))$/u.test(ink ?? ''))).toEqual([])
            expect(drawing(name)).not.toMatch(/oklch\(|#[\da-f]{3}|rgb|\bstyle=|<style|currentColor/iu)
            expect(body).toMatch(new RegExp(`mask(?:-2)?:\\s[^;]*url\\('\\./koi-pond/${name}\\?inline'\\)`, 'u'))
        },
    )

    // The second crosser's defaults are held with the canvas's knobs, above; the aurora's mask has none to hold.
    it('cuts no aurora by default', () => {
        expect(rule(':root')).not.toContain('--aurora-mask')
    })

    it.each(
        (['light', 'dark'] as const).flatMap((mode) =>
            PALETTES[mode].slice(1).map((palette) => [`${palette} ${mode}`, palette, paletteRule(mode, palette)]),
        ),
    )('%s sets a second crosser or cuts its aurora if and only if it is Koi Pond', (_name, palette, selector) => {
        const other = rule(selector)
        expect(other.includes('--meteor-2:')).toBe(palette === 'koi-pond')
        expect(other.includes('--meteor-mask-2:')).toBe(palette === 'koi-pond')
        expect(other.includes('--aurora-mask:')).toBe(palette === 'koi-pond')
    })
})

/** The strength `--code-chip` mixes its ink at, as a fraction; a chip written another way fails rather than passes. */
function codeChip(): number {
    const percent = /--code-chip: color-mix\(in oklab, currentColor ([\d.]+)%, transparent\);/u.exec(css)?.[1]
    if (percent === undefined) {
        throw new Error('tokens.css sets --code-chip in a form this test does not read')
    }
    return Number(percent) / 100
}

/** One of Koi Pond's drawings, an SVG file beside tokens.css, as text. */
function drawing(name: string): string {
    return readFileSync(resolve(import.meta.dirname, 'koi-pond', name), 'utf8')
}

/**
 * Every color one of Koi Pond's drawings paints: the attribute that names it, a fill, a stroke, or a gradient's stop,
 * and its oklch coordinates. A paint that is neither `none`, a reference to the drawing's own gradient, nor an opaque
 * oklch color throws: a color spelled any other way would escape what the tests hold the drawings to.
 */
function paints(name: string): { attribute: string; ink: Oklch }[] {
    return [...drawing(name).matchAll(/\b(fill|stroke|stop-color)=(["'])(.*?)\2/gu)].flatMap(
        ([, attribute = '', , value = '']) => {
            if (value === 'none' || /^url\(#[\w-]+\)$/u.test(value)) {
                return []
            }
            const [, l, c, h] = /^oklch\(([\d.]+) ([\d.]+) ([\d.]+)\)$/u.exec(value) ?? []
            if (l === undefined) {
                throw new Error(`${name} paints ${attribute}="${value}", a color this test does not read`)
            }
            return [{ attribute, ink: [Number(l), Number(c), Number(h)] as Oklch }]
        },
    )
}

/** The selector of the rule that sets `palette` over `mode`'s default. */
function paletteRule(mode: ResolvedTheme, palette: string): string {
    return mode === 'light'
        ? `:root[data-light-palette='${palette}']:not(.dark)`
        : `.dark[data-dark-palette='${palette}']`
}

/** A reader of one theme's opaque tokens as sRGB, by name, which throws on a token that theme does not set. */
function tokens(themeName: string): (name: string) => Rgb {
    const colors = THEMES[themeName] ?? {}
    return (name) => {
        const value = colors[name]
        if (value === undefined) {
            throw new Error(`tokens.css sets no --${name} for ${themeName}`)
        }
        return srgb(...value)
    }
}

/** The opaque oklch tokens a rule sets, by name. */
function theme(selector: string): Theme {
    const body = rule(selector)
    const colors: Theme = {}
    for (const [, name, l, c, h] of body.matchAll(/--([\w-]+): oklch\(([\d.]+) ([\d.]+) ([\d.]+)\)/gu)) {
        colors[name ?? ''] = [Number(l), Number(c), Number(h)]
    }
    return colors
}

/**
 * How a rule inks the nav's active label: the token it names when it draws the highlight as a block, and the shade
 * it sets, as a fraction, or `shade` when it sets none.
 */
function navLabel(selector: string, shade: number): NavLabel {
    const body = rule(selector)
    const ink = body.includes('--nav-block: 1;') ? /--nav-on-ink: var\(--([\w-]+)\)/u.exec(body)?.[1] : undefined
    const own = /--nav-label-shade: ([\d.]+)%/u.exec(body)?.[1]
    return { ink, shade: own === undefined ? shade : Number(own) / 100 }
}

/** The body of the rule for `selector`. */
function rule(selector: string): string {
    const start = css.indexOf(`\n${selector} {`)
    if (start === -1) {
        throw new Error(`tokens.css has no rule for ${selector}`)
    }
    return css.slice(start, css.indexOf('\n}', start))
}

/** A line naming the pair when it reads below AA, else null. */
function below(pair: string, fg: Rgb, bg: Rgb): string | null {
    const ratio = contrast(fg, bg)
    return ratio < AA ? `${pair}: ${ratio.toFixed(2)}:1` : null
}

/** `fg` at `alpha` over `bg`, composited in sRGB as a browser paints a translucent color. */
function over(fg: Rgb, alpha: number, bg: Rgb): Rgb {
    const [r, g, b] = bg
    return [fg[0] * alpha + r * (1 - alpha), fg[1] * alpha + g * (1 - alpha), fg[2] * alpha + b * (1 - alpha)]
}

/** WCAG 2's contrast ratio of two sRGB colors. */
function contrast(a: Rgb, b: Rgb): number {
    const [x, y] = [luminance(a), luminance(b)]
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}

/** WCAG 2's relative luminance of an sRGB color. */
function luminance(rgb: Rgb): number {
    const [r, g, b] = rgb.map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)) as Rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** An oklch color as gamma-encoded sRGB, each channel clipped to 0..1 (CSS Color 4's conversion). */
function srgb(l: number, c: number, h: number): Rgb {
    const a = c * Math.cos((h * Math.PI) / 180)
    const b = c * Math.sin((h * Math.PI) / 180)
    const lms = [
        l + 0.3963377774 * a + 0.2158037573 * b,
        l - 0.1055613458 * a - 0.0638541728 * b,
        l - 0.0894841775 * a - 1.291485548 * b,
    ]
    const [x, y, z] = lms.map((v) => v ** 3) as Rgb
    const linear = [
        4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z,
        -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z,
        -0.0041960863 * x - 0.7034186147 * y + 1.707614701 * z,
    ]
    return linear.map((v) => {
        const clipped = Math.min(1, Math.max(0, v))
        return clipped <= 0.0031308 ? 12.92 * clipped : 1.055 * clipped ** (1 / 2.4) - 0.055
    }) as Rgb
}
