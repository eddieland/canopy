// Walks a model's declared paths for the twelve journeys and checks each one ends where the journey says.
//
//   node verify.mjs <file.html> [--shots]
//
// Opens the page by file:// in Chromium at 1720x1000. For each journey it loads the page fresh with ?shot=1 (no HUD,
// no toasts), resets the demo state, performs the steps of window.__PATHS__, and asserts K.journeys[i].done(K).
// Prints a table, writes journeys/<file>.json, and with --shots saves screenshots/<file>-home.jpg and -item.jpg.
// Exits 1 on a step that finds nothing, a journey not done, or any console or page error.
import { createRequire } from 'node:module';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const shots = args.includes('--shots');
const file = args.find((a) => !a.startsWith('--'));
if (!file) {
    console.error('usage: node verify.mjs <file.html> [--shots]');
    process.exit(2);
}
const target = resolve(here, file);
const stem = basename(file, '.html');
const url = (query, hash = '') => `${pathToFileURL(target).href}?${query}${hash}`;

const { chromium } = await loadPlaywright();
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1720, height: 1000 }, deviceScaleFactor: shots ? 2 : 1 });
// The pages ask Google Fonts for IBM Plex; a check must not depend on the network, so serve the fonts from the
// repository's own packages when they are installed, and an empty stylesheet (the system fallbacks) when not.
const fontCss = localFonts();
await context.route(/fonts\.(googleapis|gstatic)\.com/, (route) => route.fulfill({ status: 200, contentType: 'text/css', body: fontCss }));

const errors = [];
const results = {};
let failed = false;
let model = stem;
let sidebar = { top: 0, total: 0 };

async function open(query, hash) {
    const page = await context.newPage();
    page.on('console', (m) => m.type() === 'error' && errors.push(`console: ${m.text()}`));
    page.on('pageerror', (e) => errors.push(`page: ${e.message}`));
    await page.goto(url(query, hash));
    await page.waitForFunction(() => window.K && window.__PATHS__ && document.querySelector('[data-k="main"]')?.children.length);
    await page.evaluate(() => window.K.act.reset(true));
    return page;
}

{
    const page = await open('shot=1');
    const meta = await page.evaluate(() => ({ model: window.K.cfg.name, ids: window.K.journeys.map((j) => j.id), paths: window.__PATHS__, sidebar: { top: [...document.querySelectorAll('[data-k="sidebar"] [data-nav]')].filter((el) => el.getClientRects().length).length, total: document.querySelectorAll('[data-k="sidebar"] [data-nav]').length } }));
    model = meta.model;
    sidebar = meta.sidebar;
    await page.close();

    for (const id of meta.ids) {
        const path = meta.paths[id];
        if (!path) {
            results[id] = { steps: null, concepts: null, ok: false, error: 'no path declared' };
            failed = true;
            continue;
        }
        const run = await open('shot=1');
        let error = null;
        for (const [i, step] of path.steps.entries()) {
            const selector = step.click || step.into;
            try {
                if (step.key) {
                    await run.keyboard.press(step.key);
                } else {
                    const el = run.locator(selector).filter({ visible: true }).first();
                    await el.waitFor({ state: 'visible', timeout: 3000 });
                    if (step.click) await el.click();
                    else await el.fill(step.type);
                }
            } catch {
                error = `step ${i + 1}: nothing visible matches ${selector || step.key}`;
                break;
            }
        }
        let ok = false;
        if (!error) {
            try {
                await run.waitForFunction((jid) => window.K.journeys.find((j) => j.id === jid).done(window.K), id, { timeout: 3000 });
                ok = true;
            } catch {
                error = 'its steps ran, but the journey is not done';
            }
        }
        results[id] = { steps: path.steps.length, concepts: path.concepts.length, ok, ...(error ? { error } : {}), names: path.concepts };
        if (!ok) failed = true;
        await run.close();
    }

    if (shots) {
        mkdirSync(join(here, 'screenshots'), { recursive: true });
        const home = await open('shot=1');
        await home.evaluate(() => document.fonts.ready);
        await home.screenshot({ path: join(here, 'screenshots', `${stem}-home.jpg`), type: 'jpeg', quality: 82 });
        const item = await home.evaluate(() => window.K.href('ticket:ABC-102'));
        await home.goto(url('shot=1', item));
        await home.waitForSelector('[data-k="view"][data-uid="ticket:ABC-102"]');
        await home.screenshot({ path: join(here, 'screenshots', `${stem}-item.jpg`), type: 'jpeg', quality: 82 });
        await home.close();
    }
}
await browser.close();

const total = { steps: 0, concepts: 0 };
console.log(`\n${model}  (${file})   sidebar: ${sidebar.top} entries showing, ${sidebar.total} in all\n`);
console.log('journey  steps  concepts  result');
for (const [id, r] of Object.entries(results)) {
    total.steps += r.steps || 0;
    total.concepts += r.concepts || 0;
    console.log(`${id.padEnd(8)} ${String(r.steps ?? '-').padStart(5)}  ${String(r.concepts ?? '-').padStart(8)}  ${r.ok ? 'ok' : 'FAILED: ' + r.error}${r.ok && r.names ? '   ' + r.names.join(', ') : ''}`);
}
console.log(`${'total'.padEnd(8)} ${String(total.steps).padStart(5)}  ${String(total.concepts).padStart(8)}`);
for (const e of new Set(errors)) console.log('ERROR ' + e);

mkdirSync(join(here, 'journeys'), { recursive: true });
const journeys = Object.fromEntries(Object.entries(results).map(([id, r]) => [id, { steps: r.steps, concepts: r.concepts, ok: r.ok }]));
writeFileSync(join(here, 'journeys', `${stem}.json`), JSON.stringify({ model, sidebar, journeys }, null, 2) + '\n');
process.exit(failed || errors.length ? 1 : 0);

/** Playwright from wherever it is installed: beside this file, globally, or in the web UI's packages. */
async function loadPlaywright() {
    try {
        return await import('playwright');
    } catch {
        const require = createRequire(import.meta.url);
        for (const at of [process.env.PLAYWRIGHT_PATH, '/opt/node22/lib/node_modules/playwright', resolve(here, '../../../ui/node_modules/playwright'), resolve(here, '../../../ui/node_modules/@playwright/test')]) {
            if (at && existsSync(at)) return require(at);
        }
        throw new Error('Playwright is not installed: set PLAYWRIGHT_PATH to its package directory.');
    }
}

function localFonts() {
    const modules = resolve(here, '../../../ui/node_modules');
    const faces = [
        ['IBM Plex Sans', '400 600', '@fontsource-variable/ibm-plex-sans/files/ibm-plex-sans-latin-wght-normal.woff2'],
        ['IBM Plex Mono', '400', '@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-400-normal.woff2'],
        ['IBM Plex Mono', '500', '@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-500-normal.woff2'],
        ['IBM Plex Mono', '600', '@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-600-normal.woff2'],
    ];
    return faces
        .filter(([, , path]) => existsSync(join(modules, path)))
        .map(([family, weight, path]) => `@font-face{font-family:'${family}';font-weight:${weight};font-style:normal;src:url(data:font/woff2;base64,${readFileSync(join(modules, path)).toString('base64')}) format('woff2')}`)
        .join('\n');
}
