import { Tip } from '@/components/tip'
import { THIN_BELOW, thinText } from '@/lib/samples'
import { cn } from '@/lib/utils'

/**
 * What a report shows in place of a figure read from too few samples (`isThin`): `too few to say (3)`, muted and small,
 * whatever the figure's own size, with the rule in its tip. The count stays, so a reader sees how far off it is.
 */
export function Thin({ n, className }: { n: number; className?: string }) {
    return (
        <Tip fact={`A figure from fewer than ${THIN_BELOW} moves too much with each one to be read`}>
            <span className={cn('font-sans text-xs whitespace-nowrap text-muted-foreground', className)}>
                {thinText(n)}
            </span>
        </Tip>
    )
}
