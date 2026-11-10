"""Counterfactual replay: same seed, one intervention changed, everything else identical."""

from __future__ import annotations

from datetime import date

from redflag_sim.world import Uniform, World
from redflag_sim.world.rules import CashDeposits

START, END = "2025-09-01", "2026-02-27"
WINDOW_START = date(2026, 2, 9)


def _world(window_days: int | None) -> World:
    world = World(seed=2026)
    maria = world.add_customer(occupation="nurse", onboarded="2025-03-01")
    world.open_account(maria, opened="2025-03-01", opening_balance=5_000)
    bystander = world.add_customer(occupation="teacher", onboarded="2025-01-01")
    world.open_account(bystander, opened="2025-01-01", opening_balance=3_000)
    world.apply_normal_model(maria, start=START, end=END)
    world.apply_normal_model(bystander, start=START, end=END)
    if window_days is not None:
        world.intervene(
            maria,
            window=(WINDOW_START, WINDOW_START.fromordinal(WINDOW_START.toordinal() + window_days - 1)),
            replace="cash_deposits",
            rule=CashDeposits(count=4, amount=Uniform(9_000, 9_900)),
            evidence="rf_cash_structuring",
        )
    world.build()
    return world


def _in_window(txn, days: int) -> bool:
    return 0 <= (txn.ts.date() - WINDOW_START).days < days


def _observable(txn):
    return (txn.txn_id, txn.account_id, txn.ts, txn.amount, txn.code, txn.branch_id)


def test_changing_window_only_changes_cash_deposits_inside_windows() -> None:
    a = _world(window_days=5)
    b = _world(window_days=9)

    outside_a = {_observable(t) for t in a.ledger if not _in_window(t, 9)}
    outside_b = {_observable(t) for t in b.ledger if not _in_window(t, 9)}
    assert outside_a == outside_b
    assert len(outside_a) > 100

    inside_a = {_observable(t) for t in a.ledger if _in_window(t, 9)}
    inside_b = {_observable(t) for t in b.ledger if _in_window(t, 9)}
    changed = inside_a ^ inside_b
    assert changed, "the two windows should place deposits differently"
    assert {row[4] for row in changed} == {"CASH_DEPOSIT"}


def test_same_intervention_settings_are_reused_across_windows() -> None:
    a = _world(window_days=5)
    b = _world(window_days=9)

    amounts_a = sorted(t.amount for t in a.ledger if t.evidence)
    amounts_b = sorted(t.amount for t in b.ledger if t.evidence)
    assert len(amounts_a) == 4
    assert amounts_a == amounts_b


def test_removing_intervention_changes_only_replaced_rule_inside_window() -> None:
    with_iv = _world(window_days=5)
    without = _world(window_days=None)

    normal_with = {_observable(t) for t in with_iv.ledger if not t.evidence}
    normal_without = {_observable(t) for t in without.ledger}
    dropped = normal_without - normal_with

    assert normal_with <= normal_without
    for txn in without.ledger:
        if _observable(txn) in dropped:
            assert txn.code == "CASH_DEPOSIT"
            assert _in_window(txn, 5)
