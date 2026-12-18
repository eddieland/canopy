import { Search, X } from 'lucide-react'
import type { ComponentProps, ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

const FIELD = [
    'w-full rounded-md border border-control bg-surface-raised px-2.5 text-sm text-foreground outline-none',
    'placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50',
    'disabled:opacity-50',
    // A field holding what its form would not send wears the failure color; its form says why beside it.
    'aria-invalid:border-status-failed aria-invalid:focus-visible:ring-status-failed/30',
]

// A search field's two sizes (ui/DESIGN.md, "Primitives"): in the rail or over a list, and in a panel's own line,
// beside `text-xs` data. Its icon follows its text's size, as every icon does. Written out so Tailwind finds them.
const SEARCH_SIZE = {
    default: { field: 'h-8 px-2.5', input: 'text-sm', icon: 'size-4' },
    sm: { field: 'h-7 px-2', input: 'text-xs', icon: 'size-3' },
} as const

/** A one-line text field on the raised surface, at one height everywhere: a form's, beside its default buttons. */
export function Input({ className, ...props }: ComponentProps<'input'>) {
    return <input className={cn(FIELD, 'h-9', className)} {...props} />
}

/** A multi-line text field on the raised surface. */
export function Textarea({ className, ...props }: ComponentProps<'textarea'>) {
    return <textarea className={cn(FIELD, 'min-h-24 py-2 leading-relaxed', className)} {...props} />
}

/**
 * A search field: a magnifier, the field, what it says at its end (`end`, such as how many lines hold the query), then
 * while it holds text a ghost clear button, named `clearLabel`, that calls `onClear`; while empty, `idle` (such as a
 * keycap) in its place. It is the field alone: the caller puts it in a `<search>` landmark, or a form in one. The rest
 * of its props are the input's.
 */
export function SearchField({
    size = 'default',
    value,
    onClear,
    clearLabel,
    end,
    idle,
    className,
    ...props
}: Omit<ComponentProps<'input'>, 'size' | 'type' | 'value' | 'className'> & {
    /** `default` in the rail or over a list; `sm` in a panel's line of `text-xs` data. */
    size?: keyof typeof SEARCH_SIZE
    /** What the field holds. */
    value: string
    /** Empties the field, from its clear button. */
    onClear: () => void
    /** The clear button's name, for a screen reader. */
    clearLabel: string
    /** What sits at the field's end, before the clear button. */
    end?: ReactNode
    /** What takes the clear button's place while the field is empty. */
    idle?: ReactNode
    /** Classes for the field's box, such as its width. */
    className?: string
}) {
    const sized = SEARCH_SIZE[size]
    return (
        <div
            className={cn(
                'flex items-center gap-2 rounded-md border border-control bg-surface-raised',
                'focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50',
                sized.field,
                className,
            )}
        >
            <Search aria-hidden className={cn('shrink-0 text-muted-foreground', sized.icon)} />
            <input
                type="search"
                value={value}
                className={cn(
                    'min-w-0 flex-1 bg-transparent text-foreground outline-none',
                    'placeholder:text-muted-foreground [&::-webkit-search-cancel-button]:hidden',
                    sized.input,
                )}
                {...props}
            />
            {end}
            {value === '' ? (
                idle
            ) : (
                <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={clearLabel}
                    onClick={onClear}
                    className="hover:bg-muted"
                >
                    <X aria-hidden />
                </Button>
            )}
        </div>
    )
}

/**
 * A field for an amount of money: a `$`, the amount, then while it holds text a ghost clear button, named
 * `clearLabel`, that calls `onClear`. A filter's, at a search field's height, beside one. It keeps digits and one
 * decimal point of what is typed or pasted (`$1,200.50` is `1200.50`), so it never holds what is no amount. The rest
 * of its props are the input's.
 */
export function AmountField({
    value,
    onAmount,
    onClear,
    clearLabel,
    className,
    ...props
}: Omit<ComponentProps<'input'>, 'type' | 'inputMode' | 'value' | 'onChange' | 'className'> & {
    /** What the field holds. */
    value: string
    /** Hears the text after each edit: digits, with at most one decimal point. */
    onAmount: (text: string) => void
    /** Empties the field, from its clear button. */
    onClear: () => void
    /** The clear button's name, for a screen reader. */
    clearLabel: string
    /** Classes for the field's box, such as its width. */
    className?: string
}) {
    return (
        <div
            className={cn(
                'flex h-8 items-center gap-1 rounded-md border border-control bg-surface-raised pr-1 pl-2.5',
                'focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50',
                className,
            )}
        >
            <span aria-hidden="true" className="readout text-sm text-muted-foreground">
                $
            </span>
            <input
                type="text"
                inputMode="decimal"
                value={value}
                onChange={(event) => onAmount(amountText(event.target.value))}
                className={cn(
                    'min-w-0 flex-1 bg-transparent readout text-sm text-foreground outline-none',
                    'placeholder:text-muted-foreground',
                )}
                {...props}
            />
            {value !== '' && (
                <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={clearLabel}
                    onClick={onClear}
                    className="hover:bg-muted"
                >
                    <X aria-hidden />
                </Button>
            )}
        </div>
    )
}

/**
 * A field for a day: the browser's own date field, which types and picks a day as the operator's system writes one,
 * then while it holds one a ghost clear button, named `clearLabel`, that calls `onClear`. A filter's, at a search
 * field's height, beside one. Empty, it reads muted, as a placeholder does. `invalid` draws it in the failure color,
 * for a day its filter cannot use; what is wrong is said where the filter's result is. The rest of its props are the
 * input's, `min` and `max` among them.
 */
export function DateField({
    value,
    onDay,
    onClear,
    clearLabel,
    invalid = false,
    className,
    ...props
}: Omit<ComponentProps<'input'>, 'type' | 'value' | 'onChange' | 'className'> & {
    /** What the field holds: a day as `2026-10-08`, or nothing. */
    value: string
    /** Hears the day after each edit, or the empty string while the field holds no whole day. */
    onDay: (day: string) => void
    /** Empties the field, from its clear button. */
    onClear: () => void
    /** The clear button's name, for a screen reader. */
    clearLabel: string
    /** Whether the field holds a day its filter cannot use. */
    invalid?: boolean
    /** Classes for the field's box, such as its width. */
    className?: string
}) {
    return (
        <div
            className={cn(
                'flex h-8 items-center gap-1 rounded-md border border-control bg-surface-raised pr-1 pl-2.5',
                'focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50',
                invalid && 'border-status-failed focus-within:border-status-failed focus-within:ring-status-failed/30',
                className,
            )}
        >
            <input
                type="date"
                value={value}
                onChange={(event) => onDay(event.target.value)}
                aria-invalid={invalid || undefined}
                className={cn(
                    'min-w-0 flex-1 bg-transparent readout text-sm outline-none',
                    value === '' ? 'text-muted-foreground' : 'text-foreground',
                    // The browser's calendar button, quiet until it is pointed at, as the clear button is.
                    '[&::-webkit-calendar-picker-indicator]:cursor-pointer',
                    '[&::-webkit-calendar-picker-indicator]:opacity-60',
                    '[&::-webkit-calendar-picker-indicator]:hover:opacity-100',
                    // The part of the day being typed, on the accent's tint as a chosen chip is, not the browser's.
                    '[&::-webkit-datetime-edit-month-field:focus]:bg-accent/30',
                    '[&::-webkit-datetime-edit-day-field:focus]:bg-accent/30',
                    '[&::-webkit-datetime-edit-year-field:focus]:bg-accent/30',
                    '[&::-webkit-datetime-edit-month-field:focus]:text-foreground',
                    '[&::-webkit-datetime-edit-day-field:focus]:text-foreground',
                    '[&::-webkit-datetime-edit-year-field:focus]:text-foreground',
                )}
                {...props}
            />
            {value !== '' && (
                <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={clearLabel}
                    onClick={onClear}
                    className="hover:bg-muted"
                >
                    <X aria-hidden />
                </Button>
            )}
        </div>
    )
}

// The digits of `text` and the first of its decimal points: what an amount field keeps of what is typed.
function amountText(text: string): string {
    const [whole = '', ...rest] = text.replaceAll(/[^\d.]/gu, '').split('.')
    return rest.length === 0 ? whole : `${whole}.${rest.join('')}`
}
