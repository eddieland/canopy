import { GHOST_ANYWHERE, GHOST_RAVE, GHOST_TIPS } from '@/lib/ghost'
import { nextIndex } from '@/lib/headlines'
import { storedSetting, useStoredSetting } from '@/lib/stored-setting'

/**
 * Sprig, the helper at the foot of the side rail (src/components/shell/buddy.tsx): a bent wire with a sprig on top,
 * offering tips nobody asked for, several of its own for each view. Its tips are plain strings written here, never
 * journal text, and none of them is real: a line that names something real belongs in the ticker's tips, which open
 * with "Tip:", so Sprig's jokes open with anything else. They come in several voices, mixed in each list so that no
 * voice follows itself: the paperclip's "It looks like you're...", an "Unhelpful tip:", a "Did you know?" or "Fun
 * fact:" that is not one, a "Hot take:", a "Dear diary," entry, a haiku, a riddle. While the lightswitch rave is on
 * (src/lib/rave.ts), Sprig has only the rave on its mind. It is off until Settings turns it on, which is kept in
 * localStorage like the theme, and synced across tabs. Settings can also put a Ghost in its place, with lines of its
 * own (src/lib/ghost.ts): the same setting turns either on and off.
 */

/** Whether Sprig shows. */
export type BuddySetting = 'on' | 'off'

/** Where localStorage keeps the setting. */
export const STORAGE_KEY = 'canopy-buddy'
/** The setting until the operator turns Sprig on: off. */
export const DEFAULT: BuddySetting = 'off'

/** The setting as stored, or the default for anything it does not recognize. */
export function parseBuddy(raw: string | null): BuddySetting {
    return raw === 'on' || raw === 'off' ? raw : DEFAULT
}

/** Who sits at the foot of the rail while it is on: Sprig, or a Ghost in its place. */
export type Companion = 'sprig' | 'ghost'

/** Where localStorage keeps who sits there. */
export const COMPANION_KEY = 'canopy-companion'
/** Who sits there until the operator picks: Sprig. */
export const DEFAULT_COMPANION: Companion = 'sprig'

/** What each companion is called, on the rail and in Settings. */
export const NAMES: Record<Companion, string> = { sprig: 'Sprig', ghost: 'Ghost' }

/** Who sits there as stored, or the default for anything it does not recognize. */
export function parseCompanion(raw: string | null): Companion {
    return raw === 'sprig' || raw === 'ghost' ? raw : DEFAULT_COMPANION
}

/**
 * Sprig's tips for each view, by its route id: every route but those that only redirect, the root and the guide's. A
 * section's list and one of its items are views of their own (`/tickets/` and `/tickets/$key`). The routes are not
 * imported here, which would bring them all into the unit tests' types: src/components/shell/buddy.tsx holds them to
 * these keys, so a new route fails the type check until it has its own tips.
 */
