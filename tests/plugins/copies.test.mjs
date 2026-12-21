// The copies, the plugin's job that has a call of the skill tool name canopy's copy of the skill as its directory in a
// worker's or planner's run (DESIGN §13), under Node's own test runner: `make test-plugin`.
// It is driven as the agent runtime drives it: loaded with the run's environment, then its hook called after each tool
// call with the call's event, whose result the hook replaces when a job changes its content. canopy writes the copies,
// which the test writes as canopy would.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, test } from "node:test";

import { plugin, sent } from "./runtime.mjs";

let copies;

beforeEach(async () => {
    copies = await mkdtemp(path.join(tmpdir(), "copies-"));
    process.env.CANOPY_SKILL_COPIES = copies;
});

afterEach(async () => {
    delete process.env.CANOPY_SKILL_COPIES;
    await rm(copies, { recursive: true, force: true });
});

/** The skill tool's result for a skill found in `dir`, as OpenCode 2.6.1 writes it. */
function loaded(dir, name = path.basename(dir)) {
    return [
        `<skill_content name="${name}">`,
        `# Skill: ${name}`,
        "",
        "Run scripts/go.sh.",
        "",
        `Base directory for this skill: ${dir}`,
        "Relative paths in this skill (e.g., scripts/, reference/) are relative to this base directory.",
        "Note: file list is sampled.",
        "",
        "<skill_files>",
        `<file>${dir}/scripts/go.sh</file>`,
        "</skill_files>",
        "</skill_content>",
    ].join("\n");
}

/** Write canopy's copy of skill `id`. */
async function copied(id) {
    await mkdir(path.join(copies, id), { recursive: true });
    await writeFile(path.join(copies, id, "SKILL.md"), "---\nname: x\n---\nRun scripts/go.sh.\n");
}

test("a skill canopy copied is named by its copy, its directory and each file the result lists", async () => {
    await copied("open-pr");
    const { after } = await plugin();
    const [text] = await sent(after, { tool: "skill", result: { output: loaded("/home/op/.agents/skills/open-pr") } });
    assert.equal(text, loaded(path.join(copies, "open-pr"), "open-pr"));
});

test("canopy's own skill, from its read-only snapshot, is named by its copy too", async () => {
    await copied("tracker-jira");
    const { after } = await plugin();
    const found = "/state/runtime/abc123/skills/tracker-jira";
    const [text] = await sent(after, { tool: "skill", result: { output: loaded(found) } });
    assert.equal(text, loaded(path.join(copies, "tracker-jira")));
});

test("a skill with no copy, or a result of another tool, is left as the runtime wrote it", async () => {
    await copied("open-pr");
    const { after } = await plugin();
    const lint = loaded("/home/op/.agents/skills/lint");
    assert.deepEqual(await sent(after, { tool: "skill", result: { output: lint } }), [lint]);
    const other = loaded("/home/op/.agents/skills/open-pr");
    assert.deepEqual(await sent(after, { tool: "read", result: { output: other } }), [other]);
});

test("a directory whose name is no path component canopy writes is left as it is", async () => {
    await copied("Open-PR");
    const { after } = await plugin();
    const found = loaded("/home/op/.agents/skills/Open-PR");
    assert.deepEqual(await sent(after, { tool: "skill", result: { output: found } }), [found]);
});

test("without the variable, or with one that names no absolute path, no result changes", async () => {
    await copied("open-pr");
    const found = loaded("/home/op/.agents/skills/open-pr");
    delete process.env.CANOPY_SKILL_COPIES;
    assert.deepEqual(await sent((await plugin()).after, { tool: "skill", result: { output: found } }), [found]);
    process.env.CANOPY_SKILL_COPIES = "relative/copies";
    assert.deepEqual(await sent((await plugin()).after, { tool: "skill", result: { output: found } }), [found]);
});
