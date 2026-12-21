// canopy's plugin for a running agent: each job canopy asks of the agent process, as hooks the runtime calls. Its
// first job is the clock (DESIGN §33): near the end of the run's time, one line on each tool call's result tells the
// agent the minutes left before canopy stops the run, so it keeps its work before the kill; and a shell command that
// would outlast the run, whose call would return no result to carry the line, has its timeout cut to end in time.
//
// The agent runtime loads it from canopy's snapshot of its definitions, inside every agent process, sandboxed or not
// (TRUST_MODEL T4). So it is plain JavaScript that imports nothing but the runtime's own `node:fs`, and that only when
// a job reads a file canopy wrote or looks a directory up, so it loads with no network; and each job does as little as
// it can: it reads only what it is handed for that job (the clock, CANOPY_DEADLINE, the time, and a shell call's
// timeout; the nudge, CANOPY_RUN_ID and each call's tool and session, and in a run that follows a plan, CANOPY_PLAN and
// the steps of each `status` call; the answer, the wrap-up, and the message, CANOPY_RUN_ID and each its one file canopy
// writes in the directory CANOPY_ANSWERS names, and the answer also the question of each `status` call,
// CANOPY_QUESTION_HOLD, and CANOPY_DEADLINE; the directory, a shell call's command and working directory, and
// whether a directory its leading `mkdir -p` names is there; the wait, the MCP servers' names and states and the tools'
// names; the model, the session's agent, its model, and the models the runtime lists; the refusal, a refused call's
// permission and resources, and a refused shell call's command; the reach, each call's tool, session, and path, the
// runtime's events that name what it saved, HOME, and each directory the run's rules leave to it; the copies,
// CANOPY_SKILL_COPIES, the skill tool's results, and whether canopy's copy of a skill is there), changes only what
// its hook is handed, but for the answer, which may wake a session that waits on it with the answer's line, writes no
// file, and grants no tool; it allows or refuses no call but those the run's rules leave to the reach. Each job's hooks
// run in its own try, in the order of `JOBS`, so a job that throws neither fails a call that has already run nor keeps
// the jobs after it from theirs.
//
// Its second is the nudge (DESIGN §41): in a worker's, planner's, reviewer's, or one-off task's run, after a number of
// tool calls with no call of canopy's `status` tool, one line on the next tool call's result asks the agent to post an
// update of its progress; in a worker's run that follows an approved plan, the line also names the plan's file and the
// steps the worker last reported working and next.
//
// Its third is the answer (DESIGN §41): in a run that keeps its progress, when the operator has answered the question
// it asks, one line on the next tool call's result tells the agent the letter and the option it names, once. A session
// that ends its turn while its question waits is held, for the minutes canopy names and never into the clock's warning,
// and woken with that line if the answer comes meanwhile.
//
// Its fourth is the directory (DESIGN §33): a shell command that opens with `cd <dir> &&` runs with that directory as
// its working directory instead, which the runtime checks as it checks the `cd`, so the rest of the command is checked
// from where it runs; so does one that opens `mkdir -p <dir> && cd <dir> &&` when the directory is already there.
//
// Its fifth is the wrap-up (DESIGN §22): in a run that keeps its progress, once the operator stops its ticket and asks
// it to wrap up, one line on the next tool call's result asks the agent to keep its work and report its result.
//
// Its sixth is the message (DESIGN §44): in a worker's, planner's, or one-off task's run, once the operator sends it
// a message, one line on the next tool call's result says a message waits and names canopy's tool that returns it,
// once per message; the line carries none of the message's words, which come only from that tool.
//
// Its seventh is the wait (DESIGN §33): a session's first prompt waits until the tools of its MCP servers are
// registered, which the runtime does only after the server connects, so that the first model call is sent them
// (`mcpTools`).
//
// Its ninth is the model (DESIGN §33): a session's first prompt waits until the runtime lists the model its agent
// names, since a provider that fetches its own models lists some, a router such as `github-copilot/auto` among them,
// only once it has, and the runtime runs an agent whose model it does not list yet on its default instead
// (`listedModel`).
//
// Its eighth is the refusal (DESIGN §33): a call the run's permission rules refuse, which the runtime reports to the
// agent as no more than `Permission denied:` and the permission, also says what it asked for and that the refusal is
// on purpose, not to be tried another way (`explain`); it reads the refusal's permission and resources, and a refused
// shell call's command, and changes only the reason the agent is told.
//
// Its tenth is the reach (DESIGN §33): where canopy's definitions leave a directory outside the agent's to the plugin,
// marking it `ask`, the job lets a call of the read tool reach the whole output the runtime saved for that session's
// own cut results, and the files of the operator's skills, and refuses every other call there (`reach`). A rule that
// denies never reaches it, and an `ask` it leaves is refused, since a run has nobody to answer one.
//
// Its eleventh is the copies (DESIGN §13): in a worker's or planner's run, which reaches no directory outside where it
// starts, the result of a call of the skill tool that loads a skill canopy copied for the run, into the directory
// CANOPY_SKILL_COPIES names, names the copy as the skill's directory, and its files there, in place of where the
// runtime found it, so the agent reads and runs the copy, which it reaches (`copies`). It looks only whether a copy is
// there, and changes only that result's paths.
//
// OpenCode loads it by its one export, the default: its id, and `setup`, which registers the jobs' hooks. It calls no
// other export, so the file has none.
//
// Its types are JSDoc, checked by `make lint` against the pinned runtime's own plugin types (tests/plugins/): a type
// import in a comment is no import at all, so the file stays one the runtime loads with nothing installed.

// @ts-check

/** @typedef {import("@opencode/plugin").Plugin.Context} Context */
/** @typedef {Parameters<Parameters<Context["tool"]["hook"]>[1]>[0]} ToolEvent */
/** @typedef {Exclude<ToolEvent, { status: string }>} BeforeEvent */
/** @typedef {Extract<ToolEvent, { status: string }>} AfterEvent */
/** @typedef {Extract<AfterEvent, { status: "completed" }>["result"]} Result */
/** @typedef {Exclude<Result["content"], string | undefined>[number]} Content */
/** @typedef {{ name: string, status: { status: string } }} McpServer */
/** @typedef {Parameters<Parameters<Context["session"]["hook"]>[1]>[0]} SessionEvent */
/** @typedef {Extract<SessionEvent, { delivery: unknown }>} PromptEvent */
/** @typedef {Extract<SessionEvent, { background: unknown }>} IdleEvent */
/** @typedef {Parameters<Parameters<Context["permission"]["hook"]>[1]>[0]} EvaluateEvent */
/**
 * A job's hooks, each called as the runtime calls its own: `prompt` before a session's prompt goes on, `before` each
 * tool call, whose input it may change in place, `after` each, with the content of the call's result, to put a line
 * first in, or null for a call that failed, which has none, `idle` as a session ends its turn, before it goes idle, and
 * `evaluate` as the runtime weighs a permission the run's rules do not deny, whose effect it may change in place.
 *
 * @typedef {object} Job
 * @property {(event: PromptEvent) => Promise<void>} [prompt]
 * @property {(event: BeforeEvent) => Promise<void>} [before]
 * @property {(event: AfterEvent, content: Content[] | null) => Promise<void>} [after]
 * @property {(event: IdleEvent) => Promise<void>} [idle]
 * @property {(event: EvaluateEvent) => Promise<void>} [evaluate]
 */

/** The share of the time the run had when the clock loaded that it warns in: its last fifth. */
const SHARE = 5;
/** The most seconds before the deadline the clock warns from, however long the run. */
const MOST_SECONDS = 600;
/** The share of that warning a shell command may run into before the clock ends it: its first half. */
const RUN_INTO = 2;
/** What every line of canopy's starts with, as the prompts name it. */
const MARK = "[canopy]";
/** A run that keeps progress, as CANOPY_RUN_ID names it: a worker's or a planner's id, a review's, `review-7`, or a
 * task's, `task-3`. */
