"""Example scripts: the contract, running them in the sandbox, and checking a set.

An example is a Python file that declares its intended outcome and builds a world::

    EXPECTED = "fire"        # or "silent"
    BREAKS = None            # or the condition id a near-miss breaks, e.g. "c2"
    DESCRIPTION = "..."
    def build() -> World: ...

``positive.py`` must fire; ``near_miss_<cond>.py`` must be silent and break ``<cond>``.
"""

from __future__ import annotations

import csv
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from redflag_sim.cards import Card
from redflag_sim.sandbox import SCRIPT_IMPORTS, run_script

_DRIVER = Path(__file__).with_name("_example_driver.py")
POSITIVE = "positive"
EXAMPLE_TIMEOUT = 120.0


def near_miss_name(condition_id: str) -> str:
    return f"near_miss_{condition_id}"


def expected_names(card: Card) -> list[str]:
    return [POSITIVE, *(near_miss_name(c.id) for c in card.conditions)]


@dataclass(frozen=True)
class ExampleRun:
    name: str
    script: Path
    ok: bool
    error: str = ""
    expected: str | None = None
    breaks: str | None = None
    description: str = ""
    observable_dir: Path | None = None
    evidence_txn_ids: tuple[str, ...] = field(default_factory=tuple)


def run_example(script: Path, out_dir: Path, *, timeout: float = EXAMPLE_TIMEOUT) -> ExampleRun:
    """Run one example script in the sandbox and keep its exported world under ``out_dir``."""
    name = script.stem
    if out_dir.exists():
        shutil.rmtree(out_dir)
    result = run_script(
        _DRIVER,
        files={"example.py": script},
        allowed_imports=SCRIPT_IMPORTS | {"example"},
        timeout=timeout,
        root=out_dir / "sandbox",
    )
    if not result.ok:
        return ExampleRun(name=name, script=script, ok=False, error=result.error)
    if "meta.json" not in result.outputs:
        return ExampleRun(
            name=name, script=script, ok=False,
            error="the script exited before build() finished (no world was exported)",
        )
    meta = json.loads(result.outputs["meta.json"].read_text())
    world_dir = result.workdir / "out" / "world"
    with (world_dir / "answer" / "evidence.csv").open(newline="") as handle:
        evidence = tuple(row["txn_id"] for row in csv.DictReader(handle))
    return ExampleRun(
        name=name,
        script=script,
        ok=True,
        expected=meta["expected"],
        breaks=meta["breaks"],
        description=meta["description"],
        observable_dir=world_dir / "observable",
        evidence_txn_ids=evidence,
    )


def check_example_set(card: Card, runs: dict[str, ExampleRun]) -> list[str]:
    """Problems with a set of example runs, phrased as feedback for the example author."""
    problems = []
    near_misses = {near_miss_name(c.id): c.id for c in card.conditions}
    for name in expected_names(card):
        if name not in runs:
            problems.append(f"{name}.py is missing")
    for name, run in runs.items():
        if not run.ok:
            problems.append(f"{name}.py failed to run: {run.error}")
            continue
        if name == POSITIVE:
            if run.expected != "fire" or run.breaks is not None:
                problems.append(f"{name}.py must declare EXPECTED = 'fire' and BREAKS = None")
            if not run.evidence_txn_ids:
                problems.append(f"{name}.py tags no transactions as evidence")
        elif name in near_misses:
            condition = near_misses[name]
            if run.expected != "silent" or run.breaks != condition:
                problems.append(
                    f"{name}.py must declare EXPECTED = 'silent' and BREAKS = {condition!r}"
                )
        else:
            problems.append(f"{name}.py is not an expected example name")
    return problems


@dataclass(frozen=True)
class TxnDiff:
    added: int
    removed: int
    changed: int
    first_day: str | None
    last_day: str | None


def diff_transactions(positive_dir: Path, other_dir: Path) -> TxnDiff:
    """Compare two exported worlds' transactions by txn_id."""

    def rows(directory: Path) -> dict[str, dict[str, str]]:
        with (directory / "transactions.csv").open(newline="") as handle:
            return {row["txn_id"]: row for row in csv.DictReader(handle)}

    a, b = rows(positive_dir), rows(other_dir)
    added = [b[k] for k in b.keys() - a.keys()]
    removed = [a[k] for k in a.keys() - b.keys()]
    changed = [b[k] for k in a.keys() & b.keys() if a[k] != b[k]]
    days = sorted(row["ts"][:10] for row in (*added, *removed, *changed))
    return TxnDiff(
        added=len(added),
        removed=len(removed),
        changed=len(changed),
        first_day=days[0] if days else None,
        last_day=days[-1] if days else None,
    )
