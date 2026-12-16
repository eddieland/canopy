import type { AgentModel } from '@/api/types'
import { Chip } from '@/components/status'
import { Tip } from '@/components/tip'
import { trialTip, trialWord } from '@/lib/models'

/**
 * Whether a ticket's workers are in a model trial (DESIGN §13), as a chip beside its title: `trial arm` when the trial
 * drew it into one of its arms, `trial control` when into the control the arms are read against. Its tip says what the
 * draw means for the ticket's worker runs, the trial named by its last day, what an override set after the draw did
 * to it, and the command that compares the arms. Nothing for a ticket never drawn.
 */
export function TrialChip({ models }: { models: readonly AgentModel[] }) {
    const worker = models.find((m) => m.agent === 'worker')
    const tip = worker === undefined ? null : trialTip(worker)
    if (worker?.trial === undefined || worker.trial === null || tip === null) {
        return null
    }
    return (
        <Tip fact={tip.fact} detail={tip.detail}>
            <span className="inline-flex" data-testid="ticket-trial">
                <Chip>{trialWord(worker.trial)}</Chip>
            </span>
        </Tip>
    )
}
