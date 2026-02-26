"""State contract tests for the phase 1 workflow."""

from src.workflow.state import PipelineState


def test_pipeline_state_shape() -> None:
    state: PipelineState = {
        "run_id": "run-001",
        "red_flag_text": "Multiple cash deposits under $10K",
        "iteration": 0,
        "max_iterations": 5,
        "status": "pending",
    }

    assert state["run_id"] == "run-001"
    assert state["iteration"] == 0
    assert state["status"] in {"pending", "passed", "failed", "max_iterations"}
