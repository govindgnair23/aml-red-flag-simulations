from __future__ import annotations

from decimal import Decimal

import pytest

from redflag_sim.world import World, WorldInvariantError
from redflag_sim.world.codes import CODES
from redflag_sim.world.core import use_institution, use_institution_file
from redflag_sim.world.institution import INSTITUTION_ERROR_PREFIX, Profile


def _world_with_account(*, opening_balance: float = 100, allow_overdraft: bool = False):
    world = World(seed=1)
    customer = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    account = world.open_account(
        customer,
        opened="2025-01-10",
        opening_balance=opening_balance,
        allow_overdraft=allow_overdraft,
    )
    return world, account


def test_overdraft_rejected_at_build() -> None:
    world, account = _world_with_account(opening_balance=100)
    world.post(account, "debit", "CARD_PURCHASE", 150, "2025-01-11T12:00")

    with pytest.raises(WorldInvariantError, match="overdraft"):
        world.build()


def test_overdraft_allowed_when_account_opts_in() -> None:
    world, account = _world_with_account(opening_balance=100, allow_overdraft=True)
    world.post(account, "debit", "CARD_PURCHASE", 150, "2025-01-11T12:00")

    world.build()

    assert world.balance(account) == Decimal("-50.00")


def test_balance_checked_in_timestamp_order_not_call_order() -> None:
    world, account = _world_with_account(opening_balance=0)
    # Debit is posted first in code, but the credit happens earlier in time.
    world.post(account, "debit", "CARD_PURCHASE", 80, "2025-01-12T12:00")
    world.post(account, "credit", "PAYROLL", 100, "2025-01-11T06:00")

    world.build()

    assert world.balance(account) == Decimal("20.00")


def test_money_must_arrive_before_it_leaves() -> None:
    world, account = _world_with_account(opening_balance=0)
    world.post(account, "credit", "PAYROLL", 100, "2025-01-12T06:00")
    world.post(account, "debit", "CARD_PURCHASE", 80, "2025-01-11T12:00")

    with pytest.raises(WorldInvariantError, match="overdraft"):
        world.build()


def test_posting_before_account_open_rejected() -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="before account"):
        world.post(account, "credit", "PAYROLL", 10, "2025-01-09T06:00")


def test_account_cannot_open_before_customer_onboarded() -> None:
    world = World(seed=1)
    customer = world.add_customer(occupation="nurse", onboarded="2025-01-01")

    with pytest.raises(WorldInvariantError, match="onboarded"):
        world.open_account(customer, opened="2024-12-31", opening_balance=0)


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        (9999.999, Decimal("10000.00")),
        (9999.994, Decimal("9999.99")),
        (0.005, Decimal("0.01")),
        ("12.345", Decimal("12.35")),
    ],
)
def test_amounts_round_half_up_to_cents(raw, stored) -> None:
    world, account = _world_with_account(opening_balance=0)
    txn = world.post(account, "credit", "CASH_DEPOSIT", raw, "2025-01-11T10:00")

    assert txn.amount == stored


@pytest.mark.parametrize("amount", [0, -5, 0.004])
def test_non_positive_amount_rejected(amount) -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="amount"):
        world.post(account, "credit", "CASH_DEPOSIT", amount, "2025-01-11T10:00")


def test_unknown_code_rejected() -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="unknown transaction code"):
        world.post(account, "credit", "STRUCTURED_DEPOSIT", 10, "2025-01-11T10:00")


def test_code_inconsistent_with_direction_rejected() -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="direction"):
        world.post(account, "debit", "CASH_DEPOSIT", 10, "2025-01-11T10:00")


def test_branch_cash_outside_business_hours_rejected() -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="teller hours"):
        world.post(account, "credit", "CASH_DEPOSIT", 10, "2025-01-11T03:00")


def test_branch_cash_on_sunday_rejected() -> None:
    world, account = _world_with_account()

    # 2025-01-12 is a Sunday.
    with pytest.raises(WorldInvariantError, match="teller hours"):
        world.post(account, "credit", "CASH_DEPOSIT", 10, "2025-01-12T11:00")


def test_cash_deposit_defaults_to_account_home_branch() -> None:
    world, account = _world_with_account()

    txn = world.post(account, "credit", "CASH_DEPOSIT", 10, "2025-01-11T10:00")

    assert txn.branch_id == account.branch_id


def test_unknown_branch_rejected() -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="branch"):
        world.post(
            account, "credit", "CASH_DEPOSIT", 10, "2025-01-11T10:00", branch_id="nope"
        )


