// shadcn/ui Sheet, Radix base, Vega style, ported by hand; see button.tsx. Only the left side, the one the rail opens
// from, and the right, which a ticket's drafts open from, and only the parts canopy uses. Its overlay is the canvas at
// 70%, a token, rather than shadcn's black.
import { Dialog as SheetPrimitive } from 'radix-ui'
import type { ComponentProps } from 'react'

import { cn } from '@/lib/utils'

/** A panel that slides over the page from its edge: a dialog, so it traps the focus and Escape closes it. */
function Sheet(props: ComponentProps<typeof SheetPrimitive.Root>) {
    return <SheetPrimitive.Root data-slot="sheet" {...props} />
}

/** What opens its `Sheet`. Radix sets its `aria-expanded` and `aria-controls`. */
function SheetTrigger(props: ComponentProps<typeof SheetPrimitive.Trigger>) {
    return <SheetPrimitive.Trigger data-slot="sheet-trigger" {...props} />
}

/**
 * The sheet itself, over an overlay that dims the page and closes it on a click, against the window's `side` edge, the
 * left by default, and as tall as it. Its children are rendered only while it is open. It needs a `SheetTitle`, which
 * may be `sr-only`.
 */
function SheetContent({
    side = 'left',
    className,
    children,
    ...props
}: ComponentProps<typeof SheetPrimitive.Content> & { side?: 'left' | 'right' }) {
    return (
        <SheetPrimitive.Portal>
            <SheetPrimitive.Overlay
                data-slot="sheet-overlay"
                className="fixed inset-0 z-50 animate-scrim bg-background/70"
            />
            <SheetPrimitive.Content
                data-slot="sheet-content"
                // Its slide-in reads the side (index.css, `animate-sheet`).
                data-side={side}
                className={cn(
                    'fixed inset-y-0 z-50 flex h-full w-3/4 max-w-xs flex-col border-edge bg-surface',
                    side === 'left' ? 'left-0 border-r' : 'right-0 border-l',
                    'animate-sheet shadow-float outline-none',
                    className,
                )}
                {...props}
            >
                {children}
            </SheetPrimitive.Content>
        </SheetPrimitive.Portal>
    )
}

/** What closes its `Sheet`, as Escape and a click on the overlay do. */
function SheetClose(props: ComponentProps<typeof SheetPrimitive.Close>) {
    return <SheetPrimitive.Close data-slot="sheet-close" {...props} />
}

/** The sheet's name, which a screen reader announces as it opens. */
function SheetTitle(props: ComponentProps<typeof SheetPrimitive.Title>) {
    return <SheetPrimitive.Title data-slot="sheet-title" {...props} />
}

/** One line on what the sheet holds, which a screen reader reads after its title. */
function SheetDescription(props: ComponentProps<typeof SheetPrimitive.Description>) {
    return <SheetPrimitive.Description data-slot="sheet-description" {...props} />
}

export { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle, SheetTrigger }
