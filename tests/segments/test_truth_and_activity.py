"""True profiles drawn from templates, the activity they generate, and checks on the rows."""

from __future__ import annotations

import csv
import itertools
import json
import math
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from redflag_sim.segments import activity, verify
from redflag_sim.segments.template import Range, SegmentTemplate
from redflag_sim.segments.truth import TrueProfile, draw_true_profile
from redflag_sim.segments.vocabulary import RECEIPT_SHARE_KEYS
from redflag_sim.world import World
from redflag_sim.world.export import export
from redflag_sim.world.institution import Profile

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "segments"
START, END = date(2025, 1, 1), date(2025, 6, 30)


def template(name: str) -> SegmentTemplate:
    return SegmentTemplate.from_dict(json.loads((FIXTURES / f"{name}.json").read_text()))


RESTAURANT, LEAN, SALARIED = template("restaurant"), template("lean_shop"), template("salaried")
BUSINESSES = (RESTAURANT, LEAN)


def _rows(world: World, tmp: Path) -> list[dict[str, str]]:
    export(world, tmp)
    with (tmp / "observable" / "transactions.csv").open(newline="") as handle:
        return list(csv.DictReader(handle))


def _costs(p: TrueProfile) -> float:
    f = p.facts
    if p.customer_type == "business":
        return f["monthly_payroll"] + f["rent"] + f["monthly_supplier_payments"]
    return f["housing_payment"] + f["monthly_card_spend"] + f["atm_withdrawals_per_month"] * activity.ATM_MEAN \
        + f["foreign_wires_per_year"] / 12 * activity.WIRE_OUT_SHARE * f["foreign_wire_amount"]


def _volume(p: TrueProfile) -> float:
    return p.facts["monthly_revenue" if p.customer_type == "business" else "monthly_income"]


# ------------------------------------------------------------------ draws
def test_facts_stay_inside_the_template_ranges() -> None:
    world = World(seed=11)
    for t in (RESTAURANT, LEAN, SALARIED):
        for i in range(200):
            p = draw_true_profile(world, t, f"t/{t.segment_id}/{i}")
            assert p.segment_id == t.segment_id and p.template_version == t.version
            assert p.industry in t.industries
            for key, value in t.settings.items():
                fact = p.facts[key]
                if isinstance(value, Range):
                    assert value.low - 1e-9 <= fact <= value.high + 1e-9, (key, fact, value)
                elif key == "foreign_countries":
                    assert fact and set(fact) <= set(value)
                else:
                    assert fact in value
            assert p.facts["opening_balance"] >= 2 * _costs(p) - 0.01


def test_a_profile_round_trips_and_its_id_is_neutral() -> None:
    p = draw_true_profile(World(seed=3), RESTAURANT, "background/0")
    assert TrueProfile.from_dict(json.loads(json.dumps(p.to_dict()))) == p
    assert p.profile_id.isalnum() and p.profile_id.isupper()
    assert "restaurant" not in p.profile_id.lower()


def test_unknown_facts_and_words_outside_the_vocabulary_are_refused() -> None:
    p = draw_true_profile(World(seed=3), RESTAURANT, "k").to_dict()
    with pytest.raises(ValueError, match="crypto_share"):
        TrueProfile.from_dict({**p, "facts": {**p["facts"], "crypto_share": 0.5}})
    with pytest.raises(ValueError, match="industry"):
        TrueProfile.from_dict({**p, "industry": "structuring front"})


def _corners(t: SegmentTemplate) -> list[SegmentTemplate]:
    keys = [k for k, v in t.settings.items() if isinstance(v, Range)]
    out = []
    for ends in itertools.product((0, 1), repeat=len(keys)):
        settings = dict(t.settings)
        for key, end in zip(keys, ends, strict=True):
            r = t.settings[key]
            v = r.low if end == 0 else r.high
            settings[key] = Range(v, v)
        out.append(replace(t, settings=settings))
    return out


@pytest.mark.parametrize("base", [RESTAURANT, SALARIED], ids=lambda t: t.segment_id)
def test_extreme_template_corners_are_feasible(base: SegmentTemplate) -> None:
    world = World(seed=5)
    for n, t in enumerate(_corners(base)):
        p = draw_true_profile(world, t, f"corner/{n}")
        if t.customer_type == "business":
            assert math.isclose(sum(p.facts[k] for k in RECEIPT_SHARE_KEYS), 1.0, abs_tol=1e-9)
        assert _costs(p) <= 0.85 * _volume(p) + 0.01, (n, p.facts)
        assert all(not isinstance(v, float) or v >= 0 for v in p.facts.values())


def test_declared_volume_is_a_band_not_the_truth() -> None:
    world = World(seed=9)
    for i in range(100):
        for t, band in ((RESTAURANT, 5_000), (SALARIED, 1_000)):
            p = draw_true_profile(world, t, f"band/{t.segment_id}/{i}")
            declared = activity.declared_fields(p)
            volume = declared["expected_monthly_volume"]
            assert volume % band == 0
            assert volume <= _volume(p) < volume + band
            if _volume(p) % band:
                assert volume != _volume(p)
            assert declared["occupation"] == p.industry


