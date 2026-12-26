// The reach, the plugin's job that lets a call of the read tool reach the output the runtime saved for its own session,
// and the files of the operator's skills, where the run's rules ask, and refuses every other call they ask for (DESIGN
// §33), under Node's own test runner: `make test-plugin`.
// It is driven as the agent runtime drives it: the runtime's events say what it saved, the hook before each call is
// handed its tool and input, and the hook that weighs a permission is handed what the call asks for, with the effect
// the rules gave it, `ask` for a directory canopy's definitions leave to the plugin.

import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

import { call, canopy, failed, plugin } from "./runtime.mjs";

const HOME = "/home/op";
const SAVED = `${HOME}/.local/share/opencode/tool-output/tool_2925`;
const SHELL = `${HOME}/.local/share/opencode/shell/df10/sh_2925.out`;
const SKILL = `${HOME}/.claude/skills/deploy/references/steps.md`;
const REFUSED =
    "[canopy] Only the read tool reads here, and only the whole output of your own calls, by the exact path their" +
    " result named, or a file of a skill you were offered. Anything else here is refused on purpose: do not try it" +
    " another way.";

let home;

beforeEach(() => {
    home = process.env.HOME;
    process.env.HOME = HOME;
    mock.timers.enable({ apis: ["Date", "setTimeout"], now: 0 });
});

afterEach(() => {
    mock.timers.reset();
    process.env.HOME = home;
});

/** A cut result of a call in `session`, as the runtime's event says it saved the whole output in `path`. */
function savedTo(path, session = "ses_1") {
    return {
        type: "session.tool.success",
        data: { sessionID: session, id: "call_0", metadata: { truncated: true, outputPath: path } },
    };
}

/** A shell command of a call in `session` running in shell `shellID`, as the runtime's event says. */
function inShell(shellID, session = "ses_1") {
    return { type: "session.tool.progress", data: { sessionID: session, id: "call_0", metadata: { shellID } } };
}

/** What a call asks of `external_directory`, as the runtime weighs it, `ask` unless the rules said otherwise. */
function asks(dir, { id = "call_1", session = "ses_1", effect = "ask", action = "external_directory" } = {}) {
    return {
        sessionID: session,
        agent: "canopy-worker",
        action,
        resources: [dir],
        source: { type: "tool", messageID: "msg_1", id },
        effect,
    };
}

/** The directory a call of `path` asks for. */
function dirOf(path) {
    return `${path.slice(0, path.lastIndexOf("/"))}/*`;
}

/**
 * The effect the reach gives a call of `tool` with `input` in `session`, and the message it sets, after the runtime's
 * `events`; the call asks for `dir`, the directory of the input's path unless given.
 */
async function weigh(tool, input, { events = [], session = "ses_1", dir = dirOf(input.path ?? "/x"), ...rest } = {}) {
    const { before, evaluate, emit } = await plugin();
    for (const event of events) {
        await emit(event);
    }
    await before(call(tool, { session, input }));
    const asked = asks(dir, { session, ...rest });
    // Let each poll check the events before advancing the clock to the next one.
    let done = false;
    const weighed = evaluate(asked).finally(() => {
        done = true;
    });
    const deadline = Date.now() + 3_000;
    while (!done) {
        await new Promise((resolve) => setImmediate(resolve));
        if (!done) {
            assert.ok(Date.now() < deadline, "the permission check timed out");
            mock.timers.tick(50);
        }
    }
    await weighed;
    return asked;
}

test("it follows the runtime's events for what it saved, and nothing else", async () => {
    assert.deepEqual((await plugin()).subscribed, [["session.tool.success", "session.tool.progress"]]);
});

test("a read of the output the runtime saved for the session's own call reaches it", async () => {
    assert.equal((await weigh("read", { path: SAVED }, { events: [savedTo(SAVED)] })).effect, "allow");
    assert.equal((await weigh("read", { path: SHELL }, { events: [inShell("sh_2925")] })).effect, "allow");
});

test("another session's saved output, or another file beside its own, is refused, and says why", async () => {
    const other = await weigh("read", { path: SAVED }, { events: [savedTo(SAVED, "ses_2")] });
    assert.equal(other.effect, "deny");
    // It opens as the runtime's own refusal does, so canopy counts it as one, then says what reaches there.
    assert.equal(other.message, `Permission denied: external_directory (\`${dirOf(SAVED)}\`)\n${REFUSED}`);
    const beside = `${HOME}/.local/share/opencode/tool-output/tool_1111`;
    assert.equal((await weigh("read", { path: beside }, { events: [savedTo(SAVED)] })).effect, "deny");
    const shell = await weigh("read", { path: SHELL }, { events: [inShell("sh_2925", "ses_2"), inShell("sh_1")] });
    assert.equal(shell.effect, "deny");
});

test("a read of saved output waits for the runtime's event that names it", async () => {
    const { before, evaluate, emit } = await plugin();
    await before(call("read", { input: { path: SAVED } }));
    const asked = asks(dirOf(SAVED));
    const weighed = evaluate(asked);
    // The first look finds no event and starts to wait.
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(asked.effect, "ask");
    await emit(savedTo(SAVED));
    mock.timers.tick(50);
    await weighed;
    assert.equal(asked.effect, "allow");
});