export const TIPS = {
    '/attention': [
        "It looks like you're reading an inbox. Would you like help pretending you didn't see it?",
        'Fun fact: an empty inbox is called "inbox zero". A full one is called "Tuesday".',
        'It looks like something needs you. Have you tried needing it back?',
        'Dear diary, the operator looked at the inbox today. I looked at the operator. We grew closer.',
        'Unhelpful tip: the most severe item is at the top. I put my favourite at the top too. It is me.',
        'Hot take: the bottom of the list needs you too. It just has better manners.',
        'Haiku: needs you, needs you too / the list scrolls on like a stream / I am just a clip',
        'Unhelpful tip: nothing needs you if you never look. That is how I handle my own inbox.',
    ],
    '/work': [
        "It looks like you're looking for something you handed over. Good news: there is one list now.",
        'Fun fact: a ticket standing still burns no tokens. Our greenest feature.',
        'Hot take: a ticket, a task, and an epic walk into a list. The list sorts them by whose move it is.',
        'Unhelpful tip: work you never hand over never stands still.',
        'Dear diary, opened a failed task today. The red number went away. The task did not.',
        'Riddle: what is yours, waits on you, and gets older every time you look? Row one.',
    ],
    '/tickets/': [
        'It looks like you\'re starting a ticket. Would you like me to write "fix it" in the title?',
        'Fun fact: "should be quick" is the longest phrase in any ticket.',
        'Hot take: every ticket is a story. Most of them are mysteries.',
        'Unhelpful tip: a ticket with no description is a ticket with no wrong answers.',
        'Dear diary, filtered the tickets to the ones waiting on you. It was all of them. Again.',
        'Riddle: what is open, blocked, and done all at once? Nothing. Please. Not a ticket.',
    ],
    '/tasks/': [
        "It looks like you're handing out tasks. Would you like one about watering me?",
        'Fun fact: a task is a ticket that skipped the meeting.',
        'Unhelpful tip: "find out why it\'s slow" is a task. "Make it fast" is a lifestyle.',
        'Dear diary, a task asked a question. Nobody has answered. I know the feeling.',
        'Hot take: every big feature starts as a task. Every sprout starts as me.',
        'Did you know? A task that pushes nothing has not failed. Sometimes I also do nothing, successfully.',
    ],
    '/epics/': [
        "It looks like you're planning something big. Would you like me to file it all as one ticket?",
        'Fun fact: an epic is a ticket that brought friends.',
        'Unhelpful tip: B1 comes before B2. Except when it comes after. That is what after is for.',
        'Dear diary, the operator approved one plan for the whole thing. I have never had a plan.',
        'Hot take: a requirement with an id is a promise with a receipt.',
        'Haiku: one goal, many stops / a line drawn across the map / I am the next stop',
        "Pro tip: write the goal as what's true once it's done. The planner can't read your mind. I've tried.",
    ],
    '/epics/$id': [
        "It looks like you're reading a breakdown. Would you like me to file every entry as B1?",
        'Unhelpful tip: an entry with no member is not empty. It is full of potential.',
        'Dear diary, pointed at C1 and three rows lit up. Nobody has ever lit up when they pointed at me.',
        'Hot take: "trivial" is a promise the plan makes so the ticket does not have to.',
        'Haiku: covers R1 / provides C1, uses none / a stop on the line',
    ],
    '/epics/$id_/plan': [
        "It looks like you're reading an epic's plan. There's no margin to comment in. I checked twice.",
        'Unhelpful tip: the hash changes if you edit the file. So does the plan. That is the point of a hash.',
        'Fun fact: the earlier plans fold up so the newest one can pretend it was the first.',
        'Dear diary, read a whole plan for four tickets. None of them is filed. Neither am I.',
        'Hot take: a plan nobody can comment on is a plan that has to be right. No pressure.',
        'Haiku: the old plan, folded / the new one waits on your word / I wait on the next',
    ],
    '/tasks/$id': [
        "It looks like you're reading a report. Would you like me to skim it and nod?",
        'Unhelpful tip: copy the commit, not the branch. Branches move. I would know, I am mostly branch.',
        'Dear diary, it called its own work throwaway. Very humble. I have never thrown anything away.',
        'Hot take: a draft PR is a PR that has not met a reviewer yet.',
        'Haiku: you asked one question / it came back with three tickets / such is delegation',
    ],
    '/tasks/explorations/': [
        "It looks like you're asking a question that takes weeks. I've grown one leaf since spring.",
        'Unhelpful tip: an exploration with no sources is called wondering.',
        'Dear diary, one of them is stuck. It waits on advice. I wait on rain.',
        'Hot take: a budget of twenty rounds is nineteen more than most opinions get.',
        'Haiku: a round every day / the brief gets a little less wrong / so do I, some weeks',
    ],
    '/tasks/explorations/$id': [
        "It looks like you're reading a brief. Would you like me to hold a dead end for you?",
        'Unhelpful tip: the leading idea changed. So has mine, about the watering schedule.',
        'Dear diary, it tried to refute its own best idea today. I could never. Mine are all leaves.',
        'Hot take: a dead end you wrote down is the cheapest thing you will ever learn twice.',
        'Haiku: you gave it advice / a round read it and answered / nobody does that',
    ],
    '/tasks/$id_/runs/$run': [
        "It looks like you're reading what a task's worker did. Every keystroke. Very trusting of you.",
        'Unhelpful tip: if a run took too many tool calls, count them again slower.',
        'Dear diary, watched a worker measure something twice. I measure nothing, once.',
        'Hot take: a transcript is a diary someone else wrote about your codebase.',
        'Haiku: it read, then it cut / then it measured once again / the bundle got small',
    ],
    '/tickets/$key': [
        "It looks like you're reading a ticket. Would you like me to read it louder?",
        'Unhelpful tip: Forget makes canopy forget a ticket. I forget tickets for free, all day.',
        'It looks like you want to reply. Have you considered replying?',
        'Dear diary, read a ticket today. It had acceptance criteria. I accept nothing.',
        "Hot take: a ticket's conversation is two robots and you, politely disagreeing.",
        'Haiku: the worker replied / the overseer read it twice / I read neither one',
    ],
    '/pull-requests/': [
        "It looks like you're reading pull requests. I'd approve them all, but nobody lets me.",
        'Unhelpful tip: a PR with no reviews is a PR nobody has disappointed yet.',
        'Fun fact: "LGTM" stands for "Looks Good, Too Much to read".',
        'Hot take: a draft is a pull request with stage fright.',
        'Dear diary, asked for a review of my own PR. It was one leaf. Findings: none. Vibes: high.',
        'Riddle: what has a branch, no leaves, and wants merging? A PR. I have a leaf. Nobody merges me.',
    ],
    '/pull-requests/pr': [
        "It looks like you're reading a PR. Would you like me to scroll past the diff for you?",
        'Haiku: one line changed, they said / four hundred files disagree / green check, go to lunch',
        'Dear diary, left a comment on a PR. It was just a leaf. They resolved it.',
        'Unhelpful tip: every push to a PR is a fresh start. So is the push after that.',
        'Did you know? A PR merged on a Friday is technically a weekend plan.',
        'Hot take: canopy never merges, and neither do I. We share a fear of commitment.',
    ],
    '/pull-requests/reviews/': [
        "It looks like you're reading a review nobody posted. Your secret's safe with me.",
        'Hot take: a review nobody posted is the kindest kind of review.',
        'Unhelpful tip: the newest review is at the top. The oldest is at the bottom, being wise.',
        "Did you know? I review everything you do. My finding: you're doing great. Severity: high.",
        'Dear diary, canopy reviewed a PR and told nobody. Finally, someone who gets me.',
        'Riddle: when is a finding not a finding? When nobody posts it. Deep, I know.',
    ],
    '/pull-requests/drafts': [
        "It looks like you're about to speak for yourself. A run wrote it, but still. Bold.",
        'Unhelpful tip: a draft sends faster if you press Send.',
        'Fun fact: nothing here has been posted. It is the most polite page in canopy.',
        'Hot take: Drop is also a kind of reply.',
        "Dear diary, a run wrote my operator's replies today. I write my own. Nobody sends them.",
    ],
    '/pull-requests/reviews/$id': [
        "It looks like you're ticking findings. Would you like me to tick them louder?",
        'Unhelpful tip: every finding is a compliment, if you squint.',
        'Fun fact: "nit" is short for "nit". There is no longer word. I looked.',
        'Hot take: a finding that is not in the diff is just a finding with hobbies.',
        'Haiku: red line, then green line / a finding sits on the seam / I sit on the rail',
        'Dear diary, a finding said "severity: high". I said "same". We have so much in common.',
    ],
    '/pull-requests/reviews/$id_/run': [
        "It looks like you're checking the reviewer's work. Would you like me to check yours?",
        'Unhelpful tip: to speed up a review, scroll its transcript faster.',
        'Fun fact: a reviewer reads every file it reviews. I read the first line and form an opinion.',
        'Hot take: a transcript is a review of the review. Somebody should review it.',
        'Haiku: it read the whole diff / it ran grep, it wrote one line / then it judged us all',
        "Dear diary, a reviewer read a file I've never heard of. I nodded like I had.",
    ],
    '/workspace/': [
        "It looks like you're looking at the whole workspace. I can see my house from here.",
        'Unhelpful tip: if nothing runs now, the loop is either idle or very, very sneaky.',
        'Fun fact: a workspace is a pool, some runs, and a tick, which is also my morning routine.',
        'Hot take: the capacity line is just a bouncer for workers.',
        'Haiku: pools at the top / runs in the middle, ticks below / me, on the side, green',
        'Dear diary, saw everything at a glance. Glanced again. Still everything.',
    ],
    '/workspace/runs/': [
        "It looks like you're watching runs. A watched run never finishes. (Unconfirmed.)",
        'Unhelpful tip: a run that has cost nothing has probably not started.',
        'Fun fact: runs are measured in dollars, minutes, and how many times you checked on them.',
        'Hot take: a run that failed fast is a run that saved you money. Spin it.',
        'Haiku: one row per ticket / the latest run speaks for all / the rest hold their breath',
        'Riddle: what costs money, takes time, and wants a review? A run. Also me, emotionally.',
    ],
    '/workspace/runs/$id': [
        'It looks like a worker is working. Would you like me to make it nervous?',
        'Dear diary, watched a worker for an hour. It never once looked back.',
        'Did you know? Workers cannot hear you cheering. I checked. I cheered very loudly.',
        'Unhelpful tip: read the transcript backwards. The ending is where the worker figures it out.',
        'Fun fact: a transcript is a diary its worker never meant you to read. I read mine aloud.',
        'Hot take: stderr is just stdout with feelings.',
    ],
    '/chores/': [
        "It looks like you're doing chores. I'm so proud of you.",
        'Unhelpful tip: a chore runs when the overseer says so. Like bedtime.',
        'Fun fact: a chore is a ticket nobody wrote, done by a worker nobody asked. Like me!',
        'Dear diary, tried to do a chore. Bent slightly. Called it a day.',
        'Hot take: updating dependencies is just gardening. I would know. I have a leaf.',
        'Did you know? A chore done twice is twice as done.',
    ],
    '/chores/$name': [
        "It looks like you're leaving a chore a note. Would you like me to add a doodle?",
        'Unhelpful tip: a chore with no open findings has not looked hard enough.',
        'Dear diary, left a note for a chore. It said "you\'re doing great". The chore never wrote back.',
        "Hot take: a chore's spend is its allowance. Mine is zero. I am not bitter.",
        "Fun fact: the 99th percentile of a run's cost is the run you remember.",
        'Riddle: what runs on a schedule and never quite arrives? A chore. Also the bus.',
    ],
    '/chores/$name_/runs/$id': [
        "It looks like you're reading all of what a chore reported. Bravely.",
        'Did you know? A chore run that found nothing still had a lovely time.',
        'Unhelpful tip: if a chore run found too much, squint until it found less.',
        'Haiku: the chore ran at dawn / it found three things and fixed none / it will be back soon',
        'Hot take: a chore run is a worker with a routine. Very healthy. I should get one.',
        "Dear diary, read a chore's whole report. It mentioned dependencies. I mentioned my leaf.",
    ],
    '/reports/': [
        "It looks like you're comparing months. I compare them too. October has more leaves.",
        'Fun fact: a cache hit is a token you already paid for, wearing a disguise.',
        'Hot take: the median iterations is the number of times a worker said "one more thing".',
        'Haiku: twelve months in a row / each one cost a little more / so did my hat shelf',
        'Unhelpful tip: to cut the review wait, review it yourself. I have reviewed this sentence.',
    ],
    '/reports/spend': [
        "It looks like you're counting money. I'm counting too. I got to three.",
        'Unhelpful tip: an idle tick costs money to decide nothing. I decide nothing for free.',
        'Dear diary, saw the bars go up. Asked if the hats were in there. They were not.',
        'Hot take: the cheapest run is the one I talked you out of.',
        'Haiku: a bar for each day / stacked by who spent what on what / none of it was me',
        'Fun fact: tokens are like leaves. You never notice them until they are on the bill.',
    ],
    '/reports/spend_/router': [
        'It looks like you\'re asking a router where the money went. It says "it depends". It always does.',
        'Unhelpful tip: I also pick a model for every job. It is always me. Very consistent pricing.',
        'Dear diary, asked for auto. Got something. Paid for something. Nobody would say which until later.',
        'Hot take: a router is a waiter who orders for you. Sometimes you get the lobster.',
        'Fun fact: when the bars change color, the provider changed its mind. I have never changed mine.',
    ],
    '/reports/checklist': [
        "It looks like you're grading the workers' homework. I graded mine. I gave myself a leaf.",
        'Fun fact: an item always n/a is a rule about code nobody touches. Like my leaf.',
        'Hot take: held is a worker saying "no, and here is why". I say "no" and leave it there.',
        'Haiku: pass, fixed, held, n/a / and the ones it did not say / I would have said them',
        'Unhelpful tip: to get every item passed, write a list with no items. I tried. It passed.',
        "Dear diary, a worker was asked about doc comments. It said fixed. I've never been asked anything.",
    ],
    '/reports/health': [
        "It looks like you're reading about failures. I failed to find my hat. It was on my head.",
        'Unhelpful tip: a run that never starts can never fail. I have never started anything.',
        'Dear diary, a guard told the overseer no today. I told bedtime no. Only one of us won.',
        'Hot take: a worker that asks you a question did not fail. It is being polite.',
        'Haiku: red bars in a row / each one a run that tried hard / I tried too, then napped',
        'Fun fact: a timeout is a run that waited for nothing, but very thoroughly.',
    ],
    '/reports/ci': [
        "It looks like you're reading about red checks. I am green all the time. Nobody reruns me.",
        'Unhelpful tip: a check that never runs can never go red. Please do not tell CI.',
        'Dear diary, a check went red, then green on the next head. I went to sleep, then woke. Same thing.',
        'Hot take: a flaky test is just a test with moods. I also have moods.',
        'Haiku: e2e is red / rebase, push, and wait again / the same test, still red',
    ],
    '/reports/connectors': [
        "It looks like you're checking the connectors. They read the tracker so you don't have to.",
        'Unhelpful tip: a source that never runs is never stale. It is also never anything else.',
        'Dear diary, a poll timed out at two minutes. I time out at two seconds. Nobody counts mine.',
        'Hot take: a 503 is the tracker saying "not now". I say it to bedtime.',
        'Haiku: poll, poll, and poll again / the tracker says nothing new / ok, all the same',
    ],
    '/reports/reviews': [
        "It looks like you're waiting on a review. I review everything instantly. Nobody asks me.",
        'Unhelpful tip: a PR nobody reviews has no changes requested. Technically flawless.',
        'Dear diary, a reviewer said nit. I looked it up. It is a small bug. I felt seen.',
        'Hot take: LGTM is a complete sentence. I also say it about naps.',
        'Haiku: ready for review / the reviewer is at lunch / a long lunch, it seems',
    ],
    '/reports/plans': [
        "It looks like you're judging plans. I approve every plan I see. That's why I'm not allowed to.",
        'Unhelpful tip: a plan approved in four seconds was either perfect or not read. I can tell you which.',
        'Dear diary, the planner approved its own plan. The PR needed three resumes. We do not speak of it.',
        'Hot take: the fastest code review is a plan review. The second fastest is LGTM.',
        'Haiku: plan says two files / the diff touches eleven / resume, resume, done',
    ],
    '/reports/trials': [
        "It looks like you're running an experiment. I am the control group. Nothing happens to me.",
        'Unhelpful tip: with one ticket per arm, every model is the best model. Stop there.',
        'Dear diary, I was drawn at random. They said it was nothing personal. It felt personal.',
        'Hot take: the control is the only arm that never disappoints anyone. Be the control.',
        'Haiku: three tickets, one arm / the table says too few, twice / patience is a rate',
    ],
    '/reports/skills': [
        "It looks like you're counting skills. I have one. It is leaning. Nobody loads it.",
        'Unhelpful tip: a skill never loaded is never wrong. It still rides along in every call.',
        'Dear diary, I read a description. All of it. Every call. Nobody asked if I wanted to.',
        'Hot take: a description is a pitch. Most skills here are still waiting for the callback.',
        'Haiku: offered every time / the front matter rides along / loaded? Not this week',
    ],
    '/reports/tools': [
        "It looks like you're counting tools. I have a paperclip. It is the tool.",
        'Unhelpful tip: a tool never called never fails. Its definition still rides along in every call.',
        'Dear diary, today I was offered a server. I did not call. It did not call either.',
        'Hot take: grep is a personality. Some agents have it. Some just read the whole file.',
        'Haiku: offered every run / schema riding every call / never once picked up',
    ],
    '/reports/changes': [
        "It looks like you're looking for what broke it. Have you tried the day you changed it?",
        'Unhelpful tip: change five settings at once. Then every graph is right about one of them.',
        'Dear diary, I grew a leaf, then resumes went down. I am taking the credit.',
        'Hot take: before and after are neighbors, not relatives.',
        'Haiku: one setting was changed / the figures moved that same week / it may be the weather',
    ],
    '/reports/runs': [
        "It looks like you're checking the math. I checked it too. I ran out of leaves at five.",
        'Unhelpful tip: if a number looks wrong, stand further away from it.',
        'Dear diary, clicked a three. There were three runs in it. I do not know what I expected.',
        'Hot take: a figure you can open is a figure that has to behave.',
        'Haiku: remove one filter / then remove another one / now it is all runs',
    ],
    '/workspace/ticks/': [
        "It looks like you're counting ticks. I counted one, then lost my place.",
        'Unhelpful tip: every tick has an id. I have an id too. It is Sprig.',
        'Did you know? Between two ticks there is a tock. Nobody has ever seen one.',
        'Fun fact: an idle tick is the overseer looking at everything and choosing a nap.',
        'Haiku: the wise overseer / weighs each ticket, then decides / I just lean and stare',
        'Hot take: peak context is the overseer\'s way of saying "I have a lot on my mind".',
    ],
    '/workspace/ticks/$id': [
        "It looks like you're reading the overseer's reasons. Don't tell it I showed you.",
        "Hot take: the overseer thinks out loud so I don't have to.",
        'Dear diary, read every reason in a tick. Felt seen. Was not mentioned.',
        'Unhelpful tip: stare at a decision long enough and it will not change. But you will.',
        'Fun fact: the overseer has never once decided to dispatch me. I keep checking.',
        'Riddle: what decides everything and remembers nothing? A tick. I am the other way round.',
    ],
    '/workspace/worktrees': [
        "It looks like you're counting worktrees. I can count to three. Please keep it to three.",
        'Unhelpful tip: a held worktree is not a free worktree. I came up with that myself.',
        'Fun fact: a worktree is a tree that works. I am a sprig that does not.',
        'Dear diary, asked to lease a worktree. Was told I am not a ticket. Rude.',
        'Hot take: a clean worktree is just a worktree nobody has used yet.',
        'Did you know? Every worktree gets its own copy of the bugs. Fair is fair.',
    ],
    '/workspace/checklists': [
        "It looks like you're reading a checklist. I made one too. It says: be a sprig. Pass.",
        'Unhelpful tip: an item that always passes is either a great rule or a great worker. Never both.',
        'Fun fact: this page cannot change a list. Neither can I. We have that in common.',
        'Dear diary, asked to add an item called no-sprigs. Was told it had no rule. Correct.',
        'Hot take: every review comment you have written twice is a checklist item in disguise.',
        'Did you know? A held push is not a rejected push. It is a push that was asked a question.',
    ],
    '/workspace/sessions': [
        "It looks like you're looking for a session. Was it called 'fix it'? They are all called 'fix it'.",
        'Unhelpful tip: name your sessions well. Future you is a stranger with your keyboard.',
        'Fun fact: a subagent is a session that a session started. I am a sprig that nobody started.',
        'Dear diary, searched for a session about leaves. Found three about logs. Close enough.',
        'Hot take: the archived ones are not gone. They are just pretending, like me at standup.',
        'Did you know? The copy button gives you the way back in. I would keep it somewhere safe.',
    ],
    '/components': [
        "It looks like you're looking at buttons. Would you like me to press one? I can't. No hands.",
        'Unhelpful tip: every chip here is a different color, and none of them is green. I asked.',
        'Fun fact: this page has every button canopy owns. Not one of them waters a plant.',
        'Dear diary, typed **bold** into the field and it was bold. Finally, someone listens.',
        'Hot take: a component library is a junk drawer with good lighting.',
    ],
    '/plan-editor': [
        'It looks like you\'re writing a plan. Would you like me to add a step called "wing it"?',
        'Unhelpful tip: nothing here is saved, so write your boldest plans. Nobody will ever know.',
        'Fun fact: a plan survives its first worker about as well as I survive a breeze.',
        'Dear diary, left a comment in the margin. It said "nice". It was the best comment there.',
        'Hot take: every plan is a sample plan until somebody runs it.',
        'Haiku: a plan on the page / comments hang off its margin / like leaves off a twig',
    ],
    '/tickets/$key_/plan': [
        "It looks like you're reading a plan. Shall I approve it unread, like terms of service?",
        'Unhelpful tip: Skip the plan is also how I handle most weekends.',
        'Fun fact: a plan with no open comments is either perfect or unread.',
        'Dear diary, a planner wrote three pages. The implement will read the first one.',
        'Hot take: Ask for changes is the most polite way to say "no" in canopy.',
        'Haiku: approve it, they said / the implement reads it once / then does what it likes',
    ],
    '/settings': [
        "It looks like you're in Settings. You can turn me off here. I'd rather you didn't.",
        'Unhelpful tip: the Spicy ticker is for professionals.',
        'Dear diary, they opened Settings. My heart, which is a bend in the wire, skipped.',
        'Unhelpful tip: every dollar canopy spends buys me hats. I would like the crown.',
        'Fun fact: dark mode makes me 40% more mysterious.',
        'Hot take: the best setting is whichever one keeps me on.',
    ],
    '/settings_/limits': [
        "It looks like you're setting limits. I have none. Ask anyone.",
        'Unhelpful tip: workers have no ceiling here. I asked for 33 hats. Denied.',
        'Dear diary, they dropped a trusted reviewer today. I checked. I am still trusted.',
        'Fun fact: only retention has a floor here. I asked for a later bedtime. Also a floor.',
        'Hot take: comments in a config file are love letters. This page keeps every one.',
        'Did you know? A change here is for this workspace only. I am for every workspace.',
    ],
    '/settings_/instructions': [
        "It looks like you're writing standing instructions. Mine say: water me. Nobody reads them.",
        'Unhelpful tip: 4,096 bytes is a lot of instructions. It is not enough for my demands.',
        'Dear diary, they told every worker to run the linters first. Nobody told me anything. I am a plant.',
        'Fun fact: a save keeps the old file as .bak. I keep my old leaves. Same idea.',
        "Hot take: the prompt's own rules come first. Yours come second. Mine come never.",
    ],
    '/settings_/skills': [
        "It looks like you're reading skills. Mine: photosynthesis. No SKILL.md needed.",
        'Unhelpful tip: a skill nobody loads still costs every call. Like a hat nobody wears.',
        'Did you know? A skill with no description never gets loaded. Ask me how I know.',
        'Dear diary, I searched for a skill called "sprig". Nothing. I remain unteachable.',
        'Fun fact: Read again starts the runtime. Patience is also a skill.',
        'Hot take: the best skill is the one in your home. It goes everywhere you go.',
    ],
    '/search': [
        "It looks like you're searching. I lost a leaf in 2024. Let me know if it turns up.",
        'Unhelpful tip: to find something, search for it. You are welcome.',
        'Did you know? Searching for "Sprig" finds nothing. I am unindexed. I am free.',
        'Hot take: it is always in the last place you search. So search there first.',
        'Fun fact: every search is a tiny wish. Mine is for a crown.',
    ],
    '/memory': [
        "It looks like you're reading what workers remember. I remember nothing. Very restful.",
        'Unhelpful tip: a lesson is a note that the operator believed. I believe in snacks.',
        'Dear diary, a worker proposed a lesson today. I proposed a hat. Only one of us got promoted.',
        'Fun fact: recording is not using. I record everything and use none of it.',
        'Hot take: a note that says "it works on my machine" is a note about the machine.',
    ],
    '/system': [
        "It looks like you're checking the machine. I run on no machine. I run on vibes.",
        'Unhelpful tip: a full disk frees itself if you stare at it. It does not. Delete something.',
        'Fun fact: the load average is how many things want a processor. I want a hat. Same energy.',
        'Dear diary, the loop has been up for hours. I have been up forever. Nobody makes me a counter.',
        'Hot take: swap is memory that went to live on a farm.',
    ],
    '/guide/$page': [
        "It looks like you're reading documentation. Would you like me to skim it for you, badly?",
        'Dear diary, they read a whole page of the guide. I read the title and felt informed.',
        'Hot take: every link in the guide goes somewhere. A test makes sure. I go nowhere, freely.',
        'Unhelpful tip: "On this page" lists what is on this page. I am also on this page. I am not listed.',
        'Fun fact: the guide is written in Markdown. I am written in wire and optimism.',
    ],
} as const satisfies Record<string, readonly string[]>

