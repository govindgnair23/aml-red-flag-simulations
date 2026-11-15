from __future__ import annotations

import time
from collections import Counter
from datetime import date

import pytest

from redflag_sim.world import Fixed, Poisson, Uniform, World, WorldInvariantError
from redflag_sim.world.codes import CODES
from redflag_sim.world.export import export
from redflag_sim.world.institution import Profile
from redflag_sim.world.rules import (
    DEFAULT_RETAIL_RULES,
    DEFAULT_SMALL_BUSINESS_RULES,
    AtmWithdrawal,
    CashDeposits,
    Payments,
    Salary,
)


def _salaried_world(seed: int = 8) -> tuple[World, object]:
    world = World(seed=seed)
    customer = world.add_customer(occupation="pharmacist", onboarded="2025-01-01")
    account = world.open_account(customer, opened="2025-01-01", opening_balance=2_000)
    world.apply_normal_model(customer, start="2025-03-01", end="2025-08-27")
    world.build()
    return world, account


def test_salaried_customer_has_regular_history_without_violations() -> None:
    world, account = _salaried_world()

    months = Counter((t.ts.year, t.ts.month) for t in world.ledger if t.code == "PAYROLL")
    rent = Counter((t.ts.year, t.ts.month) for t in world.ledger if t.code == "BILL_PAY")

    assert len(months) == 6
    assert all(n == 2 for n in months.values())
    assert len(rent) == 6
    assert all(n == 1 for n in rent.values())
    assert world.balance(account) > 0
    assert {t.code for t in world.ledger} >= {"PAYROLL", "BILL_PAY", "CARD_PURCHASE"}


def test_normal_model_postings_stay_inside_range() -> None:
    world, _ = _salaried_world()

    assert min(t.ts.date().isoformat() for t in world.ledger) >= "2025-03-01"
    assert max(t.ts.date().isoformat() for t in world.ledger) <= "2025-08-27"


def test_card_spend_happens_at_waking_hours() -> None:
    world, _ = _salaried_world()

    hours = {t.ts.hour for t in world.ledger if t.code == "CARD_PURCHASE"}
    assert hours and min(hours) >= 7 and max(hours) <= 22


def test_normal_model_is_reproducible() -> None:
    first, _ = _salaried_world(seed=3)
    second, _ = _salaried_world(seed=3)

    assert first.ledger == second.ledger


def test_rules_have_unique_names() -> None:
    names = [rule.name for rule in DEFAULT_RETAIL_RULES]
    assert len(names) == len(set(names))
    assert "cash_deposits" in names


