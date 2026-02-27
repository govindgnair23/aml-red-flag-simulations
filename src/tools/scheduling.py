"""Scheduling utilities from AMLgentex (reused) and AMLSim (ported)."""

from __future__ import annotations

from enum import IntEnum

import numpy as np


def _compute_burstiness_probs(bias: float) -> dict[int, float]:
    scores = np.array([0, 1, 2, 3], dtype=float)
    weighted_scores = np.exp(bias * scores)
    probs = weighted_scores / weighted_scores.sum()
    return {index + 1: float(prob) for index, prob in enumerate(probs)}


def _sample_burstiness_level(bias: float, rng: np.random.RandomState) -> int:
    probs = _compute_burstiness_probs(bias)
    levels = list(probs.keys())
    probabilities = list(probs.values())
    return int(rng.choice(levels, p=probabilities))


def _pattern_scheduler_steps(
    start_step: int,
    end_step: int,
    num_transactions: int,
    burstiness_level: int,
    rng: np.random.RandomState,
) -> list[int]:
    beta_params = {
        1: (1.0, 1.0),
        2: (2.0, 2.0),
        3: (0.5, 3.0),
        4: (0.1, 5.0),
    }

    if num_transactions <= 0:
        return []
    if start_step >= end_step:
        return [start_step] * num_transactions
    if num_transactions == 1:
        return [int(rng.randint(start_step, end_step))]

    period = end_step - start_step
    alpha, beta = beta_params[burstiness_level]
    fractions = np.sort(rng.beta(alpha, beta, num_transactions))
    steps = start_step + (fractions * period).astype(int)
    steps = np.clip(steps, start_step, end_step - 1)

    if num_transactions <= period:
        unique_steps = np.unique(steps)
        if len(unique_steps) < num_transactions:
            available_steps = np.arange(start_step, end_step)
            weights = rng.beta(alpha, beta, len(available_steps)) + 0.01
            weights = weights / weights.sum()
            chosen_steps = rng.choice(
                available_steps,
                size=min(num_transactions, len(available_steps)),
                replace=False,
                p=weights,
            )
            steps = np.sort(chosen_steps)
            if num_transactions > len(available_steps):
                extra_needed = num_transactions - len(available_steps)
                extra_steps = rng.choice(available_steps, size=extra_needed)
                steps = np.sort(np.concatenate([steps, extra_steps]))

    return [int(value) for value in steps.tolist()]


class SchedulingMode(IntEnum):
    """AMLSim scheduling mode identifiers."""

    FIXED_INTERVAL = 0
    RANDOM_INTERVAL = 1
    UNORDERED = 2
    SIMULTANEOUS = 3



def amlgentex_burst_schedule(
    start_step: int,
    end_step: int,
    num_transactions: int,
    burstiness_level: int,
    seed: int | None = None,
) -> list[int]:
    """Reuse AMLgentex burst scheduler behavior."""
    if num_transactions < 0:
        raise ValueError("num_transactions must be >= 0")
    if burstiness_level not in {1, 2, 3, 4}:
        raise ValueError("burstiness_level must be one of 1, 2, 3, 4")
    random_state = np.random.RandomState(seed if seed is not None else 0)
    return _pattern_scheduler_steps(
        start_step=start_step,
        end_step=end_step,
        num_transactions=num_transactions,
        burstiness_level=burstiness_level,
        rng=random_state,
    )



def schedule_transactions_multimode(
    n_transactions: int,
    start_step: int,
    end_step: int,
    mode: SchedulingMode,
    seed: int | None = None,
) -> list[int]:
    """Port AMLSim scheduling modes to deterministic Python behavior."""
    if n_transactions < 0:
        raise ValueError("n_transactions must be >= 0")
    if n_transactions == 0:
        return []
    if end_step < start_step:
        raise ValueError("end_step must be >= start_step")

    rng = np.random.default_rng(seed)
    span = max(1, end_step - start_step + 1)

    if mode == SchedulingMode.FIXED_INTERVAL:
        if n_transactions == 1:
            return [start_step]
        raw = np.linspace(start_step, end_step, num=n_transactions)
        return [int(round(value)) for value in raw]

    if mode == SchedulingMode.RANDOM_INTERVAL:
        if n_transactions == 1:
            return [int(rng.integers(start_step, end_step + 1))]
        gaps = rng.random(n_transactions)
        normalized = np.cumsum(gaps / gaps.sum())
        steps = [start_step + int(round((span - 1) * value)) for value in normalized]
        steps.sort()
        return steps

    if mode == SchedulingMode.UNORDERED:
        return [int(rng.integers(start_step, end_step + 1)) for _ in range(n_transactions)]

    if mode == SchedulingMode.SIMULTANEOUS:
        step = int(rng.integers(start_step, end_step + 1))
        return [step] * n_transactions

    raise ValueError(f"Unsupported scheduling mode: {mode}")



def create_alert_window(start_step: int, end_step: int, pattern_id: int) -> dict[str, int]:
    """Create a step-bounded alert window."""
    if end_step < start_step:
        raise ValueError("end_step must be >= start_step")
    return {
        "pattern_id": int(pattern_id),
        "start_step": int(start_step),
        "end_step": int(end_step),
    }



def is_valid_step(step: int, alert_window: dict[str, int]) -> bool:
    """Check whether a simulation step is inside the alert window."""
    return alert_window["start_step"] <= step <= alert_window["end_step"]



def generate_decentralized_start_steps(
    n_patterns: int,
    total_steps: int,
    distribution: str = "uniform",
    seed: int | None = None,
) -> list[int]:
    """Generate decentralized start steps across simulation horizon."""
    if n_patterns < 0:
        raise ValueError("n_patterns must be >= 0")
    if total_steps <= 0:
        raise ValueError("total_steps must be > 0")

    if n_patterns == 0:
        return []

    rng = np.random.default_rng(seed)
    dist = distribution.strip().lower()

    if dist == "uniform":
        values = rng.integers(0, total_steps, size=n_patterns)
    elif dist == "normal":
        values = rng.normal(loc=(total_steps - 1) / 2.0, scale=max(1.0, total_steps / 6.0), size=n_patterns)
    elif dist == "exponential":
        values = rng.exponential(scale=max(1.0, total_steps / 3.0), size=n_patterns)
    else:
        raise ValueError("distribution must be one of uniform, normal, exponential")

    clipped = np.clip(values, 0, total_steps - 1).astype(int)
    starts = [int(value) for value in clipped]
    starts.sort()
    return starts
