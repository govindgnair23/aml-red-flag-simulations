"""Validation and reproducibility guardrails."""

from __future__ import annotations

import random
from typing import Any

import numpy as np

REQUIRED_TRANSACTION_FIELDS = {
    "id",
    "amount",
    "timestamp",
    "channel",
    "transaction_type",
}



def set_random_seed(seed: int) -> int:
    """Set both Python and NumPy RNG seeds and return the seed."""
    random.seed(seed)
    np.random.seed(seed)
    return seed


def _validate_referential_consistency(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    entities = data.get("entities", [])
    accounts = data.get("accounts", [])
    transactions = data.get("transactions", [])

    entity_ids = {entity.get("id") for entity in entities if isinstance(entity, dict)}
    account_ids = {account.get("id") for account in accounts if isinstance(account, dict)}

    for account in accounts:
        if not isinstance(account, dict):
            errors.append("Account entries must be objects")
            continue
        owner_id = account.get("owner_id")
        if owner_id is not None and owner_id not in entity_ids:
            errors.append(f"Account owner_id does not exist: {owner_id}")

    for txn in transactions:
        if not isinstance(txn, dict):
            errors.append("Transaction entries must be objects")
            continue
        missing = REQUIRED_TRANSACTION_FIELDS - set(txn.keys())
        if missing:
            errors.append(f"Transaction missing required fields: {sorted(missing)}")

        from_id = txn.get("from_account_id")
        to_id = txn.get("to_account_id")
        if from_id is None and to_id is None:
            errors.append("Transaction must have at least one account reference")
        if from_id is not None and from_id not in account_ids:
            errors.append(f"Transaction from_account_id does not exist: {from_id}")
        if to_id is not None and to_id not in account_ids:
            errors.append(f"Transaction to_account_id does not exist: {to_id}")

    if not transactions:
        warnings.append("No transactions present")
    if not accounts:
        warnings.append("No accounts present")

    return errors, warnings


def _validate_required_sections(data: dict[str, Any], ontology: dict[str, Any] | None) -> list[str]:
    errors: list[str] = []
    if ontology is None:
        return errors

    required_top_level = ontology.get("required_top_level", [])
    for key in required_top_level:
        if key not in data:
            errors.append(f"Missing required top-level section: {key}")

    required_fields = ontology.get("required_fields", {})
    for section, fields in required_fields.items():
        for item in data.get(section, []):
            if not isinstance(item, dict):
                errors.append(f"Section {section} must contain objects")
                continue
            for field in fields:
                if field not in item:
                    errors.append(f"{section} entry missing field: {field}")

    return errors


def validate_constraints(
    data: dict[str, Any],
    ontology: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate minimum structural and referential constraints."""
    errors, warnings = _validate_referential_consistency(data)
    errors.extend(_validate_required_sections(data, ontology))

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }
