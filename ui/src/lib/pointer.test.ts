import { describe, expect, it, vi } from 'vitest'

import { isHoveredThroughCard, isOver, pointerAt } from './pointer'

describe('pointerAt', () => {
    it('is where the pointer last moved to, and unknown once it leaves the window', () => {
        document.dispatchEvent(new MouseEvent('pointermove', { clientX: 40, clientY: 12 }))
        expect(pointerAt()).toEqual({ x: 40, y: 12 })
        document.documentElement.dispatchEvent(new MouseEvent('pointerleave'))
        expect(pointerAt()).toBeNull()
    })
})

describe('isOver', () => {
    it('is true on the element and within its reach, and never for no element or no point', () => {
        const element = document.createElement('div')
        element.getBoundingClientRect = () => new DOMRect(10, 10, 100, 20)
        expect(isOver(element, { x: 50, y: 20 })).toBe(true)
        expect(isOver(element, { x: 114, y: 20 })).toBe(false)
        expect(isOver(element, { x: 114, y: 20 }, 8)).toBe(true)
        expect(isOver(null, { x: 50, y: 20 })).toBe(false)
        expect(isOver(element, null)).toBe(false)
    })
})

describe('isHoveredThroughCard', () => {
    it('is true of what is hovered under an open card the pointer passes through, and of nothing else', () => {
        const link = document.createElement('a')
        const hovered = vi.spyOn(link, 'matches').mockReturnValue(true)
        const card = document.createElement('div')
        card.dataset['slot'] = 'hover-card-content'
        card.className = 'pointer-events-none'
        card.getBoundingClientRect = () => new DOMRect(10, 10, 100, 100)
        document.dispatchEvent(new MouseEvent('pointermove', { clientX: 40, clientY: 40 }))
        expect(isHoveredThroughCard(link)).toBe(false)

        document.body.append(card)
        expect(isHoveredThroughCard(link)).toBe(true)
        expect(isHoveredThroughCard(null)).toBe(false)
        // Off the card, or on a card that takes the pointer itself.
        document.dispatchEvent(new MouseEvent('pointermove', { clientX: 200, clientY: 40 }))
        expect(isHoveredThroughCard(link)).toBe(false)
        document.dispatchEvent(new MouseEvent('pointermove', { clientX: 40, clientY: 40 }))
        card.className = ''
        expect(isHoveredThroughCard(link)).toBe(false)
        // The keyboard's focus came to it, with the pointer resting on the card.
        card.className = 'pointer-events-none'
        hovered.mockReturnValue(false)
        expect(isHoveredThroughCard(link)).toBe(false)
        card.remove()
    })
})
