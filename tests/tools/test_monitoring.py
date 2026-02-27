from __future__ import annotations

from src.tools.monitoring import (
    compute_network_diameter,
    track_diameter_over_time,
    track_transaction_counters,
)


TRANSACTIONS = [
    {
        "id": "txn_1",
        "from_account_id": "a",
        "to_account_id": "b",
        "amount": 100.0,
        "channel": "transfer",
        "transaction_type": "normal",
        "step": 1,
    },
    {
        "id": "txn_2",
        "from_account_id": "b",
        "to_account_id": "c",
        "amount": 100.0,
        "channel": "transfer",
        "transaction_type": "sar_alert",
        "step": 2,
    },
    {
        "id": "txn_3",
        "from_account_id": None,
        "to_account_id": "c",
        "amount": 100.0,
        "channel": "cash",
        "transaction_type": "deposit",
        "step": 3,
    },
]



def test_track_transaction_counters_by_step() -> None:
    counters = track_transaction_counters(TRANSACTIONS, by_step=True)

    assert counters[1].normal_count == 1
    assert counters[2].sar_count == 1
    assert counters[3].cash_in_count == 1



def test_compute_network_diameter_has_expected_keys() -> None:
    stats = compute_network_diameter(TRANSACTIONS)

    assert {"diameter", "average_path_length", "n_components"}.issubset(stats.keys())
    assert stats["diameter"] >= 0



def test_track_diameter_over_time_returns_snapshots() -> None:
    snapshots = track_diameter_over_time(TRANSACTIONS, interval_steps=1)

    assert len(snapshots) >= 2
    assert all("step" in snapshot for snapshot in snapshots)
