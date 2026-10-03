from __future__ import annotations

from redflag_sim.seeding import derive_effective_seed, derive_tool_seed


def test_derive_effective_seed_is_deterministic_for_same_inputs() -> None:
    contract = {"a": 1, "b": {"c": 2}}

    first = derive_effective_seed(None, contract, run_id="run-1", iteration=0)
    second = derive_effective_seed(None, contract, run_id="run-1", iteration=0)

    assert first == second



def test_derive_effective_seed_changes_with_root_seed() -> None:
    contract = {"a": 1}

    derived = derive_effective_seed(None, contract, run_id="run-1", iteration=0)
    provided = derive_effective_seed(42, contract, run_id="run-1", iteration=0)

    assert derived != provided



def test_derive_tool_seed_is_deterministic() -> None:
    first = derive_tool_seed(123456, tool_id="sample_distribution", call_index=2)
    second = derive_tool_seed(123456, tool_id="sample_distribution", call_index=2)

    assert first == second
