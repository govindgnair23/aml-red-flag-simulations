"""Subprocess runner for model-written code (OS sandbox on macOS)."""

from redflag_sim.sandbox.runner import (
    DETECTOR_IMPORTS,
    SCRIPT_IMPORTS,
    SandboxResult,
    SandboxUnavailable,
    check_sandbox,
    run_script,
    sandbox_mode,
)

__all__ = [
    "DETECTOR_IMPORTS",
    "SCRIPT_IMPORTS",
    "SandboxResult",
    "SandboxUnavailable",
    "check_sandbox",
    "run_script",
    "sandbox_mode",
]
