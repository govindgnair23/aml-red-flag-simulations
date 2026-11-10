from __future__ import annotations

from src.tools.scheduling import (
    SchedulingMode,
    amlgentex_burst_schedule,
    create_alert_window,
    generate_decentralized_start_steps,
    is_valid_step,
    schedule_transactions_multimode,
)



def test_amlgentex_burst_schedule_is_deterministic() -> None:
    first = amlgentex_burst_schedule(0, 100, 8, burstiness_level=3, seed=4)
    second = amlgentex_burst_schedule(0, 100, 8, burstiness_level=3, seed=4)

    assert first == second



def test_multimode_scheduler_behaviors() -> None:
    fixed = schedule_transactions_multimode(5, 10, 20, SchedulingMode.FIXED_INTERVAL, seed=1)
    random_interval = schedule_transactions_multimode(5, 10, 20, SchedulingMode.RANDOM_INTERVAL, seed=1)
    unordered = schedule_transactions_multimode(5, 10, 20, SchedulingMode.UNORDERED, seed=1)
    simultaneous = schedule_transactions_multimode(5, 10, 20, SchedulingMode.SIMULTANEOUS, seed=1)

    assert fixed == sorted(fixed)
    assert random_interval == sorted(random_interval)
    assert len(unordered) == 5
    assert len(set(simultaneous)) == 1



def test_alert_window_validation() -> None:
    window = create_alert_window(start_step=5, end_step=10, pattern_id=3)

    assert is_valid_step(5, window)
    assert is_valid_step(10, window)
    assert not is_valid_step(4, window)



def test_generate_decentralized_start_steps_is_sorted_and_bounded() -> None:
    steps = generate_decentralized_start_steps(20, 200, distribution="normal", seed=8)

    assert steps == sorted(steps)
    assert min(steps) >= 0
    assert max(steps) < 200
