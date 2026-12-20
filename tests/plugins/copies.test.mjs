// The copies, the plugin's job that has the runtime read each skill canopy copied for a worker's or planner's run from
// its copy (DESIGN §13), under Node's own test runner: `make test-plugin`.
// It is driven as the agent runtime drives it: loaded with the run's environment, then the skills the runtime found
// listed through the transform it registered. canopy writes the copies, which the test writes as canopy would.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, test } from "node:test";

import { plugin } from "./runtime.mjs";

let copies;

beforeEach(async () => {
    copies = await mkdtemp(path.join(tmpdir(), "copies-"));
    process.env.CANOPY_SKILL_COPIES = copies;
});

afterEach(async () => {
    delete process.env.CANOPY_SKILL_COPIES;
    await rm(copies, { recursive: true, force: true });
});

/** A skill as the runtime found it, in the operator's home. */
function found(id, file = `/home/op/.agents/skills/${id}/SKILL.md`) {
    return { id, name: id, description: `the ${id} skill`, path: file, content: "Run scripts/go.sh." };
}

/** Write canopy's copy of skill `id`. */
async function copied(id) {
    await mkdir(path.join(copies, id), { recursive: true });
    await writeFile(path.join(copies, id, "SKILL.md"), "---\nname: x\n---\nRun scripts/go.sh.\n");
}

test("a skill canopy copied is read from its copy, and one it did not is left where the runtime found it", async () => {
    await copied("open-pr");
    const { skills } = await plugin();
    const listed = skills([found("open-pr"), found("lint")]);
    assert.deepEqual(
        listed.map((skill) => [skill.id, skill.path]),
        [
            ["open-pr", path.join(copies, "open-pr", "SKILL.md")],
            ["lint", "/home/op/.agents/skills/lint/SKILL.md"],
        ],
    );
    // Nothing else of it changes.
    assert.equal(listed[0].content, "Run scripts/go.sh.");
    assert.equal(listed[0].description, "the open-pr skill");
});

test("each time the runtime lists them again, a copied skill is pointed at its copy again", async () => {
    await copied("open-pr");
    const { skills } = await plugin();
    skills([found("open-pr")]);
    assert.equal(skills([found("open-pr")])[0].path, path.join(copies, "open-pr", "SKILL.md"));
});

test("a skill whose name is no path component canopy writes is left as it is", async () => {
    await copied("Open-PR");
    const { skills } = await plugin();
    assert.equal(skills([found("Open-PR")])[0].path, "/home/op/.agents/skills/Open-PR/SKILL.md");
});

test("without the variable, or with one that names no absolute path, no skill is moved", async () => {
    await copied("open-pr");
    delete process.env.CANOPY_SKILL_COPIES;
    assert.equal((await plugin()).skills([found("open-pr")])[0].path, "/home/op/.agents/skills/open-pr/SKILL.md");
    process.env.CANOPY_SKILL_COPIES = "relative/copies";
    assert.equal((await plugin()).skills([found("open-pr")])[0].path, "/home/op/.agents/skills/open-pr/SKILL.md");
});
