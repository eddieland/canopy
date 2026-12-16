import { Fragment, useState } from 'react'
import type { ReactNode } from 'react'

import { Code } from '@/components/code'
import { CodeBlock } from '@/components/code-block'
import { LinkedText } from '@/components/linked-text'
import { MoreLines } from '@/components/more-lines'
import { PullRequestLink } from '@/components/pull-request-link'
import { RunLink } from '@/components/run-link'
import { splitLinks } from '@/lib/links'
import type { Piece } from '@/lib/links'
import { markOverflowEdges } from '@/lib/overflow-edges'
import { isPullRequest, pullRequestLabel } from '@/lib/pull-request-label'
import { splitRunRefs } from '@/lib/refs'
import { ALIGN, clamp, codeSpans, inline, parse } from '@/lib/rich-text'
import type { Align, Block, Inline, Line, Run } from '@/lib/rich-text'
import { cn } from '@/lib/utils'

/** How many lines a summary or a rationale shows in a list's row before its toggle. */
export const SUMMARY_LINES = 4

// Written out so Tailwind finds them.
const DEPTH: Record<number, string> = { 0: '', 1: 'ml-4', 2: 'ml-8', 3: 'ml-12' }

/**
 * Agent-written text laid out as it was written: line breaks, lists, headings, quotes, rules, tables, and code
 * (`src/lib/rich-text.ts`), a fenced block colored by the language its fence names (`CodeBlock`). It is untrusted, so
 * every piece is React text, never HTML; a URL outside code is a link to itself (`LinkedText`, D113).
 * With `lines`, text longer than that shows its first lines and a toggle for the rest; a long line counts as the lines
 * it wraps to, so one long paragraph folds too. With `prose`, a paragraph's or an item's lines join with a space, as
 * Markdown's soft breaks do, for a file wrapped at a column (a persona) rather than written a line a thought. With
 * `pullRequests`, a GitHub PR's address is its `PullRequestLink`, as `LinkedText` names it. With `raised`, on a
 * surface already raised (a conversation's bubble), a fenced block sits on the canvas's color so it still stands apart;
 * inline code needs no flag, its chip a tint of the ink it sits in.
 */
export function RichText({
    text,
    lines,
    prose = false,
    pullRequests = false,
    raised = false,
    className,
}: {
    text: string
    lines?: number
    prose?: boolean
    pullRequests?: boolean
    raised?: boolean
    className?: string
}) {
    const [open, setOpen] = useState(false)
    const blocks = parse(text)
    const cut = lines === undefined ? { blocks, hidden: 0 } : clamp(blocks, lines)
    const shown = open ? blocks : cut.blocks
    return (
        <div className={cn('flex min-w-0 flex-col gap-1.5 text-sm wrap-break-word', className)}>
            {shown.map((block, i) => (
                <BlockView key={i} block={block} prose={prose} look={{ pullRequests, raised, links: true }} />
            ))}
            {cut.hidden > 0 && <MoreLines hidden={cut.hidden} open={open} onToggle={() => setOpen(!open)} />}
        </div>
    )
}

/**
 * One line an agent wrote, set as a line of `RichText` is: its code spans as code, its **strong**, *emphasis*, and
 * ~~struck~~ runs marked, and nothing else read, as for a question's options. It is untrusted, so every piece is React
 * text; its URLs are links unless `links` is false, as inside a button or an element that is already a link.
 */
export function InlineText({ text, links = true }: { text: string; links?: boolean }) {
    return <LineView line={inline(text)} look={{ pullRequests: false, raised: false, links }} />
}

/**
 * A line the harness wrote, an attention item's detail, with its `code` spans set as code and nothing else read: the
 * rest stays text, its URLs and the runs it names (`run:40`) linked unless `links` is false, as inside an element that
 * is already a link. A GitHub PR's address is named as the PR is anywhere (`acme/web#88`): a `PullRequestLink`, or its
 * name alone without links.
 */
export function InlineCode({ text, links = true }: { text: string; links?: boolean }) {
    return codeSpans(text).map((piece, i) =>
        piece.kind === 'code' ? (
            <Code key={i}>{piece.text}</Code>
        ) : (
            <Fragment key={i}>
                {splitLinks(piece.text).map((part, j) => (
                    <HarnessText key={j} part={part} links={links} />
                ))}
            </Fragment>
        ),
    )
}

function HarnessText({ part, links }: { part: Piece; links: boolean }) {
    if (part.href === undefined) {
        if (!links) {
            return part.text
        }
        return splitRunRefs(part.text).map((piece, i) =>
            piece.run === undefined ? piece.text : <RunLink key={i} id={piece.run} />,
        )
    }
    if (isPullRequest(part.href)) {
        return links ? <PullRequestLink url={part.href} /> : pullRequestLabel(part.href)
    }
    return links ? <LinkedText text={part.text} /> : part.text
}

