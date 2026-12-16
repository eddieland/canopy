import { Copy, Download, Sheet } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { useToast } from '@/hooks/use-toast'
import { diagramPng } from '@/lib/diagram-picture'
import { saveFile } from '@/lib/save-file'
import { csv } from '@/lib/table-export'
import type { Rows } from '@/lib/table-export'

/**
 * A chart taken out of the page, from a menu in its panel's header: its picture copied as an image or saved as a PNG
 * or an SVG, and its numbers saved as CSV, each file named `name` with its extension. The picture is drawn when asked
 * for, by `picture`, as an SVG of shapes and text alone in the theme the page shows, on `surface`; the PNG is that
 * drawn at twice its pixels. Copying needs the clipboard, which a page reaches only in a secure context, and an image
 * on it, which a browser without `ClipboardItem` cannot put there. `what` names the chart in what the menu says it
 * did: `the activity chart`.
 */
export function ChartExport({
    what,
    name,
    picture,
    surface,
    rows,
    testId,
}: {
    what: string
    name: string
    /** The chart as an SVG, drawn now. */
    picture: () => string
    /** The color the picture is drawn on, as CSS, drawn now. */
    surface: () => string
    /** The chart's numbers, a header row first. */
    rows: () => Rows
    testId: string
}) {
    const toast = useToast()
    const canCopy = globalThis.isSecureContext && 'ClipboardItem' in globalThis
    async function savePng() {
        const file = `${name}.png`
        try {
            saveFile(await diagramPng(picture(), surface()), file)
            toast({ title: `Saved ${what} as a PNG`, detail: file, tone: 'done' })
        } catch (error) {
            toast({ title: `Could not save ${what}`, detail: reason(error), tone: 'failed' })
        }
    }
    function saveSvg() {
        const file = `${name}.svg`
        saveFile(new Blob([picture()], { type: 'image/svg+xml' }), file)
        toast({ title: `Saved ${what} as an SVG`, detail: file, tone: 'done' })
    }
    function saveCsv() {
        const file = `${name}.csv`
        // With a byte-order mark, so Excel reads it as UTF-8 rather than guess.
        saveFile(new Blob(['﻿', csv(rows())], { type: 'text/csv;charset=utf-8' }), file)
        toast({ title: `Saved ${what}'s numbers as CSV`, detail: file, tone: 'done' })
    }
    async function copy() {
        try {
            // The PNG is a promise the clipboard waits on, so the copy keeps the click that asked for it, as Safari
            // needs.
            await navigator.clipboard.write([new ClipboardItem({ 'image/png': diagramPng(picture(), surface()) })])
            toast({ title: `Copied ${what} as an image`, tone: 'done' })
        } catch (error) {
            toast({ title: `Could not copy ${what}`, detail: reason(error), tone: 'failed' })
        }
    }
    return (
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <Button type="button" variant="ghost" size="xs" data-testid={`${testId}-export`}>
                    <Download aria-hidden />
                    Export
                </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
                {canCopy && (
                    <DropdownMenuItem onSelect={() => void copy()}>
                        <Copy aria-hidden />
                        Copy as image
                    </DropdownMenuItem>
                )}
                <DropdownMenuItem onSelect={() => void savePng()}>
                    <Download aria-hidden />
                    Save as PNG
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={saveSvg}>
                    <Download aria-hidden />
                    Save as SVG
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={saveCsv}>
                    <Sheet aria-hidden />
                    Save numbers as CSV
                </DropdownMenuItem>
            </DropdownMenuContent>
        </DropdownMenu>
    )
}

// What went wrong, in a line for a toast.
function reason(error: unknown): string {
    return error instanceof Error ? error.message : String(error)
}
