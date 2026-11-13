"""Shared Stage B test helpers: cards and flag profiles, built offline."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from redflag_sim.cards import Card, load_card
from redflag_sim.stage_b.allocate import FlagProfile
from redflag_sim.stage_b.spec import RunSpec

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")


def _simple_card(card_id: str, code: str, direction: str = "credit") -> Card:
    """A small card measured on one transaction code only (disjoint from cash)."""
    return Card.from_dict({
        "id": card_id,
        "version": 1,
        "status": "approved",
        "source": {"document": "test", "citation": "test", "text": f"Repeated {code} activity."},
        "conditions": [
            {"id": "c1", "text": f"The postings are {code} {direction}s."},
            {
                "id": "c2",
                "text": "At least 5 such postings.",
                "template": "There are at least {min_count} such postings.",
                "params": {"min_count": {"value": 5, "comparison": ">=", "unit": "count", "why": "t"}},
                "depends_on": ["c1"],
            },
            {
                "id": "c3",
                "text": "Within 10 days.",
                "template": "All within {max_days}.",
                "params": {"max_days": {"value": 10, "comparison": "<=", "unit": "days",
                                        "semantics": "calendar_days", "why": "t"}},
                "depends_on": ["c1"],
            },
        ],
        "required_fields": ["transactions.code", "transactions.amount", "transactions.ts"],
        "variation_dimensions": [
            {"name": "n_postings", "range": [5, 12], "param": "c2.min_count",
             "measure": {"stat": "count", "code": code}},
            {"name": "window_days", "range": [2, 10], "param": "c3.max_days",
             "measure": {"stat": "span_days", "code": code}},
            {"name": "amount", "range": [500, 2500], "measure": {"stat": "amount", "code": code}},
        ],
    })


@pytest.fixture(scope="session")
def structuring_card() -> Card:
    return load_card(REPO / "cards" / "rf_cash_structuring")


@pytest.fixture(scope="session")
def funnel_card() -> Card:
    return load_card(REPO / "cards" / "rf_funnel_account")


@pytest.fixture(scope="session")
def profiles(structuring_card, funnel_card) -> dict[str, FlagProfile]:
    """Four flags: two cash cards that both replace cash deposits, and two disjoint wire/P2P cards."""
    wires = _simple_card("rf_rapid_wires", "WIRE_OUT", "debit")
    p2p = _simple_card("rf_p2p_inflows", "P2P_IN")
    return {
        "rf_cash_structuring": FlagProfile(structuring_card, (("deposit_burst", "cash_deposits"),)),
        "rf_funnel_account": FlagProfile(funnel_card, (("regional_cash_and_wires", "cash_deposits"),)),
        "rf_rapid_wires": FlagProfile(wires, (("wires", None),)),
        "rf_p2p_inflows": FlagProfile(p2p, (("p2p", None),)),
    }


def make_spec(flag_ids, n: int = 10, **overrides) -> RunSpec:
    values = {
        "run_id": "run-test",
        "flag_ids": tuple(flag_ids),
        "n_episodes": n,
        "period_start": date(2024, 1, 1),
        "period_end": date(2025, 12, 31),
        "seed": 1234,
    }
    values.update(overrides)
    return RunSpec(**values)
