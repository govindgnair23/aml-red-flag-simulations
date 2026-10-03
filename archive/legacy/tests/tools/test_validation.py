from __future__ import annotations

import numpy as np

from src.tools.validation import set_random_seed, validate_constraints



def test_set_random_seed_controls_numpy_randomness() -> None:
    set_random_seed(99)
    first = float(np.random.rand())
    set_random_seed(99)
    second = float(np.random.rand())

    assert first == second



def test_validate_constraints_passes_for_consistent_payload() -> None:
    data = {
        "entities": [{"id": "ent_1"}],
        "accounts": [{"id": "acct_1", "owner_id": "ent_1"}],
        "transactions": [
            {
                "id": "txn_1",
                "from_account_id": None,
                "to_account_id": "acct_1",
                "amount": 100.0,
                "timestamp": "2026-01-01T00:00:00Z",
                "channel": "cash",
                "transaction_type": "deposit",
            }
        ],
    }

    result = validate_constraints(data)

    assert result["passed"] is True
    assert result["errors"] == []



def test_validate_constraints_detects_bad_references() -> None:
    data = {
        "entities": [{"id": "ent_1"}],
        "accounts": [{"id": "acct_1", "owner_id": "missing_ent"}],
        "transactions": [
            {
                "id": "txn_1",
                "from_account_id": "acct_missing",
                "to_account_id": None,
                "amount": 200.0,
                "timestamp": "2026-01-01T00:00:00Z",
                "channel": "transfer",
                "transaction_type": "normal",
            }
        ],
    }

    result = validate_constraints(data)

    assert result["passed"] is False
    assert any("owner_id" in error for error in result["errors"])
    assert any("from_account_id" in error for error in result["errors"])
