"""Episode scripts: building them in the sandbox (no detectors are involved).

An episode script has the same shape as a card's positive example::

    SEED = <the slot's seed>
    BRANCH_SEED = <the run's branch seed>
    def build(settings=None) -> World:
        world = World(seed=SEED, branch_seed=BRANCH_SEED)
        ...
        world.intervene(..., evidence="<flag id>", settings={...})
        return world

``run_build`` runs a script with ``build(settings)`` under ``sandbox.run_script`` and
keeps the exported world. Its run root holds only the script, the driver and the
settings file: never a card or a detector.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from redflag_sim.sandbox import SCRIPT_IMPORTS, run_script

_DRIVER = Path(__file__).with_name("_episode_driver.py")
BUILD_TIMEOUT = 120.0


@dataclass(frozen=True)
class BuildRun:
    script: Path
    ok: bool
    error: str = ""
    #: The exported world (``observable/`` and ``answer/``), when the build succeeded.
    world_dir: Path | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def interventions(self) -> list[dict[str, Any]]:
        return list(self.meta.get("interventions") or [])


def run_build(
    script: Path,
    out_dir: Path,
    *,
    settings: dict[str, Any] | None = None,
    timeout: float = BUILD_TIMEOUT,
) -> BuildRun:
    """Run ``script`` in the sandbox; its exported world lands under ``out_dir``."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    files = {"episode.py": script}
    settings_dir = None
    if settings is not None:
        settings_dir = Path(tempfile.mkdtemp(prefix="redflag-settings-"))
        files["settings.json"] = settings_dir / "settings.json"
        files["settings.json"].write_text(json.dumps(settings))
    try:
        result = run_script(
            _DRIVER,
            files=files,
            allowed_imports=SCRIPT_IMPORTS | {"episode"},
            timeout=timeout,
            root=out_dir / "sandbox",
        )
    finally:
        if settings_dir is not None:
            shutil.rmtree(settings_dir, ignore_errors=True)
    if not result.ok:
        return BuildRun(script, ok=False, error=result.error)
    if "meta.json" not in result.outputs:
        return BuildRun(script, ok=False, error="the script exited before build() finished (no world was exported)")
    meta = json.loads(result.outputs["meta.json"].read_text())
    return BuildRun(script, ok=True, world_dir=result.workdir / "out" / "world", meta=meta)
