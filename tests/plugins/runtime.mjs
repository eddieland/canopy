// A stand-in for the agent runtime, OpenCode, for the tests of the plugin canopy ships for its agent runs (DESIGN §33).
// It loads the plugin as the runtime does, through its `setup`, and hands back the hooks it registered, to be called
// with the events the runtime hands them. Each job's tests import it; it holds no test of its own, so `make
// test-plugin` does not run it.

import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const file = path.join(here, "..", "..", ".agents", "plugins", "canopy.js");

/** The plugin's module, as the runtime imports it. */
export const module = await import(pathToFileURL(file).href);
/** The plugin: the module's default export. */
export const canopy = module.default;

/**
 * Load the plugin as the runtime does, with the run's environment as it is now, and return the hooks it registered.
 *
 * @param {object} [answers] what the runtime answers the plugin when it asks.
 * @param {() => Promise<{ data: object[] }>} [answers.servers] its MCP servers, each with its name and status.
 * @param {() => Promise<object[]>} [answers.tools] its registered tools, each with its id.
 * @param {{ providerID: string, id: string }} [answers.model] the model the session's agent names; none by default.
 * @param {() => Promise<{ data: object[] }>} [answers.models] the models it lists, each with its provider and id.
 * @returns the hook before a session's `prompt` goes on, the one `before` a tool call, the one `after` it, the one as a
 *     session goes `idle`, the one that weighs a permission, `evaluate`, the names of every hook `registered`, sorted,
 *     each message the plugin had the runtime add to a session, `synthetic`, in order, the types of events each
 *     subscription asked for, `subscribed`, `emit`, which sends an event to every subscription and waits until each
 *     has taken it, and `skills`, which lists the skills given it as the runtime does, through every transform the
 *     plugin registered of them, and returns them as they leave.
 */
export async function plugin({
    servers = async () => ({ data: [] }),
    tools = async () => [],
    model = undefined,
    models = async () => ({ data: [] }),
} = {}) {
    /** @type {Record<string, (event?: object) => Promise<void>>} */
    const hooks = {};
    /** @type {object[]} */
    const synthetic = [];
    /** @type {Array<{ types: string[] | undefined, take: (event: object) => Promise<void> }>} */
    const subscriptions = [];
    /** @type {Array<(editor: object) => void>} */
    const transforms = [];
    const hook = (domain) => async (name, callback) => {
        hooks[`${domain}.${name}`] = callback;
        return { dispose: async () => {} };
    };
    await canopy.setup({
        session: {
            hook: hook("session"),
            get: async () => ({ id: "ses_1", agent: "canopy-worker" }),
            synthetic: async (input) => {
                synthetic.push(input);
            },
        },
        agent: { get: async () => ({ data: { id: "canopy-worker", model } }) },
        model: { list: models },
        tool: { hook: hook("tool"), list: tools },
        mcp: { list: servers },
        permission: { hook: hook("permission") },
        event: { subscribe: (options) => subscription(subscriptions, options?.types) },
        skill: {
            transform: async (callback) => {
                transforms.push(callback);
                return { dispose: async () => {} };
            },
        },
    });
    // Each subscription's loop runs to its first wait before the plugin is handed back, as the runtime's would.
    await new Promise((resolve) => setImmediate(resolve));
    const skills = (found) => {
        const entries = new Map(found.map((skill) => [skill.id, structuredClone(skill)]));
        const editor = {
            list: () => [...entries.values()],
            get: (id) => entries.get(id),
            add: (skill) => entries.set(skill.id, skill),
            update: (id, update) => {
                const skill = entries.get(id);
                if (skill !== undefined) {
                    update(skill);
                    skill.id = id;
                }
            },
            remove: (id) => entries.delete(id),
        };
        for (const transform of transforms) {
            transform(editor);
        }
        return [...entries.values()];
    };
    return {
        prompt: hooks["session.prompt"],
        before: hooks["tool.execute.before"],
        after: hooks["tool.execute.after"],
        idle: hooks["session.experimental.idle"],
        evaluate: hooks["permission.evaluate"],
        registered: Object.keys(hooks).sort(),
        synthetic,
        skills,
        subscribed: subscriptions.map((each) => each.types),
        emit: async (event) => {
            for (const each of subscriptions) {
                if (each.types === undefined || each.types.includes(event.type)) {
                    await each.take(event);
                }
            }
        },
    };
}

/**
 * A stream of the runtime's events, as a subscription the plugin asked for hands them: each event `emit` sends it, of
 * the `types` it asked for, in turn, and none after.
 */
function subscription(subscriptions, types) {
    /** @type {Array<{ event: object, taken: () => void }>} */
    const waiting = [];
    /** @type {(() => void) | null} */
    let wake = null;
    subscriptions.push({
        types,
        take: (event) =>
            new Promise((taken) => {
                waiting.push({ event, taken });
                wake?.();
            }),
    });
    return {
        async *[Symbol.asyncIterator]() {
            for (;;) {
                while (waiting.length > 0) {
                    const { event, taken } = waiting.shift();
                    yield event;
                    taken();
                }
                await new Promise((resolve) => {
                    wake = resolve;
                });
                wake = null;
            }
        },
    };
}

/** A prompt of `session`, as the runtime hands the hook before it goes on. */
export function prompted(session = "ses_1") {
    return { sessionID: session, messageID: "msg_1", prompt: { text: "go", files: [] }, delivery: "immediate" };
}

/** A session ending its turn, as the runtime hands the hook before it goes idle. */
export function idled(session = "ses_1") {
    return { sessionID: session, background: [] };
}

/** A call of `tool` in `session` with `input`, as the runtime hands the hook before it. */
export function call(tool = "shell", { session = "ses_1", input = {} } = {}) {
    return { tool, sessionID: session, agent: "canopy-worker", messageID: "msg_1", id: "call_1", input };
}

/** A call that completed with `result`, as the runtime hands the hook after it. */
export function completed(result, { tool, ...options } = {}) {
    return { ...call(tool, options), status: "completed", result };
}

/** A call that failed with `error`, as the runtime hands the hook after it: it has no result. */
export function failed(error = { _tag: "Tool.Error", message: "it failed" }, { tool, ...options } = {}) {
    return { ...call(tool, options), status: "error", error };
}

/** A result with the content an MCP tool returns, one text. */
export function mcp(text = "ok") {
    return { content: [{ type: "text", text }] };
}

/**
 * Run a call that completed with `result` through `after`, and return what the agent is sent of it: each text of its
 * content in order, so canopy's lines, which go first, then the tool's own.
 *
 * @param {(event: object) => Promise<void>} after the plugin's hook after a tool call.
 * @param {object} [of] the call: its `tool`, `session`, and `input`, and its `result`, a tool's output alone unless
 *     given.
 */
export async function sent(after, { result = { output: "ok" }, ...options } = {}) {
    const event = completed(result, options);
    await after(event);
    return texts(event.result);
}

/** The texts the runtime sends the model of `result`: its content's, or, with none, its output. */
export function texts(result) {
    const { content, output } = result;
    if (typeof content === "string") {
        return [content];
    }
    if (Array.isArray(content) && content.length > 0) {
        return content.map((part) => part.text);
    }
    return [typeof output === "string" ? output : JSON.stringify(output)];
}
