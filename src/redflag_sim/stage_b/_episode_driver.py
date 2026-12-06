"""Runs inside the sandbox: build an episode (or a card's positive) world, export it, record facts.

The script is copied in as ``episode.py``. ``settings.json`` (optional, next to this
driver) is passed to ``build(settings)``; without it ``build()`` is called. The slot's true
profiles, if any, are pinned from ``inputs/profiles.json`` before the script is imported. The meta
file records what the parent needs and cannot read from the CSVs: the world's seeds
and each intervention's name, replaced rule, evidence tag, owner and window.
"""

import json
from pathlib import Path

from redflag_sim.world.core import (
    use_institution_file,
    use_normal_override,
    use_slot_profiles,
)

# The runner's profile, set before the script is imported, so every World() it builds obeys it.
use_institution_file("inputs/institution.json")
# The slot's true profiles (runs with segments), addressed by index: add_profiled_customer(n, ...).
use_slot_profiles("inputs/profiles.json")
# A segment check replays a card's positive with that segment's ordinary activity (R96).
use_normal_override("inputs/normal_override.json")

import episode

from redflag_sim.world.export import export

settings_file = Path("settings.json")
settings = json.loads(settings_file.read_text()) if settings_file.is_file() else None
accepts = episode.build.__code__.co_argcount > 0  # no inspect: the driver runs under the import guard
world = episode.build(settings) if accepts and settings is not None else episode.build()
export(world, "out/world")
declared = {}
interventions = []
for iv in world.interventions:
    declared.update(iv.settings)
    interventions.append({
        "name": iv.name,
        "replace": iv.replace,
        "evidence": iv.evidence,
        "customer_id": iv.customer.customer_id,
        "account_id": iv.account.account_id,
        "window": [iv.window[0].isoformat(), iv.window[1].isoformat()],
        "settings": iv.settings,
    })
meta = {
    "seed": world.seed,
    "branch_seed": getattr(world, "branch_seed", None),
    "script_seed": getattr(episode, "SEED", None),
    "accepts_settings": accepts,
    "declared": declared,
    "interventions": interventions,
}
if world.normal_override is not None:  # the segment check: which customer the override reached
    meta["override_customer"] = world._override_customer
Path("out/meta.json").write_text(json.dumps(meta, default=str))
