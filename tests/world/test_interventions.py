from __future__ import annotations

import pytest

from redflag_sim.world import Fixed, Uniform, World, WorldInvariantError
from redflag_sim.world.interventions import InterventionConflict
from redflag_sim.world.rules import CashDeposits, Payments


def _world():
    world = World(seed=21)
    customer = world.add_customer(occupation="driver", onboarded="2025-01-01")
    world.open_account(customer, opened="2025-01-01", opening_balance=3_000)
    world.apply_normal_model(customer, start="2025-03-01", end="2025-05-31")
    return world, customer


def test_evidence_tags_only_on_added_rule_postings() -> None:
    world, customer = _world()
    world.intervene(
        customer,
        window=("2025-04-07", "2025-04-11"),
        replace="cash_deposits",
        rule=CashDeposits(count=3, amount=Uniform(9_000, 9_900)),
        evidence="rf_cash_structuring",
    )

    tagged = [t for t in world.ledger if t.evidence]
    assert len(tagged) == 3
    assert {t.evidence for t in tagged} == {"rf_cash_structuring"}
    assert all(t.code == "CASH_DEPOSIT" for t in tagged)
    assert all("2025-04-07" <= t.ts.date().isoformat() <= "2025-04-11" for t in tagged)


def test_intervention_without_evidence_flag_is_untagged() -> None:
    world, customer = _world()
    world.intervene(
        customer,
        window=("2025-04-07", "2025-04-11"),
        rule=CashDeposits(count=2, amount=Fixed(500)),
        evidence=False,
    )

    assert not any(t.evidence for t in world.ledger)


def test_intervention_that_overdraws_names_rule_and_date() -> None:
    world, customer = _world()
    world.intervene(
        customer,
        window=("2025-04-07", "2025-04-08"),
        rule=Payments(name="big_wires", code="WIRE_OUT", count=1, amount=Fixed(1_000_000)),
    )

    with pytest.raises(WorldInvariantError) as excinfo:
        world.build()
    message = str(excinfo.value)
    assert "overdraft" in message
    assert "big_wires" in message
    assert "2025-04-0" in message


def test_overlapping_replace_of_same_rule_conflicts() -> None:
    world, customer = _world()
    world.intervene(
        customer, window=("2025-04-01", "2025-04-10"), replace="cash_deposits",
        rule=CashDeposits(count=2, amount=Fixed(100)), name="first",
    )

    with pytest.raises(InterventionConflict, match="cash_deposits"):
        world.intervene(
            customer, window=("2025-04-10", "2025-04-20"), replace="cash_deposits",
            rule=CashDeposits(count=2, amount=Fixed(100)), name="second",
        )


def test_non_overlapping_replace_is_fine() -> None:
    world, customer = _world()
    world.intervene(
        customer, window=("2025-04-01", "2025-04-10"), replace="cash_deposits",
        rule=CashDeposits(count=2, amount=Fixed(100)), name="first",
    )
    world.intervene(
        customer, window=("2025-04-11", "2025-04-20"), replace="cash_deposits",
        rule=CashDeposits(count=2, amount=Fixed(100)), name="second",
    )

    assert len([t for t in world.ledger if t.evidence]) == 4


def test_duplicate_intervention_name_conflicts() -> None:
    world, customer = _world()
    world.intervene(customer, window=("2025-04-01", "2025-04-03"), rule=CashDeposits(count=1, amount=Fixed(100)))

    with pytest.raises(InterventionConflict):
        world.intervene(customer, window=("2025-05-01", "2025-05-03"), rule=CashDeposits(count=1, amount=Fixed(100)))


def test_replace_unknown_rule_rejected() -> None:
    world, customer = _world()

    with pytest.raises(WorldInvariantError, match="no normal rule"):
        world.intervene(
            customer, window=("2025-04-01", "2025-04-03"), replace="lottery",
            rule=CashDeposits(count=1, amount=Fixed(100)),
        )


def test_cash_deposits_can_use_out_of_area_branches_and_several_accounts() -> None:
    world = World(seed=5)
    customer = world.add_customer(occupation="driver", onboarded="2025-01-01")
    home = world.branches_in("NY")[0]
    world.open_account(customer, opened="2025-01-01", opening_balance=0, branch_id=home.branch_id)
    world.open_account(customer, opened="2025-01-01", opening_balance=0, branch_id=home.branch_id)
    world.intervene(
        customer,
        window=("2025-04-01", "2025-04-20"),
        rule=CashDeposits(count=12, amount=Fixed(500), branch_states=("TX", "CA"), across_accounts=True),
    )

    deposits = world.ledger
    states = {world.branch(t.branch_id).state for t in deposits}
    assert states <= {"TX", "CA"}
    assert len({t.account_id for t in deposits}) == 2


def test_rule_posting_outside_window_rejected() -> None:
    from redflag_sim.world.rules import RuleContext

    class Leaky:
        name = "leaky"

        def propose(self, ctx: RuleContext):
            return [ctx.post("x", ctx.account, "credit", "CASH_DEPOSIT", 10, "2025-06-02T10:00")]

    world, customer = _world()
    world.intervene(customer, window=("2025-04-01", "2025-04-03"), rule=Leaky())

    with pytest.raises(WorldInvariantError, match="outside"):
        world.build()


def test_replaced_rule_is_suppressed_inside_window_only() -> None:
    def world_with(replace: bool) -> World:
        world = World(seed=3)
        customer = world.add_customer(occupation="driver", onboarded="2025-01-01")
        world.open_account(customer, opened="2025-01-01", opening_balance=0)
        # A dense normal cash rule, so the window is sure to contain some of its postings.
        world.apply_normal_model(
            customer, start="2025-03-01", end="2025-05-31",
            rules=[CashDeposits(count=25, amount=Fixed(50), name="cash_deposits")],
        )
        if replace:
            world.intervene(
                customer, window=("2025-04-07", "2025-04-12"), replace="cash_deposits",
                rule=CashDeposits(count=3, amount=Fixed(9_500)),
            )
        return world

    def in_window(t) -> bool:
        return "2025-04-07" <= t.ts.date().isoformat() <= "2025-04-12"

    base = world_with(replace=False).ledger
    replaced = world_with(replace=True).ledger
    normal = [t for t in replaced if not t.evidence]

    assert any(in_window(t) for t in base)
    assert not any(in_window(t) for t in normal)
    assert [t for t in base if not in_window(t)] == normal


def test_cash_deposits_with_unknown_branch_state_rejected() -> None:
    world, customer = _world()
    world.intervene(
        customer, window=("2025-04-07", "2025-04-11"),
        rule=CashDeposits(count=2, amount=Fixed(500), branch_states=("WA",)),
    )

    with pytest.raises(WorldInvariantError, match="no branch in states"):
        world.build()


def test_reversed_window_rejected() -> None:
    world, customer = _world()

    with pytest.raises(WorldInvariantError, match="window ends before"):
        world.intervene(customer, window=("2025-04-10", "2025-04-01"), rule=CashDeposits(count=1, amount=Fixed(1)))
