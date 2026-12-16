import type { AgentModel } from '@/api/types'
import { Chip } from '@/components/status'
import { Tip } from '@/components/tip'
import { trialMeaning, trialWord } from '@/lib/models'

/**
 * Whether a ticket's workers are in a model trial (DESIGN §13), as a chip beside its title: `trial arm` when the trial
 * drew it into one of its arms, `trial control` when into the control the arms are read against. Its tip names the
 * trial, by its last day as `canopy trial report worker --until` takes it, and what the draw means for the ticket's
 * worker runs, an override set after the draw included. Nothing for a ticket never drawn.
 */
export function TrialChip({ models }: { models: readonly AgentModel[] }) {
    const worker = models.find((m) => m.agent === 'worker')
    if (worker?.trial === undefined || worker.trial === null) {
        return null
    }
    return (
        <Tip fact={`runtime.trials.worker: until=${worker.trial.until}`} mono detail={trialMeaning(worker)}>
            <span className="inline-flex" data-testid="ticket-trial">
                <Chip>{trialWord(worker.trial)}</Chip>
            </span>
        </Tip>
    )
}
