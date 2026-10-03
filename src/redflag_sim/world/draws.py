"""Named draws: every random value is derived from the world seed plus a name.

There is no shared sequential generator. ``draw("c0/2025-03/salary/amount", ...)``
returns the same value whatever else was drawn before it, which is what makes
counterfactual replay exact.
"""

from __future__ import annotations

import math
import string
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
from faker import Faker

from redflag_sim.seeding import derive_draw_seed

_TOKEN_ALPHABET = string.ascii_uppercase + string.digits


class Distribution(Protocol):
    def sample(self, rng: np.random.Generator) -> Any: ...


@dataclass(frozen=True)
class Fixed:
    value: Any

    def sample(self, rng: np.random.Generator) -> Any:
        return self.value


@dataclass(frozen=True)
class Uniform:
    """Continuous uniform on [low, high)."""

    low: float
    high: float

    def sample(self, rng: np.random.Generator) -> float:
        return float(rng.uniform(self.low, self.high))


@dataclass(frozen=True)
class IntRange:
    """Integer uniform on [low, high], inclusive."""

    low: int
    high: int

    def sample(self, rng: np.random.Generator) -> int:
        return int(rng.integers(self.low, self.high, endpoint=True))


@dataclass(frozen=True)
class Normal:
    """Normal, clipped to [low, high] when bounds are given."""

    mean: float
    sd: float
    low: float | None = None
    high: float | None = None

    def sample(self, rng: np.random.Generator) -> float:
        value = float(rng.normal(self.mean, self.sd))
        if self.low is not None:
            value = max(value, self.low)
        if self.high is not None:
            value = min(value, self.high)
        return value


@dataclass(frozen=True)
class LogNormal:
    """Log-normal parameterized by its median and log-scale sigma."""

    median: float
    sigma: float

    def sample(self, rng: np.random.Generator) -> float:
        return float(rng.lognormal(math.log(self.median), self.sigma))


@dataclass(frozen=True)
class Poisson:
    lam: float

    def sample(self, rng: np.random.Generator) -> int:
        return int(rng.poisson(self.lam))


@dataclass(frozen=True)
class Choice:
    options: Sequence[Any]
    weights: Sequence[float] | None = None

    def sample(self, rng: np.random.Generator) -> Any:
        probs = None
        if self.weights is not None:
            total = float(sum(self.weights))
            probs = [w / total for w in self.weights]
        index = int(rng.choice(len(self.options), p=probs))
        return self.options[index]


class Draws:
    """Source of named, order-independent random values for one world seed."""

    def __init__(self, seed: int) -> None:
        self.seed = seed
        self._faker = Faker("en_US")

    def rng(self, name: str) -> np.random.Generator:
        """A fresh generator owned by ``name``; use it for a single logical draw."""
        return np.random.default_rng(derive_draw_seed(self.seed, name))

    def draw(self, name: str, dist: Distribution) -> Any:
        return dist.sample(self.rng(name))

    def token(self, name: str, length: int = 12) -> str:
        """An opaque uppercase alphanumeric token, e.g. for IDs."""
        rng = self.rng(name)
        indices = rng.integers(0, len(_TOKEN_ALPHABET), size=length)
        return "".join(_TOKEN_ALPHABET[i] for i in indices)

    def fake(self, name: str) -> Faker:
        """A Faker instance seeded for ``name``. Use it for one value, then discard."""
        self._faker.seed_instance(derive_draw_seed(self.seed, name))
        return self._faker