def test_normal_model_cannot_start_before_account_opened() -> None:
    world = World(seed=1)
    customer = world.add_customer(occupation="pharmacist", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-06-01", opening_balance=0)

    with pytest.raises(WorldInvariantError, match="before"):
        world.apply_normal_model(customer, start="2025-03-01", end="2025-08-31")


def test_custom_rule_list() -> None:
    world = World(seed=1)
    customer = world.add_customer(occupation="pharmacist", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-01-01", opening_balance=0)
    world.apply_normal_model(customer, start="2025-03-01", end="2025-03-31", rules=[Salary()])

    assert {t.code for t in world.ledger} == {"PAYROLL"}


def test_three_customers_180_days_with_intervention_builds_fast() -> None:
    started = time.perf_counter()
    world = World(seed=99)
    for i in range(3):
        customer = world.add_customer(occupation="clerk", onboarded="2025-01-01")
        world.open_account(customer, opened="2025-01-01", opening_balance=3_000)
        world.apply_normal_model(customer, start="2025-03-01", end="2025-08-27")
        if i == 0:
            world.intervene(
                customer,
                window=("2025-07-07", "2025-07-11"),
                replace="cash_deposits",
                rule=CashDeposits(count=4, amount=Uniform(9_000, 9_900)),
            )
    world.build()

    # The plan targets < 1 s; the bound is loose so a busy machine doesn't fail the suite.
    assert time.perf_counter() - started < 5.0


def test_payroll_never_posts_on_a_weekend() -> None:
    # 2025-02-01 and 2025-03-01 are Saturdays; 2025-06-15 is a Sunday.
    world, _ = _salaried_world()

    payroll = [t.ts for t in world.ledger if t.code == "PAYROLL"]
    assert payroll
    assert all(ts.weekday() < 5 for ts in payroll)


def test_normal_model_can_start_mid_month_on_account_open_date() -> None:
    world = World(seed=1)
    customer = world.add_customer(occupation="clerk", onboarded="2025-03-01")
    world.open_account(customer, opened="2025-03-20", opening_balance=500)
    world.apply_normal_model(customer, start="2025-03-20", end="2025-05-31")

    world.build()

    assert min(t.ts.date().isoformat() for t in world.ledger) >= "2025-03-20"


def test_normal_model_for_another_customers_account_rejected() -> None:
    world = World(seed=1)
    alice = world.add_customer(occupation="clerk", onboarded="2025-01-01")
    bob = world.add_customer(occupation="chef", onboarded="2025-01-01")
    bobs = world.open_account(bob, opened="2025-01-01")

    with pytest.raises(WorldInvariantError, match="does not belong"):
        world.apply_normal_model(alice, start="2025-02-01", end="2025-03-31", account=bobs)


# ------------------------------------------------------------ institution profile



def _profile(**changes) -> Profile:
    data = Profile.default().to_dict()
    for key, value in changes.items():
        if key == "limits":
            data["limits"].update(value)
        else:
            data[key] = value
    return Profile.from_dict(data)


def _retail(profile: Profile, seed: int = 8) -> World:
    world = World(seed=seed, institution=profile)
    customer = world.add_customer(occupation="pharmacist", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-01-01", opening_balance=2_000)
    world.apply_normal_model(customer, start="2025-03-01", end="2025-08-27")
    return world


def test_normal_model_skips_types_not_offered() -> None:
    world = _retail(_profile(offered=[c for c in CODES if c != "ATM_WITHDRAWAL"]))
    ledger = world.build()
    assert ledger and not [t for t in ledger if t.code == "ATM_WITHDRAWAL"]


def test_normal_model_stays_within_daily_limits() -> None:
    profile = _profile(limits={"ATM_WITHDRAWAL": {"individual": {"daily": 100}}})
    world = World(seed=3, institution=profile)
    customer = world.add_customer(occupation="pharmacist", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-01-01", opening_balance=100_000)
    world.apply_normal_model(customer, start="2025-01-01", end="2025-12-31",
                             rules=(AtmWithdrawal(count=Poisson(20)),))
    totals: Counter = Counter()
    for t in world.build():
        totals[(t.account_id, t.ts.date())] += t.amount
    assert totals and max(totals.values()) <= 100


def test_manual_postings_take_the_daily_room_first() -> None:
    profile = _profile(limits={"ATM_WITHDRAWAL": {"individual": {"daily": 100}}})
    world = World(seed=3, institution=profile)
    customer = world.add_customer(occupation="pharmacist", onboarded="2025-01-01")
    account = world.open_account(customer, opened="2025-01-01", opening_balance=50_000)
    world.apply_normal_model(customer, start="2025-01-01", end="2025-01-31",
                             rules=(AtmWithdrawal(count=Poisson(40)),))
    days = [date(2025, 1, d) for d in range(1, 32)]
    for day in days:
        world.post(account, "debit", "ATM_WITHDRAWAL", 100, f"{day}T06:00")
    background = [t for t in world.build() if not t.key.startswith("manual/")]
    assert background == []


def test_narrow_teller_hours_keep_background_cash_inside_them() -> None:
    profile = _profile(teller_hours={"days": ["Tue", "Thu"], "open": 10, "close": 12})
    world = World(seed=5, institution=profile)
    business = world.add_customer(occupation="cafe", onboarded="2024-01-01", type="business")
    world.open_account(business, opened="2024-01-02", opening_balance=40_000)
    world.apply_normal_model(business, start="2025-01-01", end="2025-06-30", rules=DEFAULT_SMALL_BUSINESS_RULES)
    cash = [t for t in world.build() if t.channel == "CASH"]
    assert cash  # moved into the hours, not dropped
    assert all(t.ts.weekday() in (1, 3) and 10 <= t.ts.hour < 12 for t in cash)


def test_teller_rules_keep_their_draws_under_the_default_profile(tmp_path) -> None:
    def world():
        w = World(seed=5)
        business = w.add_customer(occupation="cafe", onboarded="2024-01-01", type="business")
        w.open_account(business, opened="2024-01-02", opening_balance=40_000)
        w.apply_normal_model(business, start="2025-01-01", end="2025-03-31", rules=DEFAULT_SMALL_BUSINESS_RULES)
        w.intervene(business, window=("2025-02-03", "2025-02-08"),
                    rule=CashDeposits(count=3, amount=Uniform(9_000, 9_500)))
        return w

    times = [(t.key, t.ts) for t in world().build() if t.channel == "CASH"]
    # Recorded under the pre-profile world core (Mon–Sat, deposits at 09:00–17:00).
    assert all(t.weekday() != 6 and 9 <= t.hour < 17 for _, t in times)
    assert times == [(t.key, t.ts) for t in world().build() if t.channel == "CASH"]


def test_normal_model_under_a_profile_is_deterministic(tmp_path) -> None:
    profile = _profile(offered=[c for c in CODES if c != "ATM_WITHDRAWAL"],
                       limits={"CARD_PURCHASE": {"individual": {"daily": 60}}})
    export(_retail(profile), tmp_path / "a")
    export(_retail(profile), tmp_path / "b")
    for name in ("transactions.csv", "accounts.csv", "customers.csv"):
        assert (tmp_path / "a" / "observable" / name).read_bytes() == (tmp_path / "b" / "observable" / name).read_bytes()


def test_intervention_breach_is_not_dropped() -> None:
    world = World(seed=8)
    customer = world.add_customer(occupation="pharmacist", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-01-01", opening_balance=20_000)
    world.apply_normal_model(customer, start="2025-03-01", end="2025-03-31")
    world.intervene(customer, window=("2025-03-10", "2025-03-10"),
                    rule=Payments(name="cash_out", code="ATM_WITHDRAWAL", count=3, amount=Fixed(500)))
    with pytest.raises(WorldInvariantError, match="institution profile: "):
        world.build()


SWITCHABLE = [c for c in CODES if c not in ("PAYROLL", "BILL_PAY", "CARD_PURCHASE", "ACH_CREDIT", "ACH_DEBIT")]


@pytest.mark.parametrize("off", [(c,) for c in SWITCHABLE if not c.startswith("INTERNAL")]
                         + [("INTERNAL_TRANSFER_IN", "INTERNAL_TRANSFER_OUT"), tuple(SWITCHABLE)])
def test_background_worlds_build_with_any_type_switched_off(tmp_path, off) -> None:
    from redflag_sim.stage_a.tools import BACKGROUND_SEEDS, background_worlds

    profile = _profile(offered=[c for c in CODES if c not in off])
    for observable in background_worlds(tmp_path, seeds=BACKGROUND_SEEDS, institution=profile):
        assert not set(off) & {line.split(",")[6] for line in (observable / "transactions.csv").read_text().splitlines()[1:]}
