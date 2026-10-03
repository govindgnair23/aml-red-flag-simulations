"""Workflow state contracts for the Phase 1 pipeline skeleton."""

from __future__ import annotations

from typing import Literal, TypedDict

PipelineStatus = Literal["pending", "passed", "failed", "max_iterations"]


class PipelineState(TypedDict):
    """Shared state carried through the LangGraph workflow."""

    run_id: str
    red_flag_text: str
    iteration: int
    max_iterations: int
    status: PipelineStatus
