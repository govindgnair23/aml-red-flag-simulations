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
from redflag_sim.segments.template import Range, SegmentTemplate, validate_template
from redflag_sim.segments.truth import (
    TrueProfile,
    TrueProfileError,
    bounded_shares,
    draw_true_profile,
)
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
def _assert_in_range(t: SegmentTemplate, p: TrueProfile) -> None:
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
    if t.customer_type == "business":
        assert math.isclose(sum(p.facts[k] for k in RECEIPT_SHARE_KEYS), 1.0, abs_tol=1e-9)
    assert _costs(p) <= 0.85 * _volume(p) + 0.02, p.facts
    assert p.facts["opening_balance"] >= 2 * _costs(p) - 0.01


def test_facts_stay_inside_the_template_ranges() -> None:
    world = World(seed=11)
    for t in (RESTAURANT, LEAN, SALARIED):
        assert validate_template(t, Profile.default()) == []
        for i in range(200):
            _assert_in_range(t, draw_true_profile(world, t, f"t/{t.segment_id}/{i}"))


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


def _corners(t: SegmentTemplate, keys: list[str]) -> list[SegmentTemplate]:
    """Every combination of range ends for ``keys`` (each range pinned to its low or its high)."""
    out = []
    for ends in itertools.product((0, 1), repeat=len(keys)):
        settings = dict(t.settings)
        for key, end in zip(keys, ends, strict=True):
            v = (t.settings[key].low, t.settings[key].high)[end]
            settings[key] = Range(v, v)
        out.append(replace(t, settings=settings))
    return out


@pytest.mark.parametrize("base", [RESTAURANT, LEAN, SALARIED], ids=lambda t: t.segment_id)
def test_extreme_template_corners_keep_every_fact_in_range(base: SegmentTemplate) -> None:
    keys = [k for k, v in base.settings.items() if isinstance(v, Range) and k not in RECEIPT_SHARE_KEYS]
    world, valid, refused = World(seed=5), 0, 0
    for n, t in enumerate(_corners(base, keys)):
        if validate_template(t, Profile.default()):
            refused += 1
            continue
        valid += 1
        for j in range(5):
            _assert_in_range(t, draw_true_profile(world, t, f"corner/{n}/{j}"))
    assert valid >= 16
    if base is RESTAURANT:
        assert refused  # the costliest corners are refused at validation, never bent at draw time


def test_receipt_share_corners_stay_in_range_and_sum_to_one() -> None:
    world = World(seed=6)
    corners = _corners(RESTAURANT, list(RECEIPT_SHARE_KEYS))
    pinned = [t for t in corners if not validate_template(t, Profile.default())]
    assert len(pinned) < len(corners)  # most all-pinned corners can't reach 100% and are refused
    # each share pinned to an end, the others free: the rest must absorb the gap inside their ranges
    for key in RECEIPT_SHARE_KEYS:
        for end in ("low", "high"):
            v = getattr(RESTAURANT.settings[key], end)
            t = replace(RESTAURANT, settings={**RESTAURANT.settings, key: Range(v, v)})
            if validate_template(t, Profile.default()):
                continue
            for j in range(20):
                _assert_in_range(t, draw_true_profile(world, t, f"share/{key}/{end}/{j}"))
    ranges = {"a": Range(0.2, 0.45), "b": Range(0.45, 0.75), "c": Range(0.0, 0.1)}
    for drawn in ({"a": 0.2, "b": 0.45, "c": 0.0}, {"a": 0.45, "b": 0.75, "c": 0.1}, {"a": 0.44, "b": 0.46, "c": 0.0}):
        shares = bounded_shares(ranges, drawn)
        assert math.isclose(sum(shares.values()), 1.0, abs_tol=1e-12)
        assert all(ranges[k].low <= v <= ranges[k].high for k, v in shares.items()), shares
    exact = {"a": Range(0.3, 0.3), "b": Range(0.6, 0.6), "c": Range(0.1, 0.1)}
    assert bounded_shares(exact, {"a": 0.3, "b": 0.6, "c": 0.1}) == {"a": 0.3, "b": 0.6, "c": 0.1}
    with pytest.raises(TrueProfileError, match="100%"):
        bounded_shares({"a": Range(0.1, 0.2), "b": Range(0.1, 0.2)}, {"a": 0.1, "b": 0.1})


