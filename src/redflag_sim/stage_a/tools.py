"""What an author may run, as plain functions over its workspace.

Deep Agents exposes these as LangChain tools; Codex runs them as shell commands
(``python -m redflag_sim.stage_a.tools run-example positive``) from the workspace
root. Everything they read or write stays inside the workspace, so they also work
under Codex's sandbox, which denies reads and writes elsewhere.

Workspace layout::

    card.yaml              the card (both authors)
    examples/<name>.py     example author's scripts
    .runs/<name>/          example runs (exported worlds)
    detector.sql           detector author's detector
    .background/           ordinary-activity world for check-detector
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from redflag_sim.cards import load_card
from redflag_sim.detect import run_detector
from redflag_sim.institution_runtime import active_profile
from redflag_sim.stage_a.examples import ExampleRun, run_example
from redflag_sim.world import World
from redflag_sim.world.export import export
from redflag_sim.world.institution import Profile

RUNS_DIR = ".runs"
BACKGROUND_DIR = ".background"
#: Stage A accepts SQL detectors only: a .py detector could read host files, which
#: would break detector/example isolation under the Deep Agents backend.
DETECTOR_FILE = "detector.sql"


def runs_dir(workspace: Path) -> Path:
    return workspace / RUNS_DIR


def format_example_run(run: ExampleRun) -> str:
    if not run.ok:
        return f"ERROR in {run.name}.py:\n{run.error}"
    return (
        f"OK {run.name}.py: EXPECTED={run.expected!r}, BREAKS={run.breaks!r}, "
        f"{len(run.evidence_txn_ids)} evidence transactions"
    )


def run_example_report(workspace: Path, name: str) -> str:
    """Run ``examples/<name>.py`` and report errors or its declared outcome."""
    stem = Path(name).stem
    script = workspace / "examples" / f"{stem}.py"
    if not script.is_file():
        return f"ERROR: examples/{stem}.py does not exist"
    try:
        return format_example_run(run_example(script, runs_dir(workspace) / stem))
    except Exception as exc:  # noqa: BLE001 -- report to the author instead of aborting its run
        return f"ERROR running {script.name}: {type(exc).__name__}: {exc}"


def background_world(out_dir: Path, seed: int = 20260930, institution: Profile | None = None) -> Path:
    """Ordinary activity only (no interventions), for smoke-testing a detector.

    Built in this (trusted) process under the active institution profile, so detectors are
    never smoke-tested on activity the institution would refuse.
    """
    world = World(seed=seed, institution=institution or active_profile())
    for i, occupation in enumerate(("nurse", "teacher", "electrician", "accountant", "chef", "driver")):
        customer = world.add_customer(occupation=occupation, onboarded="2025-01-01")
        world.open_account(customer, opened="2025-01-02", opening_balance=2_500 + 500 * i)
        world.apply_normal_model(customer, start="2025-02-01", end="2025-07-31")
    return export(world, out_dir).observable_dir


#: Seeds of the background worlds a detector must stay silent on (R32).
BACKGROUND_SEEDS = (20260930, 20261001, 20261002, 20261003, 20261004)
RETAIL_OCCUPATIONS = ("nurse", "teacher", "electrician", "accountant", "chef", "driver")
BUSINESSES = ("hardware store", "restaurant", "dental practice")


def background_worlds(
    out_dir: Path, seeds: tuple[int, ...] = BACKGROUND_SEEDS, institution: Profile | None = None
) -> list[Path]:
    """Several worlds of ordinary activity: retail customers plus small businesses.

    Each seed draws its own customers, amounts and timing; a detector must stay
    silent on all of them. Returns the observable directories.
    """
    from redflag_sim.world.rules import DEFAULT_SMALL_BUSINESS_RULES

    profile = institution or active_profile()
    dirs = []
    for seed in seeds:
        world = World(seed=seed, institution=profile)
        for i, occupation in enumerate(RETAIL_OCCUPATIONS):
            customer = world.add_customer(occupation=occupation, onboarded="2025-01-01")
            world.open_account(customer, opened="2025-01-02", opening_balance=2_500 + 500 * i)
            world.apply_normal_model(customer, start="2025-02-01", end="2025-07-31")
        for industry in BUSINESSES:
            business = world.add_customer(occupation=industry, onboarded="2024-06-01", type="business",
                                          segment="small_business")
            world.open_account(business, opened="2024-06-03", opening_balance=40_000, product="business_checking")
            world.apply_normal_model(business, start="2025-02-01", end="2025-07-31",
                                     rules=DEFAULT_SMALL_BUSINESS_RULES)
        dirs.append(export(world, out_dir / f"seed_{seed}").observable_dir)
    return dirs


def ensure_background(workspace: Path, *, rebuild_if_stale: bool = True) -> Path:
    """The workspace's cached background world, rebuilt when the institution profile changed.

    The parent calls it before the detector author runs. The author's own tool passes
    ``rebuild_if_stale=False`` and uses that cache as it is, so it never needs the profile.
    """
    root = workspace / BACKGROUND_DIR
    if not rebuild_if_stale and (root / "observable").is_dir():
        return root / "observable"
    profile = active_profile()
    observable = root / "observable"
    marker = root / ".institution.sha256"
    stale = not marker.is_file() or marker.read_text(encoding="utf-8") != profile.sha256()
    if not observable.is_dir() or stale:
        if root.exists():
            shutil.rmtree(root)
        background_world(root, institution=profile)
        marker.write_text(profile.sha256(), encoding="utf-8")
    return observable


def check_detector_report(workspace: Path) -> str:
    """Run ``detector.sql`` on a sample of ordinary bank activity."""
    detector = workspace / DETECTOR_FILE
    if not detector.is_file():
        return f"ERROR: no {DETECTOR_FILE} in the workspace; Stage A accepts SQL detectors only"
    try:
        card = load_card(workspace / "card.yaml")
        result = run_detector(
            detector, ensure_background(workspace, rebuild_if_stale=False), flag_id=card.id, scratch_dir=workspace / ".scratch"
        )
    except Exception as exc:  # noqa: BLE001 -- report to the author instead of aborting its run
        return f"ERROR: {type(exc).__name__}: {exc}"
    if not result.ok:
        return f"ERROR running {detector.name}:\n{result.error}"
    return f"OK: {detector.name} ran; {len(result.hits)} hit(s) on ordinary activity."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m redflag_sim.stage_a.tools")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run-example", help="run examples/<name>.py")
    run.add_argument("name")
    commands.add_parser("check-detector", help="run detector.sql on ordinary activity")
    args = parser.parse_args(argv)

    workspace = args.workspace.resolve()
    if args.command == "run-example":
        print(run_example_report(workspace, args.name))
    else:
        print(check_detector_report(workspace))
    return 0


if __name__ == "__main__":
    sys.exit(main())