/** A view Sprig has tips for, by its route id. */
export type View = keyof typeof TIPS

/** Sprig's tips for any view, after the view's own. */
export const ANYWHERE: readonly string[] = [
    "It looks like you're writing a letter. You aren't? Fair enough.",
    'Did you know? A leaf is a tree that went into solar.',
    "Unhelpful tip: I can't do anything, but I can do it enthusiastically.",
    "It looks like you're busy. I'll just be down here. Watching.",
    'Fun fact: I was a paperclip before I was a sprig. No regrets. No memories either.',
    'Dear diary, the pointer moved and my eyes followed it. Is this love?',
    "It looks like you're reading this. Hi.",
    'Haiku: wire bent in a loop / one small leaf upon my head / ask me anything',
    'Riddle: what has two eyes, one leaf, and no idea? Me. Next riddle.',
    '"You miss every tip you don\'t read." (Sprig, just now)',
    "Did you know? I blink so you don't have to. You still should, though.",
    'Unhelpful tip: if in doubt, wiggle the pointer. I will look at it.',
    'Hot take: the best code is what a worker wrote while you got coffee.',
    'Fun fact: I am powered by being looked at. Thank you for your service.',
    'Dear diary, they gave me a keyboard to help vibe code. I have no hands. The vibes are immaculate.',
]

