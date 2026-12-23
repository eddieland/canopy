import type { AgentModel, ModelList, ModelsServed, Run } from '@/api/types'

/** What a read of a run's session that failed says, as a reason after `none: `: canopy tries again later. */
export const FAILED_READ = 'its session could not be read, tried again later'

/**
 * The word for a run whose session canopy has not read yet, or could not, so it knows no model that served it: shown
 * muted, why in its tip, never `none`, which would say it ran on nothing.
 */
export const UNREAD = 'unread'

/**
 * What a row of runs whose sessions canopy has yet to read says on hover, as a total's split or a table of spend by
 * model lumps them: `unread`, apart from `none` (`NONE_RUNS_HINT`).
 */
export const UNREAD_RUNS_HINT =
    "Runs whose sessions canopy has yet to read: still running, not read yet (a tick reads a few ended runs' " +
    'sessions), or a read that failed, tried again later. Their cost is what the runs reported'

/** What a row of runs whose sessions, read, named no model says on hover: `none`, apart from `unread`. */
export const NONE_RUNS_HINT =
    'Runs whose sessions named no model: no longer kept by the runtime, no session to read, or no model call. Their ' +
    'cost is what the runs reported'

/** Why a row of runs no session named a model for has none, `unread` or not, as its tip says it. */
export function unnamedHint(unread: boolean): string {
    return unread ? UNREAD_RUNS_HINT : NONE_RUNS_HINT
}

/**
 * What names no model, as the runtime picks its own: shown in muted sans wherever an id would be, never monospace,
 * since it is no id.
 */
export const RUNTIME_DEFAULT = 'runtime default'

/** The model an agent's next run goes to, as a model menu shows it. */
export interface PickerModel {
    /** The model, as `provider/model` or `provider/model@variant`, or null for the runtime's default. */
    model: string | null
    /** The variant `model` names after its id, set apart; null for the model's default. */
    variant: string | null
}

/** The models and variants a menu offers, of what the runtime lists: what `runtime.hide_models` leaves in. */
export interface ShownModels {
    /** Each model shown, as `provider/model`, in the list's order. */
    models: string[]
    /** Each shown model's variants shown, in the runtime's order; a model with none is left out. */
    variants: Record<string, string[]>
}

/**
 * What a menu offers of `listed`: its models and variants but those `hidden` names, a model's hiding its variants too.
 * A model hidden is still listed, so whether one chosen is gone is read from `listed` itself, never from this.
 */
export function shownModels(listed: Pick<ModelList, 'models' | 'variants' | 'hidden'>): ShownModels {
    const hidden = new Set(listed.hidden)
    const models = listed.models.filter((model) => !hidden.has(model))
    const variants: Record<string, string[]> = {}
    for (const model of models) {
        const each = (listed.variants[model] ?? []).filter((v) => !hidden.has(`${model}@${v}`))
        if (each.length > 0) {
            variants[model] = each
        }
    }
    return { models, variants }
}

/**
 * A model as `provider/model[@variant]` with its variant set apart, as canopy reads one (`agent_models.parse`): the
 * part after its last `@` when that starts with a letter, since a model's own id may hold a dated `@20250101`.
 */
export function pickerModel(model: string | null): PickerModel {
    if (model === null) {
        return { model, variant: null }
    }
    const at = model.lastIndexOf('@')
    const variant = model.slice(at + 1)
    return at > 0 && /^[A-Za-z][A-Za-z0-9_-]{0,63}$/u.test(variant) ? { model, variant } : { model, variant: null }
}

/**
 * A model at a variant as every page names it, `provider/model@variant`, from config's model and variant apart: the
 * model alone at its default variant, never `at high`.
 */
export function withVariant(model: string, variant: string | null): string {
    return variant === null ? model : `${model}@${variant}`
}

/**
 * Whether a session naming `served` ran on the model canopy `asked` for, as `provider/model[@variant]`: the same id, or
 * `asked` at a variant and `served` the model alone, since a session names a variant only when it is not the model's
 * default, and a run whose variant the runtime no longer lists is refused before it starts.
 */
