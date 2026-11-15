"""Example scripts: the contract, running them in the sandbox, and checking a set.

An example is a Python file that declares its intended outcome and builds a world::

    EXPECTED = "fire"        # or "silent"
    BREAKS = None            # or the condition id a near-miss breaks, e.g. "c2"
    DESCRIPTION = "..."
    DEFAULT_SETTINGS = {...} # positive only: variation dimension -> value
    def build(settings: dict | None = None) -> World: ...

``positive.py`` must fire; ``near_miss_<cond>.py`` must be silent and break ``<cond>``.
The positive is parameterized: ``build(settings)`` overrides ``DEFAULT_SETTINGS`` and
passes the settings it used to ``world.intervene(..., settings=...)``. The sweep replays
it with other settings and the same seed, and ``realized_settings`` measures what was
actually built.
"""

from __future__ import annotations

import csv
import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from redflag_sim.cards import Card
from redflag_sim.institution_runtime import active_profile, finish_build, sandbox_inputs
from redflag_sim.sandbox import SCRIPT_IMPORTS, run_script
from redflag_sim.world.institution import Profile
from redflag_sim.world.measure import realized_settings as measure_world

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
    #: Settings the run was asked to build with (None: the script's defaults).
    requested: dict[str, Any] | None = None
    #: Settings the script passed to ``intervene`` (what it says it built).
    declared: dict[str, Any] = field(default_factory=dict)
    #: The script's ``DEFAULT_SETTINGS``, if any.
    defaults: dict[str, Any] | None = None
    accepts_settings: bool = False

    @property
    def world_dir(self) -> Path | None:
        return self.observable_dir.parent if self.observable_dir is not None else None


def run_example(
    script: Path,
    out_dir: Path,
    *,
    settings: dict[str, Any] | None = None,
    timeout: float = EXAMPLE_TIMEOUT,
    institution: Profile | None = None,
) -> ExampleRun:
    """Run one example script in the sandbox and keep its exported world under ``out_dir``.

    ``settings`` are passed to ``build(settings)`` (for the sweep's variants).
    """
    name = script.stem
    if out_dir.exists():
        shutil.rmtree(out_dir)
    files = {"example.py": script}
    profile = institution if institution is not None else active_profile()
    settings_dir = Path(tempfile.mkdtemp(prefix="redflag-settings-"))
    inputs = sandbox_inputs(profile, settings_dir)
    if settings is not None:
        files["settings.json"] = settings_dir / "settings.json"
        files["settings.json"].write_text(json.dumps(settings))
    try:
        result = run_script(
            _DRIVER,
            files=files,
            inputs=inputs,
            allowed_imports=SCRIPT_IMPORTS | {"example"},
            timeout=timeout,
            root=out_dir / "sandbox",
        )
    finally:
        shutil.rmtree(settings_dir, ignore_errors=True)
    if not result.ok:
        return ExampleRun(name=name, script=script, ok=False, error=result.error, requested=settings)
    if "meta.json" not in result.outputs:
        return ExampleRun(
            name=name, script=script, ok=False,
            error="the script exited before build() finished (no world was exported)",
        )
    meta = json.loads(result.outputs["meta.json"].read_text())
    world_dir = result.workdir / "out" / "world"
    problem = finish_build(world_dir, profile)
    if problem:
        return ExampleRun(name=name, script=script, ok=False, error=problem, requested=settings)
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
        requested=settings,
        declared=meta.get("declared") or {},
        defaults=meta.get("defaults"),
        accepts_settings=bool(meta.get("accepts_settings")),
    )


def realized_settings(card: Card, run: ExampleRun) -> dict[str, Any]:
    """What a run actually built, per variation dimension.

    Dimensions with a ``measure`` are measured from the exported world; the others
    fall back to the settings the script declared (unverified).
    """
    if run.world_dir is None:
        return {}
    measured = measure_world(
        ((d.name, card.measure_for(d)) for d in card.variation_dimensions if d.measure), run.world_dir
    )
    out = {d.name: run.declared.get(d.name) for d in card.variation_dimensions if not d.measure}
    out.update(measured)
    return out


#: How close a measured value must be to the requested one, by measure stat.
_TOLERANCE = {"outflow_delay_days": 1.0, "debit_credit_ratio": 0.01}


def _matches(wanted: Any, got: Any, tolerance: float) -> bool:
    if isinstance(wanted, bool) or isinstance(got, bool):
        return wanted == got
    if isinstance(wanted, int | float) and isinstance(got, int | float):
        return abs(wanted - got) <= tolerance
    return wanted == got


def settings_mismatches(card: Card, requested: dict[str, Any], realized: dict[str, Any]) -> list[str]:
    """Requested settings the example did not build, phrased for the example author."""
    problems = []
    stats = {d.name: (d.measure or {}).get("stat") for d in card.variation_dimensions}
    for key, wanted in sorted(requested.items()):
        if wanted is None or key not in realized:
            continue
        got = realized[key]
        tolerance = _TOLERANCE.get(stats.get(key) or "", 0.005)
        if not _matches(wanted, got, tolerance):
            problems.append(f"{key}: asked for {wanted!r}, built {got!r}")
    return problems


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