def test_transfer_preserves_total_balance() -> None:
    world = World(seed=3)
    alice = world.add_customer(occupation="teacher", onboarded="2025-01-01")
    bob = world.add_customer(occupation="chef", onboarded="2025-01-01")
    src = world.open_account(alice, opened="2025-01-01", opening_balance=500)
    dst = world.open_account(bob, opened="2025-01-01", opening_balance=200)

    out_txn, in_txn = world.transfer(src, dst, 125.50, "2025-01-05T09:30")
    world.build()

    assert world.balance(src) + world.balance(dst) == Decimal("700.00")
    assert world.balance(src) == Decimal("374.50")
    assert out_txn.ts == in_txn.ts
    assert out_txn.counterparty_account == dst.account_id
    assert in_txn.counterparty_account == src.account_id
    assert in_txn.counterparty_name == alice.name


def test_transfer_that_would_overdraw_source_rejected() -> None:
    world = World(seed=3)
    alice = world.add_customer(occupation="teacher", onboarded="2025-01-01")
    src = world.open_account(alice, opened="2025-01-01", opening_balance=50)
    dst = world.open_account(alice, opened="2025-01-01", opening_balance=0)
    world.transfer(src, dst, 60, "2025-01-05T09:30")

    with pytest.raises(WorldInvariantError, match="overdraft"):
        world.build()


def test_ids_reveal_nothing() -> None:
    world, account = _world_with_account()
    txn = world.post(
        account, "credit", "CASH_DEPOSIT", 10, "2025-01-11T10:00", evidence="rf_cash_structuring"
    )

    for value in (account.account_id, account.customer_id, txn.txn_id):
        lowered = value.lower()
        assert "rf_" not in lowered
        assert "cash" not in lowered
        assert "evidence" not in lowered
        assert not any(ch.isspace() for ch in value)


def test_overdraft_error_names_the_posting_and_date() -> None:
    world, account = _world_with_account(opening_balance=10)
    world.post(account, "debit", "CARD_PURCHASE", 50, "2025-02-03T12:00", key="c0/2025-02/rent/0")

    with pytest.raises(WorldInvariantError) as excinfo:
        world.build()

    message = str(excinfo.value)
    assert "c0/2025-02/rent/0" in message
    assert "2025-02-03" in message


def test_duplicate_posting_key_rejected() -> None:
    world, account = _world_with_account()
    world.post(account, "credit", "P2P_IN", 5, "2025-01-11T12:00", key="k")
    world.post(account, "credit", "P2P_IN", 6, "2025-01-12T12:00", key="k")

    with pytest.raises(WorldInvariantError, match="duplicate posting key"):
        world.build()


def test_timezone_aware_timestamp_rejected() -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="naive"):
        world.post(account, "credit", "P2P_IN", 5, "2025-01-11T12:00+00:00")


def test_branch_id_on_non_branch_channel_rejected() -> None:
    world, account = _world_with_account()

    with pytest.raises(WorldInvariantError, match="not a branch channel"):
        world.post(account, "debit", "CARD_PURCHASE", 5, "2025-01-11T12:00", branch_id=account.branch_id)


def test_negative_opening_balance_rejected() -> None:
    world = World(seed=1)
    customer = world.add_customer(occupation="nurse", onboarded="2025-01-01")

    with pytest.raises(WorldInvariantError, match="opening balance"):
        world.open_account(customer, opened="2025-01-10", opening_balance=-1)


def test_atm_withdrawals_over_the_daily_limit_rejected_at_build() -> None:
    world, account = _world_with_account(opening_balance=5000)
    world.post(account, "debit", "ATM_WITHDRAWAL", 600, "2025-01-11T09:00")
    world.post(account, "debit", "ATM_WITHDRAWAL", 400.01, "2025-01-11T21:30")

    with pytest.raises(WorldInvariantError, match="institution profile: .*spread them over more days or use another channel"):
        world.build()


def test_atm_withdrawals_up_to_the_limit_and_on_separate_days_are_allowed() -> None:
    world, account = _world_with_account(opening_balance=5000)
    world.post(account, "debit", "ATM_WITHDRAWAL", 600, "2025-01-11T09:00")
    world.post(account, "debit", "ATM_WITHDRAWAL", 400, "2025-01-11T21:30")
    world.post(account, "debit", "ATM_WITHDRAWAL", 1000, "2025-01-12T08:00")
    world.post(account, "debit", "CASH_WITHDRAWAL", 3000, "2025-01-13T10:00")  # teller cash has no ATM limit

    assert len(world.build()) == 4


