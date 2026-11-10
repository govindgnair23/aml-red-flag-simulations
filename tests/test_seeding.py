from __future__ import annotations

from redflag_sim.seeding import derive_draw_seed, derive_effective_seed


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



def test_derive_draw_seed_depends_only_on_seed_and_name() -> None:
    assert derive_draw_seed(7, "c0/2025-03/salary/amount") == derive_draw_seed(7, "c0/2025-03/salary/amount")
    assert derive_draw_seed(7, "a") != derive_draw_seed(7, "b")
    assert derive_draw_seed(7, "a") != derive_draw_seed(8, "a")