def test_a_template_validation_refuses_is_never_bent_at_draw_time() -> None:
    world = World(seed=7)
    no_countries = replace(RESTAURANT, settings={k: v for k, v in RESTAURANT.settings.items()
                                                 if k != "foreign_countries"})
    no_countries = replace(no_countries, settings={**no_countries.settings, "foreign_supplier_share": Range(0.1, 0.2)})
    assert validate_template(no_countries, Profile.default())
    with pytest.raises(TrueProfileError, match="country"):
        draw_true_profile(world, no_countries, "k")
    costly = replace(RESTAURANT, settings={**RESTAURANT.settings, "monthly_revenue": Range(20_000, 20_000),
                                           "rent": Range(6_000, 6_000), "employees": Range(8, 8)})
    assert validate_template(costly, Profile.default())
    with pytest.raises(TrueProfileError):
        draw_true_profile(world, costly, "k")
    short = replace(RESTAURANT, settings={**RESTAURANT.settings, "card_share_of_receipts": Range(0.1, 0.2)})
    assert validate_template(short, Profile.default())
    with pytest.raises(TrueProfileError, match="100%"):
        draw_true_profile(world, short, "k")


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


# ------------------------------------------------------------------ validation gaps (Codex I9)
def test_a_binding_card_cap_drops_no_card_purchase() -> None:
    """A $500 card cap passes validation (typical purchases fit); the rare larger draw is held under
    the cap rather than dropped, so the customer's purchases stay what the profile says."""
    from redflag_sim.segments.builtin import BUILTIN

    retail = BUILTIN["retail_salaried"]
    capped = Profile.from_dict({"limits": {"CARD_PURCHASE": {"individual": {"per_transaction": 500}}}})
    assert validate_template(retail, capped) == []
    for seed in range(40):
        counts = []
        for institution in (Profile.default(), capped):
            world, (c,) = _profiled_world(seed, (retail,), start=date(2025, 1, 1), end=date(2025, 12, 31),
                                          institution=institution)
            own = {a.account_id for a in world.accounts_of(c)}
            cards = [t for t in world.build() if t.code == "CARD_PURCHASE" and t.account_id in own]
            counts.append(len(cards))
            if institution is capped:
                assert max(t.amount for t in cards) <= 500, seed
        assert counts[0] == counts[1], (seed, counts)


@pytest.mark.parametrize(("ctype", "key"), [("individual", "monthly_income"), ("business", "monthly_revenue")])
def test_the_setting_generation_scales_from_is_required(ctype: str, key: str) -> None:
    base = SALARIED if ctype == "individual" else RESTAURANT
    missing = replace(base, settings={k: v for k, v in base.settings.items() if k != key})
    from redflag_sim.segments.vocabulary import SETTINGS

    found = validate_template(missing, Profile.default())
    assert any(SETTINGS[key].label in p and "needs" in p for p in found), found
    zero = replace(base, settings={**base.settings, key: Range(0, 0)})
    assert any(SETTINGS[key].label in p for p in validate_template(zero, Profile.default()))


@pytest.mark.parametrize("ctype", ["individual", "business"])
def test_an_empty_occupation_or_industry_list_is_refused(ctype: str) -> None:
    base = SALARIED if ctype == "individual" else RESTAURANT
    found = validate_template(replace(base, industries=()), Profile.default())
    word = "occupation" if ctype == "individual" else "industry"
    assert any(word in p for p in found), found


# ------------------------------------------------------------------ seasonality
def test_autumn_peak_raises_receipts_in_september_to_november(tmp_path: Path) -> None:
    from redflag_sim.world.rules import season_factor

    assert [season_factor("autumn_peak", m) for m in range(1, 13)] == [1.0] * 8 + [1.3] * 3 + [1.0]
    farm = replace(RESTAURANT, segment_id="family_farms", name="Family farms",
                   industries=("Oilseed and Grain Farming", "Cattle Ranching and Farming"),
                   settings={**RESTAURANT.settings, "seasonality": ("autumn_peak",)})
    assert validate_template(farm, Profile.default()) == []
    start, end = date(2025, 1, 1), date(2025, 12, 31)
    world, (c,) = _profiled_world(7, (farm,), start=start, end=end)
    assert world.true_profiles[c.customer_id].facts["seasonality"] == "autumn_peak"
    rows = _rows(world, tmp_path)
    accounts = {a.account_id for a in world.accounts_of(c)}
    receipts = [0.0] * 13
    for r in rows:
        if r["account_id"] in accounts and r["direction"] == "credit" and r["code"] in (
                "CASH_DEPOSIT", "ACH_CREDIT", "CHECK_DEPOSIT"):
            receipts[int(r["ts"][5:7])] += float(r["amount"])
    harvest, spring = sum(receipts[9:12]) / 3, sum(receipts[3:6]) / 3
    assert harvest > 1.15 * spring
    assert verify.mismatches(world.true_profiles[c.customer_id], rows, sorted(accounts),
                             period=(start, end)) == []