def test_atm_daily_limit_is_per_account() -> None:
    world, account = _world_with_account(opening_balance=5000)
    other = world.open_account(world.customer_of(account), opened="2025-01-10", opening_balance=5000)
    world.post(account, "debit", "ATM_WITHDRAWAL", 1000, "2025-01-11T09:00")
    world.post(other, "debit", "ATM_WITHDRAWAL", 1000, "2025-01-11T09:30")

    assert len(world.build()) == 2


# ------------------------------------------------------------ institution profile


def _profile(**changes) -> Profile:
    data = Profile.default().to_dict()
    for key, value in changes.items():
        if key == "limits":
            data["limits"].update(value)
        else:
            data[key] = value
    return Profile.from_dict(data)


def _account(world: World, *, type: str = "individual", opening_balance: float = 50_000):
    customer = world.add_customer(occupation="owner", onboarded="2025-01-01", type=type)
    return world.open_account(customer, opened="2025-01-10", opening_balance=opening_balance)


def test_world_defaults_to_the_default_profile() -> None:
    assert World(seed=1).institution == Profile.default()


def test_type_not_offered_is_rejected_at_post() -> None:
    world = World(seed=1, institution=_profile(offered=[c for c in CODES if c != "WIRE_OUT"]))
    account = _account(world)

    with pytest.raises(WorldInvariantError, match=f"{INSTITUTION_ERROR_PREFIX}.*not offered"):
        world.post(account, "debit", "WIRE_OUT", 100, "2025-01-13T10:00")


def test_transfer_types_not_offered_are_rejected() -> None:
    off = [c for c in CODES if not c.startswith("INTERNAL_TRANSFER")]
    world = World(seed=1, institution=_profile(offered=off))
    a, b = _account(world), _account(world)

    with pytest.raises(WorldInvariantError, match="not offered"):
        world.transfer(a, b, 10, "2025-01-13T10:00")


def test_per_transaction_limit_rejected_at_post() -> None:
    world = World(seed=1, institution=_profile(limits={"WIRE_OUT": {"individual": {"per_transaction": 5000}}}))
    account = _account(world)
    world.post(account, "debit", "WIRE_OUT", 5000, "2025-01-13T10:00")

    with pytest.raises(WorldInvariantError, match="per transaction"):
        world.post(account, "debit", "WIRE_OUT", 5000.01, "2025-01-13T11:00")


def test_business_customer_uses_business_daily_limit() -> None:
    world = World(seed=1)
    business = _account(world, type="business")
    world.post(business, "debit", "CARD_PURCHASE", 9000, "2025-01-13T10:00")
    assert len(world.build()) == 1

    world = World(seed=1)
    person = _account(world)
    world.post(person, "debit", "CARD_PURCHASE", 9000, "2025-01-13T10:00")
    with pytest.raises(WorldInvariantError, match="spread them over more days or use another channel"):
        world.build()


def test_teller_hours_come_from_the_profile() -> None:
    world = World(seed=1, institution=_profile(teller_hours={"days": ["Mon", "Tue"], "open": 8, "close": 20}))
    account = _account(world)
    world.post(account, "credit", "CASH_DEPOSIT", 10, "2025-01-13T19:00")  # Monday evening

    with pytest.raises(WorldInvariantError, match="teller hours"):
        world.post(account, "credit", "CASH_DEPOSIT", 10, "2025-01-15T10:00")  # Wednesday


def test_unknown_customer_type_rejected() -> None:
    with pytest.raises(WorldInvariantError, match="trust"):
        World(seed=1).add_customer(occupation="trustee", onboarded="2025-01-01", type="trust")


def test_use_institution_applies_to_new_worlds_and_resets(tmp_path) -> None:
    custom = _profile(limits={"ATM_WITHDRAWAL": {"individual": {"daily": 2000}}})
    use_institution(custom)
    try:
        assert World(seed=1).institution == custom
        assert World(seed=1, institution=Profile.default()).institution == Profile.default()
    finally:
        use_institution(None)
    assert World(seed=1).institution == Profile.default()

    path = tmp_path / "institution.json"
    import json

    path.write_text(json.dumps(custom.to_dict()))
    use_institution_file(path)
    try:
        assert World(seed=1).institution == custom
    finally:
        use_institution(None)
    use_institution_file(tmp_path / "missing.json")  # no file: the default
    assert World(seed=1).institution == Profile.default()
