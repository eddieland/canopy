/* kit.js: what every prototype of the 2026-12-23 nouns study shares. Sets window.K; needs demo-data.js first.
   No dependencies, no build step. The API is in KIT.md. Sections:
     1 helpers            2 session state        3 the model (items, attention, runs, events)
     4 actions            5 configure, router    6 ui pieces            7 detail parts
     8 views              9 palette              10 journeys and the HUD */
(function () {
'use strict';
const D = window.DEMO;
if (!D) throw new Error('kit.js: load demo-data.js before kit.js');
const K = (window.K = {});
const NOW = Date.parse(D.now);
K.now = NOW;

// ---------------------------------------------------------------------------------------------------------------
// 1. Helpers: the DOM helper, formatting, and text from the journal (always set as text, never as HTML).
// ---------------------------------------------------------------------------------------------------------------
const SVG_NS = 'http://www.w3.org/2000/svg';
const SVG_TAGS = new Set(['svg', 'path', 'circle', 'rect', 'line', 'polyline', 'g', 'text']);

/** Make an element. `attrs` are attributes, but `class`, `text`, and `on*` listeners; children nest and skip nulls. */
function h(tag, attrs, ...children) {
    const el = SVG_TAGS.has(tag) ? document.createElementNS(SVG_NS, tag) : document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
        if (v == null || v === false) continue;
        if (k === 'text') el.textContent = String(v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
        else el.setAttribute(k, v === true ? '' : String(v));
    }
    add(el, children);
    return el;
}
function add(el, children) {
    for (const c of children.flat(Infinity)) {
        if (c == null || c === false || c === '') continue;
        el.append(c.nodeType ? c : document.createTextNode(String(c)));
    }
    return el;
}
K.h = h;

const pad = (n) => String(n).padStart(2, '0');
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
K.fmt = {
    /** How long ago, against the demo's now: `now`, `12m`, `3h`, `2d`, `5w`, `4mo`. */
    age(iso) {
        if (!iso) return '';
        const s = (NOW - Date.parse(iso)) / 1000;
        if (s < 60) return 'now';
        if (s < 3600) return Math.floor(s / 60) + 'm';
        if (s < 86400) return Math.floor(s / 3600) + 'h';
        if (s < 14 * 86400) return Math.floor(s / 86400) + 'd';
        if (s < 70 * 86400) return Math.floor(s / (7 * 86400)) + 'w';
        return Math.floor(s / (30 * 86400)) + 'mo';
    },
    /** How long until, for what is due: `in 1h 20m`, `in 3d`, or `due` once past. */
    until(iso) {
        if (!iso) return '';
        const s = (Date.parse(iso) - NOW) / 1000;
        if (s <= 0) return 'due';
        if (s < 3600) return 'in ' + Math.ceil(s / 60) + 'm';
        if (s < 86400) return 'in ' + Math.floor(s / 3600) + 'h ' + pad(Math.floor((s % 3600) / 60)) + 'm';
        return 'in ' + Math.round(s / 86400) + 'd';
    },
    usd(n) {
        return n == null || Number.isNaN(Number(n)) ? '—' : '$' + Number(n).toFixed(2);
    },
    /** A time of day when it is the demo's today (UTC), else the date and the time. */
    time(iso) {
        if (!iso) return '';
        const d = new Date(iso);
        const n = new Date(NOW);
        const hm = pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes());
        if (d.getTime() > NOW) return 'just now';
        if (d.toISOString().slice(0, 10) === n.toISOString().slice(0, 10)) return hm;
        return MONTHS[d.getUTCMonth()] + ' ' + d.getUTCDate() + ' ' + hm;
    },
    dur(from, to) {
        if (!from) return '';
        const s = ((to ? Date.parse(to) : NOW) - Date.parse(from)) / 1000;
        if (s < 3600) return Math.max(1, Math.round(s / 60)) + 'm';
        return Math.floor(s / 3600) + 'h ' + pad(Math.round((s % 3600) / 60)) + 'm';
    },
};
const fmt = K.fmt;

const PR_URL = /https:\/\/github\.com\/[\w.-]+\/([\w.-]+)\/pull\/(\d+)(?:#[\w-]+)?/g;
/** A string with its GitHub PR links said short, `web#88`. */
const short = (text) => String(text ?? '').replace(PR_URL, '$1#$2');
/** The first line of a text, cut to `max` characters. */
function firstLine(text, max = 140) {
    const line = short(text).split('\n').find((l) => l.trim() !== '') || '';
    return line.length > max ? line.slice(0, max - 1).trimEnd() + '…' : line;
}
/** The first sentence of what the operator wrote: a task's or an epic's title. */
function firstSentence(text) {
    const line = String(text ?? '').split('\n')[0].trim();
    const m = /^(.{12,}?[.?!])(\s|$)/.exec(line);
    return firstLine(m ? m[1] : line, 96).replace(/\.$/, '');
}
/** Journal text as nodes: text stays text, a `code span` becomes a <code>, PR links are said short. */
function rich(text) {
    const frag = document.createDocumentFragment();
    for (const piece of short(text).split(/(`[^`\n]+`)/)) {
        if (piece.length > 2 && piece.startsWith('`') && piece.endsWith('`')) frag.append(h('code', { text: piece.slice(1, -1) }));
        else if (piece) frag.append(document.createTextNode(piece));
    }
    return frag;
}
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : '');
const sum = (xs) => xs.reduce((a, b) => a + (Number(b) || 0), 0);
function groupBy(xs, key) {
    const m = new Map();
    for (const x of xs) {
        const k = key(x);
        if (!m.has(k)) m.set(k, []);
        m.get(k).push(x);
    }
    return m;
}
K.enc = (uid) => encodeURIComponent(uid).replace(/%3A/g, ':');
K.short = short;
K.rich = rich;

// ---------------------------------------------------------------------------------------------------------------
// 2. Session state: what the operator did in this tab. In memory and sessionStorage, one per prototype file.
// ---------------------------------------------------------------------------------------------------------------
const STORE = 'canopy-nouns-study:' + location.pathname;
const blank = () => ({ resolved: {}, published: {}, promoted: {}, rejected: {}, filed: [], submitted: [], advice: [], seq: 0 });
let S = blank();
try {
    S = Object.assign(blank(), JSON.parse(sessionStorage.getItem(STORE) || '{}'));
} catch {
    S = blank();
}
function save() {
    try {
        sessionStorage.setItem(STORE, JSON.stringify(S));
    } catch {
        /* a file:// page may refuse storage: the state then lives in memory alone */
    }
}
/** A time for something the operator just did: after the demo's now, in the order done. */
const stamp = () => new Date(NOW + 1000 * ++S.seq).toISOString();

// ---------------------------------------------------------------------------------------------------------------
// 3. The model: every noun of the journal in a few shapes, rebuilt from DEMO and the session after each action.
// ---------------------------------------------------------------------------------------------------------------
// Attention reasons by severity, as ui/src/lib/attention.ts groups them.
const SEV_FAILED = new Set(['model_missing', 'model_list_failed', 'crashed', 'unpushed', 'unknown_result', 'worker_failed', 'attempt_limit', 'chore_failed', 'review_failed', 'review_limit', 'canopy_unavailable', 'disk_low', 'epic_plan_failed']);
const SEV_WAITING = new Set(['awaiting_reply', 'flaky_rerun', 'run_question', 'untrusted_review', 'untrusted_artifact_comment', 'review_rebuttal', 'review_late', 'plan_review', 'epic_changed', 'epic_drift', 'drafts_waiting', 'review_waiting', 'review_unsettled']);
// Reasons that hold nothing up: a PR parked on someone else, a warning, an exploration that only reports.
const NOT_BLOCKING = new Set(['needs_reviewer', 'ready_to_merge', 'ticket_changed', 'exploration_changed', 'exploration_ended']);
const ASK = {
    awaiting_reply: 'question', run_question: 'question', untrusted_review: 'question', untrusted_artifact_comment: 'question',
    plan_review: 'plan', epic_changed: 'plan', epic_drift: 'plan', ticket_changed: 'plan',
    drafts_waiting: 'drafts', review_waiting: 'review', review_unsettled: 'review', exploration_changed: 'changed',
};
const VERB = { question: 'Answer', plan: 'Approve plan', drafts: 'Send drafts', review: 'Read review', failed: 'Fix' };
// A ticket's phase as one of the shared states, once nothing waits on the operator.
const PHASE_STATE = {
    running: 'working', ready: 'queued', human_replied: 'queued', needs_human: 'queued', plan_proposed: 'queued',
    pushed_no_pr: 'queued', conflicted: 'queued', ci_red: 'queued', review_findings: 'queued', changes_requested: 'queued',
    ci_running: 'waiting', review_pending: 'waiting', untrusted_review: 'waiting', green_unreviewed: 'waiting',
    approved: 'waiting', blocked: 'waiting', merged: 'done', split: 'done',
};
const STANDING_STATE = {
    queued: 'queued', running: 'working', awaiting_reply: 'queued', done: 'done', stopped: 'stopped', failed: 'failed',
    planning: 'working', proposed: 'queued', approved: 'working', closed: 'done',
};
const RUN_STATE = { running: 'working', done: 'done', ok: 'done', blocked: 'needs-you', stopped: 'stopped' };
const INTENT = { 'needs-you': 'needs', working: 'moving', queued: 'moving', waiting: 'waiting', done: 'done', stopped: 'done', failed: 'done' };

function prInfo(url) {
    const m = /github\.com\/([\w.-]+)\/([\w.-]+)\/pull\/(\d+)/.exec(url || '');
    return m ? { repo: m[2], ref: `${m[2]}#${m[3]}`, uid: `pr:${m[1]}/${m[2]}#${m[3]}` } : { repo: null, ref: String(url), uid: 'pr:' + url };
}

// The other session's new noun, long-term explorations. Nothing of it is in the mock journal: these three are
// invented for this study, to its settled shape, and every place one is drawn says so.
const EXPLORATIONS = [
    {
        id: 1, question: 'Could checkout move to server components?', status: 'open', channel: 'web',
        until: 'A plan small enough to try on one route, or a reason not to.',
        opened: '2026-09-28T09:00:00Z', every_minutes: 1440, max_rounds: 20, max_cost_usd: 5, cost_usd: 3.1, due: '2026-10-09T09:00:00Z',
        sources: [['web', '~/acme/web/src/checkout'], ['rfc', '~/acme/docs/rfcs/0042-server-components.md'], ['perf', '~/acme/notes/checkout-perf']],
        seen_version: 5,
        changed: ['The leading idea moved from `whole-route` to `summary-first`.', 'Confidence rose from low to medium.', 'One new dead end: streaming the payment form.'],
        brief: {
            version: 6, at: '2026-10-08T09:12:00Z', leading: 'summary-first', confidence: 'medium',
            thinking: 'Moving the whole checkout route is not worth it yet: the payment form is client state end to end. The order summary and the totals are read-only and make up most of the bundle, so moving those two first gets most of the gain for a tenth of the risk.',
            candidates: [
                { key: 'summary-first', claim: 'Move the order summary and the totals to server components; leave the payment form on the client.',
                  for: [['perf', 'bundle-2026-09.md', 'The summary and totals are 410 kB of the 934 kB bundle.'], ['web', 'Summary.tsx', 'Neither holds state: both render from the cart query alone.']],
                  against: [['web', 'Totals.tsx', 'The totals re-render on every coupon keystroke, which would become a request each.']] },
                { key: 'whole-route', claim: 'Move the whole checkout route in one change.',
                  for: [['rfc', '0042-server-components.md', 'The RFC expects whole routes to move, not parts of one.']],
                  against: [['web', 'PaymentForm.tsx', 'The form keeps card state in a provider three levels up.'], ['perf', 'paint-trace.md', 'First paint is bound by the bundle, not by the form.']] },
            ],
            open_questions: ['Does the coupon field need to stay on the client, or can it debounce to the server?', 'Who owns the cart query once two trees read it?'],
            dead_ends: [['Stream the payment form from the server.', 'The card fields are a third-party iframe; nothing of them can render on the server.'], ['Wait for the router upgrade.', 'ABC-055 already landed it; nothing is waiting.']],
        },
        rounds: [
            [1, '2026-09-28T09:00:00Z', 'read', 'revised', 'Read the RFC and the checkout tree; first brief.'],
            [2, '2026-09-29T09:00:00Z', 'read', 'revised', 'Read the bundle notes: the summary is the heavy part.'],
            [3, '2026-09-30T09:00:00Z', 'refute', 'unchanged', 'Tried to refute `whole-route` from the paint trace; nothing new.'],
            [4, '2026-10-01T09:00:00Z', 'compare', 'revised', 'Added `summary-first` beside `whole-route`.'],
            [5, '2026-10-02T09:00:00Z', 'prune', 'refused', 'Dropped a candidate without a dead end; canopy kept the brief as it was.'],
            [6, '2026-10-03T09:00:00Z', 'answer', 'revised', 'Answered your advice on the payment form.'],
            [7, '2026-10-04T09:00:00Z', 'refute', 'unchanged', 'Looked for state in the summary; found none.'],
            [8, '2026-10-05T09:00:00Z', 'read', 'revised', 'Read `Totals.tsx`: the coupon keystrokes count against it.'],
            [9, '2026-10-07T09:00:00Z', 'refute', 'unchanged', 'The perf notes had no new file.'],
            [10, '2026-10-08T09:00:00Z', 'compare', 'revised', 'The leading idea is `summary-first` now, with medium confidence.'],
        ],
        advice: [
            ['2026-10-02T16:20:00Z', 'Do not plan around moving the payment form: the card fields are the processor\'s iframe.', 6, 'Agreed, and recorded as a dead end: nothing of the iframe can render on the server.'],
            ['2026-10-07T18:05:00Z', 'Look at what the coupon field costs before you settle on the totals.', 10, 'It re-renders the totals on every keystroke; kept as evidence against, and as an open question.'],
        ],
    },
    {
        id: 2, question: 'Why do mobile cold starts vary so much by device?', status: 'open', channel: 'cli', until: null,
        opened: '2026-10-05T14:00:00Z', every_minutes: 1440, max_rounds: 20, max_cost_usd: 4, cost_usd: 0.74, due: '2026-10-08T14:00:00Z',
        sources: [['mobile', '~/acme/mobile/app'], ['traces', '~/acme/notes/startup-traces']],
        seen_version: 2, changed: [],
        brief: {
            version: 2, at: '2026-10-07T14:09:00Z', leading: null, confidence: 'low',
            thinking: 'Too early to say. The slow starts are all on devices with under 4 GB of memory, but the traces do not yet show whether the time goes to the image cache or to the font load.',
            candidates: [
                { key: 'image-cache', claim: 'The image cache is read whole at start.', for: [['traces', 'pixel-4a.trace', '620 ms inside `ImageCache.init` on the slowest start.']], against: [] },
                { key: 'font-load', claim: 'Three font families load before the first frame.', for: [['mobile', 'App.tsx', 'All three are awaited in the root component.']], against: [['traces', 'iphone-12.trace', 'Font load is 40 ms where the start is still slow.']] },
            ],
            open_questions: ['Is there a trace from a device with 3 GB or less on the newest build?'],
            dead_ends: [],
        },
        rounds: [
            [1, '2026-10-05T14:00:00Z', 'read', 'revised', 'Read the six traces; first brief.'],
            [2, '2026-10-06T14:00:00Z', 'read', 'unchanged', 'Read the app\'s root; nothing to add yet.'],
            [3, '2026-10-07T14:00:00Z', 'compare', 'revised', 'Two candidates, neither leading.'],
        ],
        advice: [],
    },
    {
        id: 3, question: 'Is the flags service fast enough to read on every request?', status: 'done', channel: 'web',
        until: 'A yes or a no, with the numbers.',
        opened: '2026-09-08T10:00:00Z', every_minutes: 1440, max_rounds: 20, max_cost_usd: 5, cost_usd: 2.85, due: null,
        sources: [['api', '~/acme/api/src/flags'], ['load', '~/acme/notes/flags-load-tests']],
        seen_version: 9, changed: [],
        brief: {
            version: 9, at: '2026-09-24T10:14:00Z', leading: 'cache-60s', confidence: 'high',
            thinking: 'No, not on every request: p99 is 38 ms under load. Yes with a 60 second cache in the client, which every caller but the kill switch can live with. Concluded.',
            candidates: [
                { key: 'cache-60s', claim: 'Read through a 60 second cache; the kill switch alone reads live.',
                  for: [['load', 'run-4.md', 'p99 drops from 38 ms to under 1 ms with the cache.'], ['api', 'client.py', 'The client already has a cache hook, unused.']], against: [] },
            ],
            open_questions: [],
            dead_ends: [['Read live on every request.', 'p99 of 38 ms under load is over the 10 ms budget.'], ['Push flags to the callers.', 'It needs a listener in every service; D055 rules that out for now.']],
        },
        rounds: [
            [12, '2026-09-22T10:00:00Z', 'refute', 'unchanged', 'Tried to break the cache with the kill switch; it reads live, so it holds.'],
            [13, '2026-09-23T10:00:00Z', 'prune', 'revised', 'Moved `push` to the dead ends.'],
            [14, '2026-09-24T10:00:00Z', 'conclude', 'done', 'Concluded: a 60 second cache, the kill switch live.'],
        ],
        advice: [['2026-09-15T11:30:00Z', 'The kill switch must never be cached.', 8, 'It reads live in every candidate now; the cache applies to the rest.']],
    },
];
const EXPLORATION_STATE = { open: 'queued', stuck: 'needs-you', done: 'done', spent: 'done', stopped: 'stopped' };

function build() {
    const events = [];
    let n = 0;
    const ev = (e) => events.push(Object.assign({ run: null, uid: null }, e, { n: n++ }));

    // --- Pull requests: every PR canopy knows. Only the ones that are not the loop's own are items.
    const prs = D.pullRequests.map((p) => ({ ...prInfo(p.url), url: p.url, title: p.title, loop: p.loop_pr, ticket: p.ticket_key ? 'ticket:' + p.ticket_key : null, phase: p.phase, since: p.active_at, raw: p, repo: p.repo || prInfo(p.url).repo }));
    const prByUrl = new Map(prs.map((p) => [p.url, p]));
    const prOf = (url) => {
        if (!prByUrl.has(url)) {
            const p = { ...prInfo(url), url, title: null, loop: true, ticket: null, phase: null, since: null, raw: null };
            prByUrl.set(url, p);
            prs.push(p);
        }
        return prByUrl.get(url);
    };
    const ticketByKey = new Map(D.tickets.map((t) => [t.key, t]));
    const runById = new Map(D.runs.map((r) => [r.id, r]));

    // --- Attention: the journal's list, one entry the mock lacks (a plan its ticket says waits), and one invented.
    const rawAttention = D.attention.slice();
    for (const t of D.tickets) {
        if (!t.plan_waits) continue;
        const planRun = t.run_ids.map((id) => runById.get(id)).find((r) => r && r.kind === 'plan');
        rawAttention.push({ id: 'derived:plan:' + t.key, subject: t.key, ticket_key: t.key, ticket_title: t.title, reason: 'plan_review', derived: true, finding: false, since: planRun?.ended_at || t.active_at, detail: planRun ? `plan from run ${planRun.id} waits on your approval` : 'its plan waits on your approval' });
    }
    for (const x of EXPLORATIONS) {
        if (x.brief.version > x.seen_version) rawAttention.push({ id: 'invented:changed:exploration:' + x.id, subject: 'exploration:' + x.id, exploration: x.id, reason: 'exploration_changed', invented: true, finding: false, since: x.brief.at, detail: `exploration:${x.id}'s view changed since you read version ${x.seen_version} of its brief` });
    }
    const attentionAll = rawAttention.map((a) => {
        let uid = null;
        if (a.exploration != null) uid = 'exploration:' + a.exploration;
        else if (a.task != null) uid = 'task:' + a.task;
        else if (a.epic != null) uid = 'epic:' + a.epic;
        else if (a.chore) uid = 'chore:' + a.chore;
        else if (a.pr) uid = prOf(a.pr).loop && prOf(a.pr).ticket ? prOf(a.pr).ticket : prOf(a.pr).uid;
        else if (a.ticket_key) uid = 'ticket:' + a.ticket_key;
        const severity = a.finding ? 'other' : SEV_FAILED.has(a.reason) ? 'failed' : SEV_WAITING.has(a.reason) ? 'waiting' : 'other';
        const ask = a.finding ? 'finding' : severity === 'failed' ? 'failed' : ASK[a.reason] || 'note';
        const out = { id: a.id, uid, reason: a.reason, severity, ask, verb: VERB[ask] || 'Look', since: a.since, finding: !!a.finding, blocking: !a.finding && !NOT_BLOCKING.has(a.reason), derived: !!a.derived, invented: !!a.invented, resolved: S.resolved[a.id] || null, raw: a, text: '' };
        const ticket = a.ticket_key ? ticketByKey.get(a.ticket_key) : null;
        const runIn = /\brun:(\d+)\b/.exec(a.detail || '');
        // What each kind of entry is about, looked up once so a card or a row need not search for it.
        if (ask === 'question') {
            const task = a.task != null ? D.tasks.find((t) => t.id === a.task) : null;
            const run = a.run != null ? runById.get(a.run) : null;
            const msg = task ? task.messages.find((m) => m.id === task.question_id) : ticket ? ticket.messages.find((m) => m.id === ticket.awaiting) : null;
            if (run?.card?.question) out.question = { text: run.card.question.ask, options: run.card.question.options || [], recommend: run.card.question.recommend, run: 'run:' + run.id };
            else if (msg) out.question = { text: msg.body, options: [], recommend: null, run: msg.run_id != null ? 'run:' + msg.run_id : msg.task_run_id != null ? 'taskrun:' + msg.task_run_id : null };
            out.text = out.question ? out.question.text : cleanDetail(a.detail);
        } else if (ask === 'plan') {
            const feedback = /^feedback plan/.test(a.detail || '');
            const epic = a.epic != null ? D.epics.find((e) => e.id === a.epic) : null;
            const planRun = epic ? epic.runs_list.at(-1) : ticket ? ticket.run_ids.map((id) => runById.get(id)).find((r) => r && r.kind === (feedback ? 'feedback-plan' : 'plan')) : null;
            out.plan = { feedback, summary: planRun?.summary || null, run: !planRun ? null : epic ? `epicrun:${epic.id}:${planRun.id}` : 'run:' + planRun.id };
            out.text = a.reason === 'epic_changed' ? cleanDetail(a.detail) : feedback ? `The feedback plan for ${short(/https:\S+/.exec(a.detail)?.[0] || 'its PR')} waits on your approval.` : 'A plan waits on your approval.' + (planRun?.summary ? ' ' + firstLine(planRun.summary, 110) : '');
        } else if (ask === 'drafts') {
            out.drafts = D.drafts.find((g) => g.ticket_key === a.ticket_key) || null;
            out.text = cleanDetail(a.detail).replace(/\bdrafts wait\b/, 'drafted replies wait');
        } else if (ask === 'review') {
            out.reviews = [...(a.detail || '').matchAll(/\breview:(\d+)\b/g)].map((m) => Number(m[1]));
            out.text = `${out.reviews.length === 1 ? 'A review' : out.reviews.length + ' reviews'} you asked for ${out.reviews.length === 1 ? 'is' : 'are'} done: publish ${out.reviews.length === 1 ? 'it' : 'one'}, or leave ${out.reviews.length === 1 ? 'it' : 'them'}.`;
        } else if (ask === 'finding') {
            const chore = D.chores.find((c) => c.name === a.chore);
            out.found = chore?.findings.find((f) => f.id === a.reason) || { title: a.detail, detail: '', link: null };
            out.text = out.found.title;
        } else if (ask === 'failed') {
            out.run = runIn ? 'run:' + runIn[1] : null;
            out.text = cleanDetail(a.detail).replace(/^run:(\d+) \(([\w-]+), [^)]*\) ended failed/, 'Run $1 ($2) failed');
        } else if (ask === 'changed') {
            out.text = EXPLORATIONS.find((x) => x.id === a.exploration).changed.map((c) => c.replace(/`/g, '')).join(' ');
        } else {
            out.text = cleanDetail(a.detail);
        }
        return out;
    });
    const rank = { failed: 0, waiting: 1, other: 2 };
    attentionAll.sort((a, b) => rank[a.severity] - rank[b.severity] || Date.parse(a.since) - Date.parse(b.since));
    const attention = attentionAll.filter((a) => !a.resolved);
    const openBy = groupBy(attention, (a) => a.uid);
    const settle = (item) => {
        item.attention = openBy.get(item.uid) || [];
        if (item.attention.some((a) => a.blocking)) item.state = 'needs-you';
        item.intent = item.schedule && item.state === 'queued' ? 'scheduled' : INTENT[item.state];
        return item;
    };

    // --- Runs: every run of every kind in one list.
    const runs = [];
    const runState = (r) => RUN_STATE[r.state] || RUN_STATE[r.status] || 'failed';
    const pushRun = (run) => {
        runs.push(run);
        ev({ at: run.started, type: 'run-started', actor: 'harness', uid: run.of, run: run.uid, text: `${run.ref} started` });
        if (run.ended) ev({ at: run.ended, type: run.family === 'review' ? 'review' : 'run-ended', actor: run.family === 'review' ? 'reviewer' : 'worker', uid: run.of, run: run.uid, state: run.state, text: `${run.ref} ${run.state === 'done' ? 'ended' : run.state === 'needs-you' ? 'ended with a question' : run.state}` + (run.summary ? ': ' + firstLine(run.summary, 120) : '') });
    };
    for (const r of D.runs) {
        const answered = attentionAll.some((a) => a.resolved && a.question?.run === 'run:' + r.id);
        const asks = r.card?.question && !r.card.question.answer && !answered;
        pushRun({ uid: 'run:' + r.id, family: 'ticket', kind: r.kind, ref: 'run ' + r.id, of: 'ticket:' + r.ticket_key, state: r.state === 'blocked' && answered ? 'done' : runState(r), asks: !!asks, started: r.started_at, ended: r.ended_at, cost: r.cost_usd, summary: r.summary, raw: r });
    }
    for (const t of D.tasks) for (const r of t.runs_list) {
        const answered = attentionAll.some((a) => a.resolved && a.question?.run === 'taskrun:' + r.id);
        pushRun({ uid: 'taskrun:' + r.id, family: 'task', kind: 'task', ref: `task:${t.id} run ${r.id}`, of: 'task:' + t.id, state: r.state === 'blocked' && answered ? 'done' : runState(r), asks: false, started: r.started_at, ended: r.ended_at, cost: r.cost_usd, summary: r.summary, raw: r });
    }
    for (const c of D.chores) for (const r of c.runs_list) pushRun({ uid: `chorerun:${c.name}:${r.id}`, family: 'chore', kind: 'chore', ref: `${c.name} run ${r.id}`, of: 'chore:' + c.name, state: runState(r), asks: false, started: r.started_at, ended: r.ended_at, cost: r.cost_usd, summary: r.summary, raw: r });
    for (const e of D.epics) for (const r of e.runs_list) pushRun({ uid: `epicrun:${e.id}:${r.id}`, family: 'epic', kind: 'epic-plan', ref: `epic:${e.id} plan run ${r.id}`, of: 'epic:' + e.id, state: runState(r), asks: false, started: r.started_at, ended: r.ended_at, cost: r.cost_usd, summary: r.summary, raw: r });
    const reviews = D.reviews.map((r) => {
        const pr = prOf(r.pr_url);
        const draft = S.published[r.id] ? 'published' : r.draft;
        const review = { id: r.id, uid: 'review:' + r.id, pr: pr.uid, of: pr.loop && pr.ticket ? pr.ticket : pr.uid, draft, raw: r };
        pushRun({ uid: review.uid, family: 'review', kind: 'review', ref: 'review ' + r.id, of: review.of, state: runState(r), asks: false, started: r.started_at, ended: r.ended_at, cost: r.cost_usd, summary: r.summary || r.note, raw: r, review });
        return review;
    });
    runs.sort((a, b) => Date.parse(b.started) - Date.parse(a.started));
    const runsBy = groupBy(runs, (r) => r.of);

    // --- Items: everything the operator can hand to canopy or be asked about, in one shape.
    const items = [];
    const item = (o) => items.push(Object.assign({ text: '', repos: [], private: false, parent: null, children: [], schedule: null, cost: null, invented: false, phase: null }, o));
    for (const t of D.tickets) {
        const answered = attentionAll.find((a) => a.uid === 'ticket:' + t.key && a.resolved && (a.ask === 'question' || a.ask === 'plan') && !a.question?.options.length);
        const state = t.done ? (t.phase === 'merged' ? 'done' : 'stopped') : t.running_run != null ? 'working' : PHASE_STATE[t.phase] || 'queued';
        const repos = new Set([...t.units.map((u) => u.repo), ...t.limits.map((l) => l.repo), ...prs.filter((p) => p.ticket === 'ticket:' + t.key).map((p) => p.repo), ...(runById.get(t.running_run)?.worktrees || [])]);
        item({ uid: 'ticket:' + t.key, kind: 'ticket', ref: t.key, title: t.title || 'Private ticket, title withheld', state, phase: answered ? (answered.ask === 'plan' ? 'plan approved' : 'human_replied') + ' (this session)' : t.phase, since: t.active_at, repos: [...repos].filter(Boolean).sort(), private: t.private, parent: t.membership ? 'epic:' + t.membership.epic_id : null, cost: t.cost.cost_usd, raw: t });
        for (const m of t.messages) msgEvent(ev, m, 'ticket:' + t.key);
    }
    S.filed.forEach((f) => item({ uid: 'ticket:' + f.key, kind: 'ticket', ref: f.key, title: f.title, text: f.detail, state: 'queued', phase: 'ready', since: f.at, repos: f.repo ? [f.repo] : [], invented: true, raw: { filed: f, messages: [], decisions: [], units: [], pieces: [], limits: [], run_ids: [] } }));
    for (const t of D.tasks) {
        const times = [t.submitted_at, ...t.runs_list.flatMap((r) => [r.started_at, r.ended_at]), ...t.messages.map((m) => m.at)].filter(Boolean).sort();
        const answered = attentionAll.some((a) => a.uid === 'task:' + t.id && a.resolved?.how === 'answered');
        item({ uid: 'task:' + t.id, kind: 'task', ref: 'task:' + t.id, title: firstSentence(t.text), text: t.text, state: STANDING_STATE[t.standing] || 'queued', phase: answered ? 'queued (answered this session)' : t.standing, since: times.at(-1), repos: t.repo ? [t.repo] : [], cost: sum(t.runs_list.map((r) => r.cost_usd)) || null, raw: t });
        ev({ at: t.submitted_at, type: 'submitted', actor: 'operator', uid: 'task:' + t.id, text: `handed to canopy from the ${t.channel === 'cli' ? 'CLI' : 'web UI'}` });
        if (t.stopped_at) ev({ at: t.stopped_at, type: 'stopped', actor: 'operator', uid: 'task:' + t.id, text: 'stopped it' });
        for (const m of t.messages) msgEvent(ev, m, 'task:' + t.id);
    }
    for (const e of D.epics) {
        const members = e.members_list.map((m) => 'ticket:' + m.key);
        const times = [e.submitted_at, e.plan?.created_at, e.plan?.approved_at, ...e.runs_list.flatMap((r) => [r.started_at, r.ended_at]), ...e.messages.map((m) => m.at)].filter(Boolean).sort();
        const approved = attentionAll.some((a) => a.uid === 'epic:' + e.id && a.resolved?.how === 'approved');
        item({ uid: 'epic:' + e.id, kind: 'epic', ref: 'epic:' + e.id, title: firstSentence(e.text), text: e.text, state: e.standing === 'approved' && !members.length ? 'queued' : STANDING_STATE[e.standing] || 'queued', phase: approved ? 'approved (this session)' : e.standing, since: times.at(-1), repos: e.repos || [], children: members, cost: sum(members.map((u) => ticketByKey.get(u.slice(7))?.cost.cost_usd)) || null, raw: e });
        ev({ at: e.submitted_at, type: 'submitted', actor: 'operator', uid: 'epic:' + e.id, text: `handed to canopy from the ${e.channel === 'cli' ? 'CLI' : 'web UI'}` });
        if (e.stopped_at) ev({ at: e.stopped_at, type: 'stopped', actor: 'operator', uid: 'epic:' + e.id, text: 'stopped it' });
        if (e.plan?.approved_at) ev({ at: e.plan.approved_at, type: 'approved', actor: 'operator', uid: 'epic:' + e.id, text: `approved plan ${e.plan.id}` });
        for (const m of e.messages) msgEvent(ev, m, 'epic:' + e.id);
    }
    for (const c of D.chores) {
        const every = c.every_minutes % 60 === 0 ? `every ${c.every_minutes / 60}h` : `every ${c.every_minutes}m`;
        const words = [every, c.days.length ? c.days.map(cap).join(' ') : null, c.hours ? `${c.hours} ${c.timezone || ''}`.trim() : null].filter(Boolean).join(', ');
        const failed = c.latest && !['ok', 'done', 'running'].includes(c.latest.status);
        item({ uid: 'chore:' + c.name, kind: 'chore', ref: 'chore:' + c.name, title: c.title, text: c.when || '', state: c.running ? 'working' : failed ? 'failed' : 'queued', phase: c.running ? 'running' : 'due ' + fmt.until(c.due_at), since: (c.running || c.latest)?.started_at || null, schedule: { text: words, when: c.when, due: c.due_at }, cost: c.spend?.month?.cost_usd ?? null, raw: c });
        for (const f of c.findings) ev({ at: f.since, type: 'finding', actor: 'worker', uid: 'chore:' + c.name, text: f.title });
        for (const m of c.notes) msgEvent(ev, m, 'chore:' + c.name);
    }
    for (const p of prs.filter((p) => !p.loop)) {
        const mine = reviews.filter((r) => r.pr === p.uid);
        const req = p.raw.review_request;
        const author = mine[0]?.raw.author || D.reviewRequests.find((r) => r.pr_url === p.url)?.author;
        const state = mine.some((r) => r.raw.state === 'running') ? 'working' : !mine.length ? 'queued' : mine.some((r) => r.draft === 'published') ? 'done' : mine.some((r) => r.draft === 'waiting') ? 'queued' : 'done';
        item({ uid: p.uid, kind: 'pr', ref: p.ref, title: p.title || `Pull request ${p.ref}` + (author ? `, by ${author}` : ''), text: req?.notes || '', state, phase: !mine.length ? 'review asked for' : mine.some((r) => r.draft === 'published') ? 'review published' : mine.some((r) => r.draft === 'waiting') ? 'review draft waiting' : 'reviewed', since: p.since, repos: p.repo ? [p.repo] : [], cost: sum(mine.map((r) => r.raw.cost_usd)) || null, raw: p.raw });
        if (req) ev({ at: req.created_at, type: 'submitted', actor: 'operator', uid: p.uid, text: 'asked canopy to review it' });
    }
    for (const x of EXPLORATIONS) {
        const uid = 'exploration:' + x.id;
        item({ uid, kind: 'exploration', ref: uid, title: x.question, text: x.until || '', state: EXPLORATION_STATE[x.status], phase: x.status, since: x.rounds.at(-1)[1], schedule: x.status === 'open' ? { text: 'a round a day', when: null, due: x.due } : null, cost: x.cost_usd, invented: true, raw: x });
        ev({ at: x.opened, type: 'submitted', actor: 'operator', uid, invented: true, text: `opened it from the ${x.channel === 'cli' ? 'CLI' : 'web UI'}` });
        for (const [round, at, step, outcome, note] of x.rounds) ev({ at, type: 'round', actor: 'worker', uid, invented: true, state: outcome, text: `round ${round} (${step}) ${outcome}: ${note}` });
        for (const [at, text] of x.advice) ev({ at, type: 'reply', actor: 'operator', uid, invented: true, text, msg: { kind: 'reply', source: 'operator', body: text, at } });
    }
    S.advice.forEach((a) => ev({ at: a.at, type: 'reply', actor: 'operator', uid: a.uid, text: a.text, session: true, msg: { kind: 'reply', source: 'operator', body: a.text, at: a.at } }));
    S.submitted.forEach((s) => {
        item({ uid: s.uid, kind: s.kind, ref: s.kind === 'ticket' ? s.uid.slice(7) : s.uid, title: firstSentence(s.text), text: s.text, state: 'queued', phase: 'queued (handed over this session)', since: s.at, repos: s.repo ? [s.repo] : [], invented: true, raw: { submitted: s, messages: [], decisions: [], units: [], pieces: [], limits: [], run_ids: [], runs_list: [], members_list: [], findings: [], notes: [], tickets: [] } });
        ev({ at: s.at, type: 'submitted', actor: 'operator', uid: s.uid, session: true, text: 'handed to canopy in this session' });
    });
    for (const it of items) {
        settle(it);
        it.runs = runsBy.get(it.uid) || [];
        it.prs = it.kind === 'pr' ? [prByUrl.get(it.raw.url)] : it.kind === 'ticket' ? prs.filter((p) => p.ticket === it.uid) : [...new Set(it.runs.flatMap((r) => r.raw.prs || []))].map(prOf);
    }
    items.sort((a, b) => Date.parse(b.since || 0) - Date.parse(a.since || 0));

    // --- Decisions: what the overseer decided, joined to its tick; and one hold no tick decided, from attention.
    const decisions = [];
    for (const t of D.tickets) for (const d of t.decisions) decisions.push({ id: d.id, tick: d.tick_id, at: d.at, uid: 'ticket:' + t.key, subject: t.key, action: d.action, rationale: d.rationale, derived: false });
    for (const it of items) {
        if (it.kind !== 'ticket' || it.raw.phase !== 'ready' || it.raw.decisions.length) continue;
        const why = attentionAll.find((a) => a.uid === it.uid);
        if (why) decisions.push({ id: 'hold:' + it.ref, tick: null, at: why.since, uid: it.uid, subject: it.ref, action: 'held:' + why.reason, rationale: cleanDetail(why.raw.detail), derived: true });
    }
    decisions.sort((a, b) => Date.parse(b.at) - Date.parse(a.at) || String(b.id).localeCompare(String(a.id)));
    for (const d of decisions) ev({ at: d.at, type: 'decision', actor: d.derived ? 'harness' : 'overseer', uid: d.uid, decision: d, text: `${d.action}: ${firstLine(d.rationale, 120)}` });
    for (const t of D.ticks) ev({ at: t.started_at, type: 'tick', actor: 'overseer', tick: t.id, text: `tick ${t.id} (${t.woken_by}): ${firstLine(t.summary, 80)}` });

    // --- Drafts, memory, and what the operator did in this session.
    for (const g of D.drafts) ev({ at: g.since, type: 'drafts', actor: 'worker', uid: 'ticket:' + g.ticket_key, run: 'run:' + g.drafts[0].run, text: `${g.drafts.filter((d) => d.text).length} replies drafted for ${short(g.pr_url)}` });
    const proposals = D.memory.proposals.map((p) => ({ id: p.entry.id, uid: p.entry.ticket_key ? 'ticket:' + p.entry.ticket_key : null, run: p.entry.run_id != null ? 'run:' + p.entry.run_id : null, key: p.entry.key, text: p.entry.text, repo: p.entry.repo, at: p.entry.created_at, state: S.promoted[p.entry.id] ? 'promoted' : S.rejected[p.entry.id] ? 'rejected' : 'pending', raw: p }));
    for (const p of proposals) ev({ at: p.at, type: 'proposal', actor: 'worker', uid: p.uid, run: p.run, proposal: p.id, text: 'proposed a lesson: ' + p.text });
    const lessons = [...proposals.filter((p) => p.state === 'promoted').map((p) => ({ id: 'p' + p.id, key: p.key, text: p.text, repo: p.repo, at: S.promoted[p.id], fresh: true })), ...D.memory.lessons.map((l) => ({ id: l.id, key: l.key, text: l.text, repo: l.repo, at: l.created_at, pinned: !!l.pinned_at, fresh: false }))];
    const DID = { answered: 'reply', approved: 'approved', sent: 'sent', published: 'published', filed: 'filed', dismissed: 'dismissed' };
    for (const a of attentionAll) {
        if (!a.resolved) continue;
        const r = a.resolved;
        const text = r.how === 'answered' ? r.text : r.how === 'approved' ? 'approved the plan' : r.how === 'sent' ? `sent the drafted replies` : r.how === 'published' ? `published review ${r.review}` : r.how === 'filed' ? `filed ${r.key} from the finding` : 'dismissed: ' + firstLine(a.text, 80);
        ev({ at: r.at, type: DID[r.how], actor: 'operator', uid: a.uid, session: true, text, msg: r.how === 'answered' ? { kind: 'reply', source: 'operator', body: r.text, at: r.at } : null });
    }
    for (const [id, at] of Object.entries(S.promoted)) ev({ at, type: 'promoted', actor: 'operator', uid: proposals.find((p) => String(p.id) === id)?.uid, session: true, text: `promoted proposal ${id} to a lesson` });
    events.sort((a, b) => Date.parse(b.at) - Date.parse(a.at) || b.n - a.n);

    const index = new Map();
    for (const p of prs) index.set(p.uid, p);
    for (const r of runs) index.set(r.uid, r);
    for (const it of items) index.set(it.uid, it);
    Object.assign(K, { items, attention, attentionAll, runs, events, prs, reviews, decisions, proposals: proposals.filter((p) => p.state === 'pending'), proposalsAll: proposals, lessons, session: S });
    K.byUid = (uid) => index.get(uid) || null;
    K.runsOf = (uid) => runsBy.get(uid) || [];
    K.attentionOf = (uid) => openBy.get(uid) || [];
    K.eventsOf = (uid) => events.filter((e) => e.uid === uid).reverse();
    K.prsOf = (uid) => index.get(uid)?.prs || [];
}
/** An attention entry's detail in plain words: the CLI's hints cut, PR links said short. */
function cleanDetail(detail) {
    return short(detail || '')
        .replace(/^message \d+: /, '')
        .replace(/; answer with `canopy reply [^`]+`$/, '')
        .replace(/: read it with `canopy show[\s\S]*$/, '')
        .replace(/: `canopy show[\s\S]*$/, '')
        .replace(/: approve the plan again[\s\S]*$/, '')
        .replace(/: canopy plan [\s\S]*$/, '')
        .replace(/; log \S+$/, '');
}
function msgEvent(ev, m, uid) {
    const type = { question: 'question', report: 'report', reply: 'reply', comment: 'comment' }[m.kind] || 'note';
    const actor = { worker: 'worker', operator: 'operator', tracker: 'tracker' }[m.source] || 'harness';
    ev({ at: m.at, type, actor, uid, run: m.run_id != null ? 'run:' + m.run_id : m.task_run_id != null ? 'taskrun:' + m.task_run_id : null, text: m.body, msg: m });
}
build();

// ---------------------------------------------------------------------------------------------------------------
// 4. Actions: each really changes the session's state, so counts move; then the page redraws and a toast says so.
// ---------------------------------------------------------------------------------------------------------------
const openEntry = (id) => K.attention.find((a) => a.id === id) || null;
const refOf = (uid) => K.byUid(uid)?.ref || uid || 'the workspace';
function did(message, tone) {
    save();
    build();
    K.render({ keep: true });
    if (message) toast(message, tone);
}
function resolve(id, how, more) {
    S.resolved[id] = Object.assign({ how, at: stamp() }, more);
}
K.act = {
    /** Answer a worker's question. An empty answer sends nothing. */
    answer(id, text) {
        const a = openEntry(id);
        const said = String(text || '').trim();
        if (!a) return;
        if (!said) return toast('Type an answer first.', 'warn');
        resolve(id, 'answered', { text: said });
        did(`Answer sent to ${refOf(a.uid)}. canopy picks it up at its next tick.`);
    },
    approvePlan(id) {
        const a = openEntry(id);
        if (!a) return;
        resolve(id, 'approved');
        did(`Plan approved for ${refOf(a.uid)}. Its ${word('run')} starts at the next tick.`);
    },
    sendDrafts(id) {
        const a = openEntry(id);
        if (!a) return;
        const count = a.drafts ? a.drafts.drafts.length : 0;
        resolve(id, 'sent');
        did(`${count} drafted ${count === 1 ? 'reply' : 'replies'} sent to ${a.drafts ? short(a.drafts.pr_url) : refOf(a.uid)}.`);
    },
    publishReview(reviewId) {
        const review = K.reviews.find((r) => r.id === Number(reviewId));
        if (!review || review.draft !== 'waiting') return;
        S.published[review.id] = stamp();
        const a = K.attention.find((x) => x.ask === 'review' && x.reviews.includes(review.id));
        if (a) resolve(a.id, 'published', { review: review.id });
        did(`Review ${review.id} published to ${short(review.raw.pr_url)}.`);
    },
    promote(proposalId) {
        if (!K.proposals.some((p) => p.id === Number(proposalId))) return;
        S.promoted[proposalId] = stamp();
        did(`Proposal ${proposalId} is a ${word('lesson')} now: every later run reads it.`);
    },
    reject(proposalId) {
        if (!K.proposals.some((p) => p.id === Number(proposalId))) return;
        S.rejected[proposalId] = stamp();
        did(`Proposal ${proposalId} rejected.`);
    },
    /** File a chore's finding as a ticket: an invented one, since the demo files nothing. */
    fileTicket(id) {
        const a = openEntry(id);
        if (!a || !a.finding) return;
        const key = 'ABC-' + (201 + S.filed.length + S.submitted.filter((s) => s.kind === 'ticket').length);
        const at = stamp();
        S.filed.push({ key, title: a.found.title, detail: a.found.detail, from: a.uid, finding: a.reason, repo: 'web', at });
        resolve(id, 'filed', { key });
        did(`Filed ${key} from the finding. The demo invents it: nothing reached a tracker.`);
    },
    dismiss(id) {
        const a = openEntry(id);
        if (!a) return;
        resolve(id, 'dismissed');
        did(a.ask === 'changed' ? `Marked read: ${refOf(a.uid)}.` : `Dismissed: ${firstLine(a.text, 60)}`);
    },
    /** Advice or a note on an item that asked nothing: kept in its thread. */
    advise(uid, text) {
        const said = String(text || '').trim();
        if (!said) return toast('Type something first.', 'warn');
        S.advice.push({ uid, text: said, at: stamp() });
        did(`Sent to ${refOf(uid)}. Its next ${K.byUid(uid)?.kind === 'exploration' ? 'round' : word('run')} answers it.`);
    },
    /** Hand canopy something new: a queued item of `kind`. Gives back its uid. */
    submit({ kind = 'task', text, repo } = {}) {
        const said = String(text || '').trim();
        if (!said) return toast('Say what you want done first.', 'warn');
        const nth = S.submitted.filter((s) => s.kind === kind).length;
        const next = { task: D.tasks.length + 1, epic: D.epics.length + 1, exploration: EXPLORATIONS.length + 1 }[kind];
        const uid = kind === 'ticket' ? 'ticket:ABC-' + (201 + S.filed.length + nth) : kind === 'chore' ? 'chore:new-' + (nth + 1) : `${kind}:${next + nth}`;
        S.submitted.push({ uid, kind, text: said, repo: repo || null, at: stamp() });
        did(`Handed to canopy as ${uid.replace(/^ticket:/, '')}. It starts at the next tick.`);
        return uid;
    },
    reset(quiet) {
        S = blank();
        did(quiet ? null : 'Demo state reset.');
    },
};

let toastTimer = null;
function toast(message, tone) {
    document.querySelector('.k-toast')?.remove();
    clearTimeout(toastTimer);
    if (SHOT) return;
    document.body.append(h('div', { class: 'k-toast', role: 'status', 'data-k': 'toast', 'data-tone': tone || 'ok', text: message }));
    toastTimer = setTimeout(() => document.querySelector('.k-toast')?.remove(), 4200);
}
K.toast = toast;

// ---------------------------------------------------------------------------------------------------------------
// 5. A model's settings, the frame, and the hash router.
// ---------------------------------------------------------------------------------------------------------------
const WORDS = {
    ticket: ['ticket', 'tickets'], task: ['task', 'tasks'], epic: ['epic', 'epics'], chore: ['chore', 'chores'],
    pr: ['pull request', 'pull requests'], exploration: ['exploration', 'explorations'], run: ['run', 'runs'],
    tick: ['tick', 'ticks'], review: ['review', 'reviews'], draft: ['draft', 'drafts'], attention: ['attention item', 'attention'],
    memory: ['memory', 'memory'], lesson: ['lesson', 'lessons'], session: ['session', 'sessions'],
    worktree: ['worktree', 'worktrees'], checklist: ['checklist', 'checklists'], report: ['report', 'reports'],
};
const SHOT = new URLSearchParams(location.search).has('shot');
K.cfg = { name: 'Model', words: {}, href: () => null, pages: [], commands: [], home: null };
for (const [k, [one, many]] of Object.entries(WORDS)) K.cfg.words[k] = { one, many };

/**
 * A model's settings: its name, its home route, its words for the nouns (`{ticket: ['item', 'items']}`), its link
 * for any uid, and its pages and commands for the palette.
 */
K.configure = function (cfg) {
    const words = Object.assign({}, K.cfg.words);
    for (const [k, w] of Object.entries(cfg.words || {})) words[k] = Array.isArray(w) ? { one: w[0], many: w[1] || w[0] + 's' } : typeof w === 'string' ? { one: w, many: w + 's' } : w;
    Object.assign(K.cfg, cfg, { words });
    return K.cfg;
};
/** The model's word for a noun: `word('ticket')`, `word('ticket', 2)` for the plural, `Word` capitalized. */
function word(key, count = 1) {
    const w = K.cfg.words[key];
    return w ? (count === 1 ? w.one : w.many) : key;
}
const Word = (key, count) => cap(word(key, count));
K.word = word;
K.Word = Word;

/** Where the kit links a uid when the model's `href` gives nothing: an item, a run, a review, a tick, a loop's PR. */
function defaultHref(uid) {
    if (uid == null) return null;
    if (uid.startsWith('review:')) return '#/review/' + uid.slice(7);
    if (uid.startsWith('tick:')) return '#/tick/' + uid.slice(5);
    if (/^(run|taskrun|chorerun|epicrun):/.test(uid)) return '#/run/' + K.enc(uid);
    if (uid.startsWith('pr:') && K.byUid(uid)?.loop) return '#/pr/' + K.enc(uid);
    return '#/item/' + K.enc(uid);
}
K.href = (uid) => (uid == null ? null : K.cfg.href(uid) || defaultHref(uid));
K.defaultHref = defaultHref;

let frame = null;
/** Build the app frame. `sidebar` and `header` are functions giving nodes; both redraw on every render. */
K.frame = function ({ sidebar, header }) {
    const side = h('aside', { class: 'k-side', 'data-k': 'sidebar' });
    const head = h('header', { class: 'k-head', 'data-k': 'header' });
    const main = h('main', { class: 'k-main', 'data-k': 'main', tabindex: '-1' });
    frame = { side, head, main, sidebar, header };
    document.body.append(h('div', { class: 'k-app' }, side, h('div', { class: 'k-body' }, head, main)));
    return frame;
};

let router = null;
/** The current route's path and query, from the hash: `#/item/task:4?tab=runs`. */
function where() {
    const [path, query = ''] = (location.hash || '').split('?');
    return { path, query: Object.fromEntries(new URLSearchParams(query)) };
}
K.where = where;
/** Change the hash's query, keeping the page: a filter or a tab that survives a redraw. */
K.setQuery = function (changes) {
    const { path, query } = where();
    for (const [k, v] of Object.entries(changes)) {
        if (v == null || v === '') delete query[k];
        else query[k] = v;
    }
    const q = new URLSearchParams(query).toString();
    location.hash = path + (q ? '?' + q : '');
};
/** Start the hash router. `routes` maps a pattern, `#/item/:uid`, to a function of its params giving an Element. */
K.router = function (routes, notFound) {
    const table = Object.entries(routes).map(([pattern, view]) => ({ parts: pattern.replace(/^#/, '').split('/'), view }));
    router = { table, notFound, home: K.cfg.home || Object.keys(routes)[0] };
    window.addEventListener('hashchange', () => K.render());
    if (!location.hash || location.hash === '#') history.replaceState(null, '', location.pathname + location.search + router.home);
    K.render();
};
function match(path) {
    const segs = path.replace(/^#/, '').split('/');
    for (const { parts, view } of router.table) {
        if (parts.length !== segs.length) continue;
        const params = {};
        const ok = parts.every((p, i) => (p.startsWith(':') ? ((params[p.slice(1)] = decodeURIComponent(segs[i])), true) : p === segs[i]));
        if (ok) return { view, params };
    }
    return null;
}
/** Redraw the sidebar, the header and the current route. `keep` holds the scroll, as after an action. */
K.render = function ({ keep = false } = {}) {
    if (!frame || !router) return;
    const { path, query } = where();
    const hit = match(path || router.home);
    const top = frame.main.scrollTop;
    const same = path === frame.path;
    frame.path = path;
    let page;
    try {
        page = hit ? hit.view(Object.assign({ query }, hit.params)) : router.notFound ? router.notFound(path) : K.ui.empty('No such page.');
    } catch (err) {
        console.error(err);
        page = K.ui.empty('This page failed to draw: ' + err.message);
    }
    frame.side.replaceChildren(...[frame.sidebar ? frame.sidebar() : []].flat(Infinity).filter(Boolean));
    frame.head.replaceChildren(...[frame.header ? frame.header() : []].flat(Infinity).filter(Boolean));
    frame.main.replaceChildren(page || K.ui.empty('Nothing here.'));
    frame.main.scrollTop = keep || same ? top : 0;
    const title = frame.main.querySelector('[data-k="page-title"]')?.textContent;
    document.title = [title, K.cfg.name, 'canopy nouns study'].filter(Boolean).join(' · ');
    document.dispatchEvent(new CustomEvent('k:render'));
};

// ---------------------------------------------------------------------------------------------------------------
// 6. UI pieces: what a model builds its shell and its list pages from.
// ---------------------------------------------------------------------------------------------------------------
const ui = (K.ui = {});
// Icon paths from lucide (ISC license), a few drawn here. A part is a path's `d`, or `tag:attr=value;...`.
const ICONS = {
    inbox: ["polyline:points=22 12 16 12 14 15 10 15 8 12 2 12","M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11"],
    list: ["M3 5h.01","M3 12h.01","M3 19h.01","M8 5h13","M8 12h13","M8 19h13"],
    play: ["M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z"],
    clock: ["circle:cx=12;cy=12;r=10","M12 6v6l4 2"],
    "calendar-clock": ["M16 2v3","M17 15.5v1.7l1 .625","M21 8.936V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h3.935","M3 9h9.873","M8 2v3","circle:cx=17;cy=17;r=5"],
    calendar: ["M8 2v3","M16 2v3","rect:x=3;y=3;width=18;height=18;rx=2","M3 9h18"],
    "git-pull-request": ["circle:cx=18;cy=18;r=3","circle:cx=6;cy=6;r=3","M13 6h3a2 2 0 0 1 2 2v7","line:x1=6;x2=6;y1=9;y2=21"],
    brain: ["M12 18V5","M15 13a4.17 4.17 0 0 1-3-4 4.17 4.17 0 0 1-3 4","M17.707 6.294A3 3 0 1 0 12 5a3 3 0 1 0-5.707 1.294","M17.996 5.125a4 4 0 0 1 2.526 5.77","M18 18a4 4 0 0 0 2-7.465","M19.967 17.482a4 4 0 1 1-7.967.517 4 4 0 1 1-7.967-.517","M6 18a4 4 0 0 1-2-7.465","M6.004 5.125a4 4 0 0 0-2.526 5.77"],
    "book-open": ["M12 5v16","M20.001 19A2 2 0 0 0 22 17V5a2 2 0 0 0-1.999-2L16 3.002A5 5 0 0 0 12 5a5 5 0 0 0-4-2H4a2 2 0 0 0-2 2v12a2 2 0 0 0 1.999 2H8a5 5 0 0 1 4 2 5 5 0 0 1 4-2z"],
    "sliders-horizontal": ["M10 5H3","M12 19H3","M14 3v4","M16 17v4","M21 12h-9","M21 19h-5","M21 5h-7","M8 10v4","M8 12H3"],
    settings: ["M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915","circle:cx=12;cy=12;r=3"],
    search: ["m21 21-4.34-4.34","circle:cx=11;cy=11;r=8"],
    plus: ["M5 12h14","M12 5v14"],
    flag: ["M4 22V4a1 1 0 0 1 .4-.8A6 6 0 0 1 8 2c3 0 5 2 7.333 2q2 0 3.067-.8A1 1 0 0 1 20 4v10a1 1 0 0 1-.4.8A6 6 0 0 1 16 16c-3 0-5-2-8-2a6 6 0 0 0-4 1.528"],
    compass: ["circle:cx=12;cy=12;r=10","m16.24 7.76-1.804 5.411a2 2 0 0 1-1.265 1.265L7.76 16.24l1.804-5.411a2 2 0 0 1 1.265-1.265z"],
    folder: ["M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"],
    "messages-square": ["M16 10a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 14.286V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z","M20 9a2 2 0 0 1 2 2v10.286a.71.71 0 0 1-1.212.502l-2.202-2.202A2 2 0 0 0 17.172 19H10a2 2 0 0 1-2-2v-1"],
    sprout: ["M14 9.536V7a4 4 0 0 1 4-4h1.5a.5.5 0 0 1 .5.5V5a4 4 0 0 1-4 4 4 4 0 0 0-4 4c0 2 1 3 1 5a5 5 0 0 1-1 3","M4 9a5 5 0 0 1 8 4 5 5 0 0 1-8-4","M5 21h14"],
    waypoints: ["m10.586 5.414-5.172 5.172","m18.586 13.414-5.172 5.172","M6 12h12","circle:cx=12;cy=20;r=2","circle:cx=12;cy=4;r=2","circle:cx=20;cy=12;r=2","circle:cx=4;cy=12;r=2"],
    activity: ["M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"],
    check: ["M20 6 9 17l-5-5"],
    x: ["M18 6 6 18","m6 6 12 12"],
    "chevron-right": ["m9 18 6-6-6-6"],
    pin: ["M12 17v5","M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"],
    star: ["M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.12 2.12 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.12 2.12 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.12 2.12 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.12 2.12 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.12 2.12 0 0 0 1.597-1.16z"],
    zap: ["M15.914 4a1.5 1.5 0 0 0-2.474-1.561l-9 9A1.5 1.5 0 0 0 5.5 14h4.002a.5.5 0 0 1 .471.666L8.086 20a1.5 1.5 0 0 0 2.475 1.56l9-9A1.5 1.5 0 0 0 18.5 10h-3.997a.5.5 0 0 1-.472-.667z"],
    target: ["circle:cx=12;cy=12;r=10","circle:cx=12;cy=12;r=6","circle:cx=12;cy=12;r=2"],
    repeat: ["m17 2 4 4-4 4","M3 11v-1a4 4 0 0 1 4-4h14","m7 22-4-4 4-4","M21 13v1a4 4 0 0 1-4 4H3"],
    "file-text": ["M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z","M14 2v5a1 1 0 0 0 1 1h5","M10 9H8","M16 13H8","M16 17H8"],
    bell: ["M10.268 21a2 2 0 0 0 3.464 0","M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"],
    telescope: ["m10.065 12.493-6.18 1.318a.934.934 0 0 1-1.108-.702l-.537-2.15a1.07 1.07 0 0 1 .691-1.265l13.504-4.44","m13.56 11.747 4.332-.924","m16 21-3.105-6.21","M16.485 5.94a2 2 0 0 1 1.455-2.425l1.09-.272a1 1 0 0 1 1.212.727l1.515 6.06a1 1 0 0 1-.727 1.213l-1.09.272a2 2 0 0 1-2.425-1.455z","m6.158 8.633 1.114 4.456","m8 21 3.105-6.21","circle:cx=12;cy=13;r=2"],
    send: ["M10.03 15.76a3 3 0 0 0-1.8-1.8l-5.71-2.08a1 1 0 0 1 .1-1.8l17-7a1 1 0 0 1 1.3 1.3l-7 17a1 1 0 0 1-1.86-.04z","M20.7 3.3 9.34 14.66"],
    "git-branch": ["M15 6a9 9 0 0 0-9 9V3","circle:cx=18;cy=6;r=3","circle:cx=6;cy=18;r=3"],
    "list-todo": ["M13 5h8","M13 12h8","M13 19h8","m3 17 2 2 4-4","rect:x=3;y=4;width=6;height=6;rx=1"],
    user: ["M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2","circle:cx=12;cy=7;r=4"],
    hourglass: ["M5 22h14","M5 2h14","M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22","M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"],
    archive: ["rect:width=20;height=5;x=2;y=3;rx=1","M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8","M10 12h4"],
    terminal: ["M12 19h8","m4 17 6-6-6-6"],
    lightbulb: ["M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5","M9 18h6","M10 22h4"],
    ticket: ["M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z","M13 5v2","M13 17v2","M13 11v2"],
    bot: ["M12 8V4H8","rect:width=16;height=12;x=4;y=8;rx=2","M2 14h2","M20 14h2","M15 13v2","M9 13v2"],
    eye: ["M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0","circle:cx=12;cy=12;r=3"],
    timer: ["line:x1=10;x2=14;y1=2;y2=2","line:x1=12;x2=15;y1=14;y2=11","circle:cx=12;cy=14;r=8"],
    chart: ['M3 3v16a2 2 0 0 0 2 2h16', 'M18 17V9', 'M13 17V5', 'M8 17v-3'],
    layers: ['M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z', 'M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12', 'M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17'],
    home: ['M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8', 'M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'],
    history: ['M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8', 'M3 3v5h5', 'M12 7v5l4 2'],
    filter: ['M3 5h18l-7 8v6l-4 2v-8z'],
    rows: ['rect:x=3;y=3;width=18;height=18;rx=2', 'M21 9H3', 'M21 15H3'],
};
Object.assign(ICONS, { pr: ICONS['git-pull-request'], book: ICONS['book-open'], sliders: ICONS['sliders-horizontal'], messages: ICONS['messages-square'], calendar_clock: ICONS['calendar-clock'] });
K.icons = Object.keys(ICONS);
ui.icon = function (name, small) {
    const svg = h('svg', { class: 'k-icon' + (small ? ' k-icon-sm' : ''), viewBox: '0 0 24 24', 'aria-hidden': 'true' });
    for (const part of ICONS[name] || ICONS.list) {
        const m = /^(circle|rect|line|polyline):(.*)$/.exec(part);
        svg.append(m ? h(m[1], Object.fromEntries(m[2].split(';').map((kv) => kv.split('=')))) : h('path', { d: part }));
    }
    return svg;
};

const plural = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`;
const STATE_WORD = { 'needs-you': 'needs you', working: 'working', waiting: 'waiting', queued: 'queued', done: 'done', stopped: 'stopped', failed: 'failed' };
const STATE_TONE = { 'needs-you': 'blocked', working: 'running', waiting: 'done', queued: 'stopped', done: 'done', stopped: 'stopped', failed: 'failed' };
const SEV_TONE = { failed: 'failed', waiting: 'blocked', other: 'stopped' };
const SEV_STATE = { failed: 'failed', waiting: 'needs-you', other: 'queued' };
K.states = Object.keys(STATE_WORD);
K.stateWord = (state) => STATE_WORD[state] || state;
ui.chip = (text, tone, attrs) => h('span', Object.assign({ class: 'k-chip', 'data-tone': tone || 'stopped', text }, attrs));
ui.stateDot = (state) => h('span', { class: 'k-dot', 'data-state': state, title: STATE_WORD[state] || state });
ui.stateChip = (state) => ui.chip(STATE_WORD[state] || state, STATE_TONE[state]);
/** A kind's chip, in the model's word for it: a run's kind is said as the journal says it. */
ui.kindChip = (kind) => ui.chip(K.cfg.words[kind] ? word(kind) : kind, 'kind');
ui.invented = () => ui.chip('invented for this study', 'invented', { 'data-k': 'invented' });
ui.button = function ({ label, act, tone, size, onClick, href, icon, attrs }) {
    const el = h(href ? 'a' : 'button', Object.assign({ class: 'k-btn', type: href ? null : 'button', href, 'data-act': act, 'data-tone': tone, 'data-size': size, onClick }, attrs), icon ? ui.icon(icon, size === 'sm') : null, label);
    return el;
};
ui.empty = (text) => h('div', { class: 'k-empty', 'data-k': 'empty', text });
ui.list = (rows, emptyText) => {
    const kept = rows.flat(Infinity).filter(Boolean);
    return kept.length ? h('div', { class: 'k-list' }, kept) : ui.empty(emptyText || 'Nothing here.');
};

/** A sidebar's block of nav items; `navGroup` heads a few of them, `navSub` nests them under the one above. */
ui.nav = (...children) => h('nav', { class: 'k-nav', 'aria-label': 'Main' }, children);
ui.navGroup = (title, ...children) => [title ? h('div', { class: 'k-nav-head', 'data-k': 'nav-head' }, h('span', { text: title })) : null, children];
ui.navSub = (opts, ...children) => h('div', { class: 'k-nav-sub', hidden: opts && opts.hidden }, children);
/**
 * One nav entry. It marks itself active when the hash is its `href` or under it, or matches `match` (a prefix, a
 * list of them, a RegExp, or a function of the path). `count` is a number, or parts `[{n, tone, title}]`.
 */
ui.navItem = function ({ label, href, icon, count, countTone, hint, nav, match: m, exact, dense, open, onClick }) {
    const { path } = where();
    const tests = m == null ? [href ? href.split('?')[0] : null] : [].concat(m);
    const active = typeof m === 'function' ? !!m(path) : tests.some((t) => (t instanceof RegExp ? t.test(path) : t != null && (path === t || (!exact && path.startsWith(t + '/')))));
    const parts = Array.isArray(count) ? count : count ? [{ n: count, tone: countTone }] : [];
    return h('a', { class: 'k-nav-item' + (dense ? ' k-nav-dense' : ''), href, title: hint, 'data-nav': nav || label, 'aria-current': active ? 'page' : null, 'data-open': open ? 'true' : null, onClick },
        icon ? ui.icon(icon) : null,
        h('span', { class: 'k-nav-label', text: label }),
        parts.length ? h('span', { class: 'k-nav-count', 'data-k': 'nav-count' }, parts.filter((p) => p.n).map((p) => h('span', { class: 'k-tone-' + (p.tone || 'other'), title: p.title, text: p.n }))) : null);
};

ui.pageHead = ({ title, sub, actions, eyebrow }) =>
    h('div', { class: 'k-pagehead' },
        h('div', { class: 'k-grow' }, eyebrow ? h('div', { class: 'k-label', text: eyebrow }) : null, h('h1', { 'data-k': 'page-title', text: title }), sub ? h('p', { class: 'k-sub' }, typeof sub === 'string' ? rich(sub) : sub) : null),
        actions ? h('div', { class: 'k-actions' }, actions) : null);
/** A panel. `head` is its title, or `{title, count, actions, flush, k}`; `flush` drops the body's padding for rows. */
ui.panel = function (head, ...children) {
    const o = typeof head === 'string' ? { title: head } : head || {};
    return h('section', { class: 'k-panel' + (o.flush ? ' k-panel-flush' : ''), 'data-k': o.k },
        o.title ? h('div', { class: 'k-panel-head' }, h('span', { class: 'k-label', text: o.title }), o.count != null ? h('span', { class: 'k-count', text: o.count }) : null, o.actions ? h('div', { class: 'k-actions' }, o.actions) : null) : null,
        h('div', { class: 'k-panel-body' }, children));
};
/** Tabs as links: `[{id, label, href, count}]`, `current` the id shown. Each carries `data-tab`. */
ui.tabs = (tabs, current) => h('div', { class: 'k-tabs', role: 'tablist' }, tabs.map((t) => h('a', { href: t.href, 'data-tab': t.id, 'aria-current': t.id === current ? 'true' : null }, t.label, t.count != null ? h('span', { class: 'k-count', text: t.count }) : null)));
/**
 * A row of filters. `facets` is `[{key, label, options: [{value, label, count}]}]`, `value` the chosen value per key.
 * Picking one calls `onChange(next)`, or with none writes it to the hash's query. Each button carries `data-filter`.
 */
ui.filterBar = function ({ facets, value = {}, onChange }) {
    const pick = (key, v) => {
        const next = Object.assign({}, value, { [key]: value[key] === v ? null : v });
        if (onChange) onChange(next);
        else K.setQuery({ [key]: next[key] });
    };
    return h('div', { class: 'k-filter', 'data-k': 'filter' }, facets.map((f) => h('div', { class: 'k-filter-group' }, f.label ? h('span', { class: 'k-label', text: f.label }) : null,
        f.options.map((o) => h('button', { type: 'button', 'aria-pressed': String(value[f.key] === o.value), 'data-filter': `${f.key}:${o.value}`, onClick: () => pick(f.key, o.value) }, o.label, o.count != null ? h('span', { class: 'k-count', text: o.count }) : null)))));
};
ui.searchButton = (label) => h('button', { class: 'k-search-btn', type: 'button', 'data-k': 'search', onClick: () => K.palette.open() }, ui.icon('search'), h('span', { text: label || 'Search or jump to…' }), h('kbd', { text: 'Ctrl K' }));

/**
 * A list row for an item (or a run: see `runRow`). Links through the model's href, and carries `data-uid`.
 * With `opts.asks`, each open ask of the item is a link of its own under the row's line, its verb and one line,
 * carrying `data-attn` and `data-uid`; it goes where `opts.askHref(a)` says, or to the item. The row is then a
 * `div` holding the item's link and the asks' links, so no link nests in another.
 */
ui.row = function (it, opts = {}) {
    if (it.family) return ui.runRow(it, opts);
    const asks = opts.asks ? it.attention : [];
    const first = asks.length ? null : it.attention[0];
    const meta = opts.meta ? opts.meta(it) : [
        first ? ui.chip(first.verb.toLowerCase(), SEV_TONE[first.severity]) : asks.length ? null : ui.stateChip(it.state),
        !asks.length && it.attention.length > 1 ? h('span', { class: 'k-mono', text: '+' + (it.attention.length - 1) }) : null,
        it.parent && opts.parent !== false ? ui.chip(it.parent, 'stopped') : null,
        it.schedule && it.state === 'queued' ? h('span', { class: 'k-mono', text: fmt.until(it.schedule.due) }) : null,
        it.repos.length ? h('span', { text: it.repos.join(' ') }) : null,
    ];
    const main = h('a', { class: asks.length ? 'k-row-main' : 'k-row', href: opts.href || K.href(it.uid), 'data-uid': it.uid, 'data-kind': it.kind, 'data-state': it.state, 'data-indent': opts.indent },
        ui.stateDot(it.state),
        opts.kind === false ? null : h('span', { class: 'k-kind' }, ui.kindChip(it.kind)),
        h('span', { class: 'k-ref', text: it.ref }),
        h('span', { class: 'k-title' }, rich(it.title), it.invented ? [' ', ui.invented()] : null, opts.note ? h('small', { text: opts.note }) : null),
        h('span', { class: 'k-meta' }, meta),
        opts.cost ? h('span', { class: 'k-cost', text: fmt.usd(it.cost) }) : null,
        h('span', { class: 'k-age', text: fmt.age(it.since) }));
    if (!asks.length) return main;
    return h('div', { class: 'k-row k-row-asks', 'data-item': it.uid, 'data-kind': it.kind, 'data-state': it.state }, main,
        h('div', { class: 'k-asks' }, asks.map((a) => h('a', { class: 'k-ask', href: (opts.askHref && opts.askHref(a)) || K.href(it.uid), 'data-attn': a.reason, 'data-uid': it.uid, 'data-severity': a.severity },
            ui.chip(a.verb, SEV_TONE[a.severity]), h('span', { class: 'k-truncate' }, rich(firstLine(a.text, 160))), h('span', { class: 'k-age', text: fmt.age(a.since) })))));
};
/** A row for one attention entry: its verb, whose it is, what it says. Carries `data-attn` (its reason) and `data-uid`. */
ui.attentionRow = function (a, opts = {}) {
    const it = a.uid ? K.byUid(a.uid) : null;
    const href = opts.href || (a.uid ? K.href(a.uid) : null);
    return h(href ? 'a' : 'div', { class: 'k-row k-row-two', href, 'data-attn': a.reason, 'data-uid': a.uid || 'workspace', 'data-severity': a.severity, 'data-hover': '' },
        ui.stateDot(SEV_STATE[a.severity]),
        h('span', { class: 'k-verb' }, ui.chip(a.verb, SEV_TONE[a.severity])),
        h('span', { class: 'k-ref', text: it ? it.ref : a.raw.subject }),
        h('span', { class: 'k-two' },
            h('span', { class: 'k-line1' }, h('span', { class: 'k-truncate' }, it ? rich(it.title) : 'The workspace'), opts.kind === false || !it ? null : ui.kindChip(it.kind), a.invented ? ui.invented() : null),
            h('span', { class: 'k-line2' }, rich(a.text))),
        h('span', { class: 'k-age', text: fmt.age(a.since) }));
};
const splitMem = {};
/**
 * A list beside the detail of its chosen row, as today's Attention page has it: the open row's ask is settled with
 * the list still in view, and when the chosen row leaves, the row that took its place is chosen.
 *
 * `rows` is `[{id, row}]`, `row` a function of the row's link giving its Element (an `<a>` gets the link set), with
 * `{head, count}` entries between them for group heads. `selected` is the id the hash names, normally `query.at`;
 * with none, `first` or the first row is chosen. `detail(id)` gives the nodes of the right-hand pane. The choice
 * lives in the hash's query under `param`, so a row is a link and Back goes to the row before.
 */
ui.split = function ({ rows, selected, detail, param = 'at', title, count, empty, first }) {
    const { path, query } = where();
    const entries = [rows].flat(Infinity).filter(Boolean);
    const ids = entries.filter((r) => r.id != null).map((r) => String(r.id));
    if (!ids.length) return ui.panel(null, ui.empty(empty || 'Nothing here.'));
    const mem = (splitMem[`${path}?${param}`] ||= { id: null, index: 0, scroll: 0, shown: null });
    const wanted = selected == null || selected === '' ? null : String(selected);
    const left = mem.id != null && !ids.includes(mem.id) && (wanted == null || wanted === mem.id);
    const chosen = wanted && ids.includes(wanted) ? wanted : left ? ids[Math.min(mem.index, ids.length - 1)] : first != null && ids.includes(String(first)) ? String(first) : ids[0];
    const hrefOf = (id) => `${path}?${new URLSearchParams(Object.assign({}, query, { [param]: id }))}`;
    // The link names what is shown: a choice that moved on rewrites it in place, so Back goes to the row before.
    if (wanted && wanted !== chosen) history.replaceState(null, '', location.pathname + location.search + hrefOf(chosen));
    const moved = mem.shown !== chosen;
    Object.assign(mem, { id: chosen, index: ids.indexOf(chosen), shown: chosen });
    const list = h('div', { class: 'k-list' }, entries.map((r) => {
        if (r.id == null) return h('div', { class: 'k-group-head' }, h('span', { class: 'k-label', text: r.head }), r.count != null ? h('span', { class: 'k-count', text: r.count }) : null);
        const id = String(r.id);
        const el = typeof r.row === 'function' ? r.row(hrefOf(id)) : r.row;
        if (el.tagName === 'A') el.setAttribute('href', hrefOf(id));
        el.setAttribute('data-split', id);
        if (id === chosen) el.setAttribute('aria-current', 'true');
        return el;
    }));
    const scroller = h('div', { class: 'k-split-scroll', onScroll: () => (mem.scroll = scroller.scrollTop) }, list);
    // Once the page is in: the list where the operator left it, the chosen row in view, a new choice at its top.
    queueMicrotask(() => {
        if (!scroller.isConnected) return;
        scroller.scrollTop = mem.scroll;
        const row = scroller.querySelector('[aria-current="true"]');
        if (row && row.offsetTop < scroller.scrollTop) scroller.scrollTop = row.offsetTop;
        else if (row && row.offsetTop + row.offsetHeight > scroller.scrollTop + scroller.clientHeight) scroller.scrollTop = row.offsetTop + row.offsetHeight - scroller.clientHeight;
        if (moved && frame) frame.main.scrollTop = 0;
    });
    return h('div', { class: 'k-split', 'data-k': 'split' },
        h('section', { class: 'k-panel k-panel-flush k-split-list', 'data-k': 'split-list' },
            title ? h('div', { class: 'k-panel-head' }, h('span', { class: 'k-label', text: title }), count != null ? h('span', { class: 'k-count', text: count }) : null) : null, scroller),
        h('div', { class: 'k-split-detail', 'data-k': 'split-detail', 'data-selected': chosen }, detail(chosen)));
};
/** A row for a run of any kind: what it is, whose it is, what it said. Carries `data-uid`. */
ui.runRow = function (run, opts = {}) {
    const of = K.byUid(run.of);
    const said = run.asks ? 'asks you: ' + run.raw.card.question.ask : run.state === 'working' ? run.raw.card?.now || run.raw.activity?.did || 'working' : firstLine(run.summary, 150);
    return h('a', { class: 'k-row', href: opts.href || K.href(run.uid), 'data-uid': run.uid, 'data-state': run.state, 'data-indent': opts.indent },
        ui.stateDot(run.asks ? 'needs-you' : run.state),
        h('span', { class: 'k-kind' }, ui.kindChip(run.kind)),
        h('span', { class: 'k-ref', text: run.ref.replace(/^.* run /, 'run ') }),
        h('span', { class: 'k-title' }, opts.of === false || !of ? null : [h('span', { class: 'k-mono k-muted', text: of.ref }), '  '], said || h('span', { class: 'k-muted', text: 'no summary' })),
        h('span', { class: 'k-meta' }, run.state === 'working' ? h('span', { class: 'k-mono', text: 'for ' + fmt.dur(run.started) }) : ui.stateChip(run.state)),
        h('span', { class: 'k-cost', text: fmt.usd(run.cost) }),
        h('span', { class: 'k-age', text: fmt.age(run.ended || run.started) }));
};
/** A decision's small row: its subject, what was decided, and why. Carries `data-k="decision"` and `data-subject`. */
ui.decisionRow = function (d, opts = {}) {
    return h('a', { class: 'k-ev', href: opts.href || K.href(d.uid), 'data-k': 'decision', 'data-subject': d.subject },
        opts.time === false ? null : h('span', { class: 'k-ev-time', text: fmt.time(d.at) }),
        h('span', { class: 'k-ev-ref', text: d.subject }),
        h('span', { class: 'k-ev-text k-wrap' }, h('b', { text: d.action }), '  ', h('small', {}, rich(d.rationale)), d.derived ? [' ', ui.chip('no tick decided this: from its attention entry', 'invented')] : null));
};
/** A small row for one event of the timeline. A decision's carries `data-k="decision"` and `data-subject`. */
ui.eventRow = function (e, opts = {}) {
    const it = e.uid ? K.byUid(e.uid) : null;
    const href = e.run ? K.href(e.run) : e.tick != null ? K.href('tick:' + e.tick) : e.uid ? K.href(e.uid) : null;
    return h(href ? 'a' : 'div', { class: 'k-ev', href, 'data-event': e.type, 'data-uid': e.uid, 'data-k': e.type === 'decision' ? 'decision' : null, 'data-subject': e.decision?.subject },
        h('span', { class: 'k-ev-time', text: fmt.time(e.at) }),
        h('span', { class: 'k-ev-actor', text: e.actor }),
        opts.ref === false ? null : h('span', { class: 'k-ev-ref', text: it ? it.ref : '' }),
        h('span', { class: 'k-ev-text' }, EVENT_LEAD[e.type] ? h('b', { text: EVENT_LEAD[e.type] + ' ' }) : null, firstLine(e.text, 200), e.invented ? [' ', ui.invented()] : null));
};
const EVENT_LEAD = { question: 'asks:', report: 'reports:', reply: 'you:', comment: 'tracker:', note: 'note:', finding: 'found:' };
/** A row for a lesson a worker proposed, with Promote and Reject. */
ui.proposalRow = function (p) {
    return h('div', { class: 'k-row k-row-two', 'data-proposal': p.id, 'data-uid': p.uid },
        ui.stateDot('needs-you'),
        h('span', { class: 'k-ref', text: 'proposal ' + p.id }),
        h('span', { class: 'k-two' }, h('span', { class: 'k-text' }, rich(p.text)), h('span', { class: 'k-line2', text: [p.repo ? 'for ' + p.repo : 'for every repository', 'from ' + refOf(p.uid), p.run ? refOf(p.run) : null].filter(Boolean).join(' · ') })),
        ui.button({ label: 'Promote', act: 'promote', tone: 'primary', size: 'sm', onClick: () => K.act.promote(p.id) }),
        ui.button({ label: 'Reject', act: 'reject', size: 'sm', onClick: () => K.act.reject(p.id) }));
};

/** What is working now, as the rail lists it: running first, then what waits on the operator. `data-k="running-now"`. */
ui.working = function ({ limit = 3, more, families } = {}) {
    const mine = (r) => !families || families.includes(r.family);
    const live = K.runs.filter((r) => r.state === 'working' && mine(r)).reverse();
    const blocked = K.runs.filter((r) => r.state === 'needs-you' && mine(r));
    const all = [...live, ...blocked];
    const rows = all.slice(0, limit).map((r) => {
        const of = K.byUid(r.of);
        const waits = r.asks ? 'asks you' : r.state === 'needs-you' ? 'waiting on you' : null;
        return h('a', { class: 'k-rail-row', href: K.href(r.uid), 'data-uid': r.uid, 'data-state': waits ? 'needs-you' : r.state },
            h('span', { class: 'k-rail-top' }, ui.stateDot(waits ? 'needs-you' : r.state), h('b', { text: of ? of.ref : r.ref }), h('span', { class: waits ? 'k-tone-blocked' : null, text: waits || fmt.age(r.started) })),
            h('span', { class: 'k-rail-under', text: r.family === 'ticket' || r.family === 'task' ? (of ? of.title : r.ref) : r.ref }),
            r.family === 'ticket' ? h('span', { class: 'k-rail-under k-mono', text: r.kind + (r.raw.card?.percent != null ? ` · ${r.raw.card.percent}%` : '') }) : null);
    });
    return h('section', { class: 'k-rail', 'aria-label': 'Working', 'data-k': 'running-now' },
        h('div', { class: 'k-rail-head' }, h('span', { class: 'k-label', text: 'Working' }), h('span', { class: 'k-mono k-muted', text: all.length })),
        rows.length ? rows : h('p', { class: 'k-muted', style: 'padding:0 10px;font-size:12px', text: 'nothing working now' }),
        all.length > limit ? h('a', { class: 'k-rail-more', href: more || '#/runs', text: `+${all.length - limit} more` }) : null);
};
/** What the last 24 hours and 30 days cost, as the rail's foot shows it. `data-k="spend-today"`. */
ui.spend = function ({ href } = {}) {
    const line = (label, usd, title) => h('a', { href: href || null, title }, h('span', { class: 'k-label', text: label }), h('span', { text: fmt.usd(usd) }));
    return h('section', { class: 'k-rail', 'aria-label': 'Spent', 'data-k': 'spend-today' }, h('div', { class: 'k-spend' }, line('24h', D.spend.day.cost_usd, 'Spent in the last 24 hours'), line('30d', D.spend.month.cost_usd, 'Spent in the last 30 days')));
};

// ---------------------------------------------------------------------------------------------------------------
// 7. The parts of the one detail page, which every model shows the same.
// ---------------------------------------------------------------------------------------------------------------
const part = (K.part = {});
const lookup = (uid) => {
    const it = K.byUid(uid);
    return it && it.kind && !it.family ? it : null;
};
part.head = function (uid, opts = {}) {
    const it = lookup(uid);
    if (!it) return null;
    const parent = it.parent ? K.byUid(it.parent) : null;
    return h('div', { class: 'k-detail-head', 'data-part': 'head' },
        h('div', { class: 'k-eyebrow' }, ui.kindChip(it.kind), h('span', { class: 'k-mono', text: it.ref }), ui.stateChip(it.state),
            it.repos.length ? h('span', { text: it.repos.join(' · ') }) : null, it.private ? ui.chip('private', 'stopped') : null,
            parent ? h('a', { class: 'k-link', href: K.href(parent.uid), 'data-uid': parent.uid, 'data-k': 'parent', text: `in ${parent.ref}: ${firstLine(parent.title, 60)}` }) : null,
            it.invented ? ui.invented() : null,
            opts.pane ? h('a', { class: 'k-link', style: 'margin-left:auto', href: K.href(uid), 'data-k': 'open-item', 'data-uid': uid, text: `Open ${it.ref}` }) : null),
        // In a pane beside a list the page has its title already: the item's is a heading under it, and links on.
        opts.pane ? h('h2', {}, rich(it.title)) : h('h1', { 'data-k': 'page-title' }, rich(it.title)));
};

/** One attention entry as a card with its action inline. Carries `data-k="need"`, `data-attn` and `data-uid`. */
ui.need = function (a) {
    const body = [];
    const actions = [];
    const runLink = (uid, label) => (uid ? h('a', { class: 'k-link', href: K.href(uid), 'data-k': 'open-run', 'data-uid': uid, text: label || 'Open ' + refOf(uid) }) : null);
    if (a.ask === 'question') {
        const q = a.question || { text: a.text, options: [], recommend: null, run: null };
        const box = h('textarea', { class: 'k-textarea', 'data-k': 'answer-box', placeholder: q.options.length ? 'A letter, or your own words' : 'Your answer', 'aria-label': 'Your answer' });
        const send = () => K.act.answer(a.id, box.value);
        box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(); });
        body.push(h('div', { class: 'k-quote' }, h('small', { text: (q.run ? refOf(q.run) : 'the worker') + ' asks' }), h('div', { class: 'k-text' }, rich(q.text))));
        if (q.options.length) body.push(h('ol', { class: 'k-options' }, q.options.map((o, i) => h('li', {}, h('b', { text: 'ABCDEFGH'[i] }), h('span', { text: o }), 'ABCDEFGH'[i] === q.recommend ? ui.chip('recommended', 'stopped') : null))));
        body.push(box);
        actions.push(ui.button({ label: 'Send', act: 'answer', tone: 'primary', icon: 'send', onClick: send }), runLink(q.run));
    } else if (a.ask === 'plan') {
        body.push(h('p', {}, rich(a.text)));
        if (a.plan?.summary) body.push(h('div', { class: 'k-quote' }, h('small', { text: a.plan.feedback ? 'the feedback plan' : 'the plan' }), h('div', { class: 'k-text' }, rich(a.plan.summary))));
        actions.push(ui.button({ label: 'Approve', act: 'approve-plan', tone: 'primary', icon: 'check', onClick: () => K.act.approvePlan(a.id) }), runLink(a.plan?.run, 'Open the ' + word('run') + ' that wrote it'));
    } else if (a.ask === 'drafts') {
        const drafts = a.drafts ? a.drafts.drafts : [];
        body.push(h('p', {}, rich(a.text)));
        drafts.forEach((d) => body.push(h('div', { class: 'k-quote', 'data-k': 'draft' }, h('small', { text: [`reply ${d.number}`, d.kind === 'pr' ? 'on the PR' : 'in a thread', d.stance, d.edited ? 'edited by you' : null].filter(Boolean).join(' · ') }), h('div', { class: 'k-text' }, d.text ? rich(d.text) : `a ${d.reaction} reaction, no words`))));
        actions.push(ui.button({ label: 'Send all', act: 'send-drafts', tone: 'primary', icon: 'send', onClick: () => K.act.sendDrafts(a.id) }));
    } else if (a.ask === 'review') {
        body.push(h('p', {}, rich(a.text)));
        for (const id of a.reviews) {
            const r = K.reviews.find((x) => x.id === id);
            if (!r) continue;
            body.push(h('div', { class: 'k-quote', 'data-review': id },
                h('small', { text: [`review ${id}`, r.raw.persona ? 'as ' + r.raw.persona : null, r.raw.verdict, r.raw.findings ? `${plural(r.raw.findings, 'finding')}, worst ${r.raw.worst}` : null].filter(Boolean).join(' · ') }),
                h('div', { class: 'k-text', text: r.raw.summary || r.raw.note || '' }),
                h('div', { class: 'k-need-actions', style: 'margin-top:8px' },
                    r.draft === 'waiting' ? ui.button({ label: 'Publish', act: 'publish-review', tone: 'primary', size: 'sm', attrs: { 'data-review': id }, onClick: () => K.act.publishReview(id) }) : ui.chip(r.draft || 'no draft', 'done'),
                    h('a', { class: 'k-link', href: K.href(r.uid), 'data-k': 'open-review', 'data-uid': r.uid, text: 'Read it whole' }))));
        }
    } else if (a.ask === 'finding') {
        body.push(h('p', {}, h('b', { text: a.found.title })), a.found.detail ? h('p', { class: 'k-muted' }, rich(a.found.detail)) : null, a.found.link ? h('p', { class: 'k-mono k-muted', style: 'font-size:12px', text: a.found.link }) : null);
        actions.push(ui.button({ label: 'File a ' + word('ticket'), act: 'file-ticket', tone: 'primary', icon: 'plus', onClick: () => K.act.fileTicket(a.id) }), ui.button({ label: 'Dismiss', act: 'dismiss', onClick: () => K.act.dismiss(a.id) }));
    } else if (a.ask === 'failed') {
        body.push(h('p', {}, rich(a.text)));
        actions.push(a.run ? ui.button({ label: 'Open ' + refOf(a.run), href: K.href(a.run), attrs: { 'data-k': 'open-run', 'data-uid': a.run } }) : null);
    } else if (a.ask === 'changed') {
        const x = K.byUid(a.uid).raw;
        body.push(h('p', { text: `New since you last looked (version ${x.seen_version} to ${x.brief.version}):` }), h('ul', { class: 'k-options' }, x.changed.map((c) => h('li', {}, h('b', { text: '·' }), h('span', {}, rich(c))))));
        actions.push(ui.button({ label: 'Mark read', act: 'mark-read', onClick: () => K.act.dismiss(a.id) }));
    } else {
        body.push(h('p', {}, rich(a.text)));
        if (a.uid && a.reason !== 'needs_reviewer') actions.push(ui.button({ label: 'Dismiss', act: 'dismiss', onClick: () => K.act.dismiss(a.id) }));
    }
    return h('section', { class: 'k-need', 'data-k': 'need', 'data-attn': a.reason, 'data-uid': a.uid || 'workspace', 'data-severity': a.severity },
        h('div', { class: 'k-need-head' }, ui.chip(a.verb, SEV_TONE[a.severity]), h('span', { class: 'k-mono', text: a.reason }), h('span', { text: 'for ' + fmt.age(a.since) }),
            a.derived ? ui.chip('not yet on the attention list: the ticket says its plan waits', 'invented') : null, a.invented ? ui.invented() : null),
        h('div', { class: 'k-need-body' }, body, actions.filter(Boolean).length ? h('div', { class: 'k-need-actions' }, actions) : null));
};
part.needs = function (uid) {
    const open = K.attentionOf(uid);
    return open.length ? h('div', { 'data-part': 'needs', 'data-k': 'needs' }, h('div', { class: 'k-label', style: 'margin-bottom:8px', text: open.some((a) => a.blocking) ? 'Needs you' : 'For you to see' }), open.map(ui.need)) : null;
};

const WHO = { worker: 'worker', operator: 'you', tracker: 'tracker', harness: 'canopy', overseer: 'overseer', reviewer: 'reviewer' };
const LINE_TONE = { failed: 'failed', working: 'running', 'needs-you': 'blocked', done: 'done' };
/** One event of a thread: a message as a bubble, anything else as a small line that links on. */
function threadEntry(e) {
    if (e.msg) {
        const kind = e.type === 'question' ? 'question' : e.type === 'reply' ? 'reply' : e.type === 'comment' ? 'comment' : e.type === 'note' ? 'note' : 'report';
        return h('div', { class: 'k-msg', 'data-msg': kind, 'data-event': e.type },
            h('div', { class: 'k-msg-head' }, h('b', { text: WHO[e.actor] + (kind === 'question' ? ' asks' : kind === 'report' ? ' reports' : kind === 'comment' ? ' comment' : '') }), h('span', { text: fmt.time(e.at) }),
                e.run ? h('a', { href: K.href(e.run), text: refOf(e.run) }) : null, e.invented ? ui.invented() : null),
            h('div', { class: 'k-text' }, rich(e.text)));
    }
    const d = e.decision;
    const href = e.run ? K.href(e.run) : d && d.tick != null ? K.href('tick:' + d.tick) : null;
    return h(href ? 'a' : 'div', { class: 'k-line', href, 'data-event': e.type, 'data-tone': LINE_TONE[e.state], 'data-k': d ? 'decision' : null, 'data-subject': d ? d.subject : null },
        h('span', { class: 'k-line-time', text: fmt.time(e.at) }),
        h('span', { class: 'k-line-text' }, d ? [h('b', { text: (d.derived ? 'canopy holds it: ' : `tick ${d.tick} decided `) + d.action }), '  ', rich(d.rationale)] : [WHO[e.actor] === 'you' ? 'you ' : null, rich(firstLine(e.text, 220))],
            e.invented ? [' ', ui.invented()] : null));
}
part.thread = function (uid, opts = {}) {
    const it = lookup(uid);
    const events = K.eventsOf(uid).filter((e) => e.type !== 'round' || opts.rounds);
    const box = h('textarea', { class: 'k-textarea', 'data-k': 'say-box', placeholder: it && it.kind === 'exploration' ? 'Advice for its next round' : 'Say something to canopy about this', 'aria-label': 'Say something' });
    return ui.panel({ title: opts.title || 'Thread', count: events.length, flush: true, k: 'thread' },
        events.length ? h('div', { class: 'k-thread' }, events.map(threadEntry)) : ui.empty('Nothing in the journal about this yet.'),
        it && it.kind !== 'pr' && opts.box !== false ? h('div', { style: 'padding:0 14px 14px;display:flex;gap:8px;align-items:flex-end' }, box, ui.button({ label: 'Send', act: 'advise', onClick: () => K.act.advise(uid, box.value) })) : null);
};

function factsOf(it) {
    const rows = [['State', [ui.stateChip(it.state)]], ['Journal says', [h('span', { class: 'k-mono', text: it.phase || '—' })]]];
    const raw = it.raw;
    const line = (uid, left, right) => h('a', { class: 'k-fact-line', href: K.href(uid), 'data-uid': uid }, left, right != null ? h('span', { class: 'k-mono k-muted', text: right }) : null);
    if (it.repos.length) rows.push(['Repos', it.repos.map((r) => ui.chip(r, 'plain'))]);
    if (raw.branch) rows.push(['Branch', [h('span', { class: 'k-mono', style: 'font-size:12px', text: raw.branch })]]);
    if (it.parent) rows.push([Word('epic'), [line(it.parent, [h('span', { class: 'k-mono', text: it.parent }), raw.membership?.entries?.length ? h('span', { class: 'k-muted', text: 'entries ' + raw.membership.entries.join(', ') }) : null])]]);
    if (it.kind === 'epic') rows.push(['Plan', [h('span', { text: raw.plan ? `plan ${raw.plan.id}, ${raw.plan.status}` : 'none yet' })]], ['Entries', [h('span', { text: raw.entries != null ? `${raw.entries_with_members} of ${raw.entries} have a ${word('ticket')}` : '—' })]]);
    if (it.schedule) rows.push(['Schedule', [h('span', { text: it.schedule.text })]], ['Next due', [h('span', { class: 'k-mono', text: it.schedule.due ? `${fmt.until(it.schedule.due)} (${String(it.schedule.due).slice(11, 16)})` : '—' })]]);
    if (it.schedule?.when) rows.push(['When', [h('span', { class: 'k-muted', text: it.schedule.when })]]);
    if (it.kind === 'exploration' && raw.brief) {
        rows.push(['Brief', [h('span', { text: `version ${raw.brief.version}, you read ${raw.seen_version}` })]], ['Budget', [h('span', { class: 'k-mono', text: `round ${raw.rounds.at(-1)[0]} of ${raw.max_rounds} · ${fmt.usd(raw.cost_usd)} of ${fmt.usd(raw.max_cost_usd)}` })]],
            ['Sources', raw.sources.map(([name, path]) => h('span', { class: 'k-fact-line', title: path }, ui.chip(name, 'plain'), h('span', { class: 'k-mono k-muted k-truncate', text: path })))]);
        if (raw.until) rows.push(['Until', [h('span', { class: 'k-muted', text: raw.until })]]);
    }
    if (it.kind === 'task' && raw.channel) rows.push(['Handed over', [h('span', { text: `${fmt.time(raw.submitted_at)}, from the ${raw.channel === 'cli' ? 'CLI' : 'web UI'}` })]]);
    if (raw.filed) rows.push(['Filed from', [line(raw.filed.from, h('span', { class: 'k-mono', text: raw.filed.from }), 'finding')]]);
    if (it.runs.length) rows.push([Word('run', 2), it.runs.slice(0, 8).map((r) => line(r.uid, [ui.stateDot(r.asks ? 'needs-you' : r.state), h('span', { class: 'k-mono', text: r.ref.replace(/^.* run /, 'run ') }), h('span', { class: 'k-muted', text: r.kind })], fmt.usd(r.cost))).concat(it.runs.length > 8 ? [h('span', { class: 'k-muted', text: `and ${it.runs.length - 8} earlier` })] : []), true]);
    if (it.prs.length && it.kind !== 'pr') rows.push([it.prs.length === 1 ? 'PR' : 'PRs', it.prs.map((p) => line(p.uid, [h('span', { class: 'k-mono', text: p.ref }), p.phase ? h('span', { class: 'k-muted', text: p.phase }) : null])), true]);
    if (raw.limits?.length) rows.push(['Attempts', raw.limits.map((l) => h('span', { class: 'k-fact-line' }, h('span', { text: l.kind }), h('span', { class: 'k-mono k-muted', text: `${l.runs} of ${l.limit + l.granted}` }))), true]);
    rows.push(['Cost', [h('span', { class: 'k-mono', text: fmt.usd(it.cost) })]]);
    return rows;
}
part.facts = function (uid) {
    const it = lookup(uid);
    if (!it) return null;
    return ui.panel({ title: 'Facts', k: 'facts' }, h('dl', { class: 'k-facts', 'data-part': 'facts' }, factsOf(it).map(([k, v, col]) => [h('dt', { text: k }), h('dd', { class: col ? 'k-col' : null }, v)])));
};
/** What the operator wrote, when it says more than the title does. */
part.about = function (uid) {
    const it = lookup(uid);
    if (!it || !it.text || it.text.replace(/\.$/, '') === it.title) return null;
    const title = { task: 'What you asked for', epic: 'What you asked for', chore: 'When it runs', exploration: 'It runs until', pr: 'Your note to the reviewer', ticket: 'From the finding' }[it.kind];
    return ui.panel({ title, k: 'about' }, h('div', { class: 'k-text', style: 'max-width:86ch' }, rich(it.text)));
};

/** What sits under an item: an epic's entries and members, a chore's findings and runs, a task's report, a PR's reviews. */
part.children = function (uid) {
    const it = lookup(uid);
    if (!it) return null;
    const raw = it.raw;
    const out = [];
    const memberRow = (key, indent) => (K.byUid('ticket:' + key) ? ui.row(K.byUid('ticket:' + key), { indent, parent: false, kind: false }) : h('div', { class: 'k-row', 'data-indent': indent }, h('span', { class: 'k-ref', text: key })));
    if (it.kind === 'epic') {
        const o = raw.outline;
        if (o) {
            const idText = (xs) => xs.map((x) => h('div', { class: 'k-idline' }, h('span', { text: x.id }), h('span', {}, rich(x.text))));
            out.push(ui.panel({ title: `Plan ${o.plan_id}, ${o.source}`, k: 'plan' }, h('div', { class: 'k-label', text: 'Requirements' }), idText(o.requirements), o.contracts.length ? [h('div', { class: 'k-label', text: 'Contracts' }), idText(o.contracts)] : null));
            const listed = new Set(o.entries.flatMap((e) => e.members));
            out.push(ui.panel({ title: `Entries and their ${word('ticket', 2)}`, count: `${raw.entries_with_members} of ${o.entries.length} filed`, flush: true, k: 'children' }, h('div', { class: 'k-list' },
                o.entries.map((e) => [
                    h('div', { class: 'k-row', 'data-entry': e.id }, h('span', { class: 'k-ref', style: 'width:28px', text: e.id }), h('span', { class: 'k-title', text: e.title }), h('span', { class: 'k-meta' }, e.after.length ? h('span', { text: 'after ' + e.after.join(', ') }) : null, h('span', { text: e.repos.join(' ') }), e.members.length ? null : ui.chip(e.trivial ? 'trivial' : `no ${word('ticket')} yet`, 'stopped'))),
                    e.members.map((key) => memberRow(key, 1)),
                ]),
                raw.members_list.filter((m) => !listed.has(m.key)).map((m, i) => [i === 0 ? h('div', { class: 'k-group-head' }, h('span', { class: 'k-label', text: 'Members of no entry' })) : null, memberRow(m.key, 1)]))));
        } else {
            out.push(ui.panel({ title: 'Plan', k: 'children' }, ui.empty(raw.standing === 'planning' ? 'A planner is writing the first plan now.' : 'No plan yet.')));
        }
    } else if (it.kind === 'chore') {
        const open = (raw.findings || []).filter((f) => !f.dismissed && !K.attentionAll.some((a) => a.reason === f.id && a.resolved));
        out.push(ui.panel({ title: 'Open findings', count: open.length, flush: true, k: 'findings' }, open.length ? h('div', { class: 'k-list' }, open.map((f) => h('div', { class: 'k-row k-row-two', 'data-finding': f.id }, ui.stateDot('queued'), h('span', { class: 'k-two' }, h('span', { text: f.title }), h('span', { class: 'k-line2', text: f.detail })), h('span', { class: 'k-age', text: fmt.age(f.since) })))) : ui.empty('No open finding.')));
        out.push(ui.panel({ title: Word('run', 2), count: it.runs.length, flush: true, k: 'children' }, ui.list(it.runs.map((r) => ui.runRow(r, { of: false })), 'It has not run yet.')));
    } else if (it.kind === 'task') {
        const report = (raw.messages || []).filter((m) => m.kind === 'report').at(-1);
        out.push(ui.panel({ title: 'What it found', k: 'report' }, report ? h('div', { class: 'k-text', 'data-k': 'report', style: 'max-width:86ch' }, rich(report.body)) : ui.empty(it.state === 'working' ? 'Its run is still working.' : 'No report yet.'),
            raw.tickets?.length ? h('div', { class: 'k-inline' }, h('span', { class: 'k-label', text: `${Word('ticket', 2)} it filed` }), raw.tickets.map((t) => ui.chip(t.key, 'plain'))) : null));
    } else if (it.kind === 'pr') {
        const mine = K.reviews.filter((r) => r.pr === it.uid);
        out.push(ui.panel({ title: `canopy's ${word('review', 2)} of it`, count: mine.length, flush: true, k: 'children' }, ui.list(mine.map(reviewRow), raw.review_request && !raw.review_request.ended_at ? 'You asked for a review; none has started yet.' : 'None.')));
    } else if (it.kind === 'ticket' && raw.pieces?.length) {
        out.push(ui.panel({ title: 'Pieces', count: raw.pieces.length, flush: true, k: 'children' }, h('div', { class: 'k-list' }, raw.pieces.map((p) => h('div', { class: 'k-row' }, ui.stateDot(p.state === 'started' ? 'working' : 'queued'), h('span', { class: 'k-ref', text: p.key }), h('span', { class: 'k-title k-muted', text: p.state.replace('_', ' ') }), h('span', { class: 'k-meta', text: p.repo }))))));
    } else if (it.kind === 'exploration') {
        out.push(...explorationPanels(it));
    }
    return out.length ? h('div', { class: 'k-stack', 'data-part': 'children' }, out) : null;
};
function reviewRow(r) {
    const raw = r.raw;
    const tone = raw.state === 'failed' ? 'failed' : raw.worst === 'blocking' ? 'failed' : raw.worst === 'major' ? 'blocked' : 'done';
    return h('a', { class: 'k-row k-row-two', href: K.href(r.uid), 'data-uid': r.uid },
        ui.stateDot(raw.state === 'failed' ? 'failed' : 'done'), h('span', { class: 'k-ref', text: 'review ' + r.id }),
        h('span', { class: 'k-two' }, h('span', { class: 'k-line1' }, h('span', { class: 'k-truncate', text: raw.title || short(raw.pr_url) }), h('span', { class: 'k-mono k-muted', text: short(raw.pr_url) })), h('span', { class: 'k-line2', text: raw.summary || raw.note || '' })),
        h('span', { class: 'k-meta' }, ui.chip(raw.verdict ? (raw.findings ? `${plural(raw.findings, 'finding')}, worst ${raw.worst}` : raw.verdict) : 'no result', tone), raw.persona ? h('span', { text: 'as ' + raw.persona }) : null, r.draft ? ui.chip('draft ' + r.draft, r.draft === 'waiting' ? 'blocked' : 'done') : null),
        h('span', { class: 'k-age', text: fmt.age(raw.ended_at || raw.started_at) }));
}
ui.reviewRow = reviewRow;
/** A row for any pull request: one canopy reviewed for you is an item's row, a loop's own names its ticket. */
ui.prRow = function (pr, opts = {}) {
    if (!pr.loop && lookup(pr.uid)) return ui.row(lookup(pr.uid), opts);
    const ticket = pr.ticket ? K.byUid(pr.ticket) : null;
    const tone = pr.phase === 'merged' ? 'done' : pr.phase === 'ci_red' ? 'failed' : 'stopped';
    return h('a', { class: 'k-row', href: opts.href || K.href(pr.uid), 'data-uid': pr.uid, 'data-kind': 'pr' },
        ui.stateDot(ticket ? ticket.state : 'queued'), opts.kind === false ? null : h('span', { class: 'k-kind' }, ui.kindChip('pr')), h('span', { class: 'k-ref', text: pr.ref }), h('span', { class: 'k-title', text: pr.title || pr.ref }),
        h('span', { class: 'k-meta' }, pr.phase ? ui.chip(pr.phase, tone) : null, ticket ? h('span', { class: 'k-mono', text: ticket.ref }) : null, ui.chip("the loop's own", 'stopped')), h('span', { class: 'k-age', text: fmt.age(pr.since) }));
};
function adviceBox(uid) {
    const box = h('textarea', { class: 'k-textarea', 'data-k': 'say-box', placeholder: 'Advice for its next round', 'aria-label': 'Advice' });
    return h('div', { style: 'display:flex;gap:8px;align-items:flex-end' }, box, ui.button({ label: 'Send', act: 'advise', onClick: () => K.act.advise(uid, box.value) }));
}
/** An exploration's page, to the other session's shape: its living brief first, then its rounds and the advice. */
function explorationPanels(it) {
    const x = it.raw;
    const b = x.brief;
    // One handed over in this session has had no round yet, so it has no brief to draw.
    if (!b) return [ui.panel({ title: 'The brief', k: 'brief' }, h('p', { class: 'k-muted', text: 'None yet: the first round writes it.' }))];
    const cite = ([source, file, text]) => h('div', { class: 'k-idline' }, h('span', {}, ui.chip(source, 'plain', { title: file })), h('span', {}, rich(text), ' ', h('span', { class: 'k-mono k-muted', style: 'font-size:11.5px', text: file })));
    const TONE = { revised: 'done', unchanged: 'stopped', refused: 'blocked', stuck: 'blocked', done: 'running', failed: 'failed' };
    const mine = S.advice.filter((a) => a.uid === it.uid);
    return [
        ui.panel({ title: 'The brief', count: `version ${b.version}, ${fmt.age(b.at)} ago`, actions: [ui.chip(`confidence ${b.confidence}`, b.confidence === 'high' ? 'running' : b.confidence === 'medium' ? 'done' : 'stopped'), ui.invented()], k: 'brief' },
            h('div', { class: 'k-label', text: 'What it thinks now' }), h('p', { class: 'k-text', style: 'max-width:86ch' }, rich(b.thinking)),
            h('div', { class: 'k-label', text: 'Candidates' }),
            b.candidates.map((c) => h('div', { class: 'k-quote', style: 'max-width:none', 'data-candidate': c.key }, h('small', {}, c.key, c.key === b.leading ? '  · leading' : ''), h('div', { style: 'margin-bottom:6px' }, rich(c.claim)),
                c.for.length ? [h('div', { class: 'k-label k-tone-running', text: 'for' }), c.for.map(cite)] : null, c.against.length ? [h('div', { class: 'k-label k-tone-failed', style: 'margin-top:4px', text: 'against' }), c.against.map(cite)] : null)),
            b.open_questions.length ? [h('div', { class: 'k-label', text: 'Open questions' }), h('ul', { class: 'k-options' }, b.open_questions.map((q) => h('li', {}, h('b', { text: '?' }), h('span', { text: q }))))] : null,
            b.dead_ends.length ? [h('div', { class: 'k-label', text: 'Dead ends, and why' }), h('ul', { class: 'k-options' }, b.dead_ends.map(([claim, why]) => h('li', {}, h('b', { text: '×' }), h('span', {}, claim, ' ', h('span', { class: 'k-muted', text: why })))))] : null),
        ui.panel({ title: 'Advice, and how a round answered it', count: x.advice.length + mine.length, k: 'advice' },
            x.advice.length + mine.length ? null : h('p', { class: 'k-muted', text: 'You have given none yet.' }),
            x.advice.map(([at, text, round, answer]) => h('div', {}, h('div', { class: 'k-quote' }, h('small', { text: 'you, ' + fmt.time(at) }), text), h('div', { class: 'k-quote', style: 'margin:4px 0 0 18px' }, h('small', { text: `answered by round ${round}` }), answer))),
            mine.map((a) => h('div', { class: 'k-quote' }, h('small', { text: 'you, just now · the next round answers it' }), a.text)),
            x.status === 'stopped' ? null : adviceBox(it.uid)),
        ui.panel({ title: 'Rounds', count: `${x.rounds.at(-1)[0]} of ${x.max_rounds}`, flush: true, k: 'rounds' }, h('div', { class: 'k-list' }, x.rounds.slice().reverse().map(([round, at, step, outcome, note]) =>
            h('div', { class: 'k-ev', 'data-round': round }, h('span', { class: 'k-ev-time', text: fmt.time(at) }), h('span', { class: 'k-ev-ref', style: 'width:64px', text: 'round ' + round }), h('span', { class: 'k-ev-actor', text: step }), h('span', { class: 'k-ev-text k-wrap' }, rich(note)), ui.chip(outcome, TONE[outcome]))))),
    ];
}

// ---------------------------------------------------------------------------------------------------------------
// 8. Views: finished pages every model uses as they are, so a detail page is the same whatever the navigation.
// ---------------------------------------------------------------------------------------------------------------
const view = (K.view = {});
/** A page's root. `data-k="view"`, `data-view` and `data-uid` say what it shows: the journeys check them. */
const page = (kind, uid, ...children) => h('div', { class: 'k-page', 'data-k': 'view', 'data-view': kind, 'data-uid': uid }, children);
const missing = (uid) => page('missing', uid, ui.pageHead({ title: 'Nothing by that name' }), ui.panel(null, ui.empty(`The demo journal holds no ${uid}.`)));
const facts = (rows) => ui.panel({ title: 'Facts', k: 'facts' }, h('dl', { class: 'k-facts' }, rows.filter(Boolean).map(([k, v]) => [h('dt', { text: k }), h('dd', {}, v == null || v === '' ? '—' : v)])));
const mono = (text) => h('span', { class: 'k-mono', style: 'font-size:12.5px', text });
const link = (uid, text, k) => h('a', { class: 'k-link', href: K.href(uid), 'data-uid': uid, 'data-k': k, text: text || refOf(uid) });
const detail = (main, side) => h('div', { class: 'k-detail' }, h('div', { class: 'k-detail-main' }, main), h('div', { class: 'k-detail-side' }, side));

/**
 * The one detail page, for an item of any kind. `opts.parts` reorders or drops its parts: names of `K.part`, or a
 * function of the uid giving a node. `facts` always sits in the side column, `head` on top.
 */
view.item = function (uid, opts = {}) {
    const it = lookup(uid);
    if (!it) return K.byUid(uid)?.family ? view.run(uid) : K.byUid(uid)?.url ? view.pr(uid) : missing(uid);
    const order = opts.parts || (it.kind === 'exploration' ? ['head', 'needs', 'children', 'facts'] : ['head', 'needs', 'about', 'children', 'thread', 'facts']);
    const made = order.map((p) => [p, typeof p === 'function' ? p(uid) : part[p] ? part[p](uid) : null]).filter(([, el]) => el);
    const pick = (name) => made.filter(([p]) => p === name).map(([, el]) => el);
    const main = made.filter(([p]) => p !== 'head' && p !== 'facts').map(([, el]) => el);
    return page('item', uid, pick('head'), pick('facts').length ? detail(main, pick('facts')) : h('div', { class: 'k-stack' }, main));
};

/** A run of any kind: what it was, how it ended, its progress, the question it asks, and what it said. */
view.run = function (uid) {
    const run = K.byUid(uid);
    if (!run || !run.family) return missing(uid);
    if (run.family === 'review') return view.review(run.review.id);
    const raw = run.raw;
    const of = K.byUid(run.of);
    const card = raw.card;
    const asks = K.attention.filter((a) => a.question?.run === uid);
    const dispatched = K.decisions.find((d) => d.uid === run.of && d.tick != null && d.action === 'dispatch:' + run.kind && Date.parse(d.at) <= Date.parse(run.started));
    const tone = run.state === 'failed' ? 'k-tone-failed' : null;
    return page('run', uid,
        h('div', { class: 'k-detail-head' },
            h('div', { class: 'k-eyebrow' }, ui.chip(word('run'), 'kind'), mono(run.ref), ui.stateChip(run.asks ? 'needs-you' : run.state), ui.chip(run.kind + (raw.reasons?.length ? ': ' + raw.reasons.join(' + ') : ''), 'stopped'),
                of ? h('a', { class: 'k-link', href: K.href(of.uid), 'data-k': 'run-item', 'data-uid': of.uid, text: `of ${of.ref}: ${firstLine(of.title, 70)}` }) : null),
            h('h1', { 'data-k': 'page-title', text: `${cap(run.ref)}, ${run.state === 'working' ? 'running for ' + fmt.dur(run.started) : run.state === 'needs-you' ? 'ended with a question' : run.state === 'done' ? 'done in ' + fmt.dur(run.started, run.ended) : run.state + ' after ' + fmt.dur(run.started, run.ended)}` })),
        detail([
            asks.length ? h('div', { 'data-k': 'needs' }, asks.map(ui.need)) : null,
            card ? ui.panel({ title: 'Progress', count: card.percent != null ? card.percent + '%' : null, k: 'progress' },
                card.summary ? h('p', { text: card.summary }) : null,
                card.percent != null ? h('div', { class: 'k-meter' }, h('i', { style: `width:${card.percent}%` })) : null,
                h('dl', { class: 'k-facts' }, card.now ? [h('dt', { text: 'Now' }), h('dd', { text: card.now })] : null, card.next?.length ? [h('dt', { text: 'Next' }), h('dd', { text: card.next.join(', then ') })] : null, card.stuck ? [h('dt', { text: 'Stuck' }), h('dd', { text: card.stuck })] : null),
                card.steps?.length ? h('ul', { class: 'k-steps' }, card.steps.map((s) => h('li', { 'data-status': s.status }, ui.stateDot({ done: 'done', working: 'working', skipped: 'stopped' }[s.status] || 'queued'), h('span', { text: s.title }), s.stage ? ui.chip(s.stage, 'stopped') : null))) : null) : null,
            ui.panel({ title: run.state === 'working' ? 'What it is doing' : 'What it said', k: 'said' },
                run.summary ? h('div', { class: 'k-text ' + (tone || ''), 'data-k': 'run-said', style: 'max-width:86ch' }, rich(run.summary)) : raw.activity ? h('p', {}, 'Last seen running ', h('code', { text: raw.activity.did }), ` (${raw.activity.tool}), ${fmt.age(raw.activity.at)} ago.`) : ui.empty(run.state === 'working' ? 'It has reported nothing yet.' : 'It left no summary.'),
                run.state === 'failed' && raw.session_id ? h('p', { class: 'k-muted', style: 'font-size:12.5px' }, 'Its log and session stay on disk: ', h('code', { text: raw.log_path || raw.session_id })) : null),
        ], [
            facts([
                ['State', ui.stateChip(run.asks ? 'needs-you' : run.state)], ['Journal says', mono(raw.status)], ['Kind', mono(run.kind + (raw.reasons?.length ? ' (' + raw.reasons.join(', ') + ')' : ''))],
                [cap(word(of?.kind || 'ticket')), of ? link(of.uid, of.ref, 'run-item') : null],
                dispatched ? [Word('tick'), link('tick:' + dispatched.tick, `tick ${dispatched.tick} started it`, 'run-tick')] : null,
                ['Started', mono(fmt.time(run.started))], ['Ended', run.ended ? mono(fmt.time(run.ended)) : 'still running'], ['Took', mono(fmt.dur(run.started, run.ended))], ['Cost', mono(fmt.usd(run.cost))],
                raw.new_tokens ? ['Tokens', mono(raw.new_tokens.toLocaleString('en-US'))] : null, raw.persona ? ['Persona', raw.persona] : null, raw.model ? ['Model', mono(raw.model)] : null,
                raw.branch ? ['Branch', mono(raw.branch)] : null, raw.worktrees?.length ? [Word('worktree', 2), raw.worktrees.join(', ')] : null, raw.session_id ? [Word('session'), mono(raw.session_id)] : null,
                raw.prs?.length ? ['PRs', raw.prs.map((u) => link(prInfo(u).uid, short(u)))] : null,
            ]),
        ]));
};
/** Every run, the running ones first. `filter` is `{family, state, of, kind}` or a function of a run. */
view.runs = function (filter = {}, opts = {}) {
    const keep = typeof filter === 'function' ? filter : (r) => Object.entries(filter).every(([k, v]) => v == null || [].concat(v).includes(r[k]));
    const all = K.runs.filter(keep);
    const live = all.filter((r) => r.state === 'working');
    const asking = all.filter((r) => r.state === 'needs-you');
    const ended = all.filter((r) => r.state !== 'working' && r.state !== 'needs-you');
    const cap40 = opts.limit || 40;
    return page('runs', null,
        opts.head === false ? null : ui.pageHead({ title: opts.title || Word('run', 2), sub: opts.sub || `Every ${word('run')} of every kind: workers on ${word('ticket', 2)}, ${word('task', 2)}, ${word('chore', 2)}, ${word('review', 2)} and ${word('epic')} plans. Running first.` }),
        opts.before,
        ui.panel({ title: 'Running now', count: live.length, flush: true, k: 'running-now' }, ui.list(live.map((r) => ui.runRow(r)), 'Nothing is running now.')),
        asking.length ? ui.panel({ title: 'Ended with a question for you', count: asking.length, flush: true }, ui.list(asking.map((r) => ui.runRow(r)))) : null,
        ui.panel({ title: 'Ended', count: ended.length, flush: true }, ui.list(ended.slice(0, cap40).map((r) => ui.runRow(r)), 'None ended yet.'), ended.length > cap40 ? h('div', { class: 'k-empty', text: `${ended.length - cap40} earlier ${word('run', 2)} not shown.` }) : null));
};

const tickRow = (t) => h('a', { class: 'k-row', href: K.href('tick:' + t.id), 'data-uid': 'tick:' + t.id },
    ui.stateDot(t.status === 'ok' ? 'done' : t.status === 'running' ? 'working' : 'failed'), h('span', { class: 'k-ref', text: 'tick ' + t.id }), h('span', { class: 'k-title', text: firstLine(t.summary, 120) }),
    h('span', { class: 'k-meta' }, h('span', { text: 'woken by ' + t.woken_by }), t.idle ? ui.chip('idle', 'stopped') : null, h('span', { class: 'k-mono', text: `${t.decisions} decisions` })),
    h('span', { class: 'k-cost', text: fmt.usd(t.cost_usd) }), h('span', { class: 'k-age', text: fmt.age(t.started_at) }));
const holds = () => K.decisions.filter((d) => d.derived);
const holdsPanel = () => (holds().length ? ui.panel({ title: 'Held with no decision', count: holds().length, flush: true, k: 'holds' }, h('div', { class: 'k-list' }, holds().map((d) => ui.decisionRow(d)))) : null);
/** The overseer's ticks, newest first, each with the first of its decisions; then what canopy holds with none. */
view.ticks = function (opts = {}) {
    return page('ticks', null,
        opts.head === false ? null : ui.pageHead({ title: Word('tick', 2), sub: `Each ${word('tick')} is one pass of the overseer: what it read, what it decided for each ${word('ticket')}, and why.` }),
        D.ticks.map((t) => {
            const mine = K.decisions.filter((d) => d.tick === t.id);
            return ui.panel({ flush: true, k: 'tick' }, h('div', { class: 'k-list' }, tickRow(t), mine.slice(0, 6).map((d) => ui.decisionRow(d, { time: false })),
                mine.length > 6 ? h('a', { class: 'k-ev k-link', href: K.href('tick:' + t.id), text: `all ${mine.length} decisions of tick ${t.id}` }) : null));
        }),
        holdsPanel());
};
view.tick = function (id) {
    const t = D.ticks.find((x) => String(x.id) === String(id));
    if (!t) return missing('tick:' + id);
    const mine = K.decisions.filter((d) => d.tick === t.id);
    return page('tick', 'tick:' + t.id,
        h('div', { class: 'k-detail-head' }, h('div', { class: 'k-eyebrow' }, ui.chip(word('tick'), 'kind'), mono('tick ' + t.id), ui.stateChip(t.status === 'ok' ? 'done' : 'failed'), t.idle ? ui.chip('idle', 'stopped') : null, t.dry_run ? ui.chip('dry run', 'stopped') : null),
            h('h1', { 'data-k': 'page-title', text: `${Word('tick')} ${t.id}: ${firstLine(t.summary, 80)}` })),
        detail([
            ui.panel({ title: 'What it decided', count: mine.length === t.decisions ? mine.length : `${mine.length} about ${word('ticket', 2)}, of ${t.decisions}`, flush: true, k: 'decisions' }, ui.list(mine.map((d) => ui.decisionRow(d, { time: false })), 'It decided nothing.')),
            t.summary.includes('\n') ? ui.panel('Its summary', h('div', { class: 'k-text', text: t.summary })) : null,
        ], [facts([['Status', mono(t.status)], ['Woken by', t.woken_by], ['Started', mono(fmt.time(t.started_at))], ['Took', mono(fmt.dur(t.started_at, t.ended_at))], ['Cost', mono(fmt.usd(t.cost_usd))], ['Tokens', mono(t.new_tokens.toLocaleString('en-US'))], ['canopy', mono(t.canopy_version)], [Word('session'), mono(t.session_id)]])]));
};

/** One of canopy's reviews: its verdict, its findings, and its draft, with Publish while the draft waits. */
view.review = function (id) {
    const r = K.reviews.find((x) => String(x.id) === String(id));
    if (!r) return missing('review:' + id);
    const raw = r.raw;
    const draft = raw.draft_detail;
    const SEV = { blocking: 'failed', major: 'blocked', minor: 'stopped' };
    return page('review', r.uid,
        h('div', { class: 'k-detail-head' },
            h('div', { class: 'k-eyebrow' }, ui.chip(word('review'), 'kind'), mono('review ' + r.id), ui.stateChip(raw.state === 'failed' ? 'failed' : 'done'), raw.verdict ? ui.chip(raw.verdict, raw.verdict === 'clean' ? 'running' : SEV[raw.worst] || 'stopped') : null, link(r.pr, `of ${short(raw.pr_url)}`, 'review-pr')),
            h('h1', { 'data-k': 'page-title', text: raw.title || short(raw.pr_url) })),
        detail([
            ui.panel({ title: 'What it found', count: raw.findings, k: 'findings' },
                raw.summary ? h('p', { 'data-k': 'review-summary', text: raw.summary }) : h('p', { class: 'k-tone-failed', text: raw.note || 'No result.' }),
                raw.findings_list.map((f) => h('div', { class: 'k-quote', style: 'max-width:none', 'data-k': 'finding' }, h('small', {}, ui.chip(f.severity, SEV[f.severity]), '  ', f.location || ''), h('b', { style: 'font-weight:500' }, rich(f.title)), h('div', { class: 'k-text k-muted' }, rich(f.detail))))),
            draft ? ui.panel({ title: 'The draft for GitHub', count: r.draft, k: 'draft', actions: r.draft === 'waiting' ? ui.button({ label: 'Publish', act: 'publish-review', tone: 'primary', size: 'sm', attrs: { 'data-review': r.id }, onClick: () => K.act.publishReview(r.id) }) : ui.chip(r.draft, 'done') },
                draft.body ? h('div', { class: 'k-text' }, rich(draft.body)) : null,
                draft.comments.map((c) => h('div', { class: 'k-quote', style: 'max-width:none' }, h('small', { text: `${c.path}:${c.line}` }), h('div', { class: 'k-text' }, rich(c.text)))),
                !draft.body && !draft.comments.length ? h('p', { class: 'k-muted', text: 'An approval with no comment.' }) : null) : null,
        ], [facts([['Verdict', raw.verdict || 'none'], ['Findings', raw.findings ? `${plural(raw.findings, 'finding')}, worst ${raw.worst}` : 'none'], ['Persona', raw.persona], ['PR', link(r.pr, short(raw.pr_url))], raw.ticket_key ? [Word('ticket'), link('ticket:' + raw.ticket_key, raw.ticket_key)] : null, ['Author', raw.author], ['Asked by', raw.request_id != null ? 'you' : 'the loop'], ['Started', mono(fmt.time(raw.started_at))], ['Took', mono(fmt.dur(raw.started_at, raw.ended_at))], ['Cost', mono(fmt.usd(raw.cost_usd))], raw.served?.length ? ['Model', mono(raw.served.join(', '))] : null])]));
};
/** A pull request. One canopy reviewed for you is an item and gets the item page; a loop's own gets this one. */
view.pr = function (uid) {
    const pr = K.prs.find((p) => p.uid === uid || p.url === uid);
    if (!pr) return missing(uid);
    if (!pr.loop) return view.item(pr.uid);
    const ticket = pr.ticket ? K.byUid(pr.ticket) : null;
    const mine = K.reviews.filter((r) => r.pr === pr.uid);
    const drafts = K.attention.filter((a) => a.ask === 'drafts' && a.drafts?.pr_url === pr.url);
    return page('pr', pr.uid,
        h('div', { class: 'k-detail-head' }, h('div', { class: 'k-eyebrow' }, ui.chip(word('pr'), 'kind'), mono(pr.ref), pr.phase ? ui.chip(pr.phase, pr.phase === 'merged' ? 'done' : 'stopped') : null, ui.chip("the loop's own", 'stopped')),
            h('h1', { 'data-k': 'page-title', text: pr.title || pr.ref })),
        detail([
            drafts.length ? h('div', { 'data-k': 'needs' }, drafts.map(ui.need)) : null,
            ticket ? ui.panel({ title: `Its ${word('ticket')}`, flush: true }, h('div', { class: 'k-list' }, ui.row(ticket))) : null,
            ui.panel({ title: `canopy's ${word('review', 2)} of it`, count: mine.length, flush: true }, ui.list(mine.map(reviewRow), 'canopy has not reviewed it.')),
        ], [facts([['Phase', mono(pr.phase)], ['Repo', pr.repo], ['Branch', pr.raw?.branch ? mono(pr.raw.branch) : null], [Word('ticket'), ticket ? link(ticket.uid, ticket.ref) : null], ['On GitHub', mono(pr.url.replace('https://', ''))]])]));
};
/** Every reply and review a run wrote and left for the operator to send. */
view.drafts = function (opts = {}) {
    const replies = K.attention.filter((a) => a.ask === 'drafts');
    const waiting = K.reviews.filter((r) => r.draft === 'waiting');
    const sent = K.attentionAll.filter((a) => a.ask === 'drafts' && a.resolved);
    return page('drafts', null,
        opts.head === false ? null : ui.pageHead({ title: Word('draft', 2), sub: `Replies a ${word('run')} wrote for a PR's threads, and ${word('review', 2)} you asked for, each left for you to send.` }),
        replies.map(ui.need),
        ui.panel({ title: `${Word('review')} drafts waiting`, count: waiting.length, flush: true }, ui.list(waiting.map(reviewRow), 'None waits.')),
        replies.length + waiting.length === 0 || sent.length ? ui.panel({ title: 'Sent in this session', count: sent.length }, sent.length ? sent.map((a) => h('p', { text: `${a.drafts ? a.drafts.drafts.length : ''} replies to ${a.drafts ? short(a.drafts.pr_url) : refOf(a.uid)}` })) : ui.empty('Nothing waits on you here.')) : null);
};
view.worktrees = function () {
    const held = (repo) => K.runs.filter((r) => r.state === 'working' && (r.raw.worktrees || []).includes(repo));
    return page('worktrees', null, ui.pageHead({ title: Word('worktree', 2), sub: `Each repository's pool of ${word('worktree', 2)}, and the ${word('run', 2)} that hold one now.` }),
        D.meta.repos.map((repo) => ui.panel({ title: repo, count: `${held(repo).length} held`, flush: true }, ui.list(held(repo).map((r) => ui.runRow(r)), `No ${word('run')} holds a ${word('worktree')} of ${repo}.`))));
};
view.sessions = function () {
    const row = (s, indent) => h('div', { class: 'k-row k-row-two', 'data-indent': indent, 'data-session': s.session_id }, ui.stateDot('stopped'),
        h('span', { class: 'k-two' }, h('span', { text: s.title }), h('span', { class: 'k-line2 k-mono', text: s.reopen })), h('span', { class: 'k-cost', text: fmt.usd(s.cost_usd) }), h('span', { class: 'k-age', text: fmt.age(s.updated_at) }));
    const own = K.runs.filter((r) => r.raw.session_id);
    return page('sessions', null, ui.pageHead({ title: Word('session', 2), sub: `Every ${word('session')} the agent runtime keeps: yours outside canopy, and one for each of canopy's ${word('run', 2)}.` }),
        ui.panel({ title: 'Yours, outside canopy', count: D.sessions.sessions.length, flush: true }, ui.list(D.sessions.sessions.map((s) => [row(s), s.subagents.map((x) => row(x, 1))]))),
        ui.panel({ title: `canopy's ${word('run', 2)}`, count: own.length, flush: true }, ui.list(own.slice(0, 12).map((r) => ui.runRow(r))), own.length > 12 ? h('div', { class: 'k-empty', text: `${own.length - 12} more, one per ${word('run')}.` }) : null));
};
view.checklists = function () {
    const TONE = { blocking: 'failed', major: 'blocked', minor: 'stopped' };
    return page('checklists', null, ui.pageHead({ title: Word('checklist', 2), sub: `Each repository's ${word('checklist')}, item by item, as the next worker ${word('run')} in it hears it.` }),
        D.checklists.repos.map((c) => ui.panel({ title: c.repo, count: `${c.items.length} items`, flush: true }, ui.list(c.items.map((i) => h('div', { class: 'k-row k-row-two' }, h('span', { class: 'k-ref', style: 'width:150px', text: i.id }), h('span', { class: 'k-two' }, h('span', { class: 'k-text' }, rich(firstLine(i.rule, 400))), i.paths.length ? h('span', { class: 'k-line2 k-mono', text: i.paths.join('  ') }) : null), ui.chip(i.severity, TONE[i.severity]))), `No ${word('checklist')} for ${c.repo} yet.`))));
};
/** What workers remember: the lessons they proposed (Promote, Reject), the lessons in use, each ticket's notes. */
view.memory = function (opts = {}) {
    const m = D.memory;
    return page('memory', null,
        opts.head === false ? null : ui.pageHead({ title: Word('memory'), sub: `${m.state.ticket_notes.band} ${m.state.lessons.band}` }),
        ui.panel({ title: 'Proposals waiting on you', count: K.proposals.length, flush: true, k: 'proposals' }, ui.list(K.proposals.map(ui.proposalRow), 'No proposal waits on you.')),
        ui.panel({ title: Word('lesson', 2), count: K.lessons.length, flush: true, k: 'lessons' }, ui.list(K.lessons.map((l) => h('div', { class: 'k-row k-row-two', 'data-lesson': l.id }, ui.stateDot('done'), h('span', { class: 'k-ref', text: l.key }),
            h('span', { class: 'k-two' }, h('span', { class: 'k-text' }, rich(l.text)), h('span', { class: 'k-line2', text: l.repo ? 'for ' + l.repo : 'for every repository' })), l.fresh ? ui.chip('promoted just now', 'running') : l.pinned ? ui.chip('pinned', 'stopped') : null, h('span', { class: 'k-age', text: fmt.age(l.at) }))))),
        ui.panel({ title: `Notes kept per ${word('ticket')}`, count: m.tickets.length, flush: true }, ui.list(m.tickets.map((t) => h('a', { class: 'k-row', href: K.href('ticket:' + t.ticket_key), 'data-uid': 'ticket:' + t.ticket_key }, h('span', { class: 'k-ref', text: t.ticket_key }), h('span', { class: 'k-title', text: t.title }), h('span', { class: 'k-meta', text: `${plural(t.count, 'note')}, read by ${plural(t.used, 'run')}` }), h('span', { class: 'k-age', text: fmt.age(t.latest_at) }))))));
};

/** A small bar chart: one series, thin bars on a baseline, the value over each, and a tip on hover. */
function barChart(rows, { height = 150, format = String } = {}) {
    const W = 640;
    const top = 22, bottom = 22, band = W / rows.length, bw = Math.min(36, band * 0.5);
    const max = Math.max(1, ...rows.map((r) => r.value));
    const tip = h('div', { class: 'k-chart-tip', hidden: true });
    const svg = h('svg', { viewBox: `0 0 ${W} ${height}`, role: 'img', 'aria-label': rows.map((r) => `${r.label}: ${format(r.value)}`).join(', ') });
    svg.append(h('line', { x1: 0, x2: W, y1: height - bottom + 0.5, y2: height - bottom + 0.5 }));
    rows.forEach((r, i) => {
        const bh = Math.round(((height - top - bottom) * r.value) / max);
        const x = i * band + (band - bw) / 2;
        const y = height - bottom - bh;
        const show = () => { tip.hidden = false; tip.textContent = `${r.label}: ${format(r.value)}${r.note ? ' · ' + r.note : ''}`; tip.style.left = ((x + bw / 2) / W) * 100 + '%'; tip.style.top = (Math.max(0, y - 18) / height) * 100 + '%'; };
        const g = h('g', { onMouseenter: show, onMouseleave: () => (tip.hidden = true) },
            h('rect', { class: 'k-bar-hit', x: i * band, y: 0, width: band, height: height - bottom }),
            bh > 0 ? h('path', { class: 'k-bar', d: `M${x} ${y + bh}V${y + Math.min(4, bh)}a4 4 0 0 1 4-4h${bw - 8}a4 4 0 0 1 4 4V${y + bh}z` }) : null,
            h('text', { x: i * band + band / 2, y: height - 6, 'text-anchor': 'middle', text: r.label }));
        if (r.value > 0 && (rows.length <= 5 || r.value === max)) g.append(h('text', { class: 'k-bar-val', x: i * band + band / 2, y: y - 6, 'text-anchor': 'middle', text: format(r.value) }));
        svg.append(g);
    });
    return h('div', { class: 'k-chart', style: 'max-width:640px' }, svg, tip);
}
ui.barChart = barChart;
/** The pages under Reports, in the nav's order: what the demo data carries is drawn, the rest says it is not here. */
K.reportPages = [['spend', 'Spend'], ['checklist', 'Checklist'], ['health', 'Health'], ['ci', 'CI'], ['connectors', 'Connectors'], ['reviews', 'Reviews'], ['plans', 'Plans'], ['trials', 'Trials'], ['skills', 'Skills'], ['tools', 'Tools']];
view.reports = function (which) {
    const b = D.spend.budget;
    const months = D.monthly.months;
    const cur = months.at(-1);
    const tiles = () => h('div', { class: 'k-stats' },
        h('div', { class: 'k-stat', 'data-k': 'spend-today' }, h('span', { class: 'k-label', text: 'Last 24 hours' }), h('span', { class: 'k-val', text: fmt.usd(D.spend.day.cost_usd) }), h('span', { class: 'k-note', text: `${fmt.usd(b.runs_usd)} canopy's runs, ${fmt.usd(b.outside_usd)} your own sessions` })),
        h('div', { class: 'k-stat' }, h('span', { class: 'k-label', text: 'Last 30 days' }), h('span', { class: 'k-val', text: fmt.usd(D.spend.month.cost_usd) }), h('span', { class: 'k-note', text: `${fmt.usd(D.spend.total_usd)} since the journal began` })),
        h('div', { class: 'k-stat' }, h('span', { class: 'k-label', text: `Budget for ${b.month}` }), h('span', { class: 'k-val', text: `${fmt.usd(b.spent_usd)} of ${fmt.usd(b.budget_usd)}` }), h('div', { class: 'k-meter' }, h('i', { style: `width:${Math.min(100, (100 * b.spent_usd) / b.budget_usd)}%` })), h('span', { class: 'k-note', text: `${Math.round(b.elapsed * 100)}% of the month gone; on course for ${fmt.usd(b.projected_usd)}` })));
    const table = (head, rows) => ui.panel({ flush: true }, h('table', { class: 'k-table' }, h('thead', {}, h('tr', {}, head.map((c, i) => h('th', { class: i ? 'k-num' : null, text: c })))), h('tbody', {}, rows.map((r) => h('tr', {}, r.map((c, i) => h('td', { class: i ? 'k-num' : null, text: c == null ? '—' : c })))))));
    const monthly = () => [
        ui.panel({ title: 'Cost by month' }, barChart(months.map((m) => ({ label: m.month, value: Number((m.cost_usd || 0).toFixed(2)), note: `${m.runs} runs, ${m.landed.length} landed` })), { format: fmt.usd })),
        table(['Month', 'Runs', 'Cost', 'Landed', 'Cost per landed', 'Median hours to land', 'Failed runs'], months.slice().reverse().map((m) => [m.month, m.runs, fmt.usd(m.cost_usd), m.landed.length, fmt.usd(m.per_landed_usd), m.median_hours_to_land, m.failed])),
    ];
    const label = (K.reportPages.find(([id]) => id === which) || [null, Word('report', 2)])[1];
    let body;
    if (!which || which === 'home') body = [tiles(), monthly()];
    else if (which === 'spend') body = [tiles(), ui.panel({ title: `${cur.month} by kind of ${word('run')}` }, barChart(cur.kinds.map((k) => ({ label: k.kind, value: Number((k.cost_usd || 0).toFixed(2)), note: `${k.runs} runs` })), { format: fmt.usd })), table(['Kind', 'Runs', 'Cost'], cur.kinds.map((k) => [k.kind, k.runs, fmt.usd(k.cost_usd)]).concat([['your own sessions', cur.outside.sessions, fmt.usd(cur.outside.cost_usd)]]))];
    else if (which === 'health') {
        const total = (o) => sum(Object.values(o));
        const today = D.health.per_day.at(-1);
        body = [ui.panel({ title: `${Word('run', 2)} ended per day, last ${D.health.days} days` }, barChart(D.health.per_day.map((d) => ({ label: d.day.slice(5), value: total(d.ended), note: `${total(d.failed)} failed` })))),
            table(['Ended on ' + today.day, 'Ended', 'Failed'], Object.keys(today.ended).map((k) => [k, today.ended[k], today.failed[k]]))];
    } else if (which === 'skills') body = [ui.panel({ title: 'Skills the agents are offered', count: D.skills.skills.length, flush: true }, ui.list(D.skills.skills.map((s) => h('div', { class: 'k-row k-row-two' }, h('span', { class: 'k-ref', style: 'width:150px', text: s.name }), h('span', { class: 'k-two' }, h('span', { text: s.description || 'No description.' }), h('span', { class: 'k-line2 k-mono', text: s.path })), ui.chip(s.source, 'stopped')))))];
    else if (which === 'checklist') body = [ui.panel(null, ui.empty(`How workers answered each ${word('checklist')} item: canopy has this ${word('report')}; the demo data trimmed for this study does not carry it.`))];
    else body = [ui.panel(null, ui.empty(`canopy has this ${word('report')}; the demo data trimmed for this study does not carry it.`))];
    return page('reports', which || 'home', ui.pageHead({ title: !which || which === 'home' ? Word('report', 2) : label, eyebrow: !which || which === 'home' ? null : Word('report', 2), sub: !which || which === 'home' ? 'What canopy cost and got done, month by month.' : null }), body);
};
view.settings = function () {
    const cap3 = D.loop.capacity;
    return page('settings', null, ui.pageHead({ title: 'Settings', sub: 'A stub: what lives here in canopy, none of it changed by this study.' }),
        ui.panel('What lives here', h('dl', { class: 'k-facts' },
            [['Theme', 'palette, light or dark, the send key, the fun'], ['Notice', D.loop.notice || 'no notice to workers set'], ['Loop', D.loop.paused ? 'paused' : 'running'], ['Capacity', `${cap3.workers} workers, ${cap3.reviews} review, ${cap3.chores} chore at a time`], ['Reviewer', `persona ${D.personas.reviewer}`], ['Version', D.meta.version], ['Session', 'signed in; sign out']].map(([k, v]) => [h('dt', { text: k }), h('dd', { text: v })]))),
        ui.panel({ title: 'Personas', count: D.personas.personas.length, flush: true }, ui.list(D.personas.personas.map((p) => h('div', { class: 'k-row k-row-two' }, h('span', { class: 'k-ref', text: p.name }), h('span', { class: 'k-two' }, h('span', { text: p.description }), p.defaults.length ? h('span', { class: 'k-line2', text: 'default for ' + p.defaults.join(', ') }) : null))))),
        ui.panel('This prototype', h('div', { class: 'k-inline' }, ui.button({ label: 'Reset the demo state', act: 'reset', onClick: () => K.act.reset() }), h('span', { class: 'k-muted', text: 'Puts back every answer, approval and filing made in this tab.' }))));
};
/** Routes for the kit's default links, for a model that gives no `href` of its own: spread them into its routes. */
K.defaultRoutes = {
    '#/item/:uid': ({ uid }) => view.item(uid),
    '#/run/:uid': ({ uid }) => view.run(uid),
    '#/review/:id': ({ id }) => view.review(id),
    '#/tick/:id': ({ id }) => view.tick(id),
    '#/pr/:uid': ({ uid }) => view.pr(uid),
};
/**
 * The form that hands canopy something new: a panel to put on a list page. `opts.kinds` is the kinds the model
 * offers, `[{kind, label, hint}]`; with one, no picker shows. Once sent, the page goes to the new item.
 */
view.submit = function (opts = {}) {
    const kinds = opts.kinds || [{ kind: 'task', label: Word('task') }];
    const text = h('textarea', { class: 'k-textarea', 'data-k': 'submit-text', placeholder: opts.placeholder || 'What do you want done? Your own words.', 'aria-label': 'What you want done' });
    const repo = h('select', { class: 'k-select', 'data-k': 'submit-repo', 'aria-label': 'Repository' }, h('option', { value: '', text: 'no repository' }), D.meta.repos.map((r) => h('option', { value: r, text: r })));
    const picker = kinds.length > 1 ? h('div', { class: 'k-choice', 'data-k': 'submit-kind', role: 'radiogroup' }, kinds.map((k, i) => h('label', { title: k.hint, 'data-kind': k.kind }, h('input', { type: 'radio', name: 'k-kind', value: k.kind, checked: i === 0 }), k.label))) : null;
    const send = () => {
        const kind = picker ? picker.querySelector('input:checked').value : kinds[0].kind;
        const uid = K.act.submit({ kind, text: text.value, repo: repo.value });
        if (uid && opts.stay !== true) location.hash = K.href(uid);
    };
    text.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(); });
    return ui.panel({ title: opts.title || 'Hand canopy something', k: 'submit' }, text, h('div', { class: 'k-inline' }, picker, repo, ui.button({ label: opts.button || 'Submit', act: 'submit', tone: 'primary', icon: 'send', onClick: send }), opts.note ? h('span', { class: 'k-muted', style: 'font-size:12.5px', text: opts.note }) : null));
};

// ---------------------------------------------------------------------------------------------------------------
// 9. The command palette: Ctrl+K, Cmd+K or `/`. Searches items, runs, attention, and the model's pages and commands.
// ---------------------------------------------------------------------------------------------------------------
const palette = (K.palette = { el: null });
function paletteEntries() {
    const out = [];
    for (const p of K.cfg.pages) out.push({ type: 'page', page: p.id || p.label, ref: 'page', title: p.label, hint: p.hint || '', href: p.href, hay: `${p.label} ${p.keywords || ''} ${p.hint || ''}`, weight: 5 });
    for (const c of K.cfg.commands || []) out.push({ type: 'command', page: c.id || c.label, ref: 'do', title: c.label, hint: c.hint || '', href: c.href, run: c.run, hay: `${c.label} ${c.keywords || ''}`, weight: 5 });
    for (const a of K.attention) out.push({ type: 'attention', uid: a.uid, attn: a.reason, ref: a.uid ? refOf(a.uid) : a.raw.subject, title: `${a.verb}: ${firstLine(a.text, 110)}`, hint: 'needs you', href: a.uid ? K.href(a.uid) : null, hay: `${a.uid || ''} ${a.raw.subject} ${a.verb} ${a.text} ${a.uid ? K.byUid(a.uid)?.title : ''}`, weight: 4 });
    for (const it of K.items) out.push({ type: 'item', uid: it.uid, ref: it.ref, title: it.title, hint: `${word(it.kind)} · ${STATE_WORD[it.state]}`, href: K.href(it.uid), hay: `${it.uid} ${it.ref} ${it.title} ${it.text} ${word(it.kind)} ${it.repos.join(' ')}`, weight: 3 });
    for (const r of K.runs) out.push({ type: 'run', uid: r.uid, ref: r.ref.replace(/^.* run /, 'run '), title: `${r.kind} of ${refOf(r.of)}` + (r.summary ? ': ' + firstLine(r.summary, 80) : ''), hint: `${word('run')} · ${STATE_WORD[r.state]}`, href: K.href(r.uid), hay: `${r.uid} ${r.ref} ${r.kind} ${refOf(r.of)} ${r.summary || ''}`, weight: 1 });
    for (const t of D.ticks) out.push({ type: 'tick', uid: 'tick:' + t.id, ref: 'tick ' + t.id, title: firstLine(t.summary, 80), hint: word('tick'), href: K.href('tick:' + t.id), hay: `tick:${t.id} tick ${t.id} ${t.summary}`, weight: 1 });
    return out.filter((e) => e.href || e.run);
}
function paletteSearch(query) {
    const q = query.trim().toLowerCase();
    const all = paletteEntries();
    if (!q) return [...all.filter((e) => e.type === 'page' || e.type === 'command'), ...all.filter((e) => e.type === 'attention').slice(0, 6)].slice(0, 14);
    const tokens = q.split(/\s+/);
    const scored = [];
    for (const e of all) {
        const hay = e.hay.toLowerCase();
        if (!tokens.every((t) => hay.includes(t))) continue;
        const ref = e.ref.toLowerCase();
        const title = e.title.toLowerCase();
        scored.push([(ref === q || (e.uid || '').toLowerCase() === q ? 100 : ref.includes(q) ? 60 : 0) + (title.startsWith(q) ? 40 : title.includes(q) ? 20 : 0) + e.weight, e]);
    }
    return scored.sort((a, b) => b[0] - a[0]).slice(0, 12).map(([, e]) => e);
}
palette.open = function () {
    if (palette.el) return;
    let results = [];
    let at = 0;
    const input = h('input', { type: 'text', 'data-k': 'palette-input', placeholder: `Search ${word('ticket', 2)}, ${word('run', 2)}, pages…`, 'aria-label': 'Search', autocomplete: 'off', spellcheck: 'false' });
    const list = h('div', { class: 'k-palette-list', role: 'listbox' });
    const go = (e) => {
        if (!e) return;
        palette.close();
        if (e.run) e.run();
        else location.hash = e.href;
    };
    const draw = () => {
        list.replaceChildren(...(results.length ? results.map((e, i) => h('a', { class: 'k-pal-row', role: 'option', href: e.href || null, 'aria-selected': String(i === at), 'data-uid': e.uid || null, 'data-page': e.page || null, 'data-type': e.type, onClick: (ev) => { ev.preventDefault(); go(e); }, onMousemove: () => { if (at !== i) { at = i; draw(); } } },
            h('span', { class: 'k-ref', text: e.ref }), h('span', { class: 'k-title', text: e.title }), h('span', { class: 'k-hint', text: e.hint }))) : [ui.empty('Nothing matches.')]));
        list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
    };
    const search = () => { results = paletteSearch(input.value); at = 0; draw(); };
    input.addEventListener('input', search);
    input.addEventListener('keydown', (ev) => {
        if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') { ev.preventDefault(); at = (at + (ev.key === 'ArrowDown' ? 1 : results.length - 1)) % Math.max(1, results.length); draw(); }
        else if (ev.key === 'Enter') { ev.preventDefault(); go(results[at]); }
    });
    palette.el = h('div', { class: 'k-overlay', 'data-k': 'palette', onMousedown: (ev) => { if (ev.target === palette.el) palette.close(); } },
        h('div', { class: 'k-palette', role: 'dialog', 'aria-label': 'Search' }, h('div', { class: 'k-palette-top' }, ui.icon('search'), input), list,
            h('div', { class: 'k-palette-foot' }, h('span', {}, h('span', { class: 'k-kbd', text: '↑↓' }), ' move'), h('span', {}, h('span', { class: 'k-kbd', text: 'Enter' }), ' open'), h('span', {}, h('span', { class: 'k-kbd', text: 'Esc' }), ' close'))));
    document.body.append(palette.el);
    search();
    input.focus();
};
palette.close = function () {
    palette.el?.remove();
    palette.el = null;
};
const typing = (el) => el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable);
document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); palette.el ? palette.close() : palette.open(); }
    else if (e.key === '/' && !typing(e.target) && !palette.el) { e.preventDefault(); palette.open(); }
    else if (e.key === 'Escape' && palette.el) palette.close();
});

// ---------------------------------------------------------------------------------------------------------------
// 10. The twelve journeys of NOTES.md, and the HUD that walks and counts them.
// ---------------------------------------------------------------------------------------------------------------
const onScreen = (selector) => [...document.querySelectorAll(selector)].some((el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
});
const settled = (uid, reason, how) => K.attentionAll.some((a) => a.uid === uid && a.reason === reason && a.resolved?.how === how);
const showing = (...uids) => uids.some((uid) => onScreen(`[data-k="view"][data-uid="${uid}"]`));
K.onScreen = onScreen;
K.journeys = [
    { id: 'J1', title: "Answer the worker's question on ABC-102", goal: 'The worker on ABC-102 asked whether the export button should be red or blue. Tell it.', done: () => settled('ticket:ABC-102', 'awaiting_reply', 'answered') },
    { id: 'J2', title: 'Approve the plan waiting on ABC-105', goal: 'ABC-105 has a plan that waits on you. Approve it.', done: () => settled('ticket:ABC-105', 'plan_review', 'approved') },
    { id: 'J3', title: "Find why ABC-100's fix-ci run failed", goal: "ABC-100's fix-ci run failed. Open that run and read what it said.", done: () => showing('run:40') },
    { id: 'J4', title: 'Send the drafted replies on web PR 88', goal: 'A run drafted three replies for web#88. Send them.', done: () => settled('ticket:ABC-099', 'drafts_waiting', 'sent') },
    { id: 'J5', title: "Read canopy's review of api PR 14 and publish it", goal: 'You asked canopy to review api#14. Read a review and publish it.', done: () => !!(K.session.published[5] || K.session.published[6]) },
    { id: 'J6', title: 'Hand canopy a one-off job in your own words', goal: 'Hand canopy a one-off job: say what you want in your own words.', done: () => K.session.submitted.length > 0 },
    { id: 'J7', title: 'Find what the one-off about the Android build found', goal: 'You asked why the Android build takes twelve minutes. Find what canopy found.', done: () => showing('task:5', 'taskrun:5') },
    { id: 'J8', title: 'See what the dependency chore found and file it', goal: 'The dependency chore found something. Read it and file it as a ticket.', done: () => K.session.filed.some((f) => f.finding === 'lodash-advisory') },
    { id: 'J9', title: 'See where the billing v2 epic stands', goal: 'Billing is moving to the v2 API across three repositories. See where that stands.', done: () => showing('epic:1') },
    { id: 'J10', title: 'See what is running now and what today cost', goal: 'See what is running right now, and what the last 24 hours cost.', done: () => onScreen('[data-k="running-now"]') && onScreen('[data-k="spend-today"]') },
    { id: 'J11', title: 'Promote a lesson a worker proposed', goal: 'A worker proposed a lesson about running web\'s tests. Promote it.', done: () => !!K.session.promoted[5] },
    { id: 'J12', title: 'Find why canopy did not start ABC-107', goal: 'ABC-107 is ready but canopy has not started it. Find what was decided, and why.', done: () => onScreen('[data-k="decision"][data-subject="ABC-107"]') },
];

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const visible = (selector) => [...document.querySelectorAll(selector)].find((el) => el.getClientRects().length > 0) || null;
/**
 * The journey HUD, bottom right: pick a journey, and it resets the demo, counts your steps and turns green when the
 * journey is done; Show me plays the model's declared path. `paths` is `{J1: {steps, concepts}, ...}`, also kept as
 * `window.__PATHS__` for verify.mjs. A step is `{click: selector}`, `{type: text, into: selector}` or `{key: chord}`.
 */
K.hud = function (paths) {
    window.__PATHS__ = paths || {};
    if (SHOT) return;
    const st = { open: false, picked: null, steps: 0, playing: false, lastTyped: null, lastClick: 0 };
    const root = h('div', { class: 'k-hud', 'data-k': 'hud' });
    document.body.append(root);
    const journey = () => K.journeys.find((j) => j.id === st.picked) || null;
    const isDone = () => { try { return !!journey()?.done(K); } catch { return false; } };
    const pick = (id) => {
        st.picked = id; st.steps = 0; st.lastTyped = null;
        palette.close();
        K.act.reset(true);
        if (location.hash !== router.home) location.hash = router.home;
        draw();
    };
    const count = (typed) => {
        if (!st.picked) return;
        st.steps += 1;
        st.lastTyped = typed || null;
        setTimeout(draw, 0);
    };
    async function play() {
        const path = window.__PATHS__[st.picked];
        if (!path || st.playing) return;
        pick(st.picked);
        st.playing = true;
        draw();
        for (const step of path.steps) {
            await wait(350);
            if (step.key) {
                const keys = step.key.split('+');
                const key = keys.at(-1);
                (document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown', { key, ctrlKey: keys.includes('Control'), metaKey: keys.includes('Meta'), altKey: keys.includes('Alt'), bubbles: true, cancelable: true }));
                await wait(350);
                continue;
            }
            const el = visible(step.click || step.into);
            if (!el) { toast(`${st.picked}: nothing on this page matches ${step.click || step.into}`, 'warn'); break; }
            el.scrollIntoView({ block: 'nearest' });
            el.classList.add('k-ring');
            await wait(700);
            el.classList.remove('k-ring');
            if (step.click) el.click();
            else { el.focus(); el.value = step.type; el.dispatchEvent(new Event('input', { bubbles: true })); }
        }
        st.playing = false;
        draw();
    }
    function draw() {
        const j = journey();
        const done = j ? isDone() : false;
        const path = j ? window.__PATHS__[j.id] : null;
        root.dataset.done = String(done);
        if (!st.open) {
            root.replaceChildren(h('button', { class: 'k-hud-pill', type: 'button', onClick: () => { st.open = true; draw(); } }, ui.stateDot('queued'), j ? `${j.id} · ${st.steps} ${st.steps === 1 ? 'step' : 'steps'}${done ? ' · done' : ''}` : 'Journeys'));
            return;
        }
        root.replaceChildren(h('div', { class: 'k-hud-panel' },
            h('div', { class: 'k-hud-top' }, h('b', { text: 'Journeys' }), h('span', { class: 'k-muted', text: K.cfg.name }), ui.button({ label: 'Hide', size: 'sm', tone: 'ghost', onClick: () => { st.open = false; draw(); } })),
            h('div', { class: 'k-hud-list' }, K.journeys.map((x) => h('button', { type: 'button', 'aria-pressed': String(x.id === st.picked), 'data-journey': x.id, onClick: () => pick(x.id) }, h('b', { text: x.id }), h('span', { text: x.title })))),
            j ? h('div', { class: 'k-hud-now' },
                h('div', { text: j.goal }),
                h('div', { class: 'k-hud-count' }, h('b', { text: st.steps }), h('span', { text: (st.steps === 1 ? 'step' : 'steps') + (done ? ' · done' : st.playing ? ' · playing' : '') }), path ? h('span', { style: 'margin-left:auto', text: `shortest known: ${path.steps.length}` }) : null),
                path ? h('div', { class: 'k-muted', style: 'font-size:12px', text: 'Needs you to know: ' + path.concepts.join(', ') }) : null,
                h('div', { class: 'k-inline' }, path ? ui.button({ label: 'Show me', size: 'sm', tone: 'primary', icon: 'play', onClick: play }) : null, ui.button({ label: 'Start over', size: 'sm', onClick: () => pick(j.id) }))) : h('div', { class: 'k-hud-now k-muted', text: 'Pick a journey: the demo resets, and your clicks, key chords and typed queries are counted.' })));
    }
    // A step is one click on something that acts, one key chord, or one burst of typing into one field.
    document.addEventListener('click', (e) => {
        if (root.contains(e.target) || !e.target.closest('a, button, summary, label, select, [role="button"], [role="option"], input[type="checkbox"], input[type="radio"]')) return;
        if (e.timeStamp - st.lastClick < 40) return;
        st.lastClick = e.timeStamp;
        count();
    }, true);
    document.addEventListener('input', (e) => {
        if (root.contains(e.target) || !(e.target.tagName === 'TEXTAREA' || (e.target.tagName === 'INPUT' && !['checkbox', 'radio'].includes(e.target.type)))) return;
        if (st.lastTyped !== e.target) count(e.target);
    }, true);
    document.addEventListener('keydown', (e) => {
        const chord = (e.ctrlKey || e.metaKey || e.altKey) && !['Control', 'Meta', 'Alt', 'Shift'].includes(e.key);
        const inPalette = !!palette.el && ['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(e.key);
        const slash = e.key === '/' && !typing(e.target);
        const enter = e.key === 'Enter' && e.target.tagName === 'INPUT' && !palette.el;
        if (chord || inPalette || slash || enter) count();
    }, true);
    document.addEventListener('k:render', () => setTimeout(draw, 0));
    draw();
};
})();