const CARD_RUN = /^(?:review-|task-)?[0-9]{1,18}$/;
/** One whose progress may ask the operator a question: any of those but a task's, which asks in its final line. */
const ASKING_RUN = /^(?:review-)?[0-9]{1,18}$/;
/** canopy's tool that posts an update of the run's progress, as the runtime names it. */
const STATUS_TOOL = "canopy_run_status";
/** How many tool calls a session makes before its first `status` call, before the nudge asks for one. */
const FIRST_CALLS = 8;
/** How many tool calls a session makes with no `status` call after its first, and after each time the nudge asked,
 * before the nudge asks again. */
const STALE_CALLS = 20;
/** The path of a worker's copy of its plan, as CANOPY_PLAN names it: absolute, on one line, and not too long. */
const PLAN_PATH = /^\/[^\x00-\x1f\x7f]{0,4095}$/;
/** The most steps a `status` call may carry, and the longest title one may have, as canopy's server holds them. */
const MOST_STEPS = 40;
const MOST_TITLE = 200;
/** The directory of a run's copies of its skills, as CANOPY_SKILL_COPIES names it: absolute, on one line. */
const COPIES_PATH = /^\/[^\x00-\x1f\x7f]{0,4095}$/;
/** A skill canopy copies, by its name: OpenCode 1's rule, which canopy keeps to for the names of skills. */
const SKILL_NAME = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
/** The longest such name. */
const MOST_SKILL_NAME = 64;
/** The file a skill's directory holds it in. */
const SKILL_FILE = "SKILL.md";
/** The runtime's tool that loads a skill. */
const SKILL_TOOL = "skill";
/** The line of the skill tool's result that names the skill's directory, and the directory, in OpenCode 2.6.1. */
const SKILL_BASE = /^Base directory for this skill: (\/[^\n]*)$/m;
/** The file in a run's answers directory that holds the operator's latest answer. */
const ANSWER_FILE = "answer.json";
/** The seconds a session that asks a question may be held for its answer, from when it first asked, as
 * CANOPY_QUESTION_HOLD names them: canopy's `runtime.question_hold_minutes`. */
const HOLD_SECONDS = /^[0-9]{1,6}$/;
/** How often a held session reads the answer's file again, in milliseconds. */
const HOLD_POLL_MS = 2_000;
/** What the answer's line adds when it wakes a session that had ended its turn. */
const WOKEN =
    " You had ended your turn while it waited: if the answer changes what you did, change that now, then report your" +
    " result again as the last thing you do.";
/** The file in it that asks the agent to wrap up. */
const WRAP_UP_FILE = "wrap_up.json";
/** The file in it that marks the newest message the operator sent the run, by its id alone, never its text. */
const MESSAGE_FILE = "message.json";
/** A run that takes the operator's messages, as CANOPY_RUN_ID names it: a worker's or a planner's id, or a task's,
 * `task-3`. A review's takes none (DESIGN §44). */
const MESSAGE_RUN = /^(?:task-)?[0-9]{1,18}$/;
/** canopy's tool that returns the operator's messages to the run, as the runtime names it. */
const MESSAGES_TOOL = "canopy_run_messages";
/** The message's line, which the mark asks for: it names the tool, and says nothing of what the message says. */
const MESSAGE_WAITS =
    `${MARK} The operator sent you a message while you work: call ${MESSAGES_TOOL} to read it, then go on as it` +
    " says.";
/** The most of a file in it that is read: one longer is not canopy's. */
const FILE_BYTES = 4096;
/** The wrap-up's line, which the file asks for. */
const WRAP_UP =
    `${MARK} The operator stopped this ticket and asks you to wrap up now: finish what keeps your work (commit and` +
    " push it, or record your decisions), start nothing new, then report your result, its summary naming what" +
    " remains.";
/** The letter of a question's option. */
const LETTER = /^[A-E]$/;
/** The shell tool, by its name and by the other the runtime takes a call of it under. */
const SHELL_TOOLS = new Set(["shell", "bash"]);
/**
 * A directory as the directory's job reads one: written plainly, in single quotes, or in double quotes with nothing the
 * shell would expand, as three groups, of which one matches.
 */
const DIR = /(?:([\w./@%+=:,][\w./@%+=:,-]*)|'([^'\n]*)'|"([^"$`\\\n]*)")/.source;
/**
 * A command's leading `cd` and the `&&` after it: its directory, as `DIR` reads it, and the space after the `&&`, a
 * newline included.
 */
const LEADING_CD = new RegExp(String.raw`^\s*cd[ \t]+${DIR}[ \t]*&&\s*`);
/** A command's leading `mkdir -p` of one directory, as `DIR` reads it, and the `&&` and space after it. */
const LEADING_MKDIR = new RegExp(String.raw`^\s*mkdir[ \t]+-p[ \t]+${DIR}[ \t]*&&\s*`);
/**
 * A `cd` where a command of the shell starts: the command's start, after `;`, `&`, `|`, `(`, `{`, `!`, or a line's
 * end, or after `then`, `do`, or `else`. Not a parse: a `cd` in quotes or a comment matches too, which only gives a
 * call refused anyway the more specific line.
 */
