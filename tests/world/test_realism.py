"""Mechanical timestamps: times computed from a loop index instead of drawn."""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest

from redflag_sim.world.realism import MIN_POSTINGS, mechanical_times


def _at(*clock: str, code: str = "CASH_DEPOSIT") -> list[tuple[str, datetime]]:
    return [(code, datetime.fromisoformat(f"2025-03-{i + 3:02d}T{c}")) for i, c in enumerate(clock)]


@pytest.mark.parametrize("clock, phrase", [
    (("10:00", "10:00", "10:00", "10:00"), "same time of day"),
    (("09:00", "11:00", "14:00", "16:00"), "same minute past the hour"),
    (("09:13", "09:14", "09:15", "09:16", "09:17"), "consecutive minutes"),
    (("10:17", "11:19", "15:18", "14:20", "10:21"), "consecutive minutes"),
    (("09:05", "09:47", "10:29", "11:11"), "same step"),
])
def test_mechanical_patterns_are_reported(clock, phrase):
    problems = mechanical_times(_at(*clock))
    assert len(problems) == 1
    assert phrase in problems[0] and "CASH_DEPOSIT" in problems[0]


def test_drawn_times_are_not_reported():
    assert mechanical_times(_at("09:12", "13:47", "10:05", "16:31", "11:58")) == []


def test_fewer_than_the_minimum_are_not_judged():
    assert mechanical_times(_at(*["10:00"] * (MIN_POSTINGS - 1))) == []


def test_codes_are_judged_separately():
    postings = _at("10:00", "10:00", "13:00") + _at("09:12", "10:00", code="ATM_WITHDRAWAL")
    assert mechanical_times(postings) == []
    postings = _at("10:00", "10:00", "10:00", "10:00") + _at("09:12", "13:47", "10:05", "16:31",
                                                               code="ATM_WITHDRAWAL")
    assert [p.split(" ")[0] for p in mechanical_times(postings)] == ["CASH_DEPOSIT"]


def test_uniformly_drawn_times_are_rarely_reported():
    rng = np.random.default_rng(7)
    flagged = 0
    for _ in range(2000):
        minutes = rng.integers(8 * 60, 18 * 60, size=5)
        clock = [f"{m // 60:02d}:{m % 60:02d}" for m in minutes]
        flagged += bool(mechanical_times(_at(*clock)))
    assert flagged <= 2