export function sameModel(asked: string, served: string): boolean {
    if (served === asked) {
        return true
    }
    const at = asked.lastIndexOf('@')
    return at > asked.indexOf('/') && asked.slice(0, at) === served
}

/**
 * Whether `model`, as `provider/model[@variant]`, is a router: a name a provider serves by picking one of its models
 * for each request, as `github-copilot/auto` does, so no session ever names it as what served. By its name: the last
 * part of its id is `auto`, which is how most providers that have one name it, or it is one of `routers`, the models
 * `runtime.routers` names (`useRouters`), at any variant, whichever variant config named it at.
 */
export function isRouter(model: string, routers: readonly string[]): boolean {
    const id = withoutVariant(model)
    return id.slice(id.lastIndexOf('/') + 1) === 'auto' || routers.some((router) => withoutVariant(router) === id)
}

/** A model as `provider/model[@variant]` without its variant, as `pickerModel` reads one. */
export function withoutVariant(model: string): string {
    return pickerModel(model).variant === null ? model : model.slice(0, model.lastIndexOf('@'))
}

/**
 * The mark between the model canopy `asked` for and one that served instead: `→` for a router (`isRouter`, with the
 * `routers` config names), which served as it was asked to by sending the run on, and `≠` for any other, which did
 * not serve at all.
 */
export function insteadMark(asked: string, routers: readonly string[]): string {
    return isRouter(asked, routers) ? '→' : '≠'
}

/**
 * What a session's row says of its models: the one `asked` for, and those that `served` it when they differ, as a
 * router's do (`auto → gpt-5`), `routers` being those config names; null when neither is known. A model at a variant
 * asked and the model alone served are the same (`sameModel`).
 */
export function sessionModels(
    asked: string | null,
    served: readonly string[],
    routers: readonly string[],
): string | null {
    if (asked === null) {
        return served.length === 0 ? null : served.join(', ')
    }
    if (served.every((model) => sameModel(asked, model))) {
        return asked
    }
    return `${asked} ${insteadMark(asked, routers)} ${served.join(', ')}`
}

/**
 * Why no model is named as having served a run, by how canopy's last read of its session went (DESIGN §13), why a
 * failed read failed after it in parentheses; null once a model is named.
 */
export function unservedReason(models: ModelsServed): string | null {
    switch (models.status) {
        case 'found': {
            return models.models.length === 0 ? 'its session made no model call' : null
        }
        case 'running': {
            return 'read from its session once it ends'
        }
        case 'unread': {
            return "not read yet: a tick reads a few ended runs' sessions"
        }
        case 'no_session': {
            return 'it reported no session to read'
        }
        case 'missing': {
            return 'the runtime no longer keeps its session'
        }
        case 'failed': {
            return models.error === null ? FAILED_READ : `${FAILED_READ} (${models.error})`
        }
    }
}

/**
 * Whether canopy has yet to read a run's session for its models: while it runs, until a tick reads it, or after a read
 * that failed, as a page then says `unread` (`UNREAD`), why in its tip, rather than `none`, kept for a read that named
 * none.
 */
export function isUnread(models: ModelsServed): boolean {
    return models.status === 'running' || models.status === 'unread' || models.status === 'failed'
}

/**
 * How a list names each of `ids`, models as `provider/model[@variant]`: without its provider (`claude-opus-4-1`),
 * unless another provider's model in the list has the same name, which keeps its whole id. A list of runs then reads
 * short, and never names two models alike.
 */
export function modelNames(ids: Iterable<string>): ReadonlyMap<string, string> {
    const unique = new Set(ids)
    const named = new Map<string, number>()
    for (const id of unique) {
        const bare = withoutProvider(id)
        named.set(bare, (named.get(bare) ?? 0) + 1)
    }
    return new Map(
        [...unique].map((id) => {
            const bare = withoutProvider(id)
            return [id, named.get(bare) === 1 ? bare : id]
        }),
    )
}

