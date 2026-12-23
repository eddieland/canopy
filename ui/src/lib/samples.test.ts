import { describe, expect, it } from 'vitest'

import { isThin, thinText } from './samples'

describe('a thin sample', () => {
    it('is one of fewer than ten', () => {
        expect([0, 9, 10, 250].map((n) => isThin(n))).toEqual([true, true, false, false])
    })

    it('says so with its count', () => {
        expect(thinText(3)).toBe('too few to say (3)')
    })
})
