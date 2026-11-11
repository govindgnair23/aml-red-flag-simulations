"""Detect that the code on disk changed while the app is running.

Streamlit re-reads page files from disk on every interaction but keeps already-imported
modules in memory. After an update, a new page can then call something the old in-memory
modules do not have (e.g. ``ImportError: cannot import name ...``). The launcher records
this stamp at start; the entrypoint compares it on every run and asks for a restart
instead of failing.

Keep this module tiny and stable: it is itself one of the modules held in memory.
"""

from __future__ import annotations

import os
from pathlib import Path

STAMP_ENV = "REDFLAG_SIM_CODE_STAMP"


def code_stamp(root: Path | None = None) -> str:
    """A fingerprint of the package's Python files: how many there are and the newest change."""
    if root is None:
        import redflag_sim

        root = Path(redflag_sim.__file__).resolve().parent
    files = [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]
    newest = max((p.stat().st_mtime_ns for p in files), default=0)
    return f"{len(files)}-{newest}"


def code_changed() -> bool:
    """Whether the code on disk differs from the code this app process started with."""
    started = os.environ.get(STAMP_ENV)
    return bool(started) and started != code_stamp()
