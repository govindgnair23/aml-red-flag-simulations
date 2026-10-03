"""Seed derivation helpers for deterministic replay."""

from __future__ import annotations

import hashlib
import json
from typing import Any

UINT32_MOD = 2**32



def _stable_payload(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)



def _hash_to_uint32(payload: str) -> int:
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=False) % UINT32_MOD



def derive_effective_seed(
    root_seed: int | None,
    seeded_contract: dict[str, Any],
    run_id: str,
    iteration: int,
    seed_version: str = "v1",
) -> int:
    """
    Derive a deterministic seed for a specific run/iteration.

    Strategy:
    - If root_seed is provided, seed_strategy is "provided" and the derivation uses it.
    - If root_seed is absent, seed_strategy is "derived" and derivation uses only
      stable contract/run/iteration inputs.
    - seed_version namespaces the hash recipe so future policies can change without
      breaking replay for historical versions.
    """
    strategy = "provided" if root_seed is not None else "derived"
    contract_blob = _stable_payload(seeded_contract)
    material = "|".join(
        [
            strategy,
            seed_version,
            str(root_seed) if root_seed is not None else "none",
            run_id,
            str(iteration),
            contract_blob,
        ]
    )
    return _hash_to_uint32(material)



def derive_tool_seed(
    effective_seed: int,
    tool_id: str,
    call_index: int,
    seed_version: str = "v1",
) -> int:
    """Derive a deterministic per-tool call seed from the effective seed."""
    material = "|".join(
        [
            "tool",
            seed_version,
            str(effective_seed),
            tool_id,
            str(call_index),
        ]
    )
    return _hash_to_uint32(material)


def derive_draw_seed(world_seed: int, name: str, seed_version: str = "v1") -> int:
    """Derive the seed for one named draw from the world seed and the draw's name.

    The value depends only on (world_seed, name), never on how many draws came
    before, so changing one part of a world leaves every other draw unchanged.
    """
    material = "|".join(["draw", seed_version, str(world_seed), name])
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return int.from_bytes(digest[:16], byteorder="big", signed=False)
