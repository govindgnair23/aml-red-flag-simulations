"""Configuration helpers for the Phase 1 project skeleton."""

from __future__ import annotations

import os
from pathlib import Path


def get_model_provider() -> str:
    """Return configured model provider, defaulting to anthropic."""
    return os.getenv("AML_SIM_MODEL_PROVIDER", "anthropic")


def runtime_contracts_dir() -> Path:
    """Return the root directory for per-run contract artifacts."""
    return Path("runtime/contracts")


def ensure_runtime_dirs() -> Path:
    """Create runtime directories idempotently and return the contracts path."""
    contracts_dir = runtime_contracts_dir()
    contracts_dir.mkdir(parents=True, exist_ok=True)
    return contracts_dir
