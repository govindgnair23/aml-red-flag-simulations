"""Helpers for loading reference modules without importing broken package initializers."""

from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path
from types import ModuleType


@lru_cache(maxsize=None)
def load_reference_module(relative_path: str, module_key: str) -> ModuleType:
    """Load a Python module by file path from the repository root."""
    repo_root = Path(__file__).resolve().parents[2]
    module_path = repo_root / relative_path
    if not module_path.exists():
        raise FileNotFoundError(f"Reference module not found: {module_path}")

    spec = importlib.util.spec_from_file_location(f"_reference_{module_key}", module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module spec for {module_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
