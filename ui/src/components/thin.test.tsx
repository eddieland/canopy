import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { Thin } from './thin'

afterEach(() => {
    cleanup()
})

describe('Thin', () => {
    it('says there are too few to say, with how many there are', () => {
        render(<Thin n={4} />)
        expect(screen.getByText('too few to say (4)')).toBeTruthy()
    })
})
