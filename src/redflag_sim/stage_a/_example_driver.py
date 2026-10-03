"""Runs inside the sandbox: build the example's world, export it, record its declared outcome."""

import json
from pathlib import Path

import example

from redflag_sim.world.export import export

world = example.build()
export(world, "out/world")
meta = {
    "expected": getattr(example, "EXPECTED", None),
    "breaks": getattr(example, "BREAKS", None),
    "description": getattr(example, "DESCRIPTION", ""),
}
Path("out/meta.json").write_text(json.dumps(meta))
