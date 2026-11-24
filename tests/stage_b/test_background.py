"""The background provider: ordinary customers around the episodes."""

from __future__ import annotations

import hashlib
from datetime import date

from redflag_sim.stage_a import tools as stage_a_tools
from redflag_sim.stage_b.background import (
    BUSINESS_EVERY,
    DefaultBackground,
    build_background,
)
from redflag_sim.stage_b.combine import read_tables
from redflag_sim.world import World
from redflag_sim.world.export import export
from redflag_sim.world.institution import Profile

START, END = date(2024, 7, 1), date(2025, 6, 30)


def _build(tmp_path, name="bg", **overrides):
    values = {"seed": 41, "size": 12, "start": START, "end": END, "institution": Profile.default(),
              "branch_seed": 2222}
    values.update(overrides)
    return read_tables(build_background(tmp_path / name, **values) / "observable")


def _digest(tables) -> str:
    return hashlib.sha256(repr(tables).encode()).hexdigest()


def test_background_has_retail_and_business_customers_with_activity(tmp_path):
    tables = _build(tmp_path)
    types = [c["type"] for c in tables["customers"]]
    assert len(types) == 12 and types.count("business") == 12 // BUSINESS_EVERY
    assert len(tables["transactions"]) > 100
    assert all(START.isoformat() <= t["ts"][:10] <= END.isoformat() for t in tables["transactions"])
    assert all(a["opened_date"] < START.isoformat() for a in tables["accounts"])


def test_same_seed_same_background_and_other_seeds_differ(tmp_path):
    assert _digest(_build(tmp_path, "a")) == _digest(_build(tmp_path, "b"))
    assert _digest(_build(tmp_path, "a")) != _digest(_build(tmp_path, "c", seed=42))


def test_background_shares_the_episode_branch_table(tmp_path):
    world = World(seed=1, branch_seed=2222)
    customer = world.add_customer(occupation="chef", onboarded="2024-01-02")
    world.open_account(customer, opened="2024-01-03", opening_balance=100)
    episode = read_tables(export(world, tmp_path / "ep").observable_dir)
    assert _build(tmp_path)["branches"] == episode["branches"]


def test_background_answer_files_hold_no_evidence(tmp_path):
    build_background(tmp_path / "bg", seed=3, size=4, start=START, end=END, institution=Profile.default())
    assert (tmp_path / "bg" / "answer" / "evidence.csv").read_text().strip() == "txn_id,tag"


def test_stage_a_background_worlds_use_the_provider(tmp_path, monkeypatch):
    calls = []

    def recording(self, world, *, size, start, end):
        calls.append((size, start, end))
        return original(self, world, size=size, start=start, end=end)

    original = DefaultBackground.populate
    monkeypatch.setattr(DefaultBackground, "populate", recording)
    dirs = stage_a_tools.background_worlds(tmp_path, seeds=(1, 2), institution=Profile.default())
    assert len(dirs) == 2 and all((d / "transactions.csv").is_file() for d in dirs)
    assert calls == [(9, date(2025, 2, 1), date(2025, 7, 31))] * 2


def test_stage_b_background_customers_differ_from_each_other(tmp_path):
    tables = _build(tmp_path, size=12)
    assert len({c["onboarded_date"] for c in tables["customers"]}) >= 10
    assert len({a["opened_date"] for a in tables["accounts"]}) >= 10
    assert len({a["opening_balance"] for a in tables["accounts"]}) >= 10
    assert all(a["opened_date"] < START.isoformat() for a in tables["accounts"])


def test_seeds_that_once_overdrew_a_business_now_build(tmp_path):
    """Regression: about 1 business account in 120 went below zero over a year (zero-drift cash flow)."""
    from redflag_sim.seeding import derive_effective_seed

    for seed in (25, 36, 50):
        background_seed = derive_effective_seed(seed, {"purpose": "background"}, "r", 0)
        build_background(tmp_path / f"bg{seed}", seed=background_seed, size=20, start=START, end=END,
                         institution=Profile.default(), branch_seed=2222)


def test_small_businesses_take_in_more_than_they_pay_out(tmp_path):
    """Ordinary small businesses are profitable on average, so their balances don't drift to zero."""
    from decimal import Decimal

    from redflag_sim.world.rules import DEFAULT_SMALL_BUSINESS_RULES

    world = World(seed=7, branch_seed=2222)
    accounts = []
    for i in range(30):
        business = world.add_customer(occupation="restaurant", onboarded="2023-01-02", type="business",
                                      segment="small_business")
        accounts.append(world.open_account(business, opened="2023-01-03", opening_balance=1_000_000,
                                           product="business_checking"))
        world.apply_normal_model(business, start=START, end=END, rules=DEFAULT_SMALL_BUSINESS_RULES)
    nets = [(world.balance(a) - Decimal(1_000_000)) / 12 for a in accounts]
    assert sum(nets) / len(nets) > 1_000
    assert sum(n < 0 for n in nets) <= 3
