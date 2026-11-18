"""What the Stage B generator may run, as plain functions over its workspace.

Deep Agents exposes ``run_episode`` as a LangChain tool; Codex runs it as a shell
command (``python -m redflag_sim.stage_b.tools run-episode``) from the workspace root.
It builds, checks invariants, measures each flag and applies the card's oracle. It
**never runs a detector**: no detector file is in the workspace, the tool is given no
path to the cards directory, and the script runs in a sandbox whose run root holds
only the script. Detectors run in the pipeline after the agent's turn ends.

Workspace layout::

    slot.json            the slot spec (flags, settings, windows, arrangement, timing, seeds)
    cards/<flag>.yaml    the card of each slot flag (card YAML only)
    feedback.md          acceptance feedback from earlier attempts, if any
    episode.py           the generator's script
    .runs/episode/       the last build
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from redflag_sim.cards import Card, load_card
from redflag_sim.stage_b.episode import EpisodeReport, run_episode
from redflag_sim.stage_b.spec import Slot
from redflag_sim.world.institution import Profile

SLOT_FILE = "slot.json"
CARDS_DIR = "cards"
SCRIPT_FILE = "episode.py"
FEEDBACK_FILE = "feedback.md"
#: The run's institution profile, so the generator's own checks use the profile it is judged under.
PROFILE_FILE = "institution.json"
RUNS_DIR = ".runs"


def load_slot(workspace: Path) -> Slot:
    return Slot.from_dict(json.loads((workspace / SLOT_FILE).read_text(encoding="utf-8")))


def load_slot_cards(workspace: Path, slot: Slot) -> dict[str, Card]:
    return {f: load_card(workspace / CARDS_DIR / f"{f}.yaml") for f in slot.flag_ids}


def run_episode_in(workspace: Path) -> EpisodeReport:
    """Build and check ``episode.py`` against ``slot.json``; the build lands under ``.runs/``."""
    slot = load_slot(workspace)
    profile_file = workspace / PROFILE_FILE
    institution = Profile.from_dict(json.loads(profile_file.read_text(encoding="utf-8"))) \
        if profile_file.is_file() else None
    return run_episode(workspace / SCRIPT_FILE, slot, load_slot_cards(workspace, slot),
                       workspace / RUNS_DIR / "episode", institution=institution)


def run_episode_report(workspace: Path) -> str:
    """The generator-facing report for the workspace's ``episode.py``."""
    if not (workspace / SCRIPT_FILE).is_file():
        return f"ERROR: {SCRIPT_FILE} does not exist in the workspace"
    try:
        return run_episode_in(workspace).format()
    except Exception as exc:  # noqa: BLE001 -- report to the generator instead of aborting its run
        return f"ERROR: {type(exc).__name__}: {exc}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m redflag_sim.stage_b.tools")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run-episode", help="build episode.py and check it against slot.json")
    args = parser.parse_args(argv)
    print(run_episode_report(args.workspace.resolve()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