// How a piece is drawn where the text sits: its PRs named, a fenced block on the canvas when the surface is raised, and
// its URLs linked unless it sits inside a control.
interface Look {
    pullRequests: boolean
    raised: boolean
    links: boolean
}

function BlockView({ block, prose, look }: { block: Block; prose: boolean; look: Look }) {
    switch (block.kind) {
        case 'paragraph': {
            return (
                <p>
                    {block.lines.map((line, i) => (
                        <Fragment key={i}>
                            {i > 0 && (prose ? ' ' : <br />)}
                            <LineView line={line} look={look} />
                        </Fragment>
                    ))}
                </p>
            )
        }
        case 'heading': {
            // Space above sets it apart from what it closes, and `#` and `##` a step over `###`; a small step, as the
            // page's heading ladder does not apply inside a bubble.
            return (
                <p className={cn('mt-2 font-semibold first:mt-0', block.level <= 2 ? 'text-base' : 'text-sm')}>
                    <LineView line={block.line} look={look} />
                </p>
            )
        }
        case 'list': {
            const items = block.items.map((item, i) => (
                <li key={i} className={DEPTH[item.depth]}>
                    {item.lines.map((line, j) => (
                        <Fragment key={j}>
                            {j > 0 && (prose ? ' ' : <br />)}
                            <LineView line={line} look={look} />
                        </Fragment>
                    ))}
                </li>
            ))
            const list = 'flex flex-col gap-0.5 pl-5 marker:text-muted-foreground'
            return block.ordered ? (
                <ol start={block.start} className={cn(list, 'list-decimal')}>
                    {items}
                </ol>
            ) : (
                <ul className={cn(list, 'list-disc')}>{items}</ul>
            )
        }
        case 'quote': {
            return (
                <blockquote className="flex flex-col gap-1.5 border-l-2 pl-3 text-muted-foreground">
                    {block.blocks.map((inner, i) => (
                        <BlockView key={i} block={inner} prose={prose} look={look} />
                    ))}
                </blockquote>
            )
        }
        case 'rule': {
            return <hr className="my-1" />
        }
        case 'table': {
            return (
                <div ref={(box) => (box === null ? undefined : markOverflowEdges(box))} className="edge-fade">
                    <table className="document-table">
                        <thead>
                            <tr>
                                {block.head.map((line, i) => (
                                    <th key={i} scope="col" className={cellClass(block.align[i])}>
                                        <LineView line={line} look={look} />
                                    </th>
                                ))}
                            </tr>
                        </thead>
                        <tbody>
                            {block.rows.map((row, i) => (
                                <tr key={i}>
                                    {row.map((line, j) => (
                                        <td key={j} className={cellClass(block.align[j])}>
                                            <LineView line={line} look={look} />
                                        </td>
                                    ))}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )
        }
        case 'code': {
            return (
                <CodeBlock
                    lines={block.lines}
                    lang={block.lang}
                    className={cn(
                        'rounded-sm border px-2 py-1.5 text-code leading-relaxed',
                        look.raised ? 'bg-background' : 'bg-surface-raised',
                    )}
                />
            )
        }
    }
}

// A table cell's alignment, as its column's delimiter row asks; the rest is the table's (`document-table`).
function cellClass(align: Align): string | undefined {
    return align ? ALIGN[align] : undefined
}

function LineView({ line, look }: { line: Line; look: Look }) {
    return line.map((piece, i) => <InlineView key={i} piece={piece} look={look} />)
}

function InlineView({ piece, look }: { piece: Inline; look: Look }) {
    switch (piece.kind) {
        case 'text': {
            return look.links ? <LinkedText text={piece.text} pullRequests={look.pullRequests} /> : piece.text
        }
        case 'strong':
        case 'em':
        case 'del': {
            return (
                <Mark run={piece.kind}>
                    {look.links ? <LinkedText text={piece.text} pullRequests={look.pullRequests} /> : piece.text}
                </Mark>
            )
        }
        case 'code': {
            const code = <Code>{piece.text}</Code>
            return piece.within === undefined ? code : <Mark run={piece.within}>{code}</Mark>
        }
    }
}

/** `children` set as a run of rich text is: **strong**, *emphasis*, or ~~struck~~. The guide sets its runs so too. */
export function Mark({ run, children }: { run: Run; children: ReactNode }) {
    switch (run) {
        case 'strong': {
            return <strong className="font-semibold">{children}</strong>
        }
        case 'em': {
            return <em className="italic">{children}</em>
        }
        case 'del': {
            return <del className="line-through">{children}</del>
        }
    }
}
