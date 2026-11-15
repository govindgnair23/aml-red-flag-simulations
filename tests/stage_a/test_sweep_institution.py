"""Sweep variants the institution forbids: decided by the parent from card + profile, never the script."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import Card, load_card
from redflag_sim.institution_cards import variant_forbidden
from redflag_sim.stage_a.pipeline import StageAResult
from redflag_sim.stage_a.review import render_review
from redflag_sim.stage_a.sweep import Variant, build_variants, judge, plan_variants
from redflag_sim.world.institution import Profile

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")
STRUCTURING = REPO / "cards" / "rf_cash_structuring"
FUNNEL = REPO / "cards" / "rf_funnel_account"
CORRECT = FIXTURES / "structuring_calendar.sql"


def _profile(*, off=(), limits=None) -> Profile:
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c not in off]
    data["limits"].update(limits or {})
    return Profile.from_dict(data)


def _atm_card() -> Card:
    return Card.from_dict({
        "id": "rf_atm_burst", "version": 1, "status": "draft",
        "source": {"document": "t", "citation": "t", "text": "ATM bursts."},
        "conditions": [
            {"id": "c1", "text": "ATM withdrawals."},
            {"id": "c2", "text": "At least 3.", "template": "At least {min_count}.",
             "params": {"min_count": {"value": 3, "comparison": ">=", "unit": "count", "why": "t"}},
             "depends_on": ["c1"]},
        ],
        "required_fields": ["transactions.code", "transactions.amount"],
        "variation_dimensions": [
            {"name": "n", "range": [3, 6], "param": "c2.min_count", "measure": {"stat": "count", "code": "ATM_WITHDRAWAL"}},
            {"name": "amount", "range": [200, 1500], "measure": {"stat": "amount", "code": "ATM_WITHDRAWAL"}},
        ],
    })


def test_a_switched_off_code_value_is_forbidden():
    funnel = load_card(FUNNEL)
    profile = _profile(off=("ATM_WITHDRAWAL",))
    assert "not offered" in variant_forbidden(funnel, profile, {"outflow_channel": "ATM_WITHDRAWAL"})
    assert variant_forbidden(funnel, profile, {"outflow_channel": "WIRE_OUT"}) is None
    assert variant_forbidden(funnel, Profile.default(), {"outflow_channel": "ATM_WITHDRAWAL"}) is None


def test_an_amount_over_every_customer_types_limit_is_forbidden():
    card = _atm_card()
    assert "a day" in variant_forbidden(card, Profile.default(), {"amount": 1500})  # $1,000/day for both
    assert variant_forbidden(card, Profile.default(), {"amount": 900}) is None
    business_more = _profile(limits={"ATM_WITHDRAWAL": {"individual": {"daily": 1000}, "business": {"daily": 2000}}})
    assert variant_forbidden(card, business_more, {"amount": 1500}) is None  # a business customer can
    capped = _profile(limits={"ATM_WITHDRAWAL": {"individual": {"per_transaction": 400},
                                                 "business": {"per_transaction": 400}}})
    assert "per transaction" in variant_forbidden(card, capped, {"amount": 500})


def test_a_dimension_measured_on_a_switched_off_code_is_forbidden():
    card = _atm_card()
    assert "not offered" in variant_forbidden(card, _profile(off=("ATM_WITHDRAWAL",)), {"n": 4})


@pytest.fixture(scope="module")
def structuring():
    return load_card(STRUCTURING)


def test_forbidden_variants_are_not_run_and_not_judged(structuring, tmp_path, monkeypatch):
    planned = plan_variants(structuring)[:4]
    forbidden_name = planned[0].name
    monkeypatch.setattr("redflag_sim.stage_a.sweep.variant_forbidden",
                        lambda card, profile, settings: "not offered here" if settings == planned[0].settings else None)

    runs = build_variants(structuring, FIXTURES / "structuring_positive.py", tmp_path, variants=planned)
    skipped = [r for r in runs if r.skipped]
    assert [r.variant.name for r in skipped] == [forbidden_name]
    assert not (tmp_path / "v00").exists()  # never built

    result = judge(structuring, CORRECT, runs)
    statuses = {o.variant.name: o.status for o in result.outcomes}
    assert statuses[forbidden_name] == "not_buildable"
    assert result.not_buildable and result.not_buildable[0].detail == "not offered here"
    assert result.example_failures == [] and result.detector_failures == []


def test_a_script_claiming_an_institution_error_is_an_example_failure(structuring, tmp_path):
    forged = tmp_path / "positive.py"
    forged.write_text(
        (FIXTURES / "structuring_positive.py").read_text().replace(
            "def build(settings=None):",
            "def build(settings=None):\n    raise ValueError('institution profile: pretend this is not buildable')",
        )
    )
    runs = build_variants(structuring, forged, tmp_path / "v", limit=2)
    assert not any(r.skipped for r in runs)
    result = judge(structuring, CORRECT, runs)
    assert all(o.status == "example_failure" for o in result.outcomes)


def test_a_threshold_with_no_buildable_variant_fails_the_sweep(structuring, tmp_path, monkeypatch):
    planned = [v for v in plan_variants(structuring) if "c3.min_count" in v.params][:2]
    others = [v for v in plan_variants(structuring) if v.params and "c3.min_count" not in v.params][:2]
    target = {tuple(sorted(v.settings.items())) for v in planned}
    monkeypatch.setattr("redflag_sim.stage_a.sweep.variant_forbidden",
                        lambda card, profile, settings: "over the limit" if tuple(sorted(settings.items())) in target
                        else None)
    runs = build_variants(structuring, FIXTURES / "structuring_positive.py", tmp_path, variants=planned + others)
    result = judge(structuring, CORRECT, runs)
    assert result.uncovered == ["c3.min_count"]
    assert not result.passed


def test_review_lists_variants_not_buildable_here(structuring, tmp_path, monkeypatch):
    planned = plan_variants(structuring)[:2]
    monkeypatch.setattr("redflag_sim.stage_a.sweep.variant_forbidden",
                        lambda card, profile, settings: "ATM withdrawal (ATM_WITHDRAWAL) is not offered"
                        if settings == planned[0].settings else None)
    runs = build_variants(structuring, FIXTURES / "structuring_positive.py", tmp_path, variants=planned)
    sweep = judge(structuring, CORRECT, runs)
    text = render_review(_result(structuring, sweep))
    assert "## Not buildable at this institution" in text
    assert "ATM_WITHDRAWAL) is not offered" in text


def _result(card, sweep) -> StageAResult:
    from redflag_sim.stage_a.authors import ExampleSet
    from redflag_sim.stage_a.pipeline import Attempt

    return StageAResult(card=card, examples=ExampleSet(scripts={}, runs={}, problems=[]),
                        attempts=[Attempt(1, CORRECT, "", [], sweep=sweep)])


def test_user_variants_the_institution_forbids_are_not_buildable(structuring, tmp_path, monkeypatch):
    user = Variant("user_1", dict(plan_variants(structuring)[0].settings), (), "user example", "fire")
    monkeypatch.setattr("redflag_sim.stage_a.sweep.variant_forbidden", lambda *a: "forbidden")
    (run,) = build_variants(structuring, FIXTURES / "structuring_positive.py", tmp_path, variants=[user])
    assert run.skipped  # a user's own example the institution forbids is still not buildable here
