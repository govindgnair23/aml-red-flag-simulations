from __future__ import annotations

from pathlib import Path

from src.tools.patterns import (
    amlgentex_create_fan_out_pattern,
    amlgentex_create_sar_cycle_pattern,
    amlgentex_generate_scalefree_topology,
    amlgentex_select_ml_accounts,
    apply_margin_deduction,
    calculate_cycle_amounts,
    create_bipartite_homogeneous,
    create_random_walk_pattern,
    create_stack_pattern,
    generate_targeted_amount,
)
from src.tools.scheduling import SchedulingMode



def test_amlgentex_scalefree_wrapper_returns_stats() -> None:
    result = amlgentex_generate_scalefree_topology(50, mean_degree=2.5, seed=7)

    assert "degree_pairs" in result
    assert "stats" in result
    assert result["stats"]["total_edges"] > 0



def test_amlgentex_ml_account_selection_is_deterministic() -> None:
    txns = [
        {"from_account_id": "a", "to_account_id": "b"},
        {"from_account_id": "a", "to_account_id": "c"},
        {"from_account_id": "b", "to_account_id": "c"},
        {"from_account_id": "c", "to_account_id": "d"},
    ]

    first = amlgentex_select_ml_accounts(txns, n_accounts_needed=2, seed_strategy="degree", seed=99)
    second = amlgentex_select_ml_accounts(txns, n_accounts_needed=2, seed_strategy="degree", seed=99)

    assert first == second



def test_amlgentex_pattern_wrappers_are_deterministic() -> None:
    fan_out_a = amlgentex_create_fan_out_pattern(
        sender="acct_s",
        receivers=["acct_1", "acct_2", "acct_3"],
        amount_params={"mean": 1000, "std": 10, "min": 900, "max": 1100},
        start_step=0,
        end_step=20,
        seed=1,
    )
    fan_out_b = amlgentex_create_fan_out_pattern(
        sender="acct_s",
        receivers=["acct_1", "acct_2", "acct_3"],
        amount_params={"mean": 1000, "std": 10, "min": 900, "max": 1100},
        start_step=0,
        end_step=20,
        seed=1,
    )
    sar_cycle = amlgentex_create_sar_cycle_pattern(
        members=["a", "b", "c"],
        total_amount=900.0,
        start_step=0,
        end_step=30,
        seed=2,
    )

    assert fan_out_a == fan_out_b
    assert len(sar_cycle) == 3



def test_targeted_and_margin_amount_tools() -> None:
    exact = generate_targeted_amount(target_amount=105.0, min_amount=100.0, max_amount=1000.0, seed=1)
    sampled = generate_targeted_amount(target_amount=900.0, min_amount=100.0, max_amount=1000.0, seed=1)
    below_min = generate_targeted_amount(target_amount=50.0, min_amount=100.0, max_amount=1000.0, seed=1)
    net, margin = apply_margin_deduction(amount=1000.0, margin_ratio=0.1, n_hops=2)
    cycle = calculate_cycle_amounts(initial_amount=1000.0, n_members=4, margin_ratio=0.1)

    assert exact == 105.0
    assert 100.0 <= sampled <= 900.0
    assert sampled < 630.0
    assert below_min == 50.0
    assert round(net, 2) == 810.0
    assert round(margin, 2) == 190.0
    assert cycle[0] > cycle[-1]



def test_amlsim_pattern_ports_cover_tier1_shapes() -> None:
    walk = create_random_walk_pattern(
        start_account="a",
        graph_edges={"a": ["b", "c"], "b": ["c"], "c": ["a"]},
        n_steps=4,
        duration_params={"start_step": 0, "end_step": 20, "target_amount": 500},
        seed=4,
    )

    stack = create_stack_pattern(
        members=["a", "b", "c", "d", "e", "f"],
        total_amount=6000.0,
        duration_params={"start_step": 0, "end_step": 40},
        scheduling_mode=SchedulingMode.RANDOM_INTERVAL,
        seed=4,
    )

    bip = create_bipartite_homogeneous(
        members=["a", "b", "c", "d"],
        total_amount=2000.0,
        duration_params={"start_step": 0, "end_step": 20},
        scheduling_mode=SchedulingMode.RANDOM_INTERVAL,
        seed=4,
    )

    assert len(walk) > 0
    assert len(stack) > 0
    assert len(bip) == 4



def test_ported_modules_do_not_invoke_java_runtime() -> None:
    paths = [
        Path("src/tools/patterns.py"),
        Path("src/tools/scheduling.py"),
        Path("src/tools/monitoring.py"),
    ]

    for path in paths:
        text = path.read_text(encoding="utf-8").lower()
        assert "subprocess" not in text
        assert "java -cp" not in text
        assert "jpype" not in text
