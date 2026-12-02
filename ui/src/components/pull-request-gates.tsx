import type { Gate } from '@/api/types'
import { LinkOut } from '@/components/link-out-icon'
import { LinkedText } from '@/components/linked-text'
import { Panel, PanelHeader } from '@/components/panel'
import { ListRow, RowLine, RowList } from '@/components/rows'
import { Chip } from '@/components/status'
import { Clipped } from '@/components/tip'
import type { Tone } from '@/lib/tone'

// A pending gate waits on someone other than a worker, and a failed one is the operator's to see to: canopy sends no
// worker for either. One passed, or ended neither way, is quiet.
const STATE_TONE: Record<Gate['state'], Tone> = {
    pending: 'blocked',
    passed: 'plain',
    failed: 'failed',
    ended: 'plain',
}

const STATE_MEANING: Record<Gate['state'], string> = {
    pending: 'It has not completed at the head: the PR waits on it, not on CI',
    passed: 'It completed at the head, as a passing check does',
    failed: 'It completed at the head as a failing check does: not CI, so no worker is sent to fix it',
    ended: 'It completed at the head neither passing nor failing, as a stale one does',
}

const ROLE_MEANING: Record<Gate['role'], string> = {
    human: "It waits on a person's sign-off, such as an ownership or deploy approval",
    merge: "It gates the merge itself, such as a merge queue's status, never green on an open PR",
}

/**
 * The PR's gates (DESIGN §30): each check at its head its repository's map calls `human` or `merge`, a row each, by
 * name. Where it stands leads, then what it waits on, then its name, linking out to its page, and what it says of
 * itself under it, its writer's text laid out as text. CI's state leaves them out, so a PR whose CI passed can still
 * wait here. Nothing for a PR with none.
 */
export function PullRequestGates({ gates }: { gates: readonly Gate[] }) {
    if (gates.length === 0) {
        return null
    }
    const open = gates.filter((g) => g.state === 'pending' || g.state === 'failed').length
    return (
        <Panel data-testid="pull-request-gates">
            <PanelHeader label="Gates">
                <span className="readout text-xs text-muted-foreground">
                    {open === 0 ? 'none open' : `${String(open)} open`} · not CI
                </span>
            </PanelHeader>
            <RowList kind="gate" className="divide-y">
                {gates.map((g) => (
                    <ListRow key={g.name} kind="gate" data-testid="pull-request-gate">
                        <Chip
                            className="justify-self-start"
                            tone={STATE_TONE[g.state]}
                            word={g.state}
                            meaning={
                                g.conclusion === null
                                    ? STATE_MEANING[g.state]
                                    : `${STATE_MEANING[g.state]}; its host said ${g.conclusion}`
                            }
                        />
                        <Chip className="justify-self-start" word={g.role} meaning={ROLE_MEANING[g.role]} />
                        <span className="flex min-w-0 items-center gap-1">
                            <Clipped text={g.name} className="block font-mono text-xs font-medium" />
                            {g.url !== null && <LinkOut href={g.url} label={`${g.name} on its host`} />}
                        </span>
                        {g.description !== null && (
                            <RowLine from="name" className="text-xs text-muted-foreground">
                                <LinkedText text={g.description} />
                            </RowLine>
                        )}
                    </ListRow>
                ))}
            </RowList>
        </Panel>
    )
}
