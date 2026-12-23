"""`python -m tests.soak`: play many seeds, and shrink what fails.

uv run python -m tests.soak --seeds 50 --steps 200     # seeds 0 to 49, side by side
uv run python -m tests.soak --seed 7 --steps 200       # one seed, its world kept, its failure shrunk
uv run python -m tests.soak --plan plan.json           # a plan a failure wrote
"""

from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import click

from tests.soak import plan as plans
from tests.soak.machine import Played, Shrinker, play


@click.command()
@click.option("--seeds", type=int, default=20, show_default=True, help="How many seeds to play, from --first on.")
@click.option("--first", type=int, default=0, show_default=True, help="The first seed.")
@click.option("--seed", type=int, help="Play this seed alone, in this process, and shrink its failure.")
@click.option("--steps", type=int, default=150, show_default=True, help="Steps a plan has, a tick each.")
@click.option("--plan", "plan_file", type=click.Path(exists=True, path_type=Path), help="Play this plan instead.")
@click.option("--jobs", type=int, default=0, help="Worlds played side by side. Default: one per CPU.")
@click.option("--shrink/--no-shrink", default=True, show_default=True, help="Shrink a failure to a minimal plan.")
@click.option("--out", type=click.Path(path_type=Path), help="Write each failing plan here, shrunk, as JSON.")
def cmd(
    seeds: int,
    first: int,
    seed: int | None,
    steps: int,
    plan_file: Path | None,
    jobs: int,
    *,
    shrink: bool,
    out: Path | None,
) -> None:
    """Drive the real loop through a fake world, and check its promises after every tick."""
    if plan_file is not None:
        _one(play(plans.loads(plan_file.read_text()), keep=True), shrink=shrink, out=out, name=plan_file.stem)
        return
    if seed is not None:
        _one(play(plans.draw(seed, steps), keep=True), shrink=shrink, out=out, name=f"seed-{seed}")
        return
    failed: list[int] = []
    with ProcessPoolExecutor(jobs or os.cpu_count() or 1) as pool:
        waiting = {pool.submit(_seed, n, steps): n for n in range(first, first + seeds)}
        for done in as_completed(waiting):
            n, played = waiting[done], done.result()
            if played.ok:
                click.echo(f"seed {n}: {played}")
                continue
            failed.append(n)
            broke = "; ".join(dict.fromkeys(v.invariant for v in played.violations))
            click.echo(
                f"seed {n}: BROKE at step {played.broke_at}: {broke}: {played.violations[0].message[-300:]}",
            )
    if failed:
        click.echo(
            f"{len(failed)} of {seeds} seeds broke: {sorted(failed)}. Play one alone with --seed N to shrink it.",
        )
        sys.exit(1)
    click.echo(f"all {seeds} seeds held")


def _seed(n: int, steps: int) -> Played:
    return play(plans.draw(n, steps))


def _one(played: Played, *, shrink: bool, out: Path | None, name: str) -> None:
    click.echo(str(played))
    if played.ok:
        click.echo(f"The world is at {played.kept}")
        return
    if shrink:
        shrinker = Shrinker(on_smaller=lambda plan: click.echo(f"  shrunk to {len(plan)} steps", err=True))
        played = shrinker.shrink(played)
        click.echo(f"\nSmallest found, after {shrinker.played} plays:\n{plans.as_code(played.plan)}\n{played}")
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{name}.json").write_text(plans.dumps(played.plan))
    sys.exit(1)


if __name__ == "__main__":
    cmd()
