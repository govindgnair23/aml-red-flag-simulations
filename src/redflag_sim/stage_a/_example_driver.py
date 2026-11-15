"""Runs inside the sandbox: build the example's world, export it, record its declared outcome.

``settings.json`` (optional, next to this driver) holds the variation settings to
build with; they are passed to ``build(settings)``. Examples whose ``build`` takes no
argument are built as they are, and the parent reports that they ignore settings.
"""

import json
from pathlib import Path

from redflag_sim.world.core import use_institution_file

# The runner's profile, set before the script is imported, so every World() it builds obeys it.
use_institution_file("inputs/institution.json")

import example

from redflag_sim.world.export import export

settings_file = Path("settings.json")
settings = json.loads(settings_file.read_text()) if settings_file.is_file() else None
accepts = example.build.__code__.co_argcount > 0  # no inspect: the driver runs under the import guard
world = example.build(settings) if accepts and settings is not None else example.build()
export(world, "out/world")
declared = {}
for intervention in world.interventions:
    declared.update(intervention.settings)
meta = {
    "expected": getattr(example, "EXPECTED", None),
    "breaks": getattr(example, "BREAKS", None),
    "description": getattr(example, "DESCRIPTION", ""),
    "defaults": getattr(example, "DEFAULT_SETTINGS", None),
    "accepts_settings": accepts,
    "declared": declared,
}
Path("out/meta.json").write_text(json.dumps(meta, default=str))