/** Every model a list of `runs` may name: the ones that served each, and the one canopy asked for. */
export function runModelIds(runs: Iterable<Pick<Run, 'model' | 'models'>>): string[] {
    const ids: string[] = []
    for (const run of runs) {
        if (run.model !== null) {
            ids.push(run.model)
        }
        if (run.models?.status === 'found') {
            ids.push(...run.models.models.map((m) => m.model))
        }
    }
    return ids
}

/**
 * Whether `model` ran `run`: it served the run, as its session says, or, until the session names any, canopy asked
 * for it. The runs page's `?model=` keeps these.
 */
export function ranOn(run: Run, model: string): boolean {
    const served = run.models?.status === 'found' ? run.models.models : []
    return served.length === 0 ? run.model === model : served.some((m) => m.model === model)
}

// A model's name after its provider, the first part of its id; an id with none is its own name.
function withoutProvider(id: string): string {
    const slash = id.indexOf('/')
    return slash === -1 ? id : id.slice(slash + 1)
}

/** A ticket's draw into a workers' model trial as its chip names it: one of the trial's arms, or its control. */
export function trialWord(trial: NonNullable<AgentModel['trial']>): string {
    return trial.arm === null ? 'trial control' : 'trial arm'
}

/** What a ticket's tip says of its draw into a workers' model trial: what it means, then what more there is to know. */
export interface TrialTip {
    /** What the draw means for the ticket's worker runs, the trial named by its last day. */
    fact: string
    /** An override's effect on the draw, when there is one, then the command that compares the arms, each a line. */
    detail: string
}

/** What a ticket drawn into a trial's control is told of its worker runs, after the trial's name. */
const CONTROL =
    'its worker runs keep the model they would have had without the trial, the baseline each arm is read against.'

/**
 * What a ticket's draw into a workers' model trial means for its worker runs, from its workers' model: an arm's model
 * for the ticket's life, or the control's, the model they would have had without the trial; an override set after the
 * draw takes its runs off either, though `canopy trial report` still counts the ticket. Null for a ticket never drawn.
 */
export function trialTip(worker: Pick<AgentModel, 'source' | 'trial'>): TrialTip | null {
    const { trial } = worker
    if (trial === null) {
        return null
    }
    const named = `the workers' model trial ending ${trial.until}`
    const fact =
        trial.arm === null
            ? `Drawn at random into the control of ${named}: ${CONTROL}`
            : `Drawn at random into an arm of ${named}: its worker runs are on ${trial.arm} for the ticket's life.`
    const lines = worker.source === 'ticket' ? [`But ${overridden(trial)}`] : []
    // A tip is plain text, so the command goes without the backticks it would wear in the guide, on a line of its own
    // so a narrow tip never breaks it inside its date.
    lines.push('Compare the arms with:', `canopy trial report worker --until ${trial.until}`)
    return { fact, detail: lines.join('\n') }
}

/**
 * What choosing the workers' model of a ticket a trial drew does to the draw, for its model menu to say before the
 * choice is made: a model chosen takes its runs off the arm or control the trial drew it into, and clearing the
 * override puts them back. Null for a ticket never drawn, and for an agent other than its workers.
 */
export function trialCaution(model: Pick<AgentModel, 'agent' | 'source' | 'trial'>): string | null {
    const { trial } = model
    if (model.agent !== 'worker' || trial === null) {
        return null
    }
    const side = trial.arm === null ? "the trial's control" : "the trial's arm"
    return model.source === 'ticket'
        ? `Drawn into ${side}: clearing the override puts its worker runs back there.`
        : `Drawn into ${side}: a model chosen here takes its worker runs off it, though the trial still counts it.`
}

/** What an override set after a ticket's draw has done to it, as a clause. */
function overridden(trial: NonNullable<AgentModel['trial']>): string {
    const side = trial.arm === null ? 'control' : 'arm'
    return (
        `this ticket's override now chooses its workers' model, which takes its runs off the ${side}; ` +
        "the trial's report still counts the ticket."
    )
}
