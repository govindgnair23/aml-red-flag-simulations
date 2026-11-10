from __future__ import annotations

import numpy as np

from redflag_sim.world import Choice, IntRange, LogNormal, Normal, Uniform, World
from redflag_sim.world.draws import Draws


def test_named_draw_is_stable_regardless_of_prior_draws() -> None:
    fresh = Draws(seed=42)
    busy = Draws(seed=42)
    for i in range(50):
        busy.draw(f"noise/{i}", Uniform(0, 1))

    assert fresh.draw("a/b", Uniform(0, 1000)) == busy.draw("a/b", Uniform(0, 1000))


def test_named_draw_is_stable_in_any_call_order() -> None:
    forward = Draws(seed=42)
    backward = Draws(seed=42)
    names = [f"x/{i}" for i in range(10)]

    forward_values = {n: forward.draw(n, Normal(0, 1)) for n in names}
    backward_values = {n: backward.draw(n, Normal(0, 1)) for n in reversed(names)}

    assert forward_values == backward_values


def test_same_name_twice_returns_same_value() -> None:
    draws = Draws(seed=1)

    assert draws.draw("k", Uniform(0, 1)) == draws.draw("k", Uniform(0, 1))


def test_different_names_are_independent() -> None:
    draws = Draws(seed=7)
    a = np.array([draws.draw(f"c{i}/a", Uniform(0, 1)) for i in range(2_000)])
    b = np.array([draws.draw(f"c{i}/b", Uniform(0, 1)) for i in range(2_000)])

    assert not np.any(a == b)
    assert abs(np.corrcoef(a, b)[0, 1]) < 0.1


def test_different_seed_changes_value() -> None:
    assert Draws(seed=1).draw("k", Uniform(0, 1)) != Draws(seed=2).draw("k", Uniform(0, 1))


def test_distributions_respect_bounds() -> None:
    draws = Draws(seed=3)
    for i in range(200):
        assert 5 <= draws.draw(f"u/{i}", Uniform(5, 6)) < 6
        assert 2 <= draws.draw(f"i/{i}", IntRange(2, 4)) <= 4
        assert draws.draw(f"c/{i}", Choice(["x", "y"])) in {"x", "y"}
        assert draws.draw(f"n/{i}", Normal(100, 50, low=10)) >= 10
        assert draws.draw(f"l/{i}", LogNormal(median=50, sigma=0.5)) > 0


def test_world_draw_uses_world_seed() -> None:
    assert World(seed=9).draw("q", Uniform(0, 1)) == World(seed=9).draw("q", Uniform(0, 1))
    assert World(seed=9).draw("q", Uniform(0, 1)) == Draws(seed=9).draw("q", Uniform(0, 1))


def test_token_is_opaque_and_stable() -> None:
    draws = Draws(seed=4)
    token = draws.token("cust/0/id", length=10)

    assert token == Draws(seed=4).token("cust/0/id", length=10)
    assert len(token) == 10
    assert token.isalnum()
    assert token != draws.token("cust/1/id", length=10)


def test_fake_name_is_stable_per_name() -> None:
    assert Draws(seed=4).fake("cust/0/name").name() == Draws(seed=4).fake("cust/0/name").name()
