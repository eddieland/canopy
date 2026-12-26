# A tick without the overseer

Part of the canopy design, normative like all of it: what is still open of the tick that runs no overseer when the
harness has left it nothing to judge. Sections are numbered across the whole design; the [README](README.md) has the
map. Previous: [Artifacts](ARTIFACTS.md). Next: [The overseer per decision](OVERSEER_PER_DECISION.md).

## 39. A tick without the overseer

Once the harness decides what needs no judgment (§37), most ticks leave the overseer nothing: overnight, while PRs wait
on a human, after a run ends with nothing to classify. So the overseer runs only when the journal leaves it something
to judge, and reads the journal alone, and the loop ticks when a poll sees something new rather than when a timer runs
out. A tick that runs no overseer, and what it still checks, is §6 step 5; the polls that end the wait, and idle
pacing's count of the overseer's runs alone, are §6's too, and spend's count of such a tick at nothing §11's. The
harness's `wait` on a stale or unobserved subject is §37's, why config requires a `tracker` source §30's, and the
overseer's definition, which reaches no server but canopy's, §13's. TRUST_MODEL T1, T3, and T6 hold what each lets the
loop do. What is left here is open.

`canopy latency` measures each kind of run a live tick starts from its recorded ask and from the external events it
answers, where those times are known. A run can only answer an event the journal knew when the run started. The
report reads one journal snapshot for all its timings and counts a run once its launch is on record.

### Open

- Whether `runtime.allow_bash`'s overseer entry, which lets it run commands the operator names, such as a
  tracker's CLI while its MCP server is down, goes with the MCP servers. Recommended: it goes, that entry with it, since
  an overseer that calls no tracker or VCS tool has nothing left to run; the workers' entries stay.
