from __future__ import annotations

import time
from collections import Counter

import pytest

from redflag_sim.world import Uniform, World, WorldInvariantError
from redflag_sim.world.rules import DEFAULT_RETAIL_RULES, CashDeposits, Salary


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
