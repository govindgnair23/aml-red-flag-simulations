"""Built-in segments and the background drawn from segment templates (R92a, R94a, R97)."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from redflag_sim.seeding import derive_effective_seed
from redflag_sim.segments.builtin import BUILTIN
from redflag_sim.segments.template import validate_template
from redflag_sim.segments.truth import draw_true_profile
from redflag_sim.stage_b.allocate import allocate
from redflag_sim.stage_b.background import build_background
from redflag_sim.stage_b.background_segments import SegmentBackground
from redflag_sim.stage_b.spec import RunSpec, SegmentRef, shared_seed
from redflag_sim.world import World
from redflag_sim.world.institution import Profile

from .conftest import make_spec

START, END = date(2025, 1, 1), date(2025, 6, 30)
TABLES = ("customers", "accounts", "transactions", "branches")


def _refs() -> tuple[SegmentRef, ...]:
    return tuple(SegmentRef(t.segment_id, t.version, t.sha256()) for t in BUILTIN.values())


def _spec(run_id: str, flags: tuple[str, ...], segments: tuple[SegmentRef, ...] = ()) -> RunSpec:
    return RunSpec(run_id=run_id, flag_ids=flags, n_episodes=2, period_start=START, period_end=END,
                   seed=77, background_size=8, history_months=1, segments=segments)


def test_builtins_are_the_two_default_behaviours() -> None:
    assert sorted(BUILTIN) == ["retail_salaried", "small_business"]
    assert all(t.version == 1 and t.segment_id == k for k, t in BUILTIN.items())
    retail, business = BUILTIN["retail_salaried"].settings, BUILTIN["small_business"].settings
    assert (retail["monthly_income"].low, retail["monthly_income"].high) == (3_000, 6_000)
    assert (business["monthly_revenue"].low, business["monthly_revenue"].high) == (15_000, 30_000)
    cash = business["cash_share_of_receipts"]
    assert cash.low < 0.10 < cash.high


def test_builtins_validate_against_the_default_institution() -> None:
    for t in BUILTIN.values():
        assert validate_template(t, Profile.default()) == [], t.segment_id


def test_builtins_never_overdraw_over_300_seeds() -> None:
    starts = (date(2025, 1, 1), date(2025, 1, 17), date(2025, 2, 27))
    templates = tuple(BUILTIN.values())
    for seed in range(300):
        world = World(seed=seed)
        start = starts[seed % len(starts)]
        for t in templates:
            profile = draw_true_profile(world, t, f"sweep/{t.segment_id}")
            world.add_profiled_customer(profile, history_start=start, end=END)
        world.build()  # raises on an overdraft
        assert all(world.balance(a) >= 0 for a in world.accounts), seed


def _background(out: Path, spec: RunSpec) -> Path:
    return build_background(out, seed=shared_seed(spec, "background"), size=spec.background_size,
                            start=spec.period_start, end=spec.period_end, institution=Profile.default(),
                            branch_seed=shared_seed(spec, "branches"),
                            provider=SegmentBackground(tuple(BUILTIN.values())))


def test_background_is_identical_whatever_the_red_flags_and_run_id(tmp_path: Path) -> None:
    one = _spec("run_one", ("rf_a",), _refs())
    two = _spec("run_two", ("rf_a", "rf_b"), _refs())
    a, b = _background(tmp_path / "a", one), _background(tmp_path / "b", two)
    for table in TABLES:
        assert (a / "observable" / f"{table}.csv").read_bytes() == (b / "observable" / f"{table}.csv").read_bytes()
    assert (a / "answer" / "true_profiles.json").read_bytes() == (b / "answer" / "true_profiles.json").read_bytes()
    assert json.loads((a / "answer" / "true_profiles.json").read_text())


def test_segment_seeds_come_from_the_seed_only() -> None:
    spec = _spec("run_one", ("rf_a",), _refs())
    for purpose in ("background", "branches"):
        assert shared_seed(spec, purpose) == derive_effective_seed(77, {"purpose": purpose}, "", 0)
        assert shared_seed(spec, purpose) == shared_seed(_spec("other", ("rf_b",), _refs()), purpose)
    assert shared_seed(spec, "background") != shared_seed(spec, "branches")


def test_runs_without_segments_keep_the_old_seeds(profiles) -> None:
    spec = _spec("run_one", ("rf_a",))
    for purpose in ("background", "branches"):
        assert shared_seed(spec, purpose) == derive_effective_seed(77, {"purpose": purpose}, "run_one", 0)
    old = make_spec(["rf_cash_structuring"], n=2)
    allocation = allocate(old, profiles)
    assert {s.branch_seed for s in allocation.slots} == {
        derive_effective_seed(old.seed, {"purpose": "branches"}, old.run_id, 0)}


def test_segment_runs_share_one_branch_seed_across_run_ids(profiles) -> None:
    base = make_spec(["rf_cash_structuring"], n=2)
    seeds = set()
    for run_id in ("r1", "r2"):
        spec = RunSpec.from_dict({**base.to_dict(), "run_id": run_id,
                                  "segments": [r.to_dict() for r in _refs()]})
        seeds |= {s.branch_seed for s in allocate(spec, profiles).slots}
    assert seeds == {derive_effective_seed(base.seed, {"purpose": "branches"}, "", 0)}


def test_shared_seed_refuses_an_unknown_purpose() -> None:
    with pytest.raises(ValueError, match="purpose"):
        shared_seed(_spec("r", ("rf_a",)), "episode")


def test_segments_round_trip_and_old_specs_load_unchanged() -> None:
    spec = _spec("r", ("rf_a",), _refs())
    assert RunSpec.from_dict(json.loads(json.dumps(spec.to_dict()))) == spec
    plain = _spec("r", ("rf_a",))
    assert "segments" not in plain.to_dict()
    assert RunSpec.from_dict(plain.to_dict()).segments == ()


def test_every_background_customer_has_a_true_profile() -> None:
    world = World(seed=5)
    SegmentBackground(tuple(BUILTIN.values())).populate(world, size=7, start=START, end=END)
    assert len(world.customers) == 7
    assert set(world.true_profiles) == {c.customer_id for c in world.customers}


def test_customers_are_spread_over_the_templates() -> None:
    world = World(seed=5)
    # given out of order: templates are sorted by segment_id
    SegmentBackground((BUILTIN["small_business"], BUILTIN["retail_salaried"])).populate(
        world, size=10, start=START, end=END)
    profiles = [world.true_profiles[c.customer_id] for c in world.customers]
    assert Counter(p.segment_id for p in profiles) == {"retail_salaried": 5, "small_business": 5}
    assert [p.segment_id for p in profiles[:2]] == ["retail_salaried", "small_business"]


def test_a_background_needs_a_template() -> None:
    with pytest.raises(ValueError, match="template"):
        SegmentBackground(())


_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "segments"
_CAPPED = Profile.from_dict({"limits": {
    "CASH_DEPOSIT": {"individual": {"daily": 1_000}, "business": {"daily": 3_000}},
    "CHECK_DEPOSIT": {"business": {"per_transaction": 2_000}},
    "ACH_CREDIT": {"business": {"daily": 10_000}},
    "PAYROLL": {"individual": {"per_transaction": 4_000}},
    "BILL_PAY": {"individual": {"per_transaction": 3_000}, "business": {"per_transaction": 6_000}},
    "ACH_DEBIT": {"business": {"per_transaction": 25_000}},
    "WIRE_OUT": {"individual": {"per_transaction": 2_000}, "business": {"per_transaction": 10_000}},
    "ATM_WITHDRAWAL": {"individual": {"daily": 1_000}, "business": {"daily": 1_000}},
    "CARD_PURCHASE": {"individual": {"daily": 5_000}, "business": {"daily": 10_000}},
}})
#: Caps the highest salaries and cash takings of some templates can't fit: those are refused.
_TIGHT = Profile.from_dict({"limits": {
    "PAYROLL": {"individual": {"per_transaction": 2_500}},
    "CASH_DEPOSIT": {"business": {"daily": 1_500}},
}})


@pytest.mark.parametrize("institution", [Profile.default(), _CAPPED, _TIGHT], ids=["default", "capped", "tight"])
def test_a_valid_template_s_background_keeps_to_its_profiles(tmp_path: Path, institution: Profile) -> None:
    """Every customer drawn from a template that validates at this institution gets rows that
    agree with their true profile: no cap drops what the profile says (R89, R91)."""
    from redflag_sim.segments import verify
    from redflag_sim.segments.template import SegmentTemplate
    from redflag_sim.world.export import export

    fixtures = [SegmentTemplate.from_dict(json.loads(p.read_text())) for p in sorted(_FIXTURES.glob("*.json"))]
    templates = [t for t in (*BUILTIN.values(), *fixtures) if not validate_template(t, institution)]
    if institution == Profile.default():
        assert len(templates) == len(BUILTIN) + len(fixtures)
    assert templates
    for seed in range(30):
        world = World(seed=seed, institution=institution)
        SegmentBackground(templates).populate(world, size=2 * len(templates), start=START, end=END)
        export(world, tmp_path / str(seed))
        with (tmp_path / str(seed) / "observable" / "transactions.csv").open(newline="") as handle:
            import csv

            rows = list(csv.DictReader(handle))
        for c in world.customers:
            profile = world.true_profiles[c.customer_id]
            found = verify.mismatches(profile, rows, [a.account_id for a in world.accounts_of(c)],
                                      period=(START, END))
            assert found == [], (seed, profile.segment_id, found)
