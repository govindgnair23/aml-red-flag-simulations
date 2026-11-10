from __future__ import annotations

from redflag_sim.world import World


def _script(seed: int) -> World:
    world = World(seed=seed)
    alice = world.add_customer(occupation="teacher", onboarded="2025-01-01")
    bob = world.add_customer(type="business", occupation="restaurant", onboarded="2025-01-01")
    a1 = world.open_account(alice, opened="2025-01-01", opening_balance=1_000)
    b1 = world.open_account(bob, opened="2025-01-02", opening_balance=5_000, product="business_checking")
    world.post(a1, "credit", "PAYROLL", 2_100, "2025-01-15T06:00")
    world.post(a1, "debit", "CARD_PURCHASE", 42.10, "2025-01-16T13:05")
    world.transfer(b1, a1, 300, "2025-01-17T10:00")
    world.build()
    return world


def _snapshot(world: World):
    return (
        [(c.customer_id, c.name) for c in world.customers],
        [(a.account_id, a.branch_id) for a in world.accounts],
        [(t.txn_id, t.account_id, t.ts, t.amount, t.code) for t in world.ledger],
    )


def test_same_seed_same_calls_gives_identical_world() -> None:
    assert _snapshot(_script(11)) == _snapshot(_script(11))


def test_different_seed_gives_different_ids() -> None:
    first = _snapshot(_script(11))
    second = _snapshot(_script(12))

    assert first[0] != second[0]
    assert {t[0] for t in first[2]}.isdisjoint({t[0] for t in second[2]})


def test_ids_are_unique() -> None:
    world = World(seed=5)
    customer = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    account = world.open_account(customer, opened="2025-01-01", opening_balance=0)
    txns = [
        world.post(account, "credit", "P2P_IN", 1, f"2025-01-{day:02d}T12:00")
        for day in range(1, 29)
    ]

    assert len({t.txn_id for t in txns}) == len(txns)


def test_build_is_idempotent() -> None:
    world = _script(11)
    first = list(world.ledger)
    world.build()

    assert world.ledger == first
