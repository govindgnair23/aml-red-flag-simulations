"""Graph skeleton smoke tests for phase 1."""

from pathlib import Path

from langgraph.graph import END

from src.config import ensure_runtime_dirs
from src.workflow.graph import build_workflow, should_iterate
from src.workflow.state import PipelineState


def test_graph_compiles() -> None:
    graph = build_workflow()
    assert graph is not None


def test_should_iterate_for_passed_status_ends() -> None:
    state: PipelineState = {
        "run_id": "run-pass",
        "red_flag_text": "flag",
        "iteration": 1,
        "max_iterations": 5,
        "status": "passed",
    }
    assert should_iterate(state) == END


def test_should_iterate_retries_before_max_iterations() -> None:
    state: PipelineState = {
        "run_id": "run-retry",
        "red_flag_text": "flag",
        "iteration": 1,
        "max_iterations": 5,
        "status": "failed",
    }
    assert should_iterate(state) == "seeder"


def test_should_iterate_ends_at_max_iterations() -> None:
    state: PipelineState = {
        "run_id": "run-max",
        "red_flag_text": "flag",
        "iteration": 5,
        "max_iterations": 5,
        "status": "failed",
    }
    assert should_iterate(state) == END


def test_ensure_runtime_dirs_is_idempotent() -> None:
    first = ensure_runtime_dirs()
    second = ensure_runtime_dirs()

    assert first == second
    assert first == Path("runtime/contracts")
    assert first.exists()
