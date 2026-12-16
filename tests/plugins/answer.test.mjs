// The answer, the plugin's job that tells a worker, planner, or reviewer the operator's answer to the question it asks
// (DESIGN §41), under Node's own test runner: `make test-plugin`.
// It is driven as the agent runtime drives it: loaded with the run's environment, then its hook called after each tool
// call with the call's event, whose result the hook replaces when a job adds a line to it, and its hook as a session
// ends its turn. canopy writes the answer to a file in the run's answers directory, which the test writes as canopy
// would.

import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { afterEach, beforeEach, test } from "node:test";
import path from "node:path";

import { failed, idled, mcp, plugin, sent } from "./runtime.mjs";

const ASK = "Keep the old endpoint for the mobile app, or remove it?";
const TOLD_B =
    `[canopy] The operator answers your question "${ASK}": B, remove it now. Go on with it, and drop the question` +
    " from your next update.";
const WOKEN_B =
    `${TOLD_B} You had ended your turn while it waited: if the answer changes what you did, change that now, then` +
    " report your result again as the last thing you do.";
/** canopy's `status` tool, as the runtime names a call of it. */
const STATUS = "canopy_run_status";

let answers;

beforeEach(async () => {
    delete process.env.CANOPY_DEADLINE;
    delete process.env.CANOPY_QUESTION_HOLD;
    answers = await mkdtemp(path.join(tmpdir(), "answers-"));
    process.env.CANOPY_RUN_ID = "7";
    process.env.CANOPY_ANSWERS = answers;
});

afterEach(async () => {
    delete process.env.CANOPY_RUN_ID;
    delete process.env.CANOPY_ANSWERS;
    await rm(answers, { recursive: true, force: true });
});

/** Write the operator's answer as canopy writes it. */
async function answered(letter, option, ask = ASK) {
    const data = { asked: "2026-10-29T10:00:00.000Z", ask, letter, option };
    await writeFile(path.join(answers, "answer.json"), JSON.stringify(data) + "\n");
}

test("no answer yet tells nothing", async () => {
    const { after } = await plugin();
    assert.deepEqual(await sent(after), ["ok"]);
});

test("an answer is told once, first in the result's content, and a new one again", async () => {
    const { after } = await plugin();
    await answered("B", "remove it now");
    assert.deepEqual(await sent(after, { result: { output: "line\n" } }), [TOLD_B, "line\n"]);
    assert.deepEqual(await sent(after), ["ok"]);
    // Another session in the run hears it too, once.
    assert.deepEqual(await sent(after, { session: "ses_2", result: mcp("from the server") }), [
        TOLD_B,
        "from the server",
    ]);
    // The operator changes their mind.
    await answered("A", "keep it, deprecated");
    assert.match((await sent(after))[0], /: A, keep it, deprecated\. Go on with it/);
});

test("a failed call, with no result to tell, leaves the answer for the next", async () => {
    const { after } = await plugin();
    await answered("B", "remove it now");
    await after(failed());
    assert.deepEqual(await sent(after), [TOLD_B, "ok"]);
});

test("a file that is no answer of canopy's tells nothing", async () => {
    const { after } = await plugin();
    for (const text of ["not json", "null", '{"ask": "a", "letter": "F", "option": "o"}', '{"letter": "A"}']) {
        await writeFile(path.join(answers, "answer.json"), text);
        assert.deepEqual(await sent(after), ["ok"]);
    }
    await writeFile(path.join(answers, "answer.json"), "x".repeat(5000));
    assert.deepEqual(await sent(after), ["ok"]);
});

test("a run whose progress asks nothing, or that names no answers directory, is told no answer", async () => {
    await answered("B", "remove it now");
    // A chore's run keeps no progress; a task's keeps it but asks nothing.
    for (const run of ["chore-3", "task-3"]) {
        process.env.CANOPY_RUN_ID = run;
        assert.deepEqual(await sent((await plugin()).after), ["ok"], run);
    }
    process.env.CANOPY_RUN_ID = "review-7";
    delete process.env.CANOPY_ANSWERS;
    assert.deepEqual(await sent((await plugin()).after), ["ok"]);
    process.env.CANOPY_ANSWERS = "relative/dir";
    assert.deepEqual(await sent((await plugin()).after), ["ok"]);
});

/** A `status` call that asks `ask`, or nothing with null, run through `after` in `session`. */
async function asks(after, ask = ASK, session = "ses_1") {
    const question = ask === null ? null : { ask, options: ["keep it, deprecated", "remove it now"], recommend: "A" };
    return sent(after, { tool: STATUS, session, input: { summary: "s", now: "n", question } });
}

test("a run that holds nothing has no hook as a session ends its turn", async () => {
    const { idle, registered } = await plugin();
    assert.equal(idle, undefined);
    assert.ok(!registered.includes("session.experimental.idle"));
    process.env.CANOPY_QUESTION_HOLD = "0";
    assert.equal((await plugin()).idle, undefined);
});

test("a session that ends its turn while its question waits is woken by the answer", { timeout: 10_000 }, async () => {
    process.env.CANOPY_QUESTION_HOLD = "1";
    const { after, idle, synthetic } = await plugin();
    await asks(after);
    const ending = idle(idled());
    setTimeout(() => answered("B", "remove it now"), 100);
    await ending;
    assert.deepEqual(synthetic, [{ sessionID: "ses_1", text: WOKEN_B, resume: true }]);
    // Told now, it is neither told again on a call nor held as it ends its turn again.
    assert.deepEqual(await sent(after), ["ok"]);
    await idle(idled());
    assert.equal(synthetic.length, 1);
});

test("a hold with no answer lets the session go idle, waking nothing", { timeout: 10_000 }, async () => {
    process.env.CANOPY_QUESTION_HOLD = "1";
    const { after, idle, synthetic } = await plugin();
    await asks(after);
    // The answer to another question is not this one's.
    await answered("A", "yes", "Another question?");
    assert.match((await sent(after))[0], /Another question\?/);
    await idle(idled());
    assert.deepEqual(synthetic, []);
});

test("a session told its answer, or asking nothing, is not held", { timeout: 5_000 }, async () => {
    process.env.CANOPY_QUESTION_HOLD = "600";
    const { after, idle, synthetic } = await plugin();
    await answered("B", "remove it now");
    assert.deepEqual(await asks(after), [TOLD_B, "ok"]);
    await idle(idled());
    // Another session never asked; the first drops its question.
    await idle(idled("ses_2"));
    await asks(after, null);
    await idle(idled());
    assert.deepEqual(synthetic, []);
});

test("an answer already there as the session ends its turn wakes it at once", { timeout: 5_000 }, async () => {
    process.env.CANOPY_QUESTION_HOLD = "600";
    const { after, idle, synthetic } = await plugin();
    await asks(after, `  ${ASK}\n`);
    await answered("B", "remove it now");
    await idle(idled());
    assert.deepEqual(synthetic, [{ sessionID: "ses_1", text: WOKEN_B, resume: true }]);
});

test("a hold ends where the clock starts to warn", { timeout: 5_000 }, async () => {
    process.env.CANOPY_QUESTION_HOLD = "600";
    // Two seconds left as it loads: the clock warns in their last fifth, so the hold ends long before its ten minutes.
    process.env.CANOPY_DEADLINE = String(Math.floor(Date.now() / 1000) + 2);
    const { after, idle, synthetic } = await plugin();
    await asks(after);
    await idle(idled());
    assert.deepEqual(synthetic, []);
});