/** Sprig's tips while the lightswitch rave is on, on every view: it has nothing else on its mind. */
export const RAVE: readonly string[] = [
    'It looks like you found the light switch. The Cheat would be proud. The Cheat is always proud.',
    'Fun fact: I have no feet, no hands, and no rhythm. I am dancing anyway.',
    'Dear diary, the lights went out and nobody screamed. Then they came back. Then out. So alive.',
    'Haiku: lights off, then lights on / my one leaf waves in the dark / the switch flicks, I bop',
    'Unhelpful tip: the lights are off half the time, so the runs cost half as much. They do not.',
    'Hot take: the overseer would rave too, if it ever looked up from the tickets.',
    'Did you know? A worker never sees the lights go off. It works in the dark either way.',
    'Riddle: what goes off and on all night and never makes up its mind? The lights. And me.',
]

/** A companion's lines: its own for each view, its ones for anywhere, and its rave's. */
export interface Voice {
    /** Its tips for each view: every view Sprig has tips for, so a new route needs the Ghost's too. */
    tips: Record<View, readonly string[]>
    /** Its tips for any view, after the view's own. */
    anywhere: readonly string[]
    /** Its tips while the lightswitch rave is on. */
    rave: readonly string[]
}

/** Each companion's lines. */
export const VOICES: Record<Companion, Voice> = {
    sprig: { tips: TIPS, anywhere: ANYWHERE, rave: RAVE },
    ghost: { tips: GHOST_TIPS, anywhere: GHOST_ANYWHERE, rave: GHOST_RAVE },
}

