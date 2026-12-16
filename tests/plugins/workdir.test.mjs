// The directory, the fourth job of the plugin canopy ships for its agent runs (DESIGN §33), under Node's own test
// runner: `make test-plugin`.
// It is driven as the agent runtime drives it: its hook called before each tool call with the call's event, whose
// input the hook changes in place, since the runtime runs the tool with the input it handed the hook.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";

import { call, plugin } from "./runtime.mjs";

/** Hand the hook a call of `tool` with `input`, as the runtime does, and return the input it runs with. */
async function before(input, tool = "shell") {
    await (await plugin()).before(call(tool, { input }));
    return input;
}

test("a leading cd becomes the call's working directory, so the rest is checked from where it runs", async () => {
    assert.deepEqual(await before({ command: "cd app && cd ../lib" }), { command: "cd ../lib", workdir: "app" });
    assert.deepEqual(await before({ command: "  cd src/pkg&&\n  cat ../../README.md", description: "d" }), {
        command: "cat ../../README.md",
        description: "d",
        workdir: "src/pkg",
    });
});

test("each leading cd joins the one before it, onto the working directory the call names", async () => {
    const input = { command: "cd a && cd 'b c' && cd \"d\" && make test", workdir: "repo/" };
    assert.deepEqual(await before(input), { command: "make test", workdir: "repo/a/b c/d" });
    assert.deepEqual(await before({ command: "cd a && cd /abs && ls" }), { command: "ls", workdir: "/abs" });
});

test("a cd out of the directory moves as any other, so the runtime still refuses it", async () => {
    assert.deepEqual(await before({ command: "cd ../.. && git status" }), { command: "git status", workdir: "../.." });
});

test("a call of the shell tool under its other name is moved too", async () => {
    assert.deepEqual(await before({ command: "cd app && ls" }, "bash"), { command: "ls", workdir: "app" });
});

test("a command the shell would read otherwise is left as it is", async () => {
    const kept = [
        "cd app",
        "cd app && ",
        "cd app; ls",
        "cd app || ls",
        "cd - && ls",
        "cd ~/app && ls",
        "cd -P app && ls",
        "cd $HOME && ls",
        'cd "$DIR" && ls',
        'cd "a\\b" && ls',
        "cd '' && ls",
        "cd a*b && ls",
        "ls && cd app && ls",
        "cdx app && ls",
    ];
    for (const command of kept) {
        assert.deepEqual(await before({ command }), { command }, command);
    }
});

test("a call of another tool, or with no command it can read, is left as it is", async () => {
    assert.deepEqual(await before({ command: "cd app && ls" }, "read"), { command: "cd app && ls" });
    assert.deepEqual(await before({ command: ["cd", "app"] }), { command: ["cd", "app"] });
    const hooks = await plugin();
    await assert.doesNotReject(hooks.before(undefined));
    await assert.doesNotReject(hooks.before(call("shell", { input: null })));
    await assert.doesNotReject(hooks.before({ ...call("shell"), input: undefined }));
});

/** Run `body` in a new empty directory, as the agent runs in its own, and remove it after. */
async function inRepo(body) {
    const repo = await mkdtemp(path.join(tmpdir(), "canopy-workdir-"));
    const was = process.cwd();
    process.chdir(repo);
    try {
        await body(process.cwd());
    } finally {
        process.chdir(was);
        await rm(repo, { recursive: true, force: true });
    }
}

test("a mkdir -p of a directory already there is dropped, so the cd after it moves", async () => {
    await inRepo(async (repo) => {
        await mkdir(path.join("d", "e"), { recursive: true });
        assert.deepEqual(await before({ command: "mkdir -p d && cd d && true; cd .." }), {
            command: "true; cd ..",
            workdir: "d",
        });
        assert.deepEqual(await before({ command: "mkdir -p 'd' &&\ncd d && cd e && ls", workdir: `${repo}/` }), {
            command: "ls",
            workdir: `${repo}/d/e`,
        });
        assert.deepEqual(await before({ command: `mkdir -p ${repo}/d && cd ${repo}/d && ls` }), {
            command: "ls",
            workdir: `${repo}/d`,
        });
        assert.deepEqual(await before({ command: "mkdir -p e && cd e && ls", workdir: "d" }), {
            command: "ls",
            workdir: "d/e",
        });
    });
});

test("a mkdir -p the call needs, or that the cd does not follow, stays in the command", async () => {
    await inRepo(async () => {
        await mkdir("d");
        await mkdir("-p");
        await writeFile("f", "");
        const kept = [
            "mkdir -p new && cd new && ls",
            "mkdir -p f && cd f && ls",
            "mkdir -p d && cd other && ls",
            "mkdir -p d && cd d",
            "mkdir -p d && ls && cd d && ls",
            "mkdir -p d; cd d && ls",
            "mkdir d && cd d && ls",
            "mkdir -p d e && cd d && ls",
            "mkdir -p $DIR && cd d && ls",
            "mkdir -p '-p' && cd '-p' && ls",
        ];
        for (const command of kept) {
            assert.deepEqual(await before({ command }), { command }, command);
        }
    });
});

test("a mkdir -p is looked up only inside where the agent runs, so one outside stays in the command", async () => {
    const outside = await mkdtemp(path.join(tmpdir(), "canopy-outside-"));
    try {
        await mkdir(path.join(outside, "d"));
        await inRepo(async () => {
            await mkdir("d");
            const kept = [
                { command: `mkdir -p ${outside}/d && cd ${outside}/d && ls` },
                { command: "mkdir -p d && cd d && ls", workdir: outside },
                { command: "mkdir -p ../d && cd ../d && ls" },
                { command: "mkdir -p d/../d && cd d/../d && ls" },
            ];
            for (const input of kept) {
                assert.deepEqual(await before({ ...input }), input, input.command);
            }
        });
    } finally {
        await rm(outside, { recursive: true, force: true });
    }
});
