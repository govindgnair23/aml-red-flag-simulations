"""File I/O helpers for contract artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RUNTIME_CONTRACTS_ROOT = Path("runtime/contracts").resolve()


def _resolve_path(path: str) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = (Path.cwd() / candidate).resolve()
    else:
        candidate = candidate.resolve()
    return candidate


def _assert_within_runtime_contracts(path: Path) -> None:
    if path == RUNTIME_CONTRACTS_ROOT:
        return
    if RUNTIME_CONTRACTS_ROOT not in path.parents:
        raise ValueError(
            f"Refusing to write outside runtime/contracts: {path}"
        )


def read_contract(path: str) -> dict[str, Any]:
    """Read a contract JSON file from disk."""
    resolved = _resolve_path(path)
    with resolved.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"Contract payload must be a JSON object: {resolved}")
    return payload


def write_contract(path: str, data: dict[str, Any]) -> str:
    """
    Write JSON under runtime/contracts only.

    Returns the normalized absolute file path.
    """
    resolved = _resolve_path(path)
    _assert_within_runtime_contracts(resolved)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    with resolved.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return str(resolved)
