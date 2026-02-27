"""Deterministic distribution sampling helpers."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.stats import truncnorm


def _require_positive_count(count: int) -> None:
    if count < 0:
        raise ValueError(f"count must be >= 0, got {count}")


def _get_float(params: dict[str, Any], *keys: str, default: float | None = None) -> float:
    for key in keys:
        if key in params:
            return float(params[key])
    if default is not None:
        return default
    raise ValueError(f"Missing required parameter. Expected one of: {keys}")


def sample_distribution(
    family: str,
    params: dict[str, Any],
    count: int,
    seed: int | None = None,
) -> list[float]:
    """Sample numeric values from a supported distribution family."""
    _require_positive_count(count)
    family_normalized = family.strip().lower()
    rng = np.random.default_rng(seed)

    if count == 0:
        return []

    if family_normalized == "normal":
        mu = _get_float(params, "mu", "mean")
        sigma = _get_float(params, "sigma", "std")
        if sigma <= 0:
            raise ValueError("sigma must be > 0 for normal")
        samples = rng.normal(loc=mu, scale=sigma, size=count)

    elif family_normalized == "truncated_normal":
        mu = _get_float(params, "mu", "mean")
        sigma = _get_float(params, "sigma", "std")
        lower = _get_float(params, "lower", "low")
        upper = _get_float(params, "upper", "high")
        if sigma <= 0:
            raise ValueError("sigma must be > 0 for truncated_normal")
        if lower >= upper:
            raise ValueError("lower must be < upper for truncated_normal")
        a = (lower - mu) / sigma
        b = (upper - mu) / sigma
        samples = truncnorm.rvs(a, b, loc=mu, scale=sigma, size=count, random_state=rng)

    elif family_normalized == "lognormal":
        mu = _get_float(params, "mu", "mean")
        sigma = _get_float(params, "sigma", "std")
        if sigma <= 0:
            raise ValueError("sigma must be > 0 for lognormal")
        samples = rng.lognormal(mean=mu, sigma=sigma, size=count)

    elif family_normalized == "truncated_lognormal":
        mu = _get_float(params, "mu", "mean")
        sigma = _get_float(params, "sigma", "std")
        lower = _get_float(params, "lower", "low")
        upper = _get_float(params, "upper", "high")
        if sigma <= 0:
            raise ValueError("sigma must be > 0 for truncated_lognormal")
        if lower <= 0 or upper <= 0:
            raise ValueError("lower/upper must be > 0 for truncated_lognormal")
        if lower >= upper:
            raise ValueError("lower must be < upper for truncated_lognormal")
        a = (np.log(lower) - mu) / sigma
        b = (np.log(upper) - mu) / sigma
        normal_samples = truncnorm.rvs(a, b, loc=mu, scale=sigma, size=count, random_state=rng)
        samples = np.exp(normal_samples)

    elif family_normalized == "uniform":
        low = _get_float(params, "low", "lower")
        high = _get_float(params, "high", "upper")
        if low >= high:
            raise ValueError("low must be < high for uniform")
        samples = rng.uniform(low=low, high=high, size=count)

    elif family_normalized == "exponential":
        rate = _get_float(params, "lambda", "rate")
        if rate <= 0:
            raise ValueError("lambda/rate must be > 0 for exponential")
        samples = rng.exponential(scale=1.0 / rate, size=count)

    elif family_normalized == "poisson":
        rate = _get_float(params, "lambda", "rate")
        if rate < 0:
            raise ValueError("lambda/rate must be >= 0 for poisson")
        samples = rng.poisson(lam=rate, size=count)

    else:
        raise ValueError(
            "Unsupported distribution family. Expected one of "
            "normal, truncated_normal, lognormal, truncated_lognormal, "
            "uniform, exponential, poisson"
        )

    return [float(value) for value in np.asarray(samples)]
