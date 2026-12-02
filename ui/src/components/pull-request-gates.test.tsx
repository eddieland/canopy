import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import type { Gate } from '@/api/types'
import { tipOf } from '@/test-utils'

import { PullRequestGates } from './pull-request-gates'

afterEach(() => {
    cleanup()
})

function gate(name: string, role: Gate['role'], state: Gate['state'], more: Partial<Gate> = {}): Gate {
    return { name, role, state, conclusion: null, description: null, url: null, ...more }
}

// The check's writer's words: markup in them stays its characters.
const SAID = 'Not in the merge queue <img src=x onerror=alert(1)>'

describe('PullRequestGates', () => {
    it('lists each gate with its state, what it waits on, and what it says, apart from CI', () => {
        render(
            <PullRequestGates
                gates={[
                    gate('merge-queue', 'merge', 'failed', {
                        conclusion: 'failure',
                        description: SAID,
                        url: 'https://github.com/acme/api/runs/14',
                    }),
                    gate('owners', 'human', 'pending', { description: 'Waiting on 1 approval' }),
                    gate('deploy/staging', 'human', 'passed', { conclusion: 'success' }),
                ]}
            />,
        )
        expect(screen.getByRole('heading', { level: 2 }).textContent).toBe('Gates')
        expect(screen.getByText('2 open · not CI')).toBeTruthy()
        const rows = screen.getAllByTestId('pull-request-gate')
        expect(rows.map((r) => r.textContent)).toEqual([
            `failedmergemerge-queue${SAID}`,
            'pendinghumanownersWaiting on 1 approval',
            'passedhumandeploy/staging',
        ])
        expect(document.querySelector('img')).toBeNull()
        const queue = within(rows[0] as HTMLElement)
        expect(queue.getByRole('link', { name: 'merge-queue on its host' }).getAttribute('href')).toBe(
            'https://github.com/acme/api/runs/14',
        )
        expect(tipOf(queue.getByText('failed'))).toBe(
            'failed\nIt completed at the head as a failing check does: not CI, so no worker is sent to fix it; its ' +
                'host said failure',
        )
        expect(tipOf(within(rows[1] as HTMLElement).getByText('human'))).toBe(
            "human\nIt waits on a person's sign-off, such as an ownership or deploy approval",
        )
    })

    it('says none is open once every gate passed', () => {
        render(<PullRequestGates gates={[gate('owners', 'human', 'passed', { conclusion: 'success' })]} />)
        expect(screen.getByText('none open · not CI')).toBeTruthy()
    })

    it('shows nothing for a PR with no gates', () => {
        const { container } = render(<PullRequestGates gates={[]} />)
        expect(container.childElementCount).toBe(0)
    })
})