# ------------------------------------------------------------------ activity
def _profiled_world(seed: int, templates, *, start: date = START, end: date = END,
                    institution: Profile | None = None) -> tuple[World, list]:
    world = World(seed=seed, institution=institution)
    customers = []
    for i, t in enumerate(templates):
        p = draw_true_profile(world, t, f"population/{i}")
        customers.append(world.add_profiled_customer(p, history_start=start, end=end))
    return world, customers


def test_realized_activity_matches_the_facts(tmp_path: Path) -> None:
    for seed in range(50):
        world, customers = _profiled_world(seed, (RESTAURANT, RESTAURANT, SALARIED))
        rows = _rows(world, tmp_path / str(seed))
        for c in customers:
            accounts = [a.account_id for a in world.accounts_of(c)]
            problems = verify.mismatches(world.true_profiles[c.customer_id], rows, accounts)
            assert problems == [], (seed, c.occupation_or_industry, problems)


def test_realized_reports_shares_and_monthly_totals(tmp_path: Path) -> None:
    world, (c,) = _profiled_world(4, (RESTAURANT,))
    rows = _rows(world, tmp_path)
    p = world.true_profiles[c.customer_id]
    measured = verify.realized(rows, [a.account_id for a in world.accounts_of(c)])
    assert measured["months"] == 4  # the first and last months may be partial
    assert measured["cash_share_of_receipts"] == pytest.approx(p.facts["cash_share_of_receipts"], abs=0.05)
    assert measured["suppliers"] == p.facts["regular_suppliers"]
    whole = verify.realized(rows, [a.account_id for a in world.accounts_of(c)], period=(START, END))
    assert whole["months"] == 6
    skipped = verify.realized(rows, [a.account_id for a in world.accounts_of(c)], period=(START, END),
                              exclude=[(date(2025, 3, 10), date(2025, 3, 20))])
    assert skipped["months"] == 5


@pytest.mark.parametrize("t", BUSINESSES, ids=lambda t: t.segment_id)
def test_no_business_overdraws_over_300_seeds(t: SegmentTemplate) -> None:
    starts = (date(2025, 1, 1), date(2025, 1, 17), date(2025, 2, 27))
    for seed in range(300):
        start = starts[seed % len(starts)]
        world, _ = _profiled_world(seed, (t,), start=start, end=date(2025, 6, 30))
        world.build()  # raises on an overdraft
        assert all(world.balance(a) >= 0 for a in world.accounts)


def test_a_binding_daily_deposit_cap_is_a_mismatch(tmp_path: Path) -> None:
    cash_heavy = replace(RESTAURANT, settings={
        **RESTAURANT.settings, "cash_share_of_receipts": Range(0.4, 0.45), "monthly_revenue": Range(60_000, 80_000)})
    capped = Profile.from_dict({"limits": {"CASH_DEPOSIT": {"business": {"daily": 500}}}})
    world, (c,) = _profiled_world(1, (cash_heavy,), institution=capped)
    rows = _rows(world, tmp_path)
    problems = verify.mismatches(world.true_profiles[c.customer_id], rows,
                                 [a.account_id for a in world.accounts_of(c)])
    assert any("Share of receipts paid in cash" in p for p in problems), problems


def test_an_institution_cap_that_fits_is_honoured_without_mismatch(tmp_path: Path) -> None:
    capped = Profile.from_dict({"limits": {"CASH_DEPOSIT": {"business": {"daily": 4_000}}}})
    world, (c,) = _profiled_world(2, (RESTAURANT,), institution=capped)
    rows = _rows(world, tmp_path)
    assert verify.mismatches(world.true_profiles[c.customer_id], rows,
                             [a.account_id for a in world.accounts_of(c)]) == []
    cash = [Decimal(r["amount"]) for r in rows if r["code"] == "CASH_DEPOSIT"]
    assert cash and max(cash) <= 4_000


def test_postings_the_institution_forbids_are_dropped_and_reported(tmp_path: Path) -> None:
    with_checks = replace(RESTAURANT, settings={**RESTAURANT.settings, "check_share_of_receipts": Range(0.1, 0.1)})
    no_checks = Profile.from_dict({"offered": [c for c in Profile.default().offered if c != "CHECK_DEPOSIT"]})
    world, (c,) = _profiled_world(3, (with_checks,), institution=no_checks)
    rows = _rows(world, tmp_path)  # builds: the world drops them rather than raising
    assert not any(r["code"] == "CHECK_DEPOSIT" for r in rows)
    problems = verify.mismatches(world.true_profiles[c.customer_id], rows,
                                 [a.account_id for a in world.accounts_of(c)])
    assert any("Share of receipts paid by check" in p for p in problems), problems


def test_generated_codes_are_the_template_kinds(tmp_path: Path) -> None:
    world, customers = _profiled_world(6, (RESTAURANT, SALARIED), start=date(2024, 1, 1), end=date(2025, 6, 30))
    rows = _rows(world, tmp_path)
    for c, t in zip(customers, (RESTAURANT, SALARIED), strict=True):
        own = {a.account_id for a in world.accounts_of(c)}
        codes = {r["code"] for r in rows if r["account_id"] in own}
        foreign = any(r["counterparty_country"] not in ("", "US") for r in rows if r["account_id"] in own)
        assert codes | ({"FOREIGN"} if foreign else set()) <= t.kinds(), t.segment_id