const A_CD = /(?:^|[;&|({!\n]|(?:^|\s)(?:then|do|else))\s*cd(?=$|[\s;&|)])/;
/** The longest a session's first prompt waits on MCP servers still connecting, in milliseconds. */
const MCP_WAIT_MS = 30_000;
/** The longest it waits, once none is connecting, for a connected server's tools to be registered. */
const MCP_SETTLE_MS = 2_000;
/** How often it asks the runtime again while it waits. */
const MCP_POLL_MS = 50;
/** The longest a session's first prompt waits for the runtime to list its agent's model: a provider's fetch of its
 * own models, which the runtime itself gives up on after seconds. */
const MODEL_WAIT_MS = 15_000;
/** The tag of the error the runtime fails a call with when the run's permission rules refuse it. */
const BLOCKED = "Permission.BlockedError";
/** The most of a refused call's resources the reason names, and the longest each is named, in characters. */
const MOST_RESOURCES = 3;
const MOST_RESOURCE = 200;
/** What the reason adds for a permission whose refusal says more than the line every refusal ends with. */
const REFUSED = new Map([
    ["external_directory", "It is outside the directories this run may reach."],
    ["webfetch", "This agent has no web tools."],
    ["websearch", "This agent has no web tools."],
    ["codesearch", "This agent has no web tools."],
    ["execute", "This agent has no code mode, which can reach the web."],
    ["task", "This agent starts no subagents."],
]);
/** What the reason says instead of the line every refusal ends with, for a shell command refused as leaving the
 * agent's directory that holds a `cd` past its leading ones: the runtime checks it from where it starts. */
const CD_REFUSED =
    `${MARK} Every path in a shell command is checked from where the command starts, its \`workdir\`, not from` +
    " where a `cd` earlier in it went, so one inside once that `cd` is followed can still be refused as outside. Run" +
    " what follows the `cd` as a call of its own, with that directory as its `workdir` or given to a tool's `-C`;" +
    " make a directory the command creates first, in a call of its own. A path outside the directories this run may" +
    " reach is refused on purpose: do not try it another way.";

/** The tool that reads one file, by the name the runtime takes a call of it under. */
const READ_TOOL = "read";
/**
 * A directory the runtime saves a tool call's whole output in, as a permission's resource names it: a cut result's
 * under `opencode/tool-output/`, and a shell command's under `opencode/shell/<project>/`.
 */
const SAVED_DIR = /\/opencode\/(?:tool-output|shell\/[^/]+)\/\*$/;
/** A shell command's saved output, by the id of the shell that ran it. */
const SHELL_OUTPUT = /\/opencode\/shell\/[^/]+\/([^/]+)\.out$/;
/** The longest a read of saved output waits for the runtime's event that names the file, in milliseconds. */
const SAVED_WAIT_MS = 2_000;
/** How often it looks again while it waits. */
const SAVED_POLL_MS = 50;
/** The directories of the operator's home where OpenCode finds their skills, relative to it. */
const SKILL_DIRS = [".claude/skills", ".agents/skills", ".config/opencode/skills", ".config/opencode/skill"];
/** Why the reach refused a call a directory it lets the read tool into: what it lets in there, and no more. */
const READ_ONLY_THERE =
    `${MARK} Only the read tool reads here, and only the whole output of your own calls, by the exact path their` +
    " result named, or a file of a skill you were offered. Anything else here is refused on purpose: do not try it" +
    " another way.";

/**
 * Each job the plugin does, in the order its hooks run: a function that returns its hooks.
 *
 * @type {Array<(ctx: Context) => Job>}
 */
const JOBS = [clock, nudge, answer, workdir, wrapUp, message, mcpTools, listedModel, reach, explain, copies];

/**
 * The plugin, as OpenCode reads it: its id, and the entry point that registers its hooks.
 *
 * @type {import("@opencode/plugin").Plugin.Plugin}
 */
export default { id: "canopy", setup };

/**
 * The plugin's entry point: every job's hooks, each registered under the runtime's name for it.
 *
 * The runtime hands `execute.before` each call's input, which a job changes in place. It hands `execute.after` every
 * call, failed ones too, with the result as the tool returned it; it truncates the result after the hook, keeping its
 * head, whatever the tool. So the jobs get each successful call's content as a list (`contentOf`), to put a line first
 * in, and the hook puts that list back only when a job changed it. A failed call reaches them with no content, so the
 * nudge counts it and no job adds a line to it; one the permission rules refused is explained in its error (`explain`).
 *
 * @param {Context} ctx
 * @returns {Promise<void>}
 */
async function setup(ctx) {
    /** @type {Job[]} */
    const jobs = [];
    for (const job of JOBS) {
        try {
            jobs.push(job(ctx));
        } catch {
            // A job that cannot load has no hook, and the jobs after it still load.
        }
    }
    await ctx.session.hook("prompt", (event) => inTurn(jobs, (job) => job.prompt?.(event)));
    // The runtime calls it as every session ends a turn, so it is registered only for a job that holds one.
    if (jobs.some((job) => job.idle !== undefined)) {
        await ctx.session.hook("experimental.idle", (event) => inTurn(jobs, (job) => job.idle?.(event)));
    }
    // The runtime weighs every permission a call asks for with it, so it too is registered only for a job with one.
    if (jobs.some((job) => job.evaluate !== undefined)) {
        try {
            await ctx.permission.hook("evaluate", (event) => inTurn(jobs, (job) => job.evaluate?.(event)));
        } catch {
            // A runtime without the hook leaves every `ask` to nobody, which refuses it; the hooks after it still load.
        }
    }
    await ctx.tool.hook("execute.before", (event) => inTurn(jobs, (job) => job.before?.(event)));
    await ctx.tool.hook("execute.after", async (event) => {
        try {
            if (event.status !== "completed") {
                await inTurn(jobs, (job) => job.after?.(event, null));
                return;
            }
            const content = contentOf(event.result);
            const had = [...content];
            await inTurn(jobs, (job) => job.after?.(event, content));
            if (content.length !== had.length || content.some((part, i) => part !== had[i])) {
                event.result = { ...event.result, content };
            }
        } catch {
            // A hook that throws fails the call it runs after.
        }
    });
}

/**
 * Call `hook` with each job in turn, each in its own try: a hook that throws fails the prompt or the call the runtime
 * called it for, and must not keep the next job from its own.
 *
 * @param {Job[]} jobs
 * @param {(job: Job) => Promise<void> | undefined} hook
 * @returns {Promise<void>}
 */
async function inTurn(jobs, hook) {
    for (const job of jobs) {
        try {
            await hook(job);
        } catch {
            // The next job's hook still runs.
        }
    }
}

/**
 * A result's content as the runtime sends it to the model: a string as one text, a list as it is, and, without
 * either, the output as text, a string as it is and anything else as JSON.
 *
 * @param {Result} result
 * @returns {Content[]}
 */
function contentOf(result) {
    const { content, output } = result;
    if (typeof content === "string") {
        return [{ type: "text", text: content }];
    }
    if (content !== undefined && content.length > 0) {
        return [...content];
    }
    let text;
    try {
        text = typeof output === "string" ? output : (JSON.stringify(output) ?? String(output));
    } catch {
        text = String(output);
    }
    return [{ type: "text", text }];
}

/**
 * The copies' hook: in a run whose copies of its skills are in the directory CANOPY_SKILL_COPIES names, the one that
 * makes a call of the skill tool name the skill's copy, `<directory>/<skill>`, wherever its result names the directory
 * the runtime found the skill in: the line that says the skill's base directory, and each file of it the result lists.
 * The runtime decides the directory from where it found the skill, which a plugin cannot change, since OpenCode 2 adds
 * the skills it finds after every plugin's own changes to them. A skill with no copy, or one whose directory is not
 * named for it, is left as the runtime found it.
 *
 * @returns {Job}
 */
function copies() {
    const dir = process.env.CANOPY_SKILL_COPIES;
    if (typeof dir !== "string" || !COPIES_PATH.test(dir)) {
        return {};
    }
    const root = dir.replace(/\/+$/, "");
    return {
        async after(event, content) {
            if (content === null || event.tool !== SKILL_TOOL) {
                return;
            }
            for (const [i, part] of content.entries()) {
                const found = part.type === "text" ? SKILL_BASE.exec(part.text) : null;
                if (found === null || part.type !== "text") {
                    continue;
                }
                const base = found[1].replace(/\/+$/, "");
                const name = base.slice(base.lastIndexOf("/") + 1);
                const copy = `${root}/${name}`;
                if (name.length > MOST_SKILL_NAME || !SKILL_NAME.test(name) || base === copy) {
                    continue;
                }
                if (!(await isFile(`${copy}/${SKILL_FILE}`))) {
                    continue;
                }
                const text = part.text.replace(found[0], `Base directory for this skill: ${copy}`);
                content[i] = { ...part, text: text.split(`${base}/`).join(`${copy}/`) };
            }
        },
    };
}

/**
 * Whether `path` is a file, following a link: false for anything else, or nothing there.
 *
 * @param {string} path
 * @returns {Promise<boolean>}
 */
async function isFile(path) {
    try {
        const { stat } = await import("node:fs/promises");
        return (await stat(path)).isFile();
    } catch {
        return false;
    }
}

/**
 * The clock's hooks: the one that tells a tool call's result the minutes left, and the one that keeps a shell command
 * from outlasting the run, or none without a deadline.
 *
 * It counts the warning's start from its own load, at the session's start, so it needs no second variable.
 *
 * A line reaches the agent on a call's result, and a shell command still running when canopy stops the run returns
 * none: the agent hears nothing, and what it has not pushed goes with the run. So before each shell call the clock
 * cuts the timeout the call names to end the command by the middle of the warning (`endWithin`), where the runtime ends
 * it and says so in a result that carries the minutes left, with the other half left to keep the work. It only ever
 * shortens a timeout the call names, so the command reaches nothing more and runs no longer than it would have; a call
 * past that middle is left as it is, since the kill is the limit (TRUST_MODEL T3).
 *
 * @returns {Job} The clock's hooks.
 */
function clock() {
    const deadline = readDeadline();
    if (deadline === null) {
        return {};
    }
    const warnFrom = warningStart(deadline);
    // In whole milliseconds, as the shell tool takes a timeout and the runtime's clock tells the time.
    const endBy = Math.floor((deadline - (deadline - warnFrom) / RUN_INTO) * 1000);
    /** @type {Set<string>} */
    const warned = new Set();
    return {
        before: async (event) => {
            if (SHELL_TOOLS.has(event.tool)) {
                endWithin(event.input, endBy - Date.now());
            }
        },
        after: async (event, content) => {
            const now = Date.now() / 1000;
            if (now < warnFrom) {
                return;
            }
            const session = event.sessionID;
            if (tell(content, line(deadline - now, !warned.has(session)))) {
                warned.add(session);
            }
        },
    };
}

/**
 * The deadline in Unix seconds, or null when the variable is unset or not a whole number of seconds.
 *
 * @returns {number | null}
 */
function readDeadline() {
    const raw = process.env.CANOPY_DEADLINE;
    if (typeof raw !== "string" || !/^[0-9]{1,15}$/.test(raw)) {
        return null;
    }
    return Number(raw);
}

/**
 * When the clock starts to warn, in Unix seconds, for a run that must end by `deadline`: its last fifth, counted from
 * now, as the plugin loads at the session's start, and at most `MOST_SECONDS`.
 *
 * @param {number} deadline
 * @returns {number}
 */
function warningStart(deadline) {
    const loaded = Date.now() / 1000;
    return deadline - Math.min(Math.max(deadline - loaded, 0) / SHARE, MOST_SECONDS);
}

/**
 * Cut the timeout a shell call names, in place, so that its command ends within `most` milliseconds, when it would
 * not.
 *
 * The runtime's shell tool takes `timeout` in milliseconds, 0 for no timeout at all, and ends a command that passes
 * it, saying so in the call's result (OpenCode 2.2.5's build, read 2026-11-12). A call left as it is: one whose
 * command ends sooner; one that names no timeout, which the tool's own default ends, a default canopy does not assume,
 * so that it neither lengthens a timeout nor follows a default that moved; one with no time left to end in; one that
 * runs its command in the background, which returns at once; and one whose timeout is no number.
 *
 * @param {unknown} input
 * @param {number} most
 * @returns {void}
 */
function endWithin(input, most) {
    if (input === null || typeof input !== "object") {
        return;
    }
    const call = /** @type {{ timeout?: unknown, background?: unknown }} */ (input);
    const asked = call.timeout;
    if (call.background === true || typeof asked !== "number") {
        return;
    }
    // A timeout of 0 is none at all, so it is never set to less than a millisecond.
    if (most >= 1 && (asked === 0 || asked > most)) {
        call.timeout = most;
    }
}

/**
 * The line for `left` seconds before the deadline: the minutes left, and the first time, what to do with them.
 *
 * @param {number} left
 * @param {boolean} first
 * @returns {string}
 */
function line(left, first) {
    const minutes = Math.floor(left / 60);
    const amount = minutes < 1 ? "less than a minute" : minutes === 1 ? "1 minute" : `${minutes} minutes`;
    const said = `${MARK} ${amount} left before canopy stops this run.`;
    if (!first) {
        return said;
    }
    return (
        `${said} Wrap up now: finish what keeps your work (commit and push it, or record your decisions), then report` +
        " your result."
    );
}

/**
 * Add `text` to a tool call's result, and return whether it could: a failed call has no content to add it to.
 *
 * The runtime truncates a result after the hook, keeping its head, so the line goes first in its content.
 *
 * @param {Content[] | null} content
 * @param {string} text
 * @returns {boolean}
 */
function tell(content, text) {
    if (content === null) {
        return false;
    }
    content.unshift({ type: "text", text });
    return true;
}

/**
 * The steps a session last reported working and next, by the titles it gave them, either null when it reported none.
 *
 * @typedef {{ working: string | null, next: string | null }} Reported
 */

/**
 * The nudge's hooks: the one that asks for an update once a session has gone a while without one.
 *
 * A worker, a planner, a reviewer, or a task's worker keeps its progress, where its work stands, for the operator
 * (DESIGN §41), through canopy's `status` tool; one that forgets leaves the operator progress that says less each call,
 * or none at all. The nudge counts each session's tool calls since its last successful `status` call, or since it
 * started, and adds one line to a call's result asking for an update, the way the clock adds its line, so the agent
 * hears it between calls and never mid-thought: at `FIRST_CALLS` for a session that has posted none yet, so the
 * operator hears early what the work is, and at `STALE_CALLS` after its last. An agent that goes on without one is
 * asked again each `STALE_CALLS` calls after. It keeps, per session, the count, whether it has updated, and when it
 * last asked, and in a run that follows a plan the two steps below, and nothing else; in any other run, as
 * CANOPY_RUN_ID names it, it has no hook.
 *
 * A worker that follows an approved plan is told once, in its prompt, to take its steps from it (DESIGN §25); canopy
 * names its copy of the plan in CANOPY_PLAN. There the line also names that file, and the steps the session's last
 * successful `status` call reported working and next, by the titles it gave them, so the plan is restated through a
 * long run rather than read once. The line carries canopy's own words and the titles the worker itself reported, and a
 * forged one could only restate a step, so it fails safe as the ask does.
 *
 * @returns {Job} The nudge's hooks.
 */
function nudge() {
    const run = process.env.CANOPY_RUN_ID;
    if (typeof run !== "string" || !CARD_RUN.test(run)) {
        return {};
    }
    /** @type {Map<string, number>} */
    const since = new Map();
    /** @type {Set<string>} */
    const updated = new Set();
    /** @type {Map<string, number>} */
    const askedAt = new Map();
    const raw = process.env.CANOPY_PLAN;
    const plan = typeof raw === "string" && PLAN_PATH.test(raw) ? raw : null;
    /** @type {Map<string, Reported>} */
    const reported = new Map();
    return {
        after: async (event, content) => {
            const session = event.sessionID;
            // A `status` call the server refused, which failed, leaves the last update as old as it was.
            if (event.tool === STATUS_TOOL && event.status === "completed") {
                since.delete(session);
                askedAt.delete(session);
                updated.add(session);
                if (plan !== null) {
                    reported.set(session, stepsOf(event.input));
                }
                return;
            }
            const calls = (since.get(session) ?? 0) + 1;
            since.set(session, calls);
            const first = !updated.has(session);
            const last = askedAt.get(session);
            const due = last === undefined ? calls >= (first ? FIRST_CALLS : STALE_CALLS) : calls - last >= STALE_CALLS;
            if (due && tell(content, stale(calls, first) + planned(plan, reported.get(session)))) {
                askedAt.set(session, calls);
            }
        },
    };
}

/**
 * The nudge's line, after `calls` tool calls with no `status` call, `first` when the session has made none yet.
 *
 * @param {number} calls
 * @param {boolean} first
 * @returns {string}
 */
function stale(calls, first) {
    const lapse = first ? `${calls} tool calls and no update yet` : `${calls} tool calls since your last update`;
    return `${MARK} ${lapse}: call ${STATUS_TOOL} with where your work stands now, then go on.`;
}

/**
 * What the nudge's line adds in a run that follows a plan: the plan's file, and the steps last reported, if any; in
 * any other run, nothing.
 *
 * @param {string | null} plan
 * @param {Reported | undefined} steps
 * @returns {string}
 */
function planned(plan, steps) {
    if (plan === null) {
        return "";
    }
    const said = [];
    if (steps?.working) {
        said.push(`step "${steps.working}" working`);
    }
    if (steps?.next) {
        said.push(`step "${steps.next}" next`);
    }
    if (said.length === 0) {
        return ` Your plan is \`${plan}\`: take your steps from it.`;
    }
    return ` Your plan is \`${plan}\`; your last update had ${said.join(" and ")}.`;
}

/**
 * The steps a `status` call's input reports working and next: the first step working, and the first not started
 * after it, or the first not started when none is working. A call whose steps canopy's server would refuse, too many
 * or a title too long, reports none, and a title is one line, as the server makes it.
 *
 * @param {unknown} input
 * @returns {Reported}
 */
function stepsOf(input) {
    /** @type {Reported} */
    const none = { working: null, next: null };
    const steps = input !== null && typeof input === "object" && "steps" in input ? input.steps : undefined;
    if (!Array.isArray(steps) || steps.length > MOST_STEPS) {
        return none;
    }
    /** @type {Array<{ title: string, status: unknown }>} */
    const found = [];
    for (const step of steps) {
        const title = step !== null && typeof step === "object" ? step.title : undefined;
        if (typeof title !== "string" || title.length > MOST_TITLE) {
            return none;
        }
        found.push({ title: oneLine(title), status: step.status });
    }
    const at = found.findIndex((step) => step.status === "working");
    const next = found.find((step, index) => index > at && step.status === "not_started");
    return { working: found[at]?.title || null, next: next?.title || null };
}

/**
 * A title as one line, as canopy's server makes each line of an update: what is not printable made a space, and the
 * spaces collapsed.
 *
 * @param {string} title
 * @returns {string}
 */
function oneLine(title) {
    return title.replace(/\p{C}/gu, " ").split(/\s+/u).filter(Boolean).join(" ");
}

/**
 * The answer's hooks: the one that tells a tool call's result the operator's answer to the question the run asks, and
 * the one that holds a session that ends its turn while its question waits.
 *
 * A worker, a planner, or a reviewer may ask the operator a question in its progress, with lettered options, and work
 * around it meanwhile (DESIGN §41). canopy writes the operator's answer, a letter, to a file in the run's answers
 * directory, which CANOPY_ANSWERS names and a sandboxed run may read but not write. After each tool call, the job
 * reads that file and, for an answer this session has not been told, adds one line to the call's result, the way the
 * clock adds its line, so the agent hears it between calls. A later answer, to the same question or another, is told
 * in turn.
 *
 * An agent that finishes its work around the question ends its turn before the operator could answer, and its run
 * with it. So in a run that CANOPY_QUESTION_HOLD gives a number of seconds, a session whose last `status` call asked a
 * question this session has not been told the answer to is held as it ends its turn: the job reads the file every
 * `HOLD_POLL_MS` until those seconds have passed since the session first asked it, and in a run with a deadline no
 * later than the clock starts to warn, so the agent keeps the warning to act on what it hears. An answer to it in that
 * time wakes the session with the answer's line, which then asks the agent to report its result again; none lets the
 * session go idle, and the run end, as before. It holds the run no longer than its timeout, which canopy keeps
 * (TRUST_MODEL T3), and a forged answer could only choose one of the agent's own options.
 *
 * It keeps what it last told each session, and each session's question with when it first asked it, and nothing else;
 * without the variable, or in a run whose progress asks nothing, it has no hook. A file it cannot read, or that is not
 * an answer, tells nothing.
 *
 * @param {Context} ctx
 * @returns {Job} The answer's hooks.
 */
function answer(ctx) {
    const file = answersFile(ANSWER_FILE);
    if (file === null) {
        return {};
    }
    /** @type {Map<string, string>} */
    const told = new Map();
    /** @type {Map<string, { ask: string, since: number }>} */
    const asking = new Map();
    const holdUntil = holdEnd();
    /** @type {Job} */
    const job = {
        after: async (event, content) => {
            const session = event.sessionID;
            if (event.tool === STATUS_TOOL && event.status === "completed") {
                const ask = questionOf(event.input);
                const was = asking.get(session);
                if (ask === null) {
                    asking.delete(session);
                } else if (was?.ask !== ask) {
                    asking.set(session, { ask, since: Date.now() });
                }
            }
            const said = readAnswer(await readOwn(file))?.line ?? null;
            if (said !== null && told.get(session) !== said && tell(content, said)) {
                told.set(session, said);
            }
        },
    };
    if (holdUntil === null) {
        return job;
    }
    job.idle = async (event) => {
        const session = event.sessionID;
        const asked = asking.get(session);
        if (asked === undefined) {
            return;
        }
        const until = holdUntil(asked.since);
        for (;;) {
            const found = readAnswer(await readOwn(file));
            if (found !== null && found.ask === asked.ask) {
                // Told already, it ended its turn knowing the answer.
                if (told.get(session) !== found.line) {
                    await ctx.session.synthetic({ sessionID: session, text: found.line + WOKEN, resume: true });
                    told.set(session, found.line);
                }
                return;
            }
            const left = until - Date.now();
            if (left <= 0) {
                return;
            }
            await new Promise((resolve) => setTimeout(resolve, Math.min(HOLD_POLL_MS, left)));
        }
    };
    return job;
}

/**
 * When a hold of a question first asked at `since`, in milliseconds, ends, as a function, or null in a run that holds
 * none: without CANOPY_QUESTION_HOLD, or with it 0 or not a whole number of seconds.
 *
 * @returns {((since: number) => number) | null}
 */
function holdEnd() {
    const raw = process.env.CANOPY_QUESTION_HOLD;
    if (typeof raw !== "string" || !HOLD_SECONDS.test(raw) || Number(raw) === 0) {
        return null;
    }
    const hold = Number(raw) * 1000;
    const deadline = readDeadline();
    const stop = deadline === null ? Infinity : warningStart(deadline) * 1000;
    return (since) => Math.min(since + hold, stop);
}

/**
 * The question a `status` call's input asks, on one line, or null when it asks none.
 *
 * @param {unknown} input
 * @returns {string | null}
 */
function questionOf(input) {
    if (input === null || typeof input !== "object") {
        return null;
    }
    const question = /** @type {{ question?: unknown }} */ (input).question;
    if (question === null || typeof question !== "object") {
        return null;
    }
    const ask = /** @type {{ ask?: unknown }} */ (question).ask;
    return typeof ask === "string" && oneLine(ask) !== "" ? oneLine(ask) : null;
}

/**
 * The path of the file `name` in the run's answers directory, or null in a run that has none: without CANOPY_ANSWERS,
 * or in a run whose progress asks nothing, as CANOPY_RUN_ID names it.
 *
 * @param {string} name
 * @returns {string | null}
 */
function answersFile(name) {
    const dir = process.env.CANOPY_ANSWERS;
    const run = process.env.CANOPY_RUN_ID;
    if (typeof dir !== "string" || !dir.startsWith("/") || typeof run !== "string" || !ASKING_RUN.test(run)) {
        return null;
    }
    return `${dir.replace(/\/+$/, "")}/${name}`;
}

/**
 * The text of a file canopy writes in the answers directory, or null when there is none to read, or it is too long to
 * be canopy's.
 *
 * @param {string} file
 * @returns {Promise<string | null>}
 */
async function readOwn(file) {
    try {
        const { readFile } = await import("node:fs/promises");
        const text = await readFile(file, "utf8");
        return text.length <= FILE_BYTES ? text : null;
    } catch {
        return null;
    }
}

/**
 * The answer in `text`: the question it answers, on one line, and the line that tells the agent it; or null when
 * `text` is no answer canopy writes.
 *
 * @param {string | null} text
 * @returns {{ ask: string, line: string } | null}
 */
function readAnswer(text) {
    if (text === null) {
        return null;
    }
    let found;
    try {
        found = JSON.parse(text);
    } catch {
        return null;
    }
    if (found === null || typeof found !== "object") {
        return null;
    }
    const { ask, letter, option } = found;
    if (typeof ask !== "string" || typeof option !== "string" || typeof letter !== "string" || !LETTER.test(letter)) {
        return null;
    }
    const line =
        `${MARK} The operator answers your question "${ask}": ${letter}, ${option}. Go on with it, and drop the` +
        " question from your next update.";
    return { ask: oneLine(ask), line };
}

/**
 * The directory's hooks: the one that moves a shell command's leading `cd` into the call's working directory.
 *
 * Each shell call starts in the agent's directory, and the runtime checks every `cd` in it from there, not from where
 * an earlier `cd` in the same command went; so `cd app && cd ../lib`, which stays inside, is refused as leaving it, and
 * the refusal does not say why. A command that opens with `cd <dir> &&` runs the rest in that directory, as one with
 * that working directory does, so the job makes it one: it takes the leading `cd`s off the command and joins their
 * directories onto the call's working directory, and the runtime checks that directory, and the rest of the command
 * from it, as it checks any call's. So it reaches nothing the `cd` could not, and a `cd` out of the agent's directory
 * is refused as before. Only a directory written plainly moves, letters, digits, and `._/@%+=:,-`, or quoted with none
 * of `$`, `` ` ``, `\`, or a quote inside; anything else, `cd -`, `cd ~`, and a `cd` with an option among them, leaves
 * the command as it is. A `mkdir -p <dir> &&` before a `cd` into the same directory does nothing once the directory is
 * there, so then the job drops it and moves the `cd` (`withoutMade`). It reads and changes only the shell call's
 * command and working directory, and reads only whether that one directory is there.
 *
 * @returns {Job} The directory's hooks.
 */
function workdir() {
    return {
        before: async (event) => {
            const input = event.input;
            if (!SHELL_TOOLS.has(event.tool) || input === null || typeof input !== "object") {
                return;
            }
            const call = /** @type {{ command?: unknown, workdir?: unknown }} */ (input);
            if (typeof call.command !== "string") {
                return;
            }
            const named = typeof call.workdir === "string" && call.workdir !== "" ? call.workdir : null;
            const moved = leadingCd(await withoutMade(call.command, named));
            if (moved === null) {
                return;
            }
            let dir = named;
            for (const each of moved.dirs) {
                dir = joined(dir, each);
            }
            call.command = moved.rest;
            call.workdir = dir;
        },
    };
}

/**
 * The command without its leading `mkdir -p <dir> &&` when a `cd` into that same directory follows it and the directory
 * is already there, the command as it is otherwise.
 *
 * Such a `mkdir` does nothing, so the command runs the same without it, and the `cd` after it can move; a directory the
 * `mkdir` would make stays in the command, since a call cannot start in a directory that is not there yet, and the job
 * writes no file to make it. The directory is looked up from `workdir`, the working directory the call names, or from
 * where the agent runs when it names none, as the shell would make it, and only when it is inside where the agent runs
 * (`inside`); a name that opens with `-`, which `mkdir` would read as an option, stays too.
 *
 * @param {string} command
 * @param {string | null} workdir
 * @returns {Promise<string>}
 */
async function withoutMade(command, workdir) {
    const found = LEADING_MKDIR.exec(command);
    if (found === null) {
        return command;
    }
    const [whole, plain, single, double] = found;
    const made = plain ?? single ?? double ?? "";
    const rest = command.slice(whole.length);
    const cd = leadingCds(rest).dirs[0];
    const target = joined(workdir, made);
    if (made === "" || made.startsWith("-") || cd !== made || !inside(target) || !(await isDirectory(target))) {
        return command;
    }
    return rest;
}

/**
 * Whether `path` is in the agent's directory as written, with no `..` in it: relative, or under where the agent runs.
 * The job looks up no other path, so whether a directory outside is there never changes what the agent is told.
 *
 * @param {string} path
 * @returns {boolean}
 */
function inside(path) {
    if (path.split("/").includes("..")) {
        return false;
    }
    if (!path.startsWith("/")) {
        return true;
    }
    const here = process.cwd().replace(/\/+$/, "");
    return path === here || path.startsWith(`${here}/`);
}

/**
 * `dir` joined onto `base`, as a `cd` into it from `base` goes: `dir` itself when it is absolute or there is no `base`.
 *
 * @param {string | null} base
 * @param {string} dir
 * @returns {string}
 */
function joined(base, dir) {
    return base === null || dir.startsWith("/") ? dir : `${base.replace(/\/+$/, "")}/${dir}`;
}

/**
 * Whether `path` is a directory now, read from where the agent runs when it is relative; false when it cannot be read.
 *
 * @param {string} path
 * @returns {Promise<boolean>}
 */
async function isDirectory(path) {
    try {
        const { stat } = await import("node:fs/promises");
        return (await stat(path)).isDirectory();
    } catch {
        return false;
    }
}

/**
 * The directories of a command's leading `cd`s, each joined by `&&`, and the command after them, or null when it opens
 * with none the job moves, or nothing follows them.
 *
 * @param {string} command
 * @returns {{ dirs: string[], rest: string } | null}
 */
function leadingCd(command) {
    const { dirs, rest } = leadingCds(command);
    if (dirs.length === 0 || rest.trim() === "" || dirs.includes("")) {
        return null;
    }
    return { dirs, rest };
}

/**
 * The directories of every leading `cd` of a command that `LEADING_CD` takes, each joined by `&&`, and the command
 * after them, the whole command when it opens with none.
 *
 * @param {string} command
 * @returns {{ dirs: string[], rest: string }}
 */
function leadingCds(command) {
    /** @type {string[]} */
    const dirs = [];
    let rest = command;
    for (let found = LEADING_CD.exec(rest); found !== null; found = LEADING_CD.exec(rest)) {
        const [whole, plain, single, double] = found;
        dirs.push(plain ?? single ?? double ?? "");
        rest = rest.slice(whole.length);
    }
    return { dirs, rest };
}

/**
 * The wrap-up's hooks: the one that asks the agent to wrap up, once the operator stops its ticket so.
 *
 * `canopy stop --wrap-up` stops a ticket and asks the run working it to end soon, keeping its work, rather than finish
 * all of it or be killed with what it has not pushed (DESIGN §22). canopy writes when it asked to a file in the run's
 * answers directory, as it writes an answer; after each tool call, the job reads that file and, for an ask this
 * session has not been told, adds one line to the call's result, the way the clock adds its line. It keeps when it
 * last told each session, and nothing else; without the variable, or in a run whose progress asks nothing, it has no
 * hook. A file it cannot read, or that is not canopy's, tells nothing. A forged one could only ask the agent to end
 * early, which leaves its work kept, so it fails safe as the clock's line does (§33).
 *
 * @returns {Job} The wrap-up's hooks.
 */
function wrapUp() {
    const file = answersFile(WRAP_UP_FILE);
    if (file === null) {
        return {};
    }
    /** @type {Map<string, string>} */
    const told = new Map();
    return {
        after: async (event, content) => {
            const asked = askedAt(await readOwn(file));
            const session = event.sessionID;
            if (asked !== null && told.get(session) !== asked && tell(content, WRAP_UP)) {
                told.set(session, asked);
            }
        },
    };
}

/**
 * When the wrap-up file in `text` was asked, as canopy writes it, or null when `text` is no ask of canopy's.
 *
 * @param {string | null} text
 * @returns {string | null}
 */
function askedAt(text) {
    if (text === null) {
        return null;
    }
    let found;
    try {
        found = JSON.parse(text);
    } catch {
        return null;
    }
    if (found === null || typeof found !== "object" || typeof found.asked !== "string" || found.asked === "") {
        return null;
    }
    return found.asked;
}

/**
 * The message's hooks: the one that tells the agent a message from the operator waits, once per message per session.
 *
 * The operator may send a running worker, planner, or task's worker a message in their own words (DESIGN §44). canopy
 * writes the messages to the run's answers directory, which CANOPY_ANSWERS names and a sandboxed run may read but not
 * write, and beside them a mark, the newest message's id and nothing of its text. After each tool call, the job reads
 * the mark and, for a message this session has not been told of, adds one line to the call's result, the way the clock
 * adds its line, saying a message waits and which of canopy's tools returns it. It never reads the messages: their
 * words reach the agent only through that tool, over canopy's own server, so a forged line can only make the agent
 * spend a call to learn that nothing is new. It keeps the newest message it told each session of, and nothing else;
 * without the variable, or in a run that takes no message, as CANOPY_RUN_ID names it, it has no hook. A file it cannot
 * read, or that is not canopy's mark, tells nothing.
 *
 * @returns {Job} The message's hooks.
 */
function message() {
    const dir = process.env.CANOPY_ANSWERS;
    const run = process.env.CANOPY_RUN_ID;
    if (typeof dir !== "string" || !dir.startsWith("/") || typeof run !== "string" || !MESSAGE_RUN.test(run)) {
        return {};
    }
    const file = `${dir.replace(/\/+$/, "")}/${MESSAGE_FILE}`;
    /** @type {Map<string, number>} */
    const told = new Map();
    return {
        after: async (event, content) => {
            const newest = newestOf(await readOwn(file));
            const session = event.sessionID;
            if (newest !== null && told.get(session) !== newest && tell(content, MESSAGE_WAITS)) {
                told.set(session, newest);
            }
        },
    };
}

/**
 * The id of the newest message the mark in `text` names, as canopy writes it, or null when `text` is no mark of
 * canopy's.
 *
 * @param {string | null} text
 * @returns {number | null}
 */
function newestOf(text) {
    if (text === null) {
        return null;
    }
    let found;
    try {
        found = JSON.parse(text);
    } catch {
        return null;
    }
    if (found === null || typeof found !== "object" || !Number.isSafeInteger(found.newest) || found.newest < 1) {
        return null;
    }
    return found.newest;
}

/**
 * The wait's hooks: the one that holds a session's first prompt until its MCP servers' tools register.
 *
 * The runtime connects a session's MCP servers as it starts, and registers a server's tools only after the server
 * connects; the first model call is sent the tools registered when it is made, so without the wait it is sent none of
 * them, and the overseer, which acts only through canopy's MCP tools (DESIGN §27), would have nothing to call. The
 * prompt hook runs before that call, and the runtime waits on it. It waits while a server is still connecting, at most
 * `MCP_WAIT_MS`, then while a connected server has no tool registered, at most `MCP_SETTLE_MS` more, since a server
 * may have none; then the prompt goes on, as it would have. It reads the servers' names and states and the tools'
 * names, and changes nothing. Later prompts wait for nothing.
 *
 * @param {Context} ctx
 * @returns {Job} The wait's hooks.
 */
function mcpTools(ctx) {
    let waited = false;
    return {
        prompt: async () => {
            if (waited) {
                return;
            }
            waited = true;
            await untilRegistered(ctx);
        },
    };
}

/**
 * Wait until no MCP server is connecting and each connected one has a tool registered, or the time is up.
 *
 * A server's tools are registered under its name, each character but a letter, a digit, `_`, and `-` made `_`, then
 * `_` and the tool's name, as the runtime names them.
 *
 * @param {Context} ctx
 * @returns {Promise<void>}
 */
async function untilRegistered(ctx) {
    const start = Date.now();
    let settling = null;
    while (Date.now() - start < MCP_WAIT_MS) {
        /** @type {readonly McpServer[]} */
        const servers = (await ctx.mcp.list()).data;
        const ids = (await ctx.tool.list()).map((tool) => tool.id);
        const connecting = servers.some((server) => server.status.status === "pending");
        const unregistered = servers.some(
            (server) =>
                server.status.status === "connected" &&
                !ids.some((id) => id.startsWith(`${server.name.replace(/[^a-zA-Z0-9_-]/g, "_")}_`)),
        );
        if (!connecting && !unregistered) {
            return;
        }
        if (!connecting) {
            settling ??= Date.now();
            if (Date.now() - settling >= MCP_SETTLE_MS) {
                return;
            }
        }
        await new Promise((resolve) => setTimeout(resolve, MCP_POLL_MS));
    }
}

/**
 * The model's hooks: the one that holds a session's first prompt until the runtime lists its agent's model.
 *
 * The runtime starts with the models of its catalog, and a provider that fetches its own, as GitHub Copilot does once
 * it has loaded, replaces them after: only then is a model listed that the provider alone names, its router `auto`
 * among them. The runtime picks a prompt's model when the prompt goes on, and an agent whose model is not listed then
 * runs on the runtime's default without a word, a model nobody chose. The prompt hook runs before that, and the
 * runtime waits on it. So it waits while the model the session's agent names is not listed, at most `MODEL_WAIT_MS`;
 * then the prompt goes on, as it would have. An agent that names no model waits for nothing. It reads the session's
 * agent, that agent's model, and the listed models' ids, and changes nothing. Later prompts wait for nothing.
 *
 * @param {Context} ctx
 * @returns {Job} The model's hooks.
 */
function listedModel(ctx) {
    let waited = false;
    return {
        prompt: async (event) => {
            if (waited) {
                return;
            }
            waited = true;
            const session = await ctx.session.get({ sessionID: event.sessionID });
            if (session.agent === undefined) {
                return;
            }
            const model = (await ctx.agent.get({ agentID: session.agent })).data.model;
            if (model !== undefined) {
                await untilListed(ctx, model.providerID, model.id);
            }
        },
    };
}

/**
 * Wait until the runtime lists the model `id` of provider `providerID`, or the time is up.
 *
 * @param {Context} ctx
 * @param {string} providerID
 * @param {string} id
 * @returns {Promise<void>}
 */
async function untilListed(ctx, providerID, id) {
    const start = Date.now();
    while (Date.now() - start < MODEL_WAIT_MS) {
        const models = (await ctx.model.list()).data;
        if (models.some((model) => model.providerID === providerID && model.id === id)) {
            return;
        }
        await new Promise((resolve) => setTimeout(resolve, MCP_POLL_MS));
    }
}

/**
 * The reach's hooks: the ones that let a call of the read tool reach exactly the output the runtime saved for the
 * agent's own session, and the files of the operator's skills, where the run's rules ask; and that refuse every other
 * call they ask for.
 *
 * The runtime cuts a long result and names the file it saved the whole output in, under its data directory, beside
 * every other session's, the operator's own and other runs' included; and a skill in the operator's home may keep
 * references and scripts beside its `SKILL.md`. Each is outside the agent's directory. canopy's definitions mark those
 * directories `ask` among their `external_directory` rules, which the runtime refuses when nobody is there to answer,
 * as in every run of canopy's, unless a hook decides first; a directory the rules deny never reaches the hook. So the
 * job decides each such ask (`readable`): it allows one made by a call of the read tool in the same session whose path,
 * resolved as the runtime resolves it, is in the directory asked for, and is either a file the runtime said it saved
 * for that session or one in a skill directory of the operator's home; and denies every other, an edit or a shell
 * command there among them, so no agent writes a skill that steers later runs, and none runs a skill's script.
 *
 * It learns what the runtime saved from the runtime's own events, never from a result's text, which a file or a page
 * the agent read could shape: a cut result's `outputPath`, and the shell each shell command ran in, whose output is
 * saved by the shell's id (`follow`). It reads each call's tool, session, and path before it runs, and forgets the call
 * once it ran.
 *
 * @param {Context} ctx
 * @returns {Job} The reach's hooks.
 */
function reach(ctx) {
    /** @type {Map<string, { tool: string, path: unknown }>} */
    const calls = new Map();
    /** @type {Map<string, Set<string>>} */
    const saved = new Map();
    /** @type {Map<string, Set<string>>} */
    const shells = new Map();
    void follow(ctx, saved, shells);
    return {
        before: async (event) => {
            const input = /** @type {{ path?: unknown } | null} */ (event.input);
            calls.set(callKey(event.sessionID, event.id), { tool: event.tool, path: input?.path });
        },
        after: async (event) => {
            calls.delete(callKey(event.sessionID, event.id));
        },
        evaluate: async (event) => {
            if (event.action !== "external_directory" || event.effect !== "ask") {
                return;
            }
            const source = event.source;
            const call = source?.type === "tool" ? calls.get(callKey(event.sessionID, source.id)) : undefined;
            const session = event.sessionID;
            const isSaved = (/** @type {string} */ path) =>
                saved.get(session)?.has(path) === true || shellSaved(shells.get(session), path);
            if (await readable(call, event.resources, isSaved)) {
                event.effect = "allow";
                return;
            }
            // As the runtime's own refusal opens, so canopy counts it as one (DESIGN §33), then why.
            event.effect = "deny";
            event.message = `Permission denied: external_directory${askedFor(event.resources)}\n${READ_ONLY_THERE}`;
        },
    };
}

/**
 * A call's key among those running: its session's id and its own, as one string.
 *
 * @param {string} session
 * @param {string} id
 * @returns {string}
 */
function callKey(session, id) {
    return `${session}\u0000${id}`;
}

/**
 * Follow the runtime's events for what it saved: each cut result's file, by its session, into `saved`, and each shell
 * a shell command ran in, by its session, into `shells`. It returns when the runtime ends the stream, and on an error.
 *
 * @param {Context} ctx
 * @param {Map<string, Set<string>>} saved
 * @param {Map<string, Set<string>>} shells
 * @returns {Promise<void>}
 */
async function follow(ctx, saved, shells) {
    try {
        const events = ctx.event.subscribe({ types: ["session.tool.success", "session.tool.progress"] });
        for await (const event of events) {
            if (event.type !== "session.tool.success" && event.type !== "session.tool.progress") {
                continue;
            }
            const { sessionID, metadata } = event.data;
            const named = event.type === "session.tool.success" ? metadata?.outputPath : metadata?.shellID;
            if (typeof named === "string" && named !== "") {
                const into = event.type === "session.tool.success" ? saved : shells;
                into.set(sessionID, (into.get(sessionID) ?? new Set()).add(named));
            }
        }
    } catch {
        // With no events, nothing saved is known, and every read of it stays refused.
    }
}

/**
 * Whether `path` is the saved output of a shell command of one of the shells `ids` names.
 *
 * @param {Set<string> | undefined} ids
 * @param {string} path
 * @returns {boolean}
 */
function shellSaved(ids, path) {
    const id = SHELL_OUTPUT.exec(path)?.[1];
    return id !== undefined && ids?.has(id) === true;
}

/**
 * Whether the reach allows `call` the directory `resources` asks for: a call of the read tool whose path, resolved as
 * the runtime resolves it (`resolved`), is in the directory asked for, and is saved output `isSaved` holds or a file in
 * one of the operator's skill directories. A path the job resolves otherwise than the runtime did names another
 * directory than the one asked for, and is refused. A read of saved output the runtime has not yet named waits up to
 * `SAVED_WAIT_MS` for its event.
 *
 * @param {{ tool: string, path: unknown } | undefined} call
 * @param {ReadonlyArray<string>} resources
 * @param {(path: string) => boolean} isSaved
 * @returns {Promise<boolean>}
 */
async function readable(call, resources, isSaved) {
    const path = call?.tool === READ_TOOL && typeof call.path === "string" ? resolved(call.path) : null;
    if (path === null) {
        return false;
    }
    const dir = `${path.slice(0, path.lastIndexOf("/"))}/*`;
    if (resources.length !== 1 || resources[0] !== dir) {
        return false;
    }
    if (inSkills(path)) {
        return true;
    }
    if (!SAVED_DIR.test(dir)) {
        return false;
    }
    const until = Date.now() + SAVED_WAIT_MS;
    while (!isSaved(path)) {
        if (Date.now() >= until) {
            return false;
        }
        await new Promise((resolve) => setTimeout(resolve, SAVED_POLL_MS));
    }
    return true;
}

/**
 * `path` as the read tool resolves it: absolute, from the operator's home for one that opens with `~/`, and from where
 * the agent runs for a relative one, each `.` and empty part dropped and each `..` taking the part before it away; or
 * null for an empty path, one with a control character, one whose `..` would climb past the root, and the root.
 *
 * @param {string} path
 * @returns {string | null}
 */
function resolved(path) {
    if (path === "" || /[\x00-\x1f\x7f]/.test(path)) {
        return null;
    }
    let base = process.cwd();
    let rest = path;
    if (path.startsWith("/")) {
        base = "/";
    } else if (path.startsWith("~/")) {
        const home = homeDir();
        if (home === null) {
            return null;
        }
        base = home;
        rest = path.slice(2);
    }
    /** @type {string[]} */
    const parts = [];
    for (const part of [...base.split("/"), ...rest.split("/")]) {
        if (part === "" || part === ".") {
            continue;
        }
        if (part === "..") {
            if (parts.pop() === undefined) {
                return null;
            }
            continue;
        }
        parts.push(part);
    }
    return parts.length === 0 ? null : `/${parts.join("/")}`;
}

/**
 * Whether `path`, absolute and resolved, is in one of the skill directories of the operator's home, `SKILL_DIRS`.
 *
 * @param {string} path
 * @returns {boolean}
 */
function inSkills(path) {
    const home = homeDir();
    return home !== null && SKILL_DIRS.some((dir) => path.startsWith(`${home}/${dir}/`));
}

/**
 * The operator's home, as `HOME` names it and the runtime expands `~/` to: absolute, with no `.` or `..` part and no
 * trailing `/`; or null when it is unset or not so.
 *
 * @returns {string | null}
 */
function homeDir() {
    const home = process.env["HOME"]?.replace(/\/+$/, "") ?? "";
    const plain =
        home.startsWith("/") &&
        !/[\x00-\x1f\x7f]/.test(home) &&
        home
            .slice(1)
            .split("/")
            .every((part) => part !== "" && part !== "." && part !== "..");
    return plain ? home : null;
}

/**
 * The refusal's hooks: the one that tells an agent why a call was refused, in the reason the runtime tells it.
 *
 * The runtime fails a call its permission rules refuse with a `Permission.BlockedError` inside the call's error, and
 * tells the agent that error's reason, or, with none, `Permission denied:` and the permission alone: not what it asked
 * for, nor that the refusal is meant. An agent told only that tries the same another way, through another command or
 * tool, and spends its run on it. So the job sets the reason to the runtime's own words, the resources the call asked
 * for, and one line of canopy's: that the rules refuse it on purpose, not to try it another way, and to say in the
 * result what remains if the work cannot go on without it. It changes nothing else of the error, so the call stays
 * refused as the runtime refused it, and leaves an error of any other kind, or one already explained, as it is. A rule
 * the repository or the operator set (TRUST_MODEL T7) is explained as canopy's are: the line names the rules the run
 * is under, not whose they are.
 *
 * A shell command refused as leaving the agent's directory may not leave it at all: the runtime checks each path in it
 * from where the command starts, not from where a `cd` earlier in it went, and the directory's job moves only its
 * leading `cd <dir> &&`. So `mkdir -p d && cd d && touch ../x`, or `cd sub; ls ..`, is refused though it stays inside.
 * For a refused command that holds a `cd` past the leading ones, the line says so instead, and how to run it.
 *
 * @returns {Job} The refusal's hooks.
 */
function explain() {
    return {
        after: async (event) => {
            if (event.status !== "error") {
                return;
            }
            const blocked = /** @type {unknown} */ (event.error.error);
            if (blocked === null || typeof blocked !== "object" || !("_tag" in blocked) || blocked._tag !== BLOCKED) {
                return;
            }
            const refused =
                /** @type {{ message?: unknown, permission?: unknown, resources?: unknown, reason?: unknown }} */ (
                    blocked
                );
            const said = typeof refused.message === "string" ? refused.message : "Permission denied.";
            if (said.includes(MARK)) {
                return;
            }
            const permission = typeof refused.permission === "string" ? refused.permission : "";
            const line = permission === "external_directory" && cdsLater(event) ? CD_REFUSED : refusal(permission);
            refused.reason = `${said}${askedFor(refused.resources)}\n${line}`;
        },
    };
}

/**
 * Whether a call is of the shell with a command that holds a `cd` past those it opens with that the directory's job
 * moves: a `cd` the runtime does not follow as it checks the paths after it.
 *
 * @param {AfterEvent} event
 * @returns {boolean}
 */
function cdsLater(event) {
    const input = event.input;
    if (!SHELL_TOOLS.has(event.tool) || input === null || typeof input !== "object") {
        return false;
    }
    const command = /** @type {{ command?: unknown }} */ (input).command;
    return typeof command === "string" && A_CD.test(leadingCds(command).rest);
}

/**
 * What a refused call asked for, as the reason names it: up to `MOST_RESOURCES` of its resources, each on one line and
 * cut at `MOST_RESOURCE` characters, or nothing when it names none but the wildcard an MCP tool's call asks for.
 *
 * @param {unknown} resources
 * @returns {string}
 */
function askedFor(resources) {
    if (!Array.isArray(resources)) {
        return "";
    }
    const named = resources
        .filter((resource) => typeof resource === "string" && resource !== "" && resource !== "*")
        .map((resource) => {
            const line = oneLine(resource);
            return line.length > MOST_RESOURCE ? `${line.slice(0, MOST_RESOURCE)}…` : line;
        });
    if (named.length === 0) {
        return "";
    }
    const more = named.length > MOST_RESOURCES ? `, and ${named.length - MOST_RESOURCES} more` : "";
    return ` (${named
        .slice(0, MOST_RESOURCES)
        .map((resource) => `\`${resource}\``)
        .join(", ")}${more})`;
}

/**
 * canopy's line on a refusal of `permission`: what that permission's refusal means, when it says more, and what every
 * refusal asks of the agent.
 *
 * @param {string} permission
 * @returns {string}
 */
function refusal(permission) {
    const means = REFUSED.get(permission);
    return (
        `${MARK} ${means === undefined ? "" : `${means} `}The rules this run is under refuse it on purpose; it is not` +
        " a fault to fix. Do not try it another way, through another command, a script, or another tool. If your" +
        " work cannot go on without it, finish what you can and say what remains in your result."
    );
}