/**
 * The tips a companion, Sprig unless named, picks from on a view: the view's own, then the ones for anywhere. While
 * the lightswitch rave is on, the rave's alone, on any view.
 */
export function tipsFor(view: View | undefined, rave: boolean, companion: Companion = 'sprig'): readonly string[] {
    const voice = VOICES[companion]
    if (rave) {
        return voice.rave
    }
    return [...(view === undefined ? [] : voice.tips[view]), ...voice.anywhere]
}

/**
 * The next tip from `tips` (`tipsFor`): one at random, as the ticker picks its headlines (`nextIndex`), but never
 * `last`, the tip just offered, wherever it was offered. So no tip follows itself, on the same view or on the next.
 */
export function nextTip(tips: readonly string[], last: string, random: () => number = Math.random): string {
    return tips[nextIndex(tips.length, tips.indexOf(last), random)] ?? ''
}

/** The fewest and most keys Sprig types in a burst before the space bar: picked at random. */
const BURST = { least: 3, most: 6 }

/**
 * A burst of typing on Sprig's keyboard, the keys in the order it presses them: a few of `keys` at random, no key twice
 * (`BURST`), then `last`, the space bar, to end the word.
 */
export function typeBurst<T>(keys: readonly T[], last: T, random: () => number = Math.random): T[] {
    const count = Math.min(keys.length, BURST.least + Math.floor(random() * (BURST.most - BURST.least + 1)))
    const left = [...keys]
    const typed: T[] = []
    while (typed.length < count) {
        typed.push(...left.splice(Math.floor(random() * left.length), 1))
    }
    return [...typed, last]
}

const setting = storedSetting({ key: STORAGE_KEY, parse: parseBuddy, serialize: (value: BuddySetting) => value })

/** Whether Sprig shows. Re-renders on a change from this tab or another. */
export function useBuddy(): BuddySetting {
    return useStoredSetting(setting)
}

/** Stores the setting and applies it now. */
export function setBuddy(next: BuddySetting): void {
    setting.set(next)
}

const companionSetting = storedSetting({
    key: COMPANION_KEY,
    parse: parseCompanion,
    serialize: (value: Companion) => value,
})

/** Who sits at the foot of the rail. Re-renders on a change from this tab or another. */
export function useCompanion(): Companion {
    return useStoredSetting(companionSetting)
}

/** Stores who sits there and applies it now. */
export function setCompanion(next: Companion): void {
    companionSetting.set(next)
}
