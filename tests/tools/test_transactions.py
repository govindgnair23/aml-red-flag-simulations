from __future__ import annotations

import pytest

from src.tools.transactions import apply_temporal_pattern, create_transaction



def test_create_transaction_has_deterministic_id() -> None:
    txn_a = create_transaction(
        from_account_id="acct_1",
        to_account_id="acct_2",
        amount=1250.0,
        timestamp="2026-01-01T00:00:00Z",
        channel="transfer",
        transaction_type="normal",
    )
    txn_b = create_transaction(
        from_account_id="acct_1",
        to_account_id="acct_2",
        amount=1250.0,
        timestamp="2026-01-01T00:00:00Z",
        channel="transfer",
        transaction_type="normal",
    )

    assert txn_a == txn_b
    assert txn_a["id"].startswith("txn_")


def test_apply_temporal_pattern_sequential_is_deterministic() -> None:
    txns = [
        create_transaction("acct_a", "acct_b", 100.0, "2026-01-01T00:00:00Z", "cash", "deposit")
        for _ in range(3)
    ]

    params = {"start": "2026-01-01T00:00:00Z", "min_gap_minutes": 5, "max_gap_minutes": 10}
    first = apply_temporal_pattern(txns, pattern="sequential", params=params, seed=5)
    second = apply_temporal_pattern(txns, pattern="sequential", params=params, seed=5)

    assert first == second
    assert [txn["timestamp"] for txn in first] == sorted(txn["timestamp"] for txn in first)


def test_apply_temporal_pattern_rejects_unknown_pattern() -> None:
    txns = [
        create_transaction("acct_a", "acct_b", 100.0, "2026-01-01T00:00:00Z", "cash", "deposit")
    ]
    with pytest.raises(ValueError):
        apply_temporal_pattern(txns, pattern="wave", params={}, seed=1)


def test_apply_temporal_pattern_refreshes_transaction_ids() -> None:
    original = create_transaction(
        from_account_id="acct_a",
        to_account_id="acct_b",
        amount=100.0,
        timestamp="2026-01-01T00:00:00Z",
        channel="transfer",
        transaction_type="normal",
    )
    txns = [original]

    updated = apply_temporal_pattern(
        txns,
        pattern="sequential",
        params={"start": "2026-01-02T00:00:00Z", "min_gap_minutes": 1, "max_gap_minutes": 1},
        seed=1,
    )

    assert updated[0]["timestamp"] != original["timestamp"]
    assert updated[0]["id"] != original["id"]

    rebuilt = create_transaction(
        from_account_id=updated[0]["from_account_id"],
        to_account_id=updated[0]["to_account_id"],
        amount=float(updated[0]["amount"]),
        timestamp=updated[0]["timestamp"],
        channel=updated[0]["channel"],
        transaction_type=updated[0]["transaction_type"],
    )
    assert updated[0]["id"] == rebuilt["id"]
