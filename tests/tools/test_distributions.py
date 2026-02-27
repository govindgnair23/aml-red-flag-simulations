from __future__ import annotations

import pytest

from src.tools.distributions import sample_distribution


def test_uniform_distribution_is_deterministic_with_seed() -> None:
    params = {"low": 1.0, "high": 2.0}

    first = sample_distribution("uniform", params, count=5, seed=17)
    second = sample_distribution("uniform", params, count=5, seed=17)

    assert first == second


def test_truncated_lognormal_respects_bounds() -> None:
    params = {"mu": 2.0, "sigma": 0.5, "lower": 5.0, "upper": 20.0}
    samples = sample_distribution("truncated_lognormal", params, count=50, seed=9)

    assert all(5.0 <= value <= 20.0 for value in samples)


def test_unsupported_distribution_raises() -> None:
    with pytest.raises(ValueError):
        sample_distribution("gamma", {"shape": 2.0}, count=3, seed=1)
