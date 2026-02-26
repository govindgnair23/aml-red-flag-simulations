"""LangGraph workflow skeleton for the Phase 1 foundation."""

from __future__ import annotations

from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.workflow.state import PipelineState


def specifier_node(state: PipelineState) -> PipelineState:
    """Phase 1 placeholder: pass state through unchanged."""
    return state


def seeder_node(state: PipelineState) -> PipelineState:
    """Phase 1 placeholder: pass state through unchanged."""
    return state


def simulator_node(state: PipelineState) -> PipelineState:
    """Phase 1 placeholder: pass state through unchanged."""
    return state


def verifier_node(state: PipelineState) -> PipelineState:
    """
    Phase 1 placeholder verifier.

    Increments iteration count to enable deterministic routing in tests.
    """
    next_state = dict(state)
    next_state["iteration"] = state["iteration"] + 1
    return next_state  # type: ignore[return-value]


def should_iterate(state: PipelineState) -> str:
    """Route to seeder for another pass unless terminal conditions are met."""
    if state["status"] == "passed":
        return END
    if state["iteration"] >= state["max_iterations"]:
        return END
    return "seeder"


def build_workflow() -> CompiledStateGraph:
    """Build and compile the Phase 1 graph skeleton."""
    workflow = StateGraph(PipelineState)
    workflow.add_node("specifier", specifier_node)
    workflow.add_node("seeder", seeder_node)
    workflow.add_node("simulator", simulator_node)
    workflow.add_node("verifier", verifier_node)

    workflow.set_entry_point("specifier")
    workflow.add_edge("specifier", "seeder")
    workflow.add_edge("seeder", "simulator")
    workflow.add_edge("simulator", "verifier")
    workflow.add_conditional_edges("verifier", should_iterate)

    return workflow.compile()
