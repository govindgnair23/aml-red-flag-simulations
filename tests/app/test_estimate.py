"""Time and cost estimates before a job."""

from __future__ import annotations

import pytest

from redflag_sim.app.estimate import estimate


def test_default_estimate_without_price_says_unknown() -> None:
    e = estimate("stage_a", "openai:x", [], {})

    assert e.basis == "default" and e.cost_usd is None
    assert "unknown" in e.describe() and "minutes" in e.describe()


def test_measured_runs_and_prices() -> None:
    history = [{"input_tokens": 100_000, "output_tokens": 10_000}, {"input_tokens": 300_000, "output_tokens": 30_000}]
    prices = {"openai:x": {"input_per_mtok": 2.0, "output_per_mtok": 8.0}}

    e = estimate("stage_a", "openai:x", history, prices)

    assert (e.input_tokens, e.output_tokens) == (200_000, 20_000)
    assert e.cost_usd == pytest.approx(0.2 * 2 + 0.02 * 8)
    assert e.basis == "measured from 2 runs"


def test_intake_scales_with_red_flags() -> None:
    one, five = estimate("intake", "m", [], {}), estimate("intake", "m", [], {}, units=5)

    assert five.input_tokens == 5 * one.input_tokens and five.minutes[1] == 5 * one.minutes[1]