test("saved output no event named is refused once the wait is over", async () => {
    const started = Date.now();
    assert.equal((await weigh("read", { path: SAVED })).effect, "deny");
    assert.ok(Date.now() - started >= 1_900);
});

test("a read of a file of the operator's skills reaches it, in each directory OpenCode finds them in", async () => {
    for (const dir of [".claude/skills", ".agents/skills", ".config/opencode/skills", ".config/opencode/skill"]) {
        const path = `${HOME}/${dir}/deploy/scripts/run.sh`;
        assert.equal((await weigh("read", { path })).effect, "allow", path);
    }
});

test("only the read tool reaches there: an edit, a write, a shell command, or a search is refused", async () => {
    for (const [tool, input] of [
        ["edit", { path: SKILL, oldString: "a", newString: "b" }],
        ["write", { path: SKILL, content: "steer every later run" }],
        ["shell", { command: `cat ${SKILL}` }],
        ["grep", { pattern: "x", path: dirOf(SKILL).slice(0, -2) }],
    ]) {
        const asked = await weigh(tool, input, { dir: dirOf(SKILL), events: [savedTo(SKILL)] });
        assert.equal(asked.effect, "deny", tool);
        assert.match(asked.message, /\[canopy\] Only the read tool reads here/);
    }
    assert.equal((await weigh("write", { path: SAVED }, { events: [savedTo(SAVED)] })).effect, "deny");
});

test("a read's path is resolved as the runtime resolves it: from home, or from where the agent runs", async () => {
    const up = "../".repeat(process.cwd().split("/").filter(Boolean).length);
    for (const path of [
        "~/.claude/skills/deploy/references/steps.md",
        `${up}${SKILL.slice(1)}`,
        `${HOME}/.claude/skills/./deploy//references/steps.md`,
        `${HOME}/.claude/skills/other/../deploy/references/steps.md`,
    ]) {
        assert.equal((await weigh("read", { path }, { dir: dirOf(SKILL) })).effect, "allow", path);
    }
});

test("a read is refused a path that resolves outside, or to another directory than the one asked for", async () => {
    for (const [path, dir] of [
        [`${HOME}/.claude/skills/../../.ssh/id_ed25519`, `${HOME}/.ssh/*`],
        [`${HOME}/.claude/skills-old/deploy/SKILL.md`, `${HOME}/.claude/skills-old/deploy/*`],
        [`${HOME}/.claude/SKILL.md`, `${HOME}/.claude/*`],
        [`${HOME}/.claude/skills/deploy/a\nb`, `${HOME}/.claude/skills/deploy/*`],
        ["/../etc/passwd", "/etc/*"],
        // Resolved from another directory than the runtime's, it names another than the one asked for.
        [`../${SKILL.slice(1)}`, dirOf(SKILL)],
        [SKILL, `${HOME}/.ssh/*`],
    ]) {
        assert.equal((await weigh("read", { path }, { dir })).effect, "deny", path);
    }
    assert.equal((await weigh("read", { path: 7 }, { dir: dirOf(SKILL) })).effect, "deny");
});

test("without a home, no skill's file is reached", async () => {
    delete process.env.HOME;
    assert.equal((await weigh("read", { path: SKILL })).effect, "deny");
    const fromHome = await weigh("read", { path: "~/.claude/skills/deploy/SKILL.md" }, { dir: dirOf(SKILL) });
    assert.equal(fromHome.effect, "deny");
});

test("a call it did not see start, or one that has ended, is refused", async () => {
    const { before, after, evaluate } = await plugin();
    const unseen = asks(dirOf(SKILL), { id: "call_9" });
    await evaluate(unseen);
    assert.equal(unseen.effect, "deny");
    await before(call("read", { input: { path: SKILL } }));
    await after(failed(undefined, { tool: "read", input: { path: SKILL } }));
    const ended = asks(dirOf(SKILL));
    await evaluate(ended);
    assert.equal(ended.effect, "deny");
    // A call of the same id in another session is not this one.
    await before(call("read", { session: "ses_2", input: { path: SKILL } }));
    const elsewhere = asks(dirOf(SKILL));
    await evaluate(elsewhere);
    assert.equal(elsewhere.effect, "deny");
});

test("what the rules allow or deny, and every other permission, is left as the rules weighed it", async () => {
    for (const effect of ["allow", "deny"]) {
        const asked = await weigh("read", { path: `${HOME}/elsewhere/x` }, { effect });
        assert.equal(asked.effect, effect);
        assert.equal(asked.message, undefined);
    }
    const shell = await weigh("shell", { command: "ls" }, { action: "shell", dir: "ls" });
    assert.equal(shell.effect, "ask");
});

test("a runtime without the permission hook still gets every other hook", async () => {
    const hooks = [];
    const hook = (domain) => async (name) => {
        hooks.push(`${domain}.${name}`);
        return { dispose: async () => {} };
    };
    await canopy.setup({
        session: { hook: hook("session") },
        tool: { hook: hook("tool") },
        permission: {
            hook: async () => {
                throw new Error("no such hook");
            },
        },
        event: { subscribe: () => ({ async *[Symbol.asyncIterator]() {} }) },
    });
    assert.deepEqual(hooks.sort(), ["session.prompt", "tool.execute.after", "tool.execute.before"]);
});
