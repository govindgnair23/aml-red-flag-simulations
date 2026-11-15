"""Cards the institution can't run (R80), range warnings, and the allocator avoiding off types."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from redflag_sim.cards import Card, load_card
from redflag_sim.cards.scope import measured_codes
from redflag_sim.institution_cards import range_conflicts, unrunnable
from redflag_sim.stage_b.allocate import FlagProfile, allocate
from redflag_sim.stage_b.allocate import measured_codes as allocate_measured_codes
from redflag_sim.stage_b.spec import RunSpec
from redflag_sim.world.institution import Profile

REPO = Path(__file__).resolve().parents[1]
FUNNEL = load_card(REPO / "cards" / "rf_funnel_account")
STRUCTURING = load_card(REPO / "cards" / "rf_cash_structuring")
OUTFLOWS = ("WIRE_OUT", "CASH_WITHDRAWAL", "ATM_WITHDRAWAL", "P2P_OUT")


def _profile(*, off=(), limits=None) -> Profile:
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c not in off]
    data["limits"].update(limits or {})
    return Profile.from_dict(data)


def test_measured_codes_lives_with_the_cards():
    assert allocate_measured_codes is measured_codes
    assert "CASH_DEPOSIT" in measured_codes(STRUCTURING)


def test_the_funnel_cannot_run_without_any_outflow_type():
    reasons = unrunnable(FUNNEL, _profile(off=OUTFLOWS))
    assert len(reasons) == 1 and "Condition 4" in reasons[0]
    assert unrunnable(FUNNEL, _profile(off=("WIRE_OUT",))) == []
    assert unrunnable(FUNNEL, Profile.default()) == []


def test_structuring_cannot_run_without_teller_deposits():
    reasons = unrunnable(STRUCTURING, _profile(off=("CASH_DEPOSIT",)))
    assert reasons and all("cash deposits" in r.lower() for r in reasons)


def _atm_amount_card(top: float) -> Card:
    return Card.from_dict({
        "id": "rf_atm", "version": 1, "status": "draft",
        "source": {"document": "t", "citation": "t", "text": "ATM."},
        "conditions": [{"id": "c1", "text": "ATM withdrawals."}],
        "required_fields": ["transactions.code", "transactions.amount"],
        "variation_dimensions": [
            {"name": "amount", "range": [100, top], "measure": {"stat": "amount", "code": "ATM_WITHDRAWAL"}},
        ],
    })


def test_a_range_past_a_limit_gets_a_warning_that_does_not_ask_to_narrow_the_card():
    (warning,) = range_conflicts(_atm_amount_card(1500), Profile.default())
    assert "$1,500" in warning and "$1,000" in warning
    assert "episodes" in warning.lower() and "narrow" not in warning.lower()
    assert range_conflicts(_atm_amount_card(900), Profile.default()) == []
    capped = _profile(limits={"ATM_WITHDRAWAL": {"business": {"per_transaction": 500, "daily": 5000},
                                                 "individual": {"daily": 5000}}})
    (warning,) = range_conflicts(_atm_amount_card(900), capped)
    assert "per transaction" in warning


def _spec(n=4) -> RunSpec:
    return RunSpec(run_id="r", flag_ids=("rf_funnel_account",), n_episodes=n, period_start=date(2025, 1, 1),
                   period_end=date(2025, 12, 31), seed=1)


def test_the_allocator_never_draws_a_switched_off_channel():
    profiles = {"rf_funnel_account": FlagProfile(FUNNEL, (("regional_cash_and_outflows", "cash_deposits"),))}
    off = ("WIRE_OUT", "ATM_WITHDRAWAL")
    allocation = allocate(_spec(8), profiles, institution=_profile(off=off))
    channels = {f.settings["outflow_channel"] for s in allocation.slots for f in s.flags}
    assert channels and not channels & set(off)
    notes = [r for r in allocation.relaxations if r.kind == "not_offered"]
    assert notes and "not available at this institution" in notes[0].detail
    assert allocate(_spec(8), profiles) == allocate(_spec(8), profiles, institution=Profile.default())


def test_allocator_without_a_profile_is_unchanged():
    profiles = {"rf_funnel_account": FlagProfile(FUNNEL, (("regional_cash_and_outflows", "cash_deposits"),))}
    channels = {f.settings["outflow_channel"] for s in allocate(_spec(8), profiles).slots for f in s.flags}
    assert channels <= set(OUTFLOWS)


@pytest.mark.parametrize("card", [FUNNEL, STRUCTURING])
def test_default_profile_runs_the_repo_cards(card):
    assert unrunnable(card, Profile.default()) == []
